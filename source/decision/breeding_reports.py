"""Report-only revisions from exact existing predictions; originals remain immutable."""
import contextlib
import datetime
import fcntl
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def generate(root,state,base,args):
    if args.get('control_policy') is not None:
        from decision.control_breeding_service import generate as controlled
        return controlled(root,state,base,args)
    from decision.run_context import catalog,ensure
    from decision.chat_files import resolve_run
    from decision.job_control import inspect_job
    from decision.request_events import write
    from decision.breeding_objectives import VERSION,policies
    root=Path(root)
    rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    if args.get('run'):
        rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
        matches=[r for r in rows if args['run'] in (r['name'],r['label'],r['display_name'],*r['aliases'])]
        if len(matches)!=1:raise ValueError('指定运行不属于本会话的可见记录，请选择运行后重试')
        name=matches[0]['name']
    else:
        choice=ensure(root,state)
        if not choice.get('run'):return choice
        name=choice['run']
    record=next((r for r in rows if r['name']==name),None)
    if record is None or record['ownership']!='owned':return {'needs_information':['所选记录为其他会话或尚未核实归属的历史关联，请选择当前批次自己的运行后生成新版。'],'run':name}
    target=resolve_run(root,name)
    if inspect_job(target)['active']:return {'needs_information':['所选运行仍在写入结果，请待预测完成后生成新版报告。'],'run':name}
    required=['selection.json','results/08_prediction/predictions/predictions_all.tsv','results/08_prediction/evaluation/metrics.tsv']
    missing=[r for r in required if not (target/r).is_file()]
    if missing:return {'needs_information':['该运行尚无完整预测和训练评价：'+', '.join(missing)+'；不会把质控图片当作预测结果。'],'run':name}
    settings=json.loads((target/'selection.json').read_text())
    if any(not isinstance(b,str) or Path(b).name!=b or b in ('.','..') for b in settings['prediction_batches']):raise ValueError('运行批次标识无效，原文件保留')
    settings['report_reuse_strategy']=True
    settings['decision_objectives']=args.get('objectives',settings.get('decision_objectives',{}))
    settings['height_units_equal']=args.get('height_units_equal',settings.get('height_units_equal',False))
    settings['decision_top_n']=args.get('top_n',20)
    if type(settings['height_units_equal']) is not bool:raise ValueError('高度单位确认须为布尔值')
    if type(settings['decision_top_n']) is not int or not 1<=settings['decision_top_n']<=100:raise ValueError('Top N 须为1到100的整数')
    rules=policies(target,settings['traits'],settings)
    extras=[p for p in ['results/08_prediction/selection/cv_selected_strategy.tsv','config.json','trait_dictionary.json','field_checks.tsv','field_checks_settings.json',
        *[f'00_input/phenotype/{batch}/{file}' for batch in settings['prediction_batches'] for file in ('phenotype_raw.tsv','upload_audit.json')]] if (target/p).is_file()]
    signatures={r:digest(target/r) for r in required+extras}
    engine_files=['breeding_reports.py','breeding_objectives.py','ranking.py','report.py','parent_evidence.py','field_controls.py']
    engines={f:digest(Path(__file__).parent/f) for f in engine_files}
    identity={'source_run':name,'source_files':signatures,'engine':VERSION,'engine_files':engines,'rules':rules,
              'height_units_equal':settings['height_units_equal'],'top_n':settings['decision_top_n'],'title':args.get('title','耐密育种目标报告')}
    revision_id=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
    reports=target/'results/followup/reports';reports.mkdir(parents=True,exist_ok=True)
    dest=reports/('breeding_'+revision_id)
    with (reports/'report-revision.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (dest/'receipt.json').is_file():
            result=json.loads((dest/'receipt.json').read_text());result['reused']=True
        else:
            with tempfile.TemporaryDirectory(dir=reports) as temporary:
                work=Path(temporary)/'work';work.mkdir()
                for rel in required+extras:
                    p=work/rel;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target/rel,p)
                write(work/'selection.json',settings)
                from decision.report import main
                with contextlib.redirect_stdout(io.StringIO()):main(work)
                output=work/'results/09_decision_report';selected=work/'results/08_prediction/selection'
                for p in selected.glob('*'):
                    if p.is_file():shutil.copy2(p,output/p.name)
                shutil.copy2(selected/'best_crosses.tsv',output/'candidate_rankings.tsv')
                write(output/'breeding_revision_sources.json',identity)
                if any(digest(target/rel)!=sha for rel,sha in signatures.items()):raise ValueError('生成期间原运行发生变化，请重新核对后生成')
                result={'run':name,'revision_id':revision_id,'title':identity['title'],'report':str((dest/'decision_report.md').relative_to(target)),
                        'status':'generated','created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                        'objective_status':{t:r['status'] for t,r in rules.items()},
                        'message':'按育种目标生成新版报告，原预测和原报告保留，未重新训练模型。',
                        'followup_questions':[t+' 请提供适宜区间及与预测值一致的单位；当前只展示该性状预测，不阻止其他推荐。' for t,r in rules.items() if r['status']=='needs_target_range']}
                write(output/'receipt.json',result);output.replace(dest)
    state['run']=name;state['report_revision']=result
    remember(state,result,base)
    versions=state.setdefault('report_revisions',[])
    if not any(r.get('revision_id')==revision_id for r in versions):versions.append(result)
    return {**result,'run_directory':str(target),'_artifact_path':str(target/result['report'])}


def render_controls(st,root,state,target,ident):
    """Explicit UI action: report-only, no LLM or training needed."""
    from decision.breeding_objectives import policies
    target=Path(target)
    if not (target/'results/08_prediction/predictions/predictions_all.tsv').is_file():return
    from decision.control_breeding_service import render_controls as render_control_rules
    render_control_rules(st,root,state,target,ident)
    settings=json.loads((target/'selection.json').read_text())
    defaults=policies(target,settings['traits'],settings)
    scope=ident+'_'+target.name+'_'
    with st.expander('按育种目标生成新版报告',expanded=False):
        st.caption('复用当前运行预测，保留旧报告。未设定方向或适宜区间的性状只展示预测值，不阻止其他候选筛选。')
        with st.form('breeding_rules_'+ident+'_'+target.name):
            objectives={}
            for trait,rule in defaults.items():
                st.markdown('**'+trait+'**')
                opts=['higher','lower','target_range','unspecified']
                labels={'higher':'提高','lower':'降低','target_range':'适宜区间','unspecified':'仅展示'}
                direction=st.selectbox('育种方向',opts,index=opts.index(rule['direction']),format_func=lambda s:labels[s],key=scope+trait+'direction')
                active=st.checkbox('已确认该性状适宜区间（仅选择适宜区间时使用）',value=bool(rule.get('target_range')),key=scope+trait+'range')
                interval=rule.get('target_range') or [0.,0.]
                low=st.number_input('区间下限',value=float(interval[0]),key=scope+trait+'low')
                high=st.number_input('区间上限',value=float(interval[1]),key=scope+trait+'high')
                unit=st.text_input('与预测值一致的单位',value='' if rule.get('unit') in ('未登记',None) else rule['unit'],key=scope+trait+'unit')
                objectives[trait]={'direction':direction,'target_range':[low,high] if direction=='target_range' and active else None,'unit':unit or rule.get('unit')}
            same_units=st.checkbox('已核实PH和EH使用相同单位（用于穗位系数）',value=False,key=scope+'same_height_units')
            submitted=st.form_submit_button('生成新版报告，保留原结果')
        if submitted:
            try:
                result=generate(root,state,None,{'run':target.name,'objectives':objectives,'height_units_equal':same_units})
                if result.get('report'):
                    st.success(result['message'])
                    st.download_button('下载本次新版报告',(target/result['report']).read_bytes(),file_name='耐密育种决策报告.md',key=scope+'new_breeding_report')
                    for question in result.get('followup_questions',[]):st.info(question)
                else:st.info('；'.join(result.get('needs_information',[])))
            except (ValueError,OSError,KeyError) as error:st.error('新版报告未生成：'+str(error)+'；原结果保留。')


def remember(state,result,base=None):
    from decision.run_view import folder
    from decision.request_events import write
    from decision.run_history import read
    target=folder(state,base)
    if target is None:return
    target.mkdir(parents=True,exist_ok=True)
    with (target/'report_views.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        views=read(target/'report_views.json');views[result['run']]=result
        write(target/'report_views.json',views)
        validation=read(target/'parent_validation_view.json')
        if validation.get('run')==result['run'] and validation.get('source_revision')!=result['revision_id']:
            (target/'parent_validation_view.json').unlink(missing_ok=True)
            state.pop('parent_validation',None)


def load_view(state,name,base=None):
    from decision.run_view import folder
    from decision.run_history import read
    target=folder(state,base)
    result=read(target/'report_views.json').get(name) if target else None
    if isinstance(result,dict) and result.get('run')==name:state['report_revision']=result
    return result
