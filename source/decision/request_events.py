"""Public execution journal and restart checkpoints; never store model reasoning."""
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import time
import uuid

LABELS={'compare_parent_recommendations':'按真实表型验证亲本推荐','unlink_run':'移除本会话运行关联','relink_run':'恢复本会话运行关联','trash_run':'将指定运行移入回收站','restore_run':'恢复运行结果','rename_run':'命名分析版本','list_run_trash':'读取结果回收站','list_runs':'查找本会话已有运行','attach_data':'保存任意数据与标签','merge_data':'追加列并保存数据版本','data_catalog':'读取追加数据目录','evaluate_predictions':'评价已有预测效果','ask_user':'确认操作或补充信息','declare_coordinates':'写入并复核 SNP 坐标声明','registration_status':'核实磁盘登记与回执','prepare_environment':'准备独立任务环境','environment_status':'读取安装进度与实际版本','cancel_environment':'取消环境构建','list_code_jobs':'定位已有脚本任务','read_code_script':'读取并提供原始脚本文件','code_environment':'检查脚本执行环境','run_code':'保存并执行自定义脚本','code_status':'核对脚本进程与产物','read_code_output':'读取脚本统计结果','fetch_data':'下载公开数据快照','cancel_code':'停止脚本任务','inventory':'读取工作区与附件','capabilities':'读取分析能力','plan_task':'确定目标与执行步骤',
 'load_skill':'读取流程规范','inspect_data':'核对附件与样本','read_input':'读取输入文件',
 'generate_breeding_report':'按育种目标生成新版决策报告','script_audit':'执行只读核对脚本','audit_pedigree':'核对子代与亲本关系','revise_decision_report':'生成新版决策报告',
 'register':'校验并登记数据','label_dataset':'保存批次标签','apply_dataset_manifest':'应用批次清单',
 'dataset_catalog':'读取批次用途','library_catalog':'读取知识库状态','supplement_batch':'追加批次输入',
 'analysis_readiness':'检查模型运行条件','analyze':'校验并提交计算','resume_analysis':'核对并继续科学计算',
 'status':'核对实际计算状态','select_run':'关联已有分析','list_results':'定位结果文件',
 'read_result':'读取结果内容','query_result':'筛选和排序结果','knowledge':'检索文献证据',
 'evidence':'整合结果与文献证据','diagnose_request':'读取实际请求诊断','plan_task':'规划目标与行动步骤','reply':'组织回答','model':'请求大模型'}
ENTRYPOINTS={'compare_parent_recommendations':['decision/parent_validation_service.py:generate','decision/parent_validation.py:compare'],'generate_breeding_report':['decision/breeding_reports.py:generate','decision/report.py:main'],'unlink_run':['decision/run_history.py:unlink'],'relink_run':['decision/run_history.py:relink'],'trash_run':['decision/run_history.py:trash'],'restore_run':['decision/run_history.py:restore'],'rename_run':['decision/run_history.py:rename'],'list_run_trash':['decision/run_history.py:trash_catalog'],'list_runs':['decision/run_context.py:catalog'],'attach_data':['decision/data_assets.py:save'],'merge_data':['decision/data_assets.py:merge'],'data_catalog':['decision/data_assets.py:catalog'],'evaluate_predictions':['decision/prediction_evaluation.py:submit'],'ask_user':['decision/chat_followup.py:request'],'declare_coordinates':['decision/coordinate_declarations.py:_declare'],'prepare_environment':['decision/environment_jobs.py:prepare','decision/environment_builder.py:perform'],'environment_status':['decision/environment_jobs.py:status'],'cancel_environment':['decision/environment_jobs.py:cancel'],'list_code_jobs':['decision/code_jobs.py:list_jobs'],'read_code_script':['decision/code_jobs.py:read_script'],'code_environment':['decision/code_jobs.py:environment'],'run_code':['decision/code_jobs.py:submit','decision/code_manager.py:perform'],'code_status':['decision/code_jobs.py:status'],'read_code_output':['decision/code_jobs.py:read_output'],'fetch_data':['decision/public_data.py:fetch'],'cancel_code':['decision/code_jobs.py:cancel'],
 'inventory':['decision/chat_runtime.py:execute'], 'capabilities':['decision/chat_capabilities.py:snapshot'],
 'load_skill':['decision/agent_skills.py:load'],'inspect_data':['decision/data_preflight.py:audit_entries'],
 'read_input':['decision/agent_data.py:read_input'],'script_audit':['decision/script_audit.py:investigate','decision/script_audit.py:run_script'],
 'audit_pedigree':['decision/pedigree_review.py:audit'],'revise_decision_report':['decision/pedigree_review.py:revise'],
 'registration_status':['decision/registration_review.py:snapshot'], 'register':['decision/chat_registration.py:normalize'],'label_dataset':['decision/dataset_dialogue.py:save_explicit'],
 'apply_dataset_manifest':['decision/dataset_manifest.py:apply'],'supplement_batch':['decision/batch_supplements.py:supplement'],
 'dataset_catalog':['decision/dataset_manifest.py:rows'],'library_catalog':['decision/chat_libraries.py:snapshot'],
 'analysis_readiness':['decision/model_availability.py:snapshot'],'analyze':['decision/chat_submission.py:prepare','decision/workspace.py:submit_plan'],
 'resume_analysis':['decision/run_recovery.py:resume'],'status':['decision/chat_panels.py:snapshot'],
 'select_run':['decision/chat_files.py:resolve_run'],'list_results':['decision/chat_files.py:file_index'],
 'read_result':['decision/agent_data.py:read_result'],'query_result':['decision/agent_data.py:query_result'],
 'knowledge':['decision/knowledge.py:prepare_answer'],'evidence':['decision/integrated_evidence.py'],
 'diagnose_request':['decision/request_diagnostics.py:collect']}
CACHE_TOOLS={'inspect_data','script_audit','audit_pedigree','revise_decision_report',
             'register','supplement_batch','label_dataset','apply_dataset_manifest'}
LABELS['preview_control_strategy']='只读预览田间对照与待确认规则'
ENTRYPOINTS['preview_control_strategy']=['decision/control_breeding_service.py:preview']
LABELS['check_action']='只读核对操作参数与授权'
ENTRYPOINTS['check_action']=['decision/action_preflight.py:check','decision/action_permissions.py:decision']


LABELS.update(inspect_results='核对已有基因注释与通路结果',reference_catalog='读取本地参考与功能注释资源')
ENTRYPOINTS.update(inspect_results=['decision/result_evidence.py:inspect'],reference_catalog=['decision/reference_assets.py:catalog','decision/reference_assets.py:preview'])

def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()


def scrub(value):
    if isinstance(value,dict):
        return {str(k):('[已隐藏]' if re.search(r'api.?key|authorization|password|secret|reasoning_content',str(k),re.I)
                        else scrub(v)) for k,v in value.items() if str(k)!='reasoning_content'}
    if isinstance(value,list):return [scrub(v) for v in value[:100]]
    if isinstance(value,str):
        value=re.sub(r'(?i)(bearer\s+|api[_-]?key\s*[:=]\s*)\S+',r'\1[已隐藏]',value)
        return re.sub(r'\bsk-[A-Za-z0-9_-]+','[已隐藏]',value)[:16000]
    if value is None or isinstance(value,(bool,int,float)):return value
    return str(value)[:1000]


def location():
    from decision.chat_activity import _CURRENT
    current=_CURRENT.get()
    if current is None:return None
    return current.path.parent/'requests'/current.row['request_id']


def read(path):
    try:
        value=json.loads(Path(path).read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):return {}


def write(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temporary=path.with_name(path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('w') as stream:
            os.chmod(temporary,0o600);json.dump(data,stream,ensure_ascii=False,indent=2)
        temporary.replace(path)
    finally:temporary.unlink(missing_ok=True)


def emit(kind,title,**fields):
    path=location()
    if path is None:return
    path.mkdir(parents=True,exist_ok=True)
    with (path/'events.jsonl').open('a+',encoding='utf8') as stream:
        os.chmod(path/'events.jsonl',0o600)
        fcntl.flock(stream,fcntl.LOCK_EX)
        stream.seek(0);sequence=sum(1 for _ in stream)+1
        stream.seek(0,2)
        stream.write(json.dumps(scrub({'sequence':sequence,'time':now(),'kind':kind,'title':title,**fields}),ensure_ascii=False)+'\n')
        stream.flush()


def history(folder,limit=160):
    try:
        rows=[]
        with (Path(folder)/'events.jsonl').open() as stream:
            for line in stream:
                try:
                    value=json.loads(line)
                    if isinstance(value,dict):rows.append(value)
                except ValueError:continue
        return rows[-limit:]
    except OSError:return []


def summarize(result):
    if not isinstance(result,dict):return {'message':'返回值类型 '+type(result).__name__}
    keys=('environment_id','manifest','manifest_sha256','image_id','packages','phase','log','job_id','state','artifacts','script_source','language','expected_outputs','stdout','stderr','exit_code','elapsed_seconds','download_id','url','sha256','bytes','message','submitted','existing_run','registered','batch','kind','scope','files_checked','total',
          'matched_rows','scanned_rows','more','audit_id','audit_passed','matched','genotype_samples',
          'pedigree_samples','missing_from_pedigree_count','extra_in_pedigree_count','conflicting_offspring_count',
          'blank_parent_count','coordinate_receipts','revision_id','report','artifact','needs_information','input_selection','executed','knowledge_status','retrieval_only','retrieval_reused','library_status','notices','error','blocked','status','cached',
          'operation','decision','reason','missing_fields','policy_code','action_policy','capability_available')
    summary={k:result[k] for k in keys if k in result}
    if 'answer' in result:summary['answer_excerpt']=str(result['answer'])[:350]
    if isinstance(result.get('files'),list):summary['files_returned']=len(result['files'])
    if isinstance(result.get('rows'),list):summary['rows_returned']=len(result['rows'])
    if isinstance(result.get('evidence'),list):summary['evidence_count']=len(result['evidence'])
    return scrub(summary) or {'message':'工具已返回实际观察'}


def input_signature(root,state,base):
    root=Path(root);base=Path(base);items=[]
    def stamp(path,label):
        try:
            info=path.stat();items.append((label,info.st_size,info.st_mtime_ns))
        except OSError:items.append((label,None,None))
    for key,value in sorted(state.get('files',{}).items()):
        relative=value.get('relative','')
        path=(base/relative).resolve()
        if path.is_relative_to(base.resolve()):stamp(path,'attachment:'+key+':'+str(value.get('sha256','')))
    for area in ('phenotype','genotype/offspring_common','environment/daily'):
        folder=root/'00_input'/area
        if folder.is_dir():
            for path in sorted(folder.rglob('*')):
                if 'input_revisions' in path.parts:continue
                if path.is_file():stamp(path,'input:'+str(path.relative_to(root)))
    return hashlib.sha256(json.dumps(items,sort_keys=True).encode()).hexdigest()


def update_checkpoint(**fields):
    path=location()
    if path is None:return
    record=read(path/'checkpoint.json');record.update(fields);write(path/'checkpoint.json',record)


def save_task(task):update_checkpoint(task=scrub(task))


def initialize(root,state,base,resume_folder=None):
    path=location()
    if path is None:return {}
    signature=input_signature(root,state,base)
    previous=read(Path(resume_folder)/'checkpoint.json') if resume_folder else {}
    changed=bool(previous and previous.get('input_signature')!=signature)
    checkpoint={'schema':1,'goal':previous.get('goal') if previous else '',
                'effective_question':previous.get('effective_question'),
                'input_signature':signature,'observations':previous.get('observations',[]) if not changed else [],
                'cache':previous.get('cache',{}) if not changed else {},'task':previous.get('task'),
                'resumed_from':Path(resume_folder).name if resume_folder else None,'inputs_changed':changed}
    write(path/'checkpoint.json',checkpoint)
    if resume_folder:
        emit('resume','恢复上次未完成目标',state='resumed',inputs_changed=changed,
             message='输入已变化，重新核对后执行；不复用旧观察。' if changed else '输入签名一致，已完成的核对和写入回执可复用。')
    return checkpoint


def continuation_context():
    path=location()
    checkpoint=read(path/'checkpoint.json') if path else {}
    if not checkpoint.get('resumed_from'):return None
    return {'original_goal':checkpoint.get('goal'),'previous_task':checkpoint.get('task'),
            'inputs_changed':checkpoint.get('inputs_changed'),
            'completed_observations':checkpoint.get('observations',[])[-16:],
            'instruction':'继续原目标，优先完成剩余步骤。已完成操作有真实回执；不要重复提交。status和结果仍需读取最新状态。输入变化时重新核对。'}


def begin_tool(name,args):
    from decision.chat_activity import mark_current
    label=LABELS.get(name,name)
    mark_current(name,label)
    call_id=uuid.uuid4().hex
    emit('tool',label,state='running',call_id=call_id,tool=name,arguments=scrub(args),entrypoints=ENTRYPOINTS.get(name,[]))
    update_checkpoint(pending={'call_id':call_id,'tool':name,'arguments':scrub(args),'started_at':now()})
    return call_id,time.monotonic()


def cached_result(name,args):
    path=location()
    if path is None or name not in CACHE_TOOLS:return None
    key=hashlib.sha256(json.dumps([name,args],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    value=read(path/'checkpoint.json').get('cache',{}).get(key)
    if not isinstance(value,dict):return None
    result=value.get('result')
    if not isinstance(result,dict):return None
    # A receipt is reusable only while its output artifact still exists.
    artifact=value.get('artifact')
    if artifact and (not Path(artifact).is_file() or hashlib.sha256(Path(artifact).read_bytes()).hexdigest()!=value.get('artifact_sha256')):
        return None
    return {**result,'cached':True,'checkpoint_reused':True}


def finish_tool(root,state,base,name,args,token,result=None,error=None):
    call_id,started=token
    if error is not None:
        from decision.chat_diagnostics import diagnostic
        observation={'error':diagnostic(error,name)};status='failed'
    else:
        observation=summarize(result)
        status='failed' if result.get('error') or result.get('blocked') else 'waiting' if result.get('needs_information') else 'reused' if result.get('checkpoint_reused') else 'finished'
    emit('tool',LABELS.get(name,name),state=status,call_id=call_id,tool=name,elapsed_seconds=round(time.monotonic()-started,2),
         entrypoints=ENTRYPOINTS.get(name,[]),observation=observation)
    path=location()
    if path is None:return
    checkpoint=read(path/'checkpoint.json')
    checkpoint.setdefault('observations',[]).append({'tool':name,'state':status,'arguments':scrub(args),'result':observation})
    checkpoint['observations']=checkpoint['observations'][-50:]
    checkpoint['pending']=None
    latest_signature=input_signature(root,state,base)
    if checkpoint.get('input_signature')!=latest_signature:checkpoint['cache']={}
    checkpoint['input_signature']=latest_signature
    if name in CACHE_TOOLS and status in ('finished','reused') and len(json.dumps(result,default=str))<40000:
        key=hashlib.sha256(json.dumps([name,args],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        cached={'result':result}
        artifact=result.get('_artifact_path')
        if artifact and Path(artifact).is_file():cached.update(artifact=artifact,artifact_sha256=hashlib.sha256(Path(artifact).read_bytes()).hexdigest())
        checkpoint.setdefault('cache',{})[key]=cached
    write(path/'checkpoint.json',checkpoint)


def pause_summary(reason,folder=None):
    path=Path(folder) if folder else location();checkpoint=read(path/'checkpoint.json') if path else {}
    task=checkpoint.get('task') or {}
    lines=['本轮暂时暂停：'+reason,'']
    if task.get('goal') or checkpoint.get('goal'):lines+=['目标：'+str(task.get('goal') or checkpoint['goal']),'']
    done=[r for r in checkpoint.get('observations',[]) if r.get('state') in ('finished','reused')]
    if done:
        lines+=['已完成：']
        for row in done[-8:]:
            detail=row.get('result',{})
            text=detail.get('message') or detail.get('answer_excerpt') or json.dumps(detail,ensure_ascii=False)
            lines.append('- '+LABELS.get(row['tool'],row['tool'])+'：'+str(text)[:220])
    else:lines+=['尚未取得已完成工具步骤的回执。']
    if checkpoint.get('phase_message'):lines+=['','暂停前记录的阶段：'+checkpoint['phase_message']]
    if task.get('remaining_requirements'):lines+=['','尚需完成：'+'；'.join(task['remaining_requirements'])]
    if checkpoint.get('next_planned_tools'):lines+=['','尚未执行的下一步工具：'+'、'.join(LABELS.get(t,t) for t in checkpoint['next_planned_tools'])]
    pending=checkpoint.get('pending')
    if pending:lines+=['','停留位置：'+LABELS.get(pending['tool'],pending['tool'])+'；执行结果尚未核实，续接前将先核对。']
    failures=[r for r in checkpoint.get('observations',[]) if r.get('state') in ('failed','waiting')]
    if failures:lines+=['','最近阻断：'+json.dumps(failures[-1].get('result'),ensure_ascii=False)[:650]]
    lines+=['','尚未确认原目标全部完成。点击“继续此请求”或回复“继续”，将携带上述步骤和回执接续；已提交的科学计算单独监控。']
    return '\n'.join(lines)
