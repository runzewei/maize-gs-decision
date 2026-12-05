"""Durable public task events and scope checks; no model reasoning."""
import copy,datetime,hashlib,json,re,uuid
from decision import agent_contract as contract

MODES={'conversation','inspect','register','analyze','results','report','code','environment','data'}

class Task:
    def __init__(self,question,state,persist,read_only=False,denied_tools=(),catalog=(),registered_batches=()):
        from decision.execution_intent import requested,code_requested,source_requested,environment_requested
        self.question=question;self.state=state;self.persist=persist;self.read_only=read_only
        known_aliases=state.get('batch_aliases',{})
        self.denied_tools=set(denied_tools);self.catalog=[{**r,'aliases':[a for a,b in known_aliases.items() if b==r.get('batch')]} for r in catalog]
        from decision.execution_intent import script_repair_requested
        self.script_repair = script_repair_requested(question)
        self.requires_source=source_requested(question)
        from decision.execution_intent import policy
        intent=policy(question)
        self.expected='results' if self.requires_source else 'environment' if intent['environment_requested'] else 'analyze' if intent['analysis_requested'] and 'analyze' not in self.denied_tools else 'code' if intent['code_requested'] and 'run_code' not in self.denied_tools else None
        from decision.parent_validation_intent import goal as parent_goal
        if parent_goal(question) and not read_only and not self.requires_source:self.expected='report'
        self.mode=self.expected or 'conversation';self.declared=False;self.receipts=[];self.failures={};self.repairs=0
        self.blocked_steps={};self.revision=0;self.required=contract.infer(question,self.catalog)
        self.analysis_request = question
        from decision.execution_intent import resumes_analysis
        if self.expected == 'analyze' and not read_only and resumes_analysis(question):
            history = state.get('chat_task_history', [])
            for row in reversed(history if isinstance(history, list) else []):
                if not isinstance(row, dict) or row.get('mode') != 'analyze':
                    continue
                if row.get('receipt') or row.get('state') not in ('not_submitted', 'waiting_information'):
                    break
                original = row.get('analysis_request') or row.get('request')
                if not isinstance(original, str) or not requested(original):
                    break
                # Legacy summaries truncate at 500 characters and may omit constraints.
                if 'analysis_request' not in row and len(original) >= 500:
                    break
                prior = contract.infer(original, self.catalog)
                if all(prior.get(k) for k in ('train','predictions','traits','models','workflow_scope')):
                    self.required = contract.merge(prior, self.required, self.catalog)
                    self.analysis_request = original
                break
        self.explicit_analysis_scope = copy.deepcopy(self.required) if self.expected == 'analyze' else {}
        self.registered_batches = set(registered_batches)
        previous=state.get('chat_task')
        if isinstance(previous,dict) and previous.get('state') in ('working','understanding','continuing'):
            interrupted={k:copy.deepcopy(previous.get(k)) for k in ('id','request','mode','contract','pending_call','receipt')}
            interrupted['state']='interrupted';state['last_interrupted_task']=interrupted
        self.row={'id':uuid.uuid4().hex,'request':question,'mode':self.mode,'state':'understanding',
                  'updated_at':self.now(),'steps':[],'receipt':None,'contract':self.required,'input_revision':0}
        if self.requires_source:self.row['delivery_requirement']='script_source'
        resumed=state.pop('_resume_task',None)
        inputs_changed=False
        if isinstance(resumed,dict) and resumed.get('mode') in MODES:
            # Re-evaluate the original user's authorization after an upgrade;
            # a stale 'conversation/inspect' classification is not a new veto.
            inferred=self.expected
            self.row=copy.deepcopy(resumed)
            self.mode=self.row['mode'];self.required=self.row.get('contract') or {}
            self.expected=self.mode if self.mode in ('register','analyze','report','code','environment','data') else None
            self.declared=bool(self.row.get('goal'));self.receipts=self.row.get('receipts') or []
            self.revision=self.row.get('input_revision',0)
            self.row['state']='continuing';self.row['resumed']=True
            if self.mode == inferred == 'analyze':
                self.restore_analysis_scope(registered_batches)
            if inferred=='analyze' and not read_only and self.mode in ('conversation','inspect','results') and not any(r.get('kind')=='analysis' for r in self.receipts):
                self.mode='analyze';self.expected='analyze';self.row['authorization_rechecked']=True
                self.required=contract.merge(self.required,self.explicit_analysis_scope,self.catalog)
                self.row.pop('delivery_requirement',None)
            if inferred=='code' and not read_only and self.mode in ('conversation','inspect','results'):
                self.mode='code';self.expected='code';self.row['authorization_rechecked']=True
                if not self.requires_source:self.row.pop('delivery_requirement',None)
            if self.requires_source:
                self.mode='results';self.expected='results';self.row['delivery_requirement']='script_source'
            inputs_changed=state.pop('_resume_inputs_changed',False)
            if inputs_changed:
                self.receipts=[];self.row['receipt']=None;self.row['readiness_stale']=True
        if isinstance(resumed,dict) and self.mode=='register' and not inputs_changed:
            # Old task_result omitted receipts. Recover only real successful
            # register observations whose batch is still in the fresh inventory.
            for step in self.row.get('steps',[]):
                result=step.get('result') or {}
                if step.get('tool')=='register' and step.get('state')=='finished' and not result.get('needs_information'):
                    for batch in contract.batch_names(result.get('registered')):
                        batch=self.batch_name(batch)
                        if batch in self.registered_batches and not any(r.get('batch')==batch and r.get('kind')=='registration' for r in self.receipts):
                            self.receipts.append({'kind':'registration','batch':batch,'state':'registered','recovered_from':'successful_register_step'})

        if isinstance(resumed,dict) and self.mode=='analyze' and not intent['analysis_requested'] and not any(r.get('kind')=='analysis' for r in self.receipts):
            from decision.execution_intent import inspection_only,without_negated_actions
            if inspection_only(self.question):
                self.mode='inspect';self.expected=None;self.declared=False;self.row['goal']=self.question;self.row['intent_repaired']=True
            elif not read_only and re.search(r'登记|注册',without_negated_actions(self.question)):
                self.mode=self.expected='register';self.row['intent_repaired']=True

        if not self.requires_source and not read_only and (parent_goal(self.question) or parent_goal(self.row.get('request','')) or self.row.get('expected_report_kind')=='parent_recommendation_validation'):
            self.mode=self.expected='report';self.row['expected_report_kind']='parent_recommendation_validation'
            self.row['expected_validation_mode']='truth_only' if __import__('decision.parent_validation_intent',fromlist=['truth_only']).truth_only(self.question) else 'compare'
        self.row.pop('partial_answer',None);self.row.pop('partial_reason',None)

    def restore_analysis_scope(self, registered_batches):
        """Correct identifiable legacy fields using the original request and live registry."""
        original = self.explicit_analysis_scope
        if not all(original.get(key) for key in ('train', 'predictions', 'traits')):
            return
        if not {original['train'], *original['predictions']} <= self.registered_batches:
            return
        saved = self.scope(self.required)
        if self.row.get('receipt') or any(r.get('kind') == 'analysis' for r in self.receipts):
            return
        if saved.get('train', original['train']) != original['train']:
            return
        from decision.task_scope import STAGE_ORDER
        sid = self.state.get('_session_id', '')
        prefix = 's' + sid[:16] + '_' if sid else ''
        replacements = {
            name: name[len(prefix):] for name in saved.get('predictions', [])
            if prefix and name.startswith(prefix * 2) and name not in self.registered_batches
            and name[len(prefix):] in original['predictions']
        }
        predictions = [replacements.get(name, name) for name in saved.get('predictions', [])]
        if set(predictions) - set(original['predictions']):
            return
        batch_names = set(contract.aliases(self.catalog))
        training = registered_batches.get(original['train'], {}) if isinstance(registered_batches, dict) else {}
        protected_traits = set(original['traits']) | set(training.get('traits', []))
        traits = saved.get('traits', [])
        cleaned_traits = [name for name in traits if name not in batch_names or name in protected_traits]
        if cleaned_traits != traits:
            saved['traits'] = list(dict.fromkeys([*cleaned_traits, *original['traits']]))
        if replacements:
            saved['predictions'] = list(dict.fromkeys([*predictions, *original['predictions']]))
            if 'batches' in saved:
                saved['batches'] = list(dict.fromkeys(replacements.get(name, name) for name in saved['batches']))
        if saved != self.scope(self.required):
            self.required = saved
            self.row['legacy_scope_repaired'] = True
        # Carry the saved nine-stage scope into the direct path when it agrees
        # with the user's original instruction and has no exclusions.
        if (original.get('workflow_scope') == 'complete'
                and saved.get('workflow_scope', 'complete') == 'complete'
                and set(saved.get('requested_stages', [])) == set(STAGE_ORDER)
                and not saved.get('excluded_stages') and not original.get('excluded_stages')):
            self.explicit_analysis_scope = {**original, 'requested_stages': list(STAGE_ORDER)}

    def batch_name(self,value):
        dynamic=self.state.get('dataset_plan') or {}
        live=dynamic.get('datasets',[]) if isinstance(dynamic,dict) else []
        names={**contract.aliases(self.catalog),**contract.aliases(live),**self.state.get('batch_aliases',{})}
        exact = {row['batch'] for row in [*self.catalog, *live]}
        seen=set()
        while isinstance(value,str) and value not in exact and value in names and names[value]!=value and value not in seen:
            seen.add(value);value=names[value]
        return value

    def scope(self,value):
        value=contract.canonical(copy.deepcopy(value),self.catalog)
        if 'train' in value:value['train']=self.batch_name(value['train'])
        for key in ('predictions','batches'):
            if key in value:value[key]=list(dict.fromkeys(self.batch_name(n) for n in value[key]))
        for update in value.get('updates',[]):update['batch']=self.batch_name(update['batch'])
        return value

    def registration_names(self):
        plan=self.state.get('dataset_plan') or {}
        live=plan.get('datasets',[]) if isinstance(plan,dict) else []
        display={self.batch_name(r['batch']):r.get('display_batch',r['batch']) for r in [*self.catalog,*live]}
        for alias,batch in self.state.get('batch_aliases',{}).items():
            display.setdefault(self.batch_name(batch),alias)
        confirmed={self.batch_name(r['batch']):r for r in self.receipts if r.get('kind')=='registration'}
        return [display.get(b,b)+('（'+str(r['samples'])+'个样本）' if r.get('samples') is not None else '') for b,r in confirmed.items()]

    @staticmethod
    def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()

    @property
    def blockers(self):return list(dict.fromkeys(x for values in self.blocked_steps.values() for x in values))

    def save(self):
        self.required=self.scope(self.required)
        self.row.update(mode=self.mode,updated_at=self.now(),contract=self.required,input_revision=self.revision,
                        active_blockers=self.blockers,receipts=self.receipts)
        history=self.state.get('chat_task_history',[])
        history=[r for r in history if isinstance(r,dict) and r.get('id')!=self.row['id']] if isinstance(history,list) else []
        self.state['chat_task_history']=[*history,{'id':self.row['id'],'mode':self.mode,'state':self.row['state'],
            'request':self.question[:500],'analysis_request':self.analysis_request,'receipt':self.row.get('receipt')}][-20:]
        self.state['chat_task']=self.row;self.persist()
        from decision.request_events import save_task
        save_task(self.row)

    def declare(self,args):
        mode=args['mode']
        if mode not in MODES or not isinstance(args.get('goal'),str) or not isinstance(args.get('steps'),list) or not all(isinstance(s,str) for s in args['steps']):raise ValueError('任务计划需要有效mode、goal和步骤数组')
        if self.expected and mode!=self.expected:raise ValueError('本轮最终目标为'+self.expected+'；核对是前置步骤，不能把目标降为只读报告')
        if self.read_only and not (self.state.get('_authorization_context',{}).get('routine') or self.state.get('_authorization_context',{}).get(mode)) and mode in ('analyze','register','report','code','environment'):raise ValueError('本轮只询问方法或条件，不能将提问改成执行任务')
        if mode=='code' and 'run_code' in self.denied_tools:raise ValueError('用户明确要求不执行代码，不能将本轮改成脚本执行任务')
        if mode=='analyze' and 'analyze' in self.denied_tools:raise ValueError('用户明确要求本轮不运行分析，不能更改任务授权')
        self.required=contract.merge(self.scope(self.required),self.scope(args.get('contract') or {}),self.catalog)
        self.mode=mode;self.declared=True;self.row.update(goal=args['goal'],planned_steps=args['steps']);self.save()
        if mode in ('analyze','register','report','code','environment','data'):self.expected=mode
        from decision.request_events import emit,update_checkpoint
        emit('plan','本轮目标与行动计划',state='planned',goal=args['goal'],steps=args['steps'])
        update_checkpoint(goal=args['goal'])
        return {'task_id':self.row['id'],'mode':mode,'contract':self.required,'steps':args['steps'],
                'completion_rule':'登记须取得逐批回执；分析须取得范围匹配提交回执；code须脚本成功退出并生成校验通过的产物。计划和提交均不等于计算完成。'}

    def prepare_call(self,name,args,*,for_confirmation=False):
        args=copy.deepcopy(args)
        if self.script_repair and name == 'run_code' and not args.get('parent_job'):
            raise ValueError('修复失败脚本需要指定 parent_job。用 list_code_jobs 找到对应失败任务，read_code_script 读取原脚本与错误。')
        if name=='compare_parent_recommendations':
            from decision.parent_validation_intent import truth_only
            if truth_only(self.question):args['mode']='truth_only'
        if name=='declare_coordinates':
            from decision.coordinate_declarations import validate_request,claimed_version
            if not (validate_request(self.question,args) or for_confirmation and claimed_version(self.question,args)):
                raise ValueError('坐标版本须来自用户明确声明；不能猜测版本或把源坐标直接标成另一版本')
            mentioned={ident for label,ident in contract.aliases(self.catalog).items()
                       if re.search(r'(?<![A-Za-z0-9_])'+re.escape(label)+r'(?![A-Za-z0-9_])',self.question)}
            names={self.batch_name(name) for name in args['batches']}
            if mentioned and not names<=mentioned:
                raise ValueError('本次坐标声明仅适用于用户指定的批次')
        if name=='analyze':
            from decision.execution_intent import recompute_requested
            rerun = recompute_requested(self.question)
            if args.get('recompute') and not rerun:
                raise ValueError('尚未明确要求独立重跑。请先复用原任务，或询问用户是否新建一次计算；已有结果保留')
            if rerun:
                args['recompute'] = True
                args.setdefault('recompute_reason', '用户明确要求新建独立运行，保留已有结果')
            if self.analysis_request != self.question:
                args["request"] = self.analysis_request
            actual=contract.canonical(args,self.catalog)
            for key in ('train','predictions','traits','models','workflow_scope','requested_stages','excluded_stages'):
                if key in self.required and key not in actual:actual[key]=copy.deepcopy(self.required[key])
            issues=contract.missing(self.required,actual)
            if issues:raise ValueError('分析参数未覆盖本轮任务：'+'；'.join(issues))
            args.update(actual)
        if name=='supplement_batch' and args.get('replace'):
            from decision.execution_intent import allows_replace
            if not allows_replace(self.question,args.get('batch'),self.catalog,args.get('kind')):raise ValueError('本轮未明确授权替换该批次观测；请先预览差异，不得为通过校验设置replace=true')
        return args

    def start_call(self,name,args,ident):
        encoded=json.dumps(args,ensure_ascii=False,sort_keys=True)
        self.row['pending_call']={'id':ident,'tool':name,'arguments':copy.deepcopy(args),
            'arguments_sha256':hashlib.sha256(encoded.encode()).hexdigest(),'input_revision':self.revision,'started_at':self.now()}
        self.row['state']='working';self.save()

    def explicit_analysis_args(self):
        """Recover a complete user instruction without trusting prose as a receipt."""
        scope = self.explicit_analysis_scope
        if self.read_only or self.mode != 'analyze' or self.blockers or self.satisfied():
            return None
        if not all(scope.get(key) for key in ('train', 'predictions', 'traits')):
            return None
        if not {scope['train'], *scope['predictions']} <= self.registered_batches:
            return None
        # A direct submission must not skip requested data changes or confirmation.
        if re.search(r'追加|补齐|补登记|补充|绑定|替换|更正|上传|先确认|等我|确认后再|先给.*计划|先给.*方案|候选方案|天气情景|历史天气|仅作|模拟', self.analysis_request):
            return None
        if re.search(r'只在|仅在|限定|按.{0,12}地点|不使用|排除|跳过|不做|换用|改用|observed_only|辅助映射|交叉验证|参数|线程', self.analysis_request):
            return None
        return {'request': self.analysis_request, 'purpose': 'predict',
                **{key: copy.deepcopy(scope[key]) for key in
                   ('train', 'predictions', 'traits', 'models', 'workflow_scope',
                    'requested_stages', 'excluded_stages') if key in scope}}

    def observe(self,name,result,args=None):
        args=args or {};result=copy.deepcopy(result)
        if result.get('cached') and not result.get('checkpoint_reused'):
            self.row.pop('pending_call',None);self.save();return
        if name in ('plan_task','load_skill'):
            self.row.pop('pending_call',None);self.save();return
        failed=bool(result.get('error') or result.get('blocked'));waiting=result.get('needs_information')
        entity=args.get('batch') or args.get('train') or args.get('job_id') or '*';key=name+':'+str(entity)
        step={'tool':name,'entity':entity,'state':'failed' if failed else 'waiting' if waiting else 'finished',
              'arguments':copy.deepcopy(args),'input_revision':self.revision,'finished_at':self.now()}
        step['result']={k:result[k] for k in ('submitted','existing_run','registered','batch','kind','preview','scope','script_source','error','blocked','needs_information','diagnostic','script_failure') if k in result}
        if name=='knowledge':
            self.row.setdefault('knowledge_queries',{})[str(result.get('query') or args.get('question',''))]={
                'state':result.get('knowledge_status','failed' if failed else 'retrieved'),
                'evidence_count':len(result.get('evidence',[])),'notices':result.get('notices',[]),'library_status':result.get('library_status',[])}
        self.row['steps'].append(step);self.row.pop('pending_call',None)
        if self.script_repair and name == 'code_status' and args.get('job_id') not in self.row.get('code_jobs', {}):
            # History is evidence for repair, not the outcome of this turn.
            self.save()
            return
        if name=='registration_status':
            for evidence in result.get('registration_evidence',[]):
                if evidence.get('verified_from_disk') and evidence.get('audit_sha256'):
                    self.receipts.append({**evidence,'batch':self.batch_name(evidence['batch'])})
        if name in ('prepare_environment','environment_status') and result.get('environment_id'):
            self.row.setdefault('environment_jobs',{})[result['environment_id']]={'state':result.get('state')}
        if name in ('run_code','evaluate_predictions','code_status') and result.get('job_id'):
            if self.mode in ('conversation','inspect','results','data'):
                self.mode='code';self.expected='code'
            self.row.setdefault('code_jobs',{})[result['job_id']]={k:result[k] for k in ('state','artifacts','message') if k in result}
        if failed and not result.get('schema_error'):
            from decision.chat_diagnostics import tool_error
            self.failures[key]=tool_error(result)+('\n'+result['log'][-2500:] if name in ('prepare_environment','environment_status') and result.get('log') else '')+('\n'+result['stderr'][-1800:] if name in ('run_code','evaluate_predictions','code_status') and result.get('stderr') else '')
        else:self.failures.pop(key,None)
        if waiting:self.blocked_steps[key]=[str(x) for x in waiting]
        elif not failed:self.blocked_steps.pop(key,None)
        if not failed and not waiting:
            if name in ('analyze','resume_analysis') and (result.get('submitted') or result.get('existing_run')) and result.get('status')!='interrupted':
                scope=contract.canonical(result.get('scope') or {},self.catalog)
                self.receipts.append({'kind':'analysis','run':result.get('submitted') or result['existing_run'],
                    'state':'submitted' if result.get('submitted') else 'associated','pid':result.get('pid'),'scope':scope})
                self.blocked_steps={}
            elif name in ('prepare_environment','environment_status') and result.get('environment_id'):
                self.row.setdefault('environment_jobs',{})[result['environment_id']]={'state':result.get('state')}
                if result.get('state')=='ready':self.receipts.append({'kind':'environment','state':'environment_ready','environment_id':result['environment_id'],'image_id':result['image_id']})
            elif name=='read_code_script' and result.get('script_source'):
                self.receipts.append({'kind':'script_source','state':'delivered',**result['script_source']})
            elif name in ('run_code','evaluate_predictions','code_status') and result.get('job_id'):
                self.row.setdefault('code_jobs',{})[result['job_id']]={k:result[k] for k in ('state','artifacts','message') if k in result}
                if result.get('state')=='completed' and result.get('artifacts'):
                    self.receipts.append({'kind':'code','job_id':result['job_id'],'state':'generated','artifacts':result['artifacts'],'script_sha256':result.get('script_sha256')})
            elif name in ('revise_decision_report','generate_breeding_report','compare_parent_recommendations') and result.get('report'):
                for old in self.row['steps']:
                    if old.get('tool')=='run_code' and old.get('state')=='failed' and '缺少参数' in str(old.get('result')):old['recovered']=True
                self.receipts.append({'kind':'report','run':result.get('run'),'report':result['report'],'revision_id':result.get('revision_id'),'state':'generated','report_kind':result.get('report_kind'),'mode':result.get('mode')})
            elif name=='register' and result.get('registered'):
                for batch in contract.batch_names(result['registered']):
                    record={'kind':'registration','batch':self.batch_name(batch),'state':'registered'}
                    if isinstance(result['registered'],dict):record.update({k:result['registered'][k] for k in ('samples','sites','traits','weather_mode','parent_map_uploaded','pedigree_known') if k in result['registered']})
                    self.receipts.append(record)
                    # A verified registration resolves earlier labelling or
                    # registration failures for this identity, not other batches.
                    for oldkey in list(self.failures):
                        oldtool,oldentity=oldkey.split(':',1)
                        if oldtool in ('label_dataset','register') and self.batch_name(oldentity)==record['batch']:self.failures.pop(oldkey,None)
                    for old in self.row['steps']:
                        if old.get('tool') in ('label_dataset','register') and old.get('state')=='failed' and self.batch_name(old.get('entity'))==record['batch']:old['recovered']=True
            elif result.get('data_saved') and result.get('data_asset'):
                asset=result['data_asset']
                self.receipts.append({'kind':'data','state':'finished','data_id':asset['data_id'],'name':asset['name'],'batch':asset.get('batch'),'usage':asset['usage']})
                if self.mode in ('conversation','inspect','register'):
                    self.mode='data';self.expected='data'
            elif name=='declare_coordinates' and result.get('coordinate_receipts'):
                self.receipts.extend({'kind':'coordinate',**row} for row in result['coordinate_receipts'])
            elif name=='supplement_batch' and not result.get('preview'):
                self.receipts.append({'kind':'registration','batch':result.get('batch'),'state':'supplemented',
                    'input_kind':result.get('kind'), 'sites':list(result.get('weather',{})) if result.get('weather') else result.get('sites',[]),
                    'auxiliary_traits':result.get('auxiliary_traits',[]),'files':[r.get('attachment_id') for r in result.get('sources',[])]})
            if name in ('declare_coordinates','register','supplement_batch','label_dataset','apply_dataset_manifest') and not result.get('preview') and not result.get('checkpoint_reused'):
                self.revision+=1
                # Conditions from the old revision must be rechecked, not
                # interpreted as either still blocked or automatically ready.
                self.blocked_steps={};self.row['readiness_stale']=True
            elif name=='analysis_readiness':self.row['readiness_stale']=False
            if self.mode=='conversation' and name in ('analyze','resume_analysis','register','supplement_batch','revise_decision_report','generate_breeding_report'):
                self.mode='report' if name in ('revise_decision_report','generate_breeding_report') else 'analyze' if name in ('analyze','resume_analysis') else 'register'
        self.row['state']='working';self.save()

    def missing(self):
        if self.requires_source:
            return [] if any(r.get('kind')=='script_source' and r.get('sha256') and r.get('filename') for r in self.receipts) else ['尚未取得当时保存的原脚本文件及下载回执']
        if self.mode=='data':
            done={r['name'] for r in self.receipts if r['kind']=='data'}
            missing=set(self.required.get('data_names',[]))-done
            return ['尚缺数据保存回执：'+', '.join(sorted(missing))] if missing else ([] if done else ['尚无数据版本保存回执'])
        if self.mode=='environment':return [] if any(r['kind']=='environment' and r.get('image_id') for r in self.receipts) else ['尚无环境构建验证及实际版本清单回执']
        if self.mode=='code':
            receipts=[r for r in self.receipts if r['kind']=='code']
            if not receipts:return ['尚无脚本成功退出及实际产物回执']
            if re.search(r'图|横坐标|纵坐标|plot|chart',self.question,re.I) and not any(__import__('pathlib').Path(a['path']).suffix.lower() in ('.png','.jpg','.jpeg','.webp','.pdf','.svg') for r in receipts for a in r.get('artifacts',[])):return ['绘图请求尚未生成图片或PDF']
            paths=[a['path'] for r in receipts for a in r.get('artifacts',[])]
            required=self.required.get('deliverables',[])
            missing=[]
            for item in required:
                target=item.lower().lstrip('.')
                if target in ('png','pdf','svg','csv','tsv') and not any(p.lower().endswith('.'+target) for p in paths):missing.append(item)
                elif target=='script' and not any(r.get('script_sha256') for r in receipts):missing.append(item)
                elif '.' in target and '/' not in target and item not in paths:missing.append(item)
            if missing:return ['用户要求的产物仍缺：'+', '.join(missing)]
            return []
        if self.mode=='report':
            expected=self.row.get('expected_report_kind')
            expected_mode=self.row.get('expected_validation_mode')
            valid=any(r['kind']=='report' and (not expected or r.get('report_kind')==expected) and (not expected_mode or r.get('mode')==expected_mode) for r in self.receipts)
            return [] if valid else ['尚无按真实表型重新推荐亲本并完成所需对照的报告；预测误差、描述统计或旧预测名单不能代替该目标'] if expected else ['尚无新版报告文件及生成回执']
        if self.mode=='register':
            done={self.batch_name(r['batch']) for r in self.receipts if r['kind']=='registration'}
            absent={self.batch_name(n) for n in self.required.get('batches',[])}-done
            problems=['尚未取得批次登记回执：'+', '.join(sorted(absent))] if absent else ([] if done else ['尚无登记回执'])
            for update in self.required.get('updates',[]):
                matching=[r for r in self.receipts if self.batch_name(r.get('batch'))==self.batch_name(update['batch']) and r.get('input_kind')==update['kind']]
                def covers(r):
                    return set(update.get('sites',[]))<=set(r.get('sites',[])) and set(update.get('auxiliary_traits',[]))<=set(r.get('auxiliary_traits',[])) and (not update.get('file') or update['file'] in r.get('files',[]))
                if not any(covers(r) for r in matching):problems.append('尚无匹配的追加回执：'+update['batch']+'/'+update['kind'])
            return problems
        if self.mode=='analyze':
            receipts=[r for r in self.receipts if r['kind']=='analysis']
            if not receipts:return ['尚无分析提交回执']
            scopes=[contract.missing(self.required,r['scope'],execution=True) for r in receipts]
            if any(not s for s in scopes):return []
            return min(scopes,key=len)
        return []

    def satisfied(self):return not self.missing()

    def correction(self):
        live_env=[i for i,r in self.row.get('environment_jobs',{}).items() if r.get('state') in ('queued','building')]
        if live_env and not self.blockers and self.repairs<2:
            self.repairs+=1
            return '环境正在后台安装。只用environment_status读取已有环境的状态与日志，不能重复prepare_environment。ready后使用environment_id继续原目标：'+','.join(live_env)
        if self.satisfied() or self.blockers or self.repairs>=2:return None
        self.repairs+=1;self.row['state']='continuing';self.save();self.expected=self.mode
        if self.requires_source:return '用户只要求取得之前实际运行的原脚本。不要重画图、重训、run_code或要求再次确认。用inventory/list_code_jobs定位本会话任务，调用read_code_script交付原文件；read_code_output不能读取/code。若原文件缺失，报告实际错误，不能重写相似脚本冒充。'
        if self.mode=='code':
            live=[ident for ident,row in self.row.get('code_jobs',{}).items() if row.get('state') in ('queued','running','waiting_environment')]
            if live:return '用户图表任务已提交但仍在执行。仅对已有job_id调用code_status（wait_seconds=20）等待；不得重新run_code或重训。取得实际产物后read_code_output解释：'+','.join(live)
            return '用户的编程分析/绘图尚未完成。若尚未提交，依据已读真实表头编写完整脚本并run_code；已有失败job时先读code_status的stderr，修正后run_code带parent_job。取得实际产物后read_code_output解释结果。执行已授权，不要让用户再次确认或换口令，也不能重训已有模型。'
        next_step='输入更新后重新查询analysis_readiness。不要用核对报告代替真实回执，确有阻断时报告具体条件。'
        return '用户本轮目标仍未完成：'+self.mode+'。'+'；'.join(self.missing())+'。请根据已执行观察继续所需工具。'+next_step

    def pause(self,reason):
        self.row.update(state='cancelled' if '已取消' in reason else 'paused',pause_reason=reason,
                        remaining_requirements=self.missing() or ['完成原目标的结果说明与核验'])
        self.save()
        from decision.request_events import pause_summary,emit
        emit('pause','本轮暂停，可接续',state='paused',reason=reason)
        return pause_summary(reason),{'tool':'task_result','result':copy.deepcopy(self.row)}

    def finish(self,answer):
        if self.row.get('partial_answer'):
            self.row.update(state='partial');self.row.pop('pending_call',None);self.save()
            return answer,{'tool':'task_result','result':copy.deepcopy(self.row)}
        if self.mode=='conversation' and not self.declared:
            if self.blockers:
                self.row.update(state='waiting_information', needs_information=self.blockers)
                answer += '\n\n当前待处理条件\n\n' + '\n'.join('- ' + reason for reason in self.blockers)
            elif self.failures:
                self.row['state']='failed'
                answer += '\n\n未完成步骤的实际原因\n\n' + '\n'.join(
                    '- ' + name.split(':',1)[0] + ' · ' + reason for name,reason in self.failures.items())
            else:
                limited=any(row.get('state') in ('partial_retrieval','unavailable','no_hits') for row in self.row.get('knowledge_queries',{}).values())
                self.row['state']='finished_with_warnings' if limited else 'finished'
            self.row.pop('pending_call',None);self.save()
            return answer, ({'tool':'task_result','result':copy.deepcopy(self.row)} if self.row['state']!='finished' else None)
        if self.satisfied():
            receipt=next((r for r in reversed(self.receipts) if (r['kind']=='analysis' and not contract.missing(self.required,r['scope'],execution=True)) or r['kind'] in ('report','code','environment','data') and not self.requires_source or r['kind']=='script_source' and self.requires_source),None)
            self.row['state']=receipt['state'] if receipt else 'finished';self.row['receipt']=receipt
            if self.mode in ('conversation','inspect','results') and not self.failures and any(row.get('state') in ('partial_retrieval','unavailable','no_hits') for row in self.row.get('knowledge_queries',{}).values()):self.row['state']='finished_with_warnings'
            if self.mode=='register':
                confirmed={self.batch_name(r['batch']):r for r in self.receipts if r.get('kind')=='registration'}
                receipt={'kind':'registration','state':'registered','batches':sorted(confirmed),'registrations':list(confirmed.values())}
                self.row.update(state='registered',receipt=receipt)
                for key in ('error','pause_reason','remaining_requirements','needs_information'):self.row.pop(key,None)
                names=self.registration_names()
                answer='已取得并核实批次登记回执：'+'、'.join(names)+'。\n\n数据登记完成；本次没有提交训练或预测计算。'
        else:
            live=[ident for ident,row in self.row.get('code_jobs',{}).items() if row.get('state') in ('queued','running','waiting_environment')]
            live_env=[ident for ident,row in self.row.get('environment_jobs',{}).items() if row.get('state') in ('queued','building')]
            if self.mode in ('code','environment') and (live or live_env):
                self.row['state']='paused';self.row['remaining_requirements']=['等待已提交脚本完成，读取产物并解释结果'];self.save()
                from decision.request_events import pause_summary
                return pause_summary('环境仍在后台构建' if live_env else '脚本仍在独立执行，尚未取得完成回执'),{'tool':'task_result','result':copy.deepcopy(self.row)}
            self.row['state']='waiting_information' if self.blockers else 'failed' if self.failures else 'not_submitted'
            target='交付原脚本文件' if self.requires_source else '提交分析' if self.mode=='analyze' else '生成图表产物' if self.mode=='code' else '生成报告' if self.mode=='report' else '准备环境' if self.mode=='environment' else '完成登记'
            if self.blockers:answer='本轮尚未'+target+'。实际检查的阻断原因：\n\n'+'\n'.join('- '+b for b in self.blockers)
            elif self.failures:answer='本轮尚未'+target+'。工具返回的实际错误：\n\n'+'\n'.join('- '+name+'：'+error for name,error in self.failures.items())
            else:
                target='原脚本文件交付' if self.requires_source else {'analyze':'分析提交','code':'脚本执行与产物生成','report':'报告生成','results':'所需文件交付','environment':'环境构建与验证'}.get(self.mode,'数据登记')
                answer='本轮没有完成'+target+'。'+'；'.join(self.missing())+'。已完成步骤保留；计划或核对不能替代实际执行回执。'
            if self.mode=='register' and self.registration_names():answer='已核实登记：'+'、'.join(self.registration_names())+'。\n\n'+answer

        self.row.pop('pending_call',None);self.save()
        result={k:v for k,v in self.row.items() if k not in ('request',)}
        if self.blockers and not self.satisfied():result['needs_information']=self.blockers
        elif not self.satisfied():result['error']='最终目标尚无范围匹配的真实执行回执'
        return answer,{'tool':'task_result','result':result}
