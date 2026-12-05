"""Separate revisions of existing reports from new scientific computations."""
import copy
import re
import uuid

KEY='pending_execution_scope'
REPORT='仅修订已有报告'
NEW='新建完整分析'
CANCEL='取消旧方案'
CHOICES=(REPORT,NEW,CANCEL)


def problem(args):
    requested=args.get('requested_stages') or []
    if set(requested)=={'09_decision_report'}:
        return '这个方案仅要求更新决策报告。应读取已有预测并生成报告新版本，不能作为新预测任务提交。'
    if requested:
        from decision.task_scope import resolve
        try:resolve(requested,args.get('excluded_stages') or [])
        except ValueError as error:return str(error)
    return None


def offer(root,state,base,args,reason=None):
    from decision.request_events import input_signature
    pending={'id':uuid.uuid4().hex,'args':copy.deepcopy(args),'reason':reason or problem(args),
             'input_signature':input_signature(root,state,base)}
    state[KEY]=pending
    state.pop('pending_model_selection',None)
    state.pop('model_supplement_request',None)
    return {'scope_offer':pending['id'],'needs_information':[
        pending['reason'],'原方案：'+str(args.get('request',''))[:240],
        '请选择「仅修订已有报告」（保留原预测、不训练），或「新建完整分析」（重新检查模型并保存独立运行）；也可取消旧方案。']}


def revise_existing(root,state,base,args,execute):
    from decision.run_context import catalog,select
    candidates=catalog(root,state,{'models':[],**{key:args.get(key,[]) for key in ('train','predictions','traits')}})['runs']
    current=next((r for r in candidates if r['name']==state.get('run')),None)
    if current is None and len(candidates)==1:current=candidates[0]
    if current is None:
        return {'needs_information':['没有找到唯一的本会话预测运行。请先选择要修订的运行；没有预测结果时需选择新建分析。'],
                'run_candidates':candidates}
    select(root,state,current['name'])
    predictions=args.get('predictions') or current['predictions']
    if len(predictions)!=1:return {'needs_information':['请明确要核对亲本并修订报告的一个预测批次。']}
    batch=predictions[0]
    files=[ident for ident,row in state.get('files',{}).items() if not row.get('derived') and
           re.search(r'match|pedigree|亲本|亲缘',row.get('name',''),re.I)]
    explicit=[ident for ident in files if ident in args.get('request','') or state['files'][ident]['name'] in args.get('request','')]
    files=explicit if explicit else files
    if len(files)!=1:return {'needs_information':['请指定本次用于修订报告的亲本附件；已有多个候选时使用附件ID。']}
    result=execute('audit_pedigree',{'file':files[0],'batch':batch,'run':current['name']})
    if not result.get('audit_passed'):return result
    audit_id=result['audit_id']
    result=execute('revise_decision_report',{'audit_id':audit_id})
    if result.get('report'):
        result.update(source_run=current['name'],source_models=current.get('generated_models') or current.get('models',[]),
                      message=result.get('message','')+' 本报告仅使用所选旧运行已有的预测，不会凭坐标声明新增GP/FULL结果。')
    return result


def handle(root,state,base,question,config,history,persist,on_tool=None):
    match=re.fullmatch('('+'|'.join(map(re.escape,CHOICES))+r')(?: ([0-9a-f]{32}))?',question.strip().rstrip('。！!'))
    if not match:return None
    pending=state.get(KEY) or {}
    if not pending or match[2] and match[2]!=pending['id']:
        return '这个旧方案选择已失效，请重新说明要修订报告还是新建分析。',[]
    if match[1]==CANCEL:
        state.pop(KEY,None);persist(state)
        return '已取消旧方案。登记数据和已有结果保留。',[]
    from decision.request_events import input_signature
    if input_signature(root,state,base)!=pending['input_signature']:
        result=offer(root,state,base,pending['args'],'输入已发生变化，请重新确认本次执行范围。');persist(state)
        return '\n\n'.join(result['needs_information']),[{'tool':'review_execution_scope','result':result}]
    from decision.chat_runtime import execute
    trace=[]
    def perform(name,args):
        if on_tool:on_tool(name)
        try:result=execute(root,state,base,name,args,config,history)
        except (ValueError,OSError,KeyError) as error:
            from decision.chat_diagnostics import diagnostic
            details=diagnostic(error,name);result={'error':details['message'],'diagnostic':details}
        trace.append({'tool':name,'result':result})
        return result
    if match[1]==REPORT:
        result=revise_existing(root,state,base,pending['args'],perform)
        if result.get('report'):state.pop(KEY,None)
        persist(state)
        from decision.chat_diagnostics import tool_error
        answer=tool_error(result) if result.get('error') else result.get('message') or '\n\n'.join(result.get('needs_information',[]))
        return answer,trace or [{'tool':'revise_existing_report','result':result}]
    original=pending['args'];args=copy.deepcopy(original)
    from pipeline.workflow import STAGE_ORDER
    args.update(purpose='predict',workflow_scope='complete',requested_stages=list(STAGE_ORDER),excluded_stages=[],
                recompute=True,recompute_reason='坐标与可用模型核实后新建独立运行，保留旧预测与报告')
    args['request']='重新运行完整九阶段分析，复用已登记的 '+str(args.get('train'))+'，对 '+ '、'.join(args.get('predictions') or [])
    args['request']+=' 预测 '+ '、'.join(args.get('traits') or [])+'；比较 '+ '、'.join(args.get('models') or [])+'。保留已有天气与辅助表型，不重复登记。'
    state['previous_execution_scope']=copy.deepcopy(pending)
    state.pop(KEY,None)
    from decision.agent_task import Task
    from decision.dataset_manifest import rows
    task=Task(args['request'],state,lambda:persist(state),catalog=rows(root,state.get('_session_id')))
    task.save()
    result=perform('analyze',args);task.observe('analyze',result,args);persist(state)
    from decision.analysis_options import answer
    return answer(result),trace
