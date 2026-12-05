"""Checked plans for the simple analysis workbench; no scientific algorithms here."""
from __future__ import annotations
import gzip
import hashlib
import json
from pathlib import Path
import re

from decision import plan_graph
from decision.dashboard import command, launch, read_json, STAGES
from decision.traits import describe
from pipeline.chip_policy import guard_stages, coordinate_reference
from pipeline.selection import validate, run_id
from pipeline.workflow import resolve_analyses, resolve_stages, ANALYSES


def eligible_predictions(cohorts, train):
    result=[]
    if train not in cohorts:
        return result
    for name in cohorts:
        if name==train:
            continue
        try:
            validate(cohorts,train,[name],[],require_prediction=True,require_traits=False)
        except ValueError:
            continue
        result.append(name)
    return result


def context_hash(cohorts, selected):
    return hashlib.sha256(json.dumps({'cohorts':cohorts,'selected':selected},sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def detect_format(upload):
    """Read a header without relying on a filename or consuming the upload."""
    upload.seek(0)
    compressed=upload.read(2)==b'\x1f\x8b'
    upload.seek(0)
    stream=gzip.GzipFile(fileobj=upload) if compressed else upload
    try:
        for _ in range(100):
            line=stream.readline(1024*1024)
            if not line:
                break
            text=line.decode('utf-8-sig').strip()
            if text.startswith(('##fileformat=VCF','#CHROM\t')):
                return 'vcf'
            if text.startswith('rs#\talleles\tchrom\tpos\t'):
                return 'hapmap'
            if text and not text.startswith('#'):
                break
        raise ValueError('未识别到 VCF 或 HapMap 表头，请检查文件内容和 TAB 分隔符')
    finally:
        if compressed:
            stream.close()
        upload.seek(0)


def trait_intent(root, request, available):
    exact=[name for name in available if re.search(r'(?<![A-Za-z0-9_])'+re.escape(name)+r'(?![A-Za-z0-9_])',request,re.I)]
    if exact:
        return exact,[]
    matched=[]
    for code in available:
        row=describe(code,root)
        if any(value and value!=code and re.search(re.escape(value),request,re.I)
               for value in (row['name_zh'],row['name_en'])):
            matched.append(code)
    density=[code for code in matched if describe(code,root)['density'] and
             re.search(r'(?<!\d)'+str(describe(code,root)['density'])+r'(?!\d)',request)]
    if density:
        matched=density
    ambiguous=[]
    for code in matched:
        family=code.rsplit('_',1)[0] if describe(code,root)['density'] else code
        same=[name for name in matched if (name.rsplit('_',1)[0] if describe(name,root)['density'] else name)==family]
        if len(same)>1:
            ambiguous.extend(same)
    return [name for name in matched if name not in ambiguous],list(dict.fromkeys(ambiguous))


def validate_plan(cohorts, plan):
    analyses=plan.get('analyses',[])
    if (not analyses and not plan.get('resolved_stages')) or set(analyses)-set(ANALYSES):
        raise ValueError('请说明要做预测、群体结构、遗传力或关联分析中的哪项任务')
    stages=resolve_stages(plan['resolved_stages']) if plan.get('stage_mode')=='range' else resolve_analyses(analyses)
    predicts='08_prediction' in stages
    needs_traits=bool(set(stages)&{'06_heritability','07_gwas','08_prediction'})
    selection=validate(cohorts,plan['train_batch'],plan.get('prediction_batches',[]) if predicts else [],
                       plan.get('traits',[]),require_prediction=predicts,require_traits=needs_traits)
    if plan.get('no_weather'):
        selection['weather_mode'] = 'genotype_only'
        selection['no_weather'] = True
    guard_stages(selection,stages)
    choice=plan.get('selection_trait') or (selection['traits'][0] if selection['traits'] else '')
    if choice and choice not in selection['traits']:
        raise ValueError('排序性状必须来自本次目标性状')
    selection['selection_trait']=choice
    from pipeline.density import configure_density
    density=configure_density({},plan)
    selection.update({k:density[k] for k in ('auxiliary_traits','auxiliary_policy')})
    if plan.get('models'):
        from decision.model_availability import models
        selection['model_variants']=models(plan['models'])
    if 'models_by_trait' in plan:
        from pipeline.selection import validate_model_matrix
        selection['models_by_trait'] = validate_model_matrix(selection, plan['models_by_trait'])
    return selection,stages


def create_plan(root, request, cohorts, selected, language='zh', config=None, previous=None):
    if not request.strip():
        raise ValueError('请先描述研究目标')
    from decision.task_scope import infer as stage_intent, resolve as stage_resolve
    requested=selected.get('requested_stages') or stage_intent(request).get('requested_stages')
    excluded=selected.get('excluded_stages') or stage_intent(request).get('excluded_stages',[])
    planned = requested
    if not planned and selected.get('predictions') and selected.get('traits') and selected.get('models_by_trait'):
        planned = list(STAGES) if selected.get('workflow_scope') == 'complete' else ['08_prediction', '09_decision_report']
        planned = [stage for stage in planned if stage not in excluded]
    if planned:
        resolved=stage_resolve(planned,excluded)
        analyses=[a for a,targets in ANALYSES.items() if any(t in planned for t in targets)]
        targets=selected.get('traits') or []
        predictions=selected.get('predictions') or [] if '08_prediction' in resolved else []
        plan={'train_batch':selected.get('train',''),'prediction_batches':predictions,'traits':targets,
              'selection_trait':selected.get('selection_trait') or (targets[0] if targets else ''),
              'analyses':analyses,'stage_mode':'range','from_stage':resolved[0],'to_stage':resolved[-1],
              'requested_stages':requested or [],'excluded_stages':excluded,'resolved_stages':resolved,
              'dependency_stages':[s for s in resolved if s not in planned],
              'threads':selected.get('threads',8),'top_n':selected.get('top_n',20),
              'title':' / '.join(STAGES[s] for s in planned)[:80],'language':language,'workflow_scope':selected.get('workflow_scope','fast'),
              'request':request,'workspace_plan_version':2,'workspace_context':context_hash(cohorts,selected),
              'workspace_blockers':[],'workspace_warnings':[],'investigation':[],'explanation':'按用户指定阶段及必要依赖执行。'}
        for key in ('models','models_by_trait','auxiliary_traits','auxiliary_policy','no_weather'):
            if key in selected:plan[key]=selected[key]
        try:validate_plan(cohorts,plan)
        except ValueError as error:plan['workspace_blockers'].append(str(error))
        return plan
    train=selected.get('train','')
    predictions=list(selected.get('predictions',[]))
    targets=list(selected.get('traits',[]))
    available=set(cohorts.get(train,{}).get('traits',[]))
    inferred,ambiguous=trait_intent(root,request,sorted(available))
    targets=targets or inferred or list((previous or {}).get('traits',[]))
    # Selection is supplied as data and included in the deterministic fallback.
    seed={**(previous or {}),'train_batch':train,'prediction_batches':predictions,'traits':targets,
          'selection_trait':targets[0] if targets else '', 'threads':selected.get('threads',8),
          'top_n':(previous or {}).get('top_n',selected.get('top_n',20)),
          'analyses':(previous or {}).get('analyses') or (['prediction'] if selected.get('purpose','predict')=='predict' else ['population_structure'])}
    context='\n用户已选择的数据：'+json.dumps({'train_batch':train,'prediction_batches':predictions,'traits':targets},ensure_ascii=False)
    # Keep explicit user selection as fallback, not a list of every available trait.
    thread=plan_graph.start(root,request+context,cohorts,list(STAGES),seed,language,config,auto_review=True)
    state=plan_graph.inspect(root,thread)
    if not state['finished']:
        raise ValueError('计划未生成，请重试')
    plan=dict(state['plan'])
    if selected.get('models'):plan['models']=list(selected['models'])
    excluded=[]
    for analysis,pattern in [('gwas','GWAS|关联分析'),('prediction','预测|prediction'),('heritability','遗传力|heritability'),
                             ('population_structure','PCA|群体结构'),('genotype_statistics','基因型统计|genotype statistics')]:
        if re.search(r'(?:不要|不做|不需要|无需|跳过|without|skip|exclude)\s*(?:做|运行|进行)?\s*(?:'+pattern+')',request,re.I):
            excluded.append(analysis)
    skipped_analyses=[]
    scope=selected.get('workflow_scope','fast')
    only_prediction=bool(re.search(r'(?:只|仅)\s*(?:做|进行)?\s*预测|only\s+(?:do\s+)?predict',request,re.I))
    if scope=='complete' and 'prediction' in plan['analyses'] and not only_prediction:
        extra=['population_structure','heritability']
        extra+=['genotype_statistics','gwas']
        plan['analyses']=list(dict.fromkeys([*extra,*plan['analyses']]))
        plan['stage_mode']='analyses'
        plan['resolved_stages']=resolve_analyses(plan['analyses'])
    if excluded:
        plan['analyses']=[a for a in plan['analyses'] if a not in excluded]
        plan['stage_mode']='analyses'
        plan['resolved_stages']=resolve_analyses(plan['analyses']) if plan['analyses'] else []
        if 'prediction' not in plan['analyses']:
            plan['prediction_batches']=[]
    if train:
        plan['train_batch']=train
    if predictions and 'prediction' in plan['analyses']:
        plan['prediction_batches']=predictions
    if targets:
        plan['traits']=targets
        plan['selection_trait']=plan.get('selection_trait') if plan.get('selection_trait') in targets else targets[0]
    for key in ('auxiliary_traits','auxiliary_policy'):
        if key in selected:plan[key]=selected[key]
    blocking=[]
    mentioned=[name for name in cohorts if re.search(r'(?<![A-Za-z0-9_])'+re.escape(name)+r'(?![A-Za-z0-9_])',request)]
    conflicts=[name for name in mentioned if (cohorts[name].get('role')!='predict' and name!=train) or
               (cohorts[name].get('role')=='predict' and predictions and name not in predictions)]
    if conflicts:
        blocking.append('目标中提到的数据与当前选择不一致，请先调整上方数据选择：'+', '.join(conflicts))
    if ambiguous and not selected.get('traits'):
        blocking.append('同一性状有多个密度/版本，请在“关注的性状”中明确选择：'+', '.join(ambiguous))
    if not previous and not config and not any(token.lower() in request.lower() for token in ('预测','基因组选择','群体','遗传力','关联','统计','PCA','GWAS','prediction','structure','heritability')):
        blocking.append('请明确要做哪项分析，或配置大模型以理解更复杂的研究目标')
    try:
        validate_plan(cohorts,plan)
    except ValueError as error:
        blocking.append(str(error))
    plan['workflow_scope']=scope
    plan['unavailable_analyses']=skipped_analyses
    plan.update(request=request,workspace_plan_version=1,workspace_context=context_hash(cohorts,selected),
                workspace_blockers=blocking,workspace_warnings=[issue for issue in state['issues'] if '只能排序' in issue or 'Only genotyped' in issue],
                investigation=state['steps'],graph_thread=thread)
    if plan.get('title') in (None,'','自然语言分析计划'):
        plan['title']=(plan['train_batch']+(' → '+', '.join(plan['prediction_batches']) if plan['prediction_batches'] else '')+
                       ' · '+', '.join(plan['traits']))[:80]
    if selected.get('field_controls_error'):
        plan['workspace_blockers'].append(selected['field_controls_error'])
    if selected.get('field_controls'):
        plan['field_controls']=selected['field_controls']
    if skipped_analyses:
        plan['workspace_warnings'].append('坐标未确认：未安排物理距离LD/基因型统计和GWAS；仍安排PCA、遗传力和预测。HapMap格式本身不限制阶段。')
    return plan


def plan_card(cohorts, plan):
    train=plan.get('train_batch','')
    predicts=plan.get('prediction_batches',[])
    rows=[('训练/分析数据',train or '待选择'),('待预测材料',', '.join(predicts) or '本次不预测新材料'),
          ('目标性状',', '.join(plan.get('traits',[])) or '本次未指定'),
          ('分析任务',', '.join(plan.get('analyses',[]))),('结果展示',f"每组前 {plan.get('top_n',20)} 名")]
    if any(cohorts.get(name,{}).get('weather_mode')=='genotype_only' for name in [train,*predicts]):
        weather='不使用天气；不解释环境效应'
    elif any(cohorts.get(name,{}).get('weather_mode')=='historical_scenario' for name in predicts):
        weather='沿用训练天气的历史环境情景，不是未来天气预报'
    else:
        weather='使用所选批次登记的天气（若本次分析需要）'
    rows.append(('天气假设',weather))
    rows.append(('实际运行阶段',', '.join(plan.get('resolved_stages',[]))))
    if plan.get('models'):rows.append(('请求的预测模型',', '.join(plan['models'])))
    if plan.get('unavailable_analyses'):
        rows.append(('未开放阶段','02/07：坐标版本未确认；需提供来源依据后重新登记并生成计划'))
    if plan.get('field_controls'):
        rows.append(('田间对照','已提交仅表型对照；完成后自动写入比较图和报告'))
    reference=coordinate_reference(cohorts[train]) if train in cohorts else None
    rows.append(('位置信息',('B73 '+reference+'；按批次登记依据使用') if reference else '按输入标记位置开展统计及关联检验；组装版本未知，跳过物理距离 LD 和按坐标注释'))
    return rows


def submit_plan(root, plan, cohorts, selected, *, recompute=False, reason='', run_instance=None):
    if plan.get('workspace_context')!=context_hash(cohorts,selected):
        raise ValueError('数据选择或登记信息已改变，请重新生成计划后启动')
    if plan.get('workspace_blockers'):
        raise ValueError('计划仍有待确认事项，不能启动')
    selection,stages=validate_plan(cohorts,plan)
    if selected.get('field_controls_error'):
        raise ValueError(selected['field_controls_error'])
    if selected.get('field_controls') and '09_decision_report' not in stages:
        raise ValueError('本次上传了对照，请选择包含预测与决策报告的任务')
    if recompute and not reason.strip():
        raise ValueError('请填写重新计算原因')
    from decision.chat_run_instances import specification
    controls=selected.get('field_controls')
    args,target=specification(root,selection,stages,controls,recompute,run_instance=run_instance,threads=int(plan.get('threads',8)))
    pid=launch(root,target,args,int(plan.get('threads',8)),title=plan.get('title') or plan['request'][:80],
               top_n=int(plan.get('top_n',20)),recompute_reason=reason,controls=controls)
    # Preserve the reviewed goal/assumptions without connection configuration/API keys.
    (target/'reviewed_plan.json').write_text(json.dumps(plan,ensure_ascii=False,indent=2),encoding='utf-8')
    return target.name,pid
