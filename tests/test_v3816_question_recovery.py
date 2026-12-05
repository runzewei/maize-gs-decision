"""Offline request/transport regressions: evidence, timeouts and input selection."""
import copy
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch,Mock
from urllib.error import URLError

from decision.agent_task import Task
from decision.agent_loop import run
from decision.execution_intent import policy


def call(name,args,ident='a'):
    return {'tool_calls':[{'id':ident,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}

ROW={'title':'Actual paper','source':'paper.pdf','text':'A measured result in a real retrieved passage.','year':'2023'}
INSPECT='请只检查刚上传的这组2023年训练数据，暂不登记或运行分析。核对VCF的实际唯一样本数，与phenotype_raw_train.tsv的材料ID对应关系，YD_6500/PH_6500/EH_6500是否有有效实测值，请返回一张训练数据核对表。'
REGISTER='请将刚核对通过的2023年数据正式登记为训练批次train_2023_demo，使用train_2023_350.vcf、phenotype_raw_train.tsv，目标YD_6500、PH_6500、EH_6500。请返回实际登记回执，不启动模型训练。'


class Intent(unittest.TestCase):
    def test_exact_screenshot_inspection_is_read_only(self):
        p=policy(INSPECT);self.assertFalse(p['analysis_requested']);self.assertFalse(p['code_requested']);self.assertTrue(p['read_only'])
        self.assertTrue({'register','analyze','resume_analysis'}<=set(p['denied_tools']))
        task=Task(INSPECT,{},lambda:None,read_only=p['read_only'],denied_tools=p['denied_tools'])
        task.declare({'mode':'inspect','goal':'检查源附件','steps':['核对样本']});self.assertEqual(task.mode,'inspect')
    def test_register_without_training_does_not_require_analyze(self):
        p=policy(REGISTER);self.assertFalse(p['analysis_requested']);self.assertNotIn('register',p['denied_tools']);self.assertIn('analyze',p['denied_tools'])
    def test_compound_negative_verb_lists(self):
        for q in ['只检查，暂不登记或运行分析','只核对，不登记和执行分析','只查看，不注册与启动训练','请登记，不启动模型训练']:
            self.assertFalse(policy(q)['analysis_requested'],q)
    def test_positive_conditional_analysis_not_lost(self):
        self.assertTrue(policy('请先核对数据，通过后运行完整九阶段分析')['analysis_requested'])
    def test_existing_prediction_plot_remains_authorized_without_retraining(self):
        p=policy('不要重新训练，请根据已有结果绘图并解释。');self.assertTrue(p['code_requested']);self.assertFalse(p['analysis_requested'])
    def test_resume_old_false_analysis_as_inspection(self):
        state={'_resume_task':{'mode':'analyze','state':'waiting_information','id':'old','request':INSPECT,'contract':{},'steps':[],'receipts':[]}}
        p=policy(INSPECT);task=Task(INSPECT,state,lambda:None,read_only=p['read_only'],denied_tools=p['denied_tools'])
        self.assertEqual(task.mode,'inspect');self.assertTrue(task.row['intent_repaired'])
    def test_resume_old_false_analysis_as_registration(self):
        state={'_resume_task':{'mode':'analyze','state':'waiting_information','id':'old','request':REGISTER,'contract':{},'steps':[],'receipts':[]}}
        task=Task(REGISTER,state,lambda:None,read_only=False);self.assertEqual(task.mode,'register')


class Transport(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.env=patch.dict(os.environ,{'GS_CONVERSATION_DIR':self.temp.name+'/conversations','GS_LLM_TIMEOUT_SECONDS':'120','GS_LLM_MAX_OUTPUT_TOKENS':'0'});self.env.start()
        self.config={'base_url':'https://fixture.invalid/v1','api_key':'fixture-key','model':'fixture'}
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def test_default_model_timeout_is_120_not_45(self):
        from decision.agent import _chat_request
        with patch('decision.agent._provider_request',return_value={'content':'ok','finish_reason':'stop'}) as provider:
            _chat_request([],self.config,structured=True)
        self.assertEqual(provider.call_args.args[2],120)
    def test_saved_model_timeout_is_independent_of_whole_budget(self):
        from decision.agent import _chat_request
        from decision.request_budget import settings_path
        settings_path().parent.mkdir(parents=True,exist_ok=True);settings_path().write_text(json.dumps({'time_budget_seconds':600,'model_timeout_seconds':240}))
        with patch('decision.agent._provider_request',return_value='ok') as provider:_chat_request([],self.config)
        self.assertEqual(provider.call_args.args[2],240)
    def test_model_timeout_clamped_to_remaining_budget(self):
        from decision.agent import _chat_request
        from decision.request_budget import install,reset
        token=install(20,lambda:12)
        try:
            with patch('decision.agent._provider_request',return_value='ok') as provider:_chat_request([],self.config)
            self.assertEqual(provider.call_args.args[2],8)
        finally:reset(token)
    def test_connection_probe_keeps_short_explicit_timeout(self):
        from decision.agent import test_llm_connection
        with patch('decision.agent._provider_request',return_value='连接成功') as provider:test_llm_connection(self.config)
        self.assertEqual(provider.call_args.args[2],20)
    def test_optional_token_cap_is_sent_only_when_explicit(self):
        from decision.agent import _provider_request
        response=json.dumps({'choices':[{'message':{'content':'ok'},'finish_reason':'stop'}]}).encode()
        for limit in (0,4096):
            class Response(io.BytesIO):
                def __enter__(self):return self
                def __exit__(self,*args):self.close()
            with patch('urllib.request.urlopen',return_value=Response(response)) as opened:
                _provider_request([],dict(self.config,model_max_output_tokens=limit))
            body=json.loads(opened.call_args.args[0].data)
            if limit:self.assertEqual(body['max_tokens'],4096)
            else:self.assertNotIn('max_tokens',body)
    def test_invalid_limits_and_symlink_rejected(self):
        from decision.model_transport_settings import settings
        for bad in [True,0,601,1.5,'abc']:
            with self.assertRaises(ValueError):settings({'model_timeout_seconds':bad})
        from decision.request_budget import settings_path
        p=settings_path();p.parent.mkdir(parents=True,exist_ok=True);target=Path(self.temp.name)/'other';target.write_text('{}');p.symlink_to(target)
        with self.assertRaisesRegex(ValueError,'软链接'):settings()


class Evidence(unittest.TestCase):
    def test_agent_knowledge_has_no_nested_model_calls(self):
        from decision.chat_runtime import _execute
        with tempfile.TemporaryDirectory() as temp,patch('decision.knowledge.prepare_answer',return_value={'mode':'rag_retrieval','query':'q','evidence':[ROW]}) as prepare,patch('decision.agent._chat_request',side_effect=AssertionError('no nested model')),patch('decision.knowledge._chat_request',side_effect=AssertionError('no rewriting')):
            r=_execute(Path(temp),{},Path(temp),'knowledge',{'question':'q'},{'model':'slow'},[])
        self.assertTrue(r['retrieval_only']);self.assertEqual(r['knowledge_status'],'retrieved');self.assertIs(prepare.call_args.args[2],False);self.assertIsNone(prepare.call_args.args[3])
    def test_same_query_is_cached_only_inside_current_request(self):
        from decision.knowledge_retrieval import retrieve,install,reset
        with patch('decision.knowledge.prepare_answer',return_value={'evidence':[ROW],'query':'q'}) as prepare:
            token=install()
            try:
                a=retrieve('q',Path('.'));b=retrieve('q',Path('.'));self.assertTrue(b['retrieval_reused']);self.assertEqual(prepare.call_count,1)
                b['evidence'][0]['title']='changed';self.assertEqual(a['evidence'][0]['title'],'Actual paper')
            finally:reset(token)
            token=install()
            try:retrieve('q',Path('.'));self.assertEqual(prepare.call_count,2)
            finally:reset(token)
    def test_one_library_failure_keeps_successful_library(self):
        from decision.knowledge import library_search
        def search(*args,**kw):
            if kw['_target']['version']=='density':raise TimeoutError('local source timeout')
            return [dict(ROW,document_id='D')]
        statuses=[]
        with patch('decision.knowledge.index_status',return_value={'ready':False}),patch('decision.libraries.current',side_effect=lambda root,ident:{'indexed_chunks':1,'version':ident,'embedding_model':'local'}),patch('decision.knowledge.vector_search',side_effect=search):
            rows=library_search('q',Path('.'),['gs','density'],status_records=statuses)
        self.assertEqual(len(rows),1);self.assertEqual(rows[0]['library_id'],'gs');self.assertEqual(statuses[-1]['state'],'unavailable')
    def test_strict_low_level_library_search_still_surfaces_failure(self):
        from decision.knowledge import library_search,RagUnavailable
        with patch('decision.knowledge.index_status',return_value={'ready':False}),patch('decision.libraries.current',return_value={'indexed_chunks':1,'version':'a','embedding_model':'local'}),patch('decision.knowledge.vector_search',side_effect=TimeoutError):
            with self.assertRaises(RagUnavailable):library_search('q',Path('.'),['gs'])
    def test_partial_library_result_does_not_become_a_failed_question(self):
        from decision.chat_requests import outcome_for
        task=Task('解释GS',{},lambda:None)
        task.observe('knowledge',{'query':'q','evidence':[ROW],'knowledge_status':'partial_retrieval','notices':['density不可用']})
        answer,receipt=task.finish('基于成功来源回答[P1]。')
        self.assertEqual(receipt['result']['state'],'finished_with_warnings');self.assertEqual(outcome_for([receipt])[0],'finished_with_warnings')
    def test_missing_index_and_no_matches_are_distinct(self):
        from decision.knowledge_retrieval import retrieve
        with patch('decision.knowledge.prepare_answer',return_value={'mode':'no_hits','index_ready':False,'evidence':[],'answer':'索引未发布'}):self.assertEqual(retrieve('q',Path('.'))['knowledge_status'],'unavailable')
        with patch('decision.knowledge.prepare_answer',return_value={'mode':'no_hits','evidence':[],'answer':'无匹配片段'}):self.assertEqual(retrieve('q',Path('.'))['knowledge_status'],'no_hits')


class AnswerRecovery(unittest.TestCase):
    def test_synthesis_timeout_returns_actual_passages_and_partial_status(self):
        from decision.chat_requests import outcome_for
        task=Task('解释GS的文献证据',{},lambda:None)
        responses=iter([call('knowledge',{'question':'q'}),TimeoutError('read timeout')])
        def model(*args):
            r=next(responses)
            if isinstance(r,Exception):raise r
            return r
        answer,trace=run([],model,lambda *_:{'evidence':[ROW],'answer':'retrieved','knowledge_status':'retrieved'},lambda:None,task=task)
        self.assertIn('Actual paper',answer);self.assertIn('[P1]',answer);self.assertIn('尚未完成',answer);self.assertEqual(outcome_for(trace)[0],'partial')
    def test_wrapped_socket_timeout_also_preserves_evidence(self):
        responses=iter([call('knowledge',{'question':'q'}),URLError(TimeoutError('timeout'))])
        def model(*args):
            r=next(responses)
            if isinstance(r,Exception):raise r
            return r
        answer,trace=run([],model,lambda *_:{'evidence':[ROW]},lambda:None,task=Task('知识问题',{},lambda:None))
        self.assertIn('Actual paper',answer)
    def test_initial_timeout_is_not_faked_as_answer(self):
        with self.assertRaises(TimeoutError):run([],Mock(side_effect=TimeoutError),lambda *_:{},lambda:None,task=Task('问题',{},lambda:None))
    def test_authentication_error_not_hidden_as_timeout(self):
        from urllib.error import HTTPError
        with self.assertRaises(HTTPError):run([],Mock(side_effect=HTTPError('url',401,'no',{},None)),lambda *_:{},lambda:None,task=Task('问题',{},lambda:None))
    def test_output_length_continues_once_without_discarding_prose(self):
        calls=[];responses=iter([{'content':'第一段正文','finish_reason':'length'},{'content':'第二段正文','finish_reason':'stop'}])
        def model(messages,tools):calls.append((copy.deepcopy(messages),tools));return next(responses)
        answer,trace=run([],model,lambda *_:{},lambda:None,task=Task('解释GS',{},lambda:None))
        self.assertIn('第一段正文',answer);self.assertIn('第二段正文',answer);self.assertIsNone(calls[1][1]);self.assertIn('断点',calls[1][0][-1]['content'])
    def test_second_truncation_is_partial_and_keeps_both_parts(self):
        from decision.chat_requests import outcome_for
        responses=iter([{'content':'第一段','finish_reason':'length'},{'content':'第二段','finish_reason':'length'}])
        answer,trace=run([],lambda *_:next(responses),lambda *_:{},lambda:None,task=Task('解释GS',{},lambda:None))
        self.assertIn('第一段',answer);self.assertIn('第二段',answer);self.assertEqual(outcome_for(trace)[0],'partial')
    def test_continuation_timeout_preserves_generated_text(self):
        from decision.chat_requests import outcome_for
        responses=iter([{'content':'已生成正文','finish_reason':'length'},TimeoutError()])
        def model(*args):
            r=next(responses)
            if isinstance(r,Exception):raise r
            return r
        answer,trace=run([],model,lambda *_:{},lambda:None,task=Task('解释GS',{},lambda:None))
        self.assertIn('已生成正文',answer);self.assertEqual(outcome_for(trace)[0],'partial')
    def test_resume_clears_old_partial_flag(self):
        state={'_resume_task':{'mode':'inspect','id':'r','partial_answer':True,'partial_reason':'old','steps':[],'contract':{},'receipts':[]}}
        task=Task('继续',state,lambda:None);self.assertNotIn('partial_answer',task.row)


class Selection(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.base=self.root/'conversations/chat_v2';self.ident='a'*32
        self.env=patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(self.base.parent)});self.env.start()
        self.file=self.base/self.ident/'files/train.vcf';self.file.parent.mkdir(parents=True)
        self.file.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\tS1\tS2\n1\t1\tm\tA\tC\t.\tPASS\t.\tGT\t0/0\t0/1\n')
        self.state={'_session_id':self.ident,'files':{'current-file-id':{'name':'train.vcf','relative':str(self.file.relative_to(self.base))}}}
    def tearDown(self):self.env.stop();self.temp.cleanup()
    def test_typo_returns_candidates_and_never_fuzzy_binds(self):
        from decision.input_clarification import resolve_attachment,InputSelectionRequired
        with self.assertRaises(InputSelectionRequired) as caught:resolve_attachment(self.state,self.base,'trian.vcf')
        result=caught.exception.result();self.assertEqual(result['input_selection']['candidates'][0]['name'],'train.vcf');self.assertFalse(result['executed'])
    def test_missing_reference_never_implicitly_chooses_the_only_file(self):
        from decision.input_clarification import resolve_attachment,InputSelectionRequired
        with self.assertRaises(InputSelectionRequired):resolve_attachment(self.state,self.base,None)
    def test_different_same_name_files_require_choice(self):
        from decision.input_clarification import resolve_attachment,InputSelectionRequired
        self.state['files']['second']={**self.state['files']['current-file-id'],'sha256':'different'}
        with self.assertRaises(InputSelectionRequired):resolve_attachment(self.state,self.base,'train.vcf')
        self.assertEqual(resolve_attachment(self.state,self.base,'current-file-id'),'current-file-id')
    def test_foreign_attachment_path_is_not_read(self):
        from decision.input_clarification import resolve_attachment,InputSelectionRequired
        foreign=self.base/('b'*32)/'secret.vcf';foreign.parent.mkdir();foreign.write_text('secret')
        self.state['files']['foreign']={'name':'secret.vcf','relative':str(foreign.relative_to(self.base))}
        with self.assertRaises(InputSelectionRequired):resolve_attachment(self.state,self.base,'foreign')
    def test_read_input_returns_waiting_instead_of_red_error(self):
        from decision.chat_runtime import execute
        result=execute(self.root,self.state,self.base,'read_input',{'file':'trian.vcf'},{},[])
        self.assertIn('input_selection',result);self.assertIn('needs_information',result);self.assertNotIn('error',result)
    def test_form_is_created_automatically_after_tool_miss(self):
        task=Task('请只检查源附件',{},lambda:None,read_only=True);asked=[]
        result={'needs_information':['文件名不匹配'],'input_selection':{'candidates':[{'id':'f','name':'train.vcf'}]},'question':'请选择train.vcf','reason':'名称未匹配','executed':False}
        def ask(args):asked.append(args);return '请选择正确文件',{'followup_id':'c'*32,'question':args['question']}
        answer,trace=run([],lambda *_:call('read_input',{'file':'trian.vcf'}),lambda *_:result,lambda:None,task=task,ask_user=ask)
        self.assertEqual(len(asked),1);self.assertEqual(task.row['state'],'waiting_information');self.assertNotIn('error',trace[0]['result'])
    def test_batch_name_miss_is_not_corrupt_registration_receipt(self):
        from decision.registration_review import snapshot
        from decision.input_clarification import InputSelectionRequired
        from decision.chat_diagnostics import diagnostic
        with patch('decision.dataset_manifest.rows',return_value=[]),self.assertRaises(InputSelectionRequired) as caught:snapshot(self.root,self.state,['wrong_batch'])
        self.assertEqual(diagnostic(caught.exception,'registration_status')['code'],'BATCH_SELECTION_REQUIRED')
    def test_empty_registry_is_a_normal_unregistered_state(self):
        from decision.registration_review import snapshot
        result=snapshot(self.root,self.state)
        self.assertNotIn('needs_information',result);self.assertEqual(result['registration_evidence'],[]);self.assertIn('尚未登记',result['message'])
    def test_explicit_input_typo_is_caught_but_new_output_name_is_not(self):
        from decision.input_clarification import explicit_missing_reference
        self.assertIsNotNone(explicit_missing_reference('请使用trian.vcf核对样本',self.state))
        self.assertIsNone(explicit_missing_reference('请读取train.vcf，然后输出new.tsv',self.state))
        self.assertIsNone(explicit_missing_reference('例如使用example.vcf',self.state))
    def test_actual_followup_corrects_filename_and_resumes_same_goal(self):
        from decision.chat_runtime import turn
        persisted=[]
        with patch('decision.chat_runtime._chat_request',side_effect=AssertionError('must ask before model')):
            answer,trace=turn(self.root,self.state,self.base,'请只检查刚上传的trian.vcf，暂不登记或运行分析。',{},[],lambda s:persisted.append(copy.deepcopy(s)))
        ident=self.state['pending_followup']['id'];self.assertIn('train.vcf',answer)
        responses=iter([call('read_input',{'file':'current-file-id'}),{'content':'已读取当前VCF，未登记或运行分析。'}])
        with patch('decision.chat_runtime._chat_request',side_effect=lambda *_a,**_k:next(responses)),patch('decision.workspace.submit_plan',side_effect=AssertionError('no analysis')),patch('decision.uploads.register_cohort',side_effect=AssertionError('no register')):
            final,trace=turn(self.root,self.state,self.base,'补充信息：'+ident+'：请使用current-file-id，也就是train.vcf。',{},[],lambda s:None)
        self.assertIn('已读取',final);self.assertFalse(self.state.get('pending_followup'));self.assertEqual(len(self.state['files']),1)


if __name__=='__main__':unittest.main()
