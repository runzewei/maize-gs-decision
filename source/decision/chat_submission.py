"""Bridge session tags to registered inputs before asking the plan generator."""
import csv,re,json
from pathlib import Path
from decision.chat_activity import set_submission_status
from decision.dataset_manifest import rows
from decision.dataset_dialogue import resolve_alias

def resolve_request(root,state,args,registered=()):
    data=rows(root,state.get('_session_id'));known={r['batch']:r for r in data}
    from decision.task_scope import infer, prediction_needed, trait_needed, complete_requested
    args={**infer(args.get('request','')),**args};args['train']=resolve_alias(root,state,args.get('train'))
    predictions=args.get('predictions') or []
    if isinstance(predictions,str):
        text=predictions.strip()
        if text.startswith('['):
            try:predictions=json.loads(text)
            except ValueError:raise ValueError('模型给出的预测批次JSON列表不完整；请重新说明预测批次名，数据无需重传')
        else:predictions=[p.strip().strip('`') for p in re.split(r'[,，;；\n]+',text) if p.strip()]
    if not isinstance(predictions,list) or not all(isinstance(x,str) for x in predictions):raise ValueError('预测批次须为批次名列表，不能将字符串拆成单字')
    args['predictions']=list(dict.fromkeys(resolve_alias(root,state,x) for x in predictions))
    train=args.get('train')
    if train is not None and not isinstance(train,str):return args,['当前一次分析只支持一个训练批次，不自动合并多个训练集。']
    if not train:
        options=[r['batch'] for r in data if r['dataset_role']=='train']
        options = [name for name in options if name in registered] or options
        if len(options)==1:args['train']=train=options[0]
        else:return args,['请明确本次使用哪个训练批次；当前训练标签：'+str(options)]
    if data and train not in known:return args,['训练批次不属于当前会话标签，请查看本会话批次清单，不使用其他会话数据。']
    request=str(args.get('request',''))
    training_only=not prediction_needed(args) or args.get('purpose')=='analyze' or bool(re.search(r'仅训练|只训练|先训练|不预测|训练集.*交叉验证',request))
    if data and not args['predictions'] and not training_only:
        options=[r['batch'] for r in data if r['dataset_role']!='train' and train in r['train_batches']]
        options = [name for name in options if name in registered] or options
        if len(options)==1:args['predictions']=options
        elif not options:args['purpose']='analyze'
        else:return args,['请明确本次预测哪些批次；关联候选：'+str(options)]
    if data and any(n not in known for n in args['predictions']):return args,['预测批次标签不存在或不属于当前会话：'+str([n for n in args['predictions'] if n not in known])]
    if not args.get('traits') and train in known:args['traits']=known[train]['traits']
    if not args.get('traits') and trait_needed(args):return args,['请明确目标性状列名；不从未选择的表型列自动启动计算。']
    args['purpose']=args.get('purpose') or ('analyze' if training_only else 'predict');args['workflow_scope']=args.get('workflow_scope') or ('complete' if complete_requested(request) else 'fast')
    return args,[]

def readiness(root,state):
    from pipeline.selection import inventory
    tags=rows(root,state.get('_session_id'))
    try:cohorts=inventory(root);issue=None
    except (ValueError,OSError,KeyError) as error:cohorts={};issue='已有输入清单异常：'+str(error)
    history=state.get('registration_history',{})
    if not isinstance(history, dict):
        issue = issue or '会话登记历史格式异常，批次状态以实际登记清单为准。'
        history = {}
    def phase(r):
        if r['batch'] in cohorts:return '已登记'
        entry = history.get(r['batch'])
        status = entry.get('state') if isinstance(entry, dict) else None
        return {'checking':'检查参数中（尚未确认完成）','registering':'登记处理中（尚未确认完成）','failed':'上次登记失败'}.get(status,'待登记')
    return {'uploaded_files':sum(not f.get('derived') for f in state.get('files',{}).values()),
            'batches':[dict(batch=r['batch'],name=r.get('display_batch',r['batch']),role=r['dataset_role'],registered=r['batch'] in cohorts,samples=r.get('sample_count',0),registration_state=phase(r)) for r in tags],
            'issue':issue,'last_submission':state.get('submission_status',{})}

def prepare(root,state,base,args,execute,on_tool=None):
    """Return refreshed cohorts or explicit blockers; no planner on missing IDs."""
    from pipeline.selection import inventory
    from decision.dataset_manifest import guard_analyze
    try:all_cohorts=inventory(root)
    except (ValueError,OSError,KeyError) as error:return args,{},['计算输入清单读取失败：'+str(error)]
    args,issues=resolve_request(root,state,args,all_cohorts)
    if issues:return args,{},issues
    guard_analyze(root,args,state.get('_session_id'))
    requested=[args['train'],*args['predictions']];data={r['batch']:r for r in rows(root,state.get('_session_id'))}
    missing=[n for n in requested if n not in all_cohorts]
    from decision.chat_registration import wants_environment,without_weather
    from decision.task_scope import weather_needed
    from decision.execution_intent import reuses_registration
    if missing and reuses_registration(args['request']):
        return args, {}, ['所选批次缺少已登记的计算输入：' + '、'.join(missing) + '。请核对原批次的登记回执。']
    if weather_needed(args) and wants_environment(args.get('request','')) and not without_weather(args.get('request','')):
        if missing:
            state['pending_analysis']=args
            return args,{},['本次明确要求环境模型，但所选批次尚未登记完整天气。请先明确天气与批次/地点/年份的对应关系；也可以回复“仅用基因型继续”先跑不含天气的基线。不会静默替换你的环境分析要求。']
    if not missing:return args,{n:all_cohorts[n] for n in requested},[]
    if any(n not in data for n in missing):return args,{},['批次尚未登记且没有当前会话文件标签：'+str(missing)+'。上传→核对→标注→登记完成后才能生成计算计划。']
    preferences=state.setdefault('registration_preferences',{})
    request=str(args.get('request',''))
    from decision.chat_registration import without_weather,wants_environment,weather_files_present
    if without_weather(request):preferences['weather_mode']='genotype_only'
    if not weather_needed(args):preferences['weather_mode']='genotype_only'
    if preferences.get('weather_mode')!='genotype_only' and not weather_files_present(state,base) and not wants_environment(request):
        preferences['weather_mode']='genotype_only'
        state['registration_mode_note']='本次未提供天气且未要求环境模型，采用仅基因型/表型流程；不解释天气驱动环境效应。'
    if preferences.get('weather_mode')!='genotype_only':
        state['pending_analysis']=args
        return args,{},['批次尚未登记：'+str(missing)+'。如要使用天气，请明确每个天气文件对应的批次、地点和年份；如需先跑不含天气的模型，回复“仅用基因型继续”。SNP参考版本不是天气建模的必填条件。']
    # Check every source and parent identity before writing the first cohort.
    for name in missing:
        row=data[name]
        if name!=args['train'] and args['train'] not in row['train_batches']:return args,{},['标签关联训练不匹配：'+name]
        for field in ('genotype_sha256','phenotype_sha256'):
            sha=row.get(field)
            if sha and not any(f.get('sha256')==sha for f in state.get('files',{}).values()):return args,{},['当前会话缺少'+name+'的源附件，请回到原会话或重新上传后标注。']
        for field in ('genotype_sha256','phenotype_sha256'):
            sha=row.get(field)
            if not sha:continue
            item=next(f for f in state['files'].values() if f.get('sha256')==sha)
            path=(Path(base)/item['relative']).resolve()
            if not path.is_relative_to(Path(base).resolve()) or not path.is_file():return args,{},['附件越界或缺失：'+name]
            import hashlib
            digest=hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
            if digest.hexdigest()!=sha:return args,{},['附件内容与标注时哈希不同：'+name+'。请重新上传并核对，不使用旧标签启动计算。']
        if row.get('phenotype_sha256'):
            item=next(f for f in state['files'].values() if f.get('sha256')==row['phenotype_sha256']);source=(Path(base)/item['relative']).resolve()
            if not source.is_relative_to(Path(base).resolve()) or not source.is_file():return args,{},['表型源文件越界或缺失：'+name]
            from decision.pedigree import require_consistent_parents
            try:require_consistent_parents(source)
            except ValueError as error:return args,{},[name+'登记前检查未通过：'+str(error)]
    for name in requested:
        if name in all_cohorts:continue
        row=data[name]
        set_submission_status(state,{'state':'registering','message':'正在登记 '+row.get('display_batch',name),'request':args['request']})
        if on_tool:on_tool('register')
        fingerprint=row['genotype_sha256'];gid=next(k for k,v in state['files'].items() if v.get('sha256')==fingerprint)
        pid=next((k for k,v in state['files'].items() if v.get('sha256')==row.get('phenotype_sha256')),None)
        registration=dict(batch=name,role='train' if row['dataset_role']=='train' else 'predict',genotype=gid,phenotype=pid,traits=row['traits'] or args['traits'],
                          train_batch=None if row['dataset_role']=='train' else args['train'],weather_files=[],weather_mode='genotype_only',
                          analysis_only=(not trait_needed(args) and not row.get('phenotype_sha256')),genotype_origin='unknown',coordinate_version=None,coordinate_evidence='')
        # The existing importer performs exact literal marker/allele checks.
        # Reference coordinates and genotype provenance stay explicitly unknown.
        execute(root,state,base,'register',registration,{},[])
        all_cohorts=inventory(root)
        if name not in all_cohorts:return args,{},['登记返回后仍未发现可用批次：'+name+'。请检查导入审计；不会继续生成计划。']
    state.pop('pending_analysis',None)
    return args,{n:all_cohorts[n] for n in requested},[]

def runnable_request(question):
    q=str(question).strip().rstrip('。.!！')
    return q in ('请运行分析','运行分析','开始分析','运行基因组预测','请运行基因组预测','开始基因组预测','请开始预测','仅用基因型继续','纯基因型继续','不使用环境数据继续','不使用天气继续','仅用基因型和表型继续')
