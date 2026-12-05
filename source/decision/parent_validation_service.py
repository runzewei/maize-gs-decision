"""Scoped recommendation validation and immutable report publication."""
import ast
import contextlib
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import fcntl


def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def saved_rule(target,state,base,args):
    from decision.code_jobs import source,verified_script
    from decision.breeding_reports import load_view
    from decision.breeding_objectives import policies
    meta=[];notes=[]
    if args.get('rule') is not None:r=args['rule'];meta.append({'source':'explicit_rule'})
    elif args.get('rule_source'):
        path,origin=source(target.parents[1],state,base,args['rule_source']);r=json.loads(path.read_text());meta.append({**origin,'sha256':digest(path)})
    elif args.get('rule_job_id'):
        _,path,data,_=verified_script(state,args['rule_job_id']);r=None
        for node in ast.parse(data.decode('utf8')).body:
            if not isinstance(node,ast.Assign):continue
            if any(isinstance(t,ast.Name) and t.id in ('SCORING_RULE','RECOMMENDATION_RULE','DECISION_RULE') for t in node.targets):
                try:r=ast.literal_eval(node.value)
                except (ValueError,TypeError):pass
        if not isinstance(r,dict):return None,[],['原脚本没有可直接复用的静态推荐规则；请读取该任务原脚本，确认权重、株高区间、标准化和入选规则，不能改成描述统计或重新按真实值定阈值。']
        meta.append({'source':'verified_script_rule','job_id':args['rule_job_id'],'sha256':digest(path)})
    else:
        load_view(state,target.name,base)
        revision=state.get('report_revision') or {};relative=revision.get('report') if revision.get('run')==target.name else None
        folder=target/Path(relative).parent if relative else target/'results/08_prediction/selection'
        path=folder/'recommendation_rule.json'
        if path.is_file():r=json.loads(path.read_text());meta.append({'source':str(path.relative_to(target)),'sha256':digest(path)})
        else:
            path=folder/'breeding_objectives.json'
            if path.is_file():r=json.loads(path.read_text());meta.append({'source':str(path.relative_to(target)),'sha256':digest(path)})
            else:
                return None,[],['尚未找到原报告冻结的推荐规则；运行配置中的性状名称不能说明旧综合分数。请智能体先读取原报告及原脚本，提取权重、株高区间、标准化、地点汇总和入选规则，再用rule或rule_job_id提交；无法确定时仅询问具体缺项，不能擅自换成逐性状统计。若本次明确改用逐性状规则，可先在“按育种目标生成新版报告”中确认并保存规则。']
            omitted=[t for t,v in r['objectives'].items() if v.get('status','ready')!='ready' or v.get('direction')=='unspecified']
            if omitted:notes.append('以下性状原规则未明确，未擅自给方向或区间：'+', '.join(omitted)+'；可补充原规则后再验证。')
            r={'kind':'per_trait','objectives':{t:{k:v.get(k) for k in ('direction','target_range','unit')} for t,v in r['objectives'].items() if v.get('status','ready')=='ready' and v.get('direction')!='unspecified'},
               'height_units_equal':r.get('height_units_equal',False),'label':'沿用该运行逐性状育种方向'}
            parent=folder/'parent_analysis_settings.json'
            if parent.is_file():
                previous=json.loads(parent.read_text());r.update(selection_kind='fraction',selection_fraction=previous.get('fraction',.2),parent_selection='positive_support');meta.append({'source':str(parent.relative_to(target)),'sha256':digest(parent)})
            notes.append('逐性状推荐验证不等于旧自定义综合评分；若原报告采用加权综合分数，请提供其规则文件或rule_job_id，才能复现同一规则。')
    if args.get('require_composite') and r.get('kind')!='composite':
        return None,meta,['原任务要求沿用综合评分，但当前只能读到逐性状规则；需要原综合评分的权重、株高区间、标准化与入选规则。可从已保存原脚本读取，不能擅自换规则。']
    from decision.parent_validation import rule_valid
    try:r=rule_valid(r)
    except (ValueError,TypeError) as error:return None,meta,[str(error)]
    return r,meta,notes


def generate(root,state,base,args):
    from decision.control_breeding_validation import current,generate as control_validation
    view=current(root,state,base,args)
    if view:return control_validation(root,state,base,args,view)
    from decision import data_assets
    from decision.run_context import catalog,ensure
    from decision.chat_files import resolve_run
    from decision.job_control import inspect_job
    from decision.code_jobs import source
    from decision.parent_validation import read_table,pair,scored,compare,render_report,ENGINE,components
    from decision.request_events import write
    root=Path(root);record=None
    rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    if args.get('run'):record=next((r for r in rows if args['run'] in (r['name'],r['label'],r['display_name'],*r['aliases'])),None)
    else:
        result=ensure(root,state)
        if not result.get('run'):return result
        record=next((r for r in rows if r['name']==result['run']),None)
    if not record or record['ownership']!='owned':raise ValueError('请选择本会话批次自己的预测运行，不能写入其他会话的历史关联')
    target=resolve_run(root,record['name'])
    if inspect_job(target)['active']:return {'needs_information':['所选运行仍在生成预测，请完成后再验证亲本推荐。']}
    settings=json.loads((target/'selection.json').read_text());row,path=data_assets.owned(state,base,args['data_id'])
    batch=row.get('batch')
    if row['usage']!='evaluation' or path is None or batch not in settings['prediction_batches']:raise ValueError('请选择绑定到本次预测批次的evaluation真实值版本；不重新登记基因型')
    rule,rule_sources,notes=saved_rule(target,state,base,args)
    if rule is None:return {'needs_information':notes,'run':target.name,'analysis_kind':'parent_recommendation_validation'}
    mode=args.get('mode','compare')
    if mode not in ('compare','truth_only'):raise ValueError('模式须为compare或truth_only')
    prediction=target/args.get('path','results/08_prediction/predictions/predictions_all.tsv')
    if not prediction.resolve().is_relative_to(target.resolve()) or prediction.is_symlink() or not prediction.is_file():raise ValueError('预测来源路径无效，请选择本运行真实预测长表')
    p=read_table(prediction);truth=read_table(path)
    from decision.phenotype_io import canonical
    aliases_in=canonical(list(truth))
    truth=truth.rename(columns={v:k for k,v in aliases_in.items() if k not in truth})
    if args.get('truth_layout'):
        from decision.phenotype_io import normalize
        with tempfile.TemporaryDirectory() as temp:
            normalized=Path(temp)/'truth.tsv'
            normalize([{'path':str(path),'layout':args['truth_layout'],'id_column':args.get('keys',{}).get('offspring_id'),'missing_codes':args.get('missing_codes',[])}],normalized)
            truth=read_table(normalized)
    if args.get('missing_codes'):truth=truth.replace(args['missing_codes'],'')
    if args.get('truth_value_column'):
        value=args['truth_value_column'];trait=args.get('truth_trait_column','trait')
        keys0=[k for k in ('offspring_id','site','year','batch','female_id','male_id') if k in truth]
        if value not in truth or trait not in truth:raise ValueError('真实值长表缺少已指定的性状或数值列')
        if truth.duplicated(keys0+[trait]).any():return {'needs_information':['真实值长表同材料、地点、性状有重复观测，请明确试验重复的聚合方式。']}
        truth=truth.pivot(index=keys0,columns=trait,values=value).reset_index().fillna('')
    strategy_path=target/'results/08_prediction/selection/cv_selected_strategy.tsv'
    provenance={'run':target.name,'batch':batch,'truth_data_id':row['data_id'],'truth_sha256':row['sha256'],'selection_sha256':digest(target/'selection.json'),
        'prediction_path':str(prediction.relative_to(target)),'prediction_sha256':digest(prediction),'rule_sources':rule_sources}
    if args.get('models'):p=p[p.model.isin(args['models'])]
    if args.get('model_scope','selected')=='selected' and strategy_path.is_file():
        chosen=read_table(strategy_path);keys=[k for k in ('batch','site','trait','density','model','backend') if k in p and k in chosen]
        if 'density' in keys:
            for frame in (p,chosen):frame['density']=frame.density.str.replace(r'\.0$','',regex=True)
        if {'batch','site','model','backend'}<=set(keys):p=p.merge(chosen[keys].drop_duplicates(),on=keys,validate='many_to_one')
        provenance['selected_strategy_sha256']=digest(strategy_path)
    elif args.get('model_scope','selected') not in ('selected','all'):raise ValueError('模型范围须为selected或all')
    elif not strategy_path.is_file():notes.append('原运行没有冻结的CV所选策略；本次按实际模型分别验证，不平均各模型或按真实值挑选模型。')
    from decision.dataset_manifest import rows as batch_rows
    tag=next((r for r in batch_rows(root,state['_session_id']) if r['batch']==batch),{})
    aliases=[tag.get('display_batch',batch)]
    truth_aliases=[]
    if 'batch' in truth:
        values=set(truth.batch)-{''}
        # An explicitly bound single-source truth label may differ from the
        # internal run ID. Preserve both names, match IDs/sites/year strictly.
        if len(values)==1:truth_aliases=list(values);provenance['truth_source_batch_labels']=truth_aliases
        elif not args.get('truth_batch') and not values.issubset({batch,*aliases}):return {'needs_information':['真实值文件包含多个batch标签，请明确用于本次验证的truth_batch，不能混合多个来源批次。']}
        if args.get('truth_batch'):
            truth=truth[truth.batch==args['truth_batch']];truth_aliases=[args['truth_batch']]
        elif len(values)>1:truth=truth[truth.batch.isin({batch,*aliases})]
    pedigree=None
    if args.get('pedigree_source'):
        file,origin=source(root,state,base,args['pedigree_source']);pedigree=read_table(file);provenance['pedigree']={**origin,'sha256':digest(file)}
    else:
        raw=target/'00_input/phenotype'/batch/'phenotype_raw.tsv'
        if raw.is_file():pedigree=read_table(raw);provenance['pedigree']={'source':'run_snapshot','sha256':digest(raw)}
    required=[]
    for s in components(rule):
        names=['EH_'+s['trait'].rsplit('_',1)[-1],'PH_'+s['trait'].rsplit('_',1)[-1]] if s['trait'].startswith('EH_PH_') else [s['trait']]
        required+=names
    columns=args.get('truth_columns') or {t:t for t in dict.fromkeys(required)}
    if set(required)-set(columns):return {'needs_information':['真值列映射缺少规则所需性状：'+', '.join(sorted(set(required)-set(columns)))]}
    year=None
    raw_audit=target/'00_input/phenotype'/batch/'upload_audit.json'
    if raw_audit.is_file():
        year=json.loads(raw_audit.read_text()).get('sample_year');provenance['batch_audit_sha256']=digest(raw_audit)
    try:
        paired,audit=pair(p,truth,batch,columns,args.get('keys'),aliases,year,pedigree,truth_aliases)
        scores,transforms,coverage,detail=scored(paired,rule)
        tables=compare(scores,rule,mode)
    except (ValueError,KeyError) as error:return {'needs_information':[str(error)],'run':target.name,'analysis_kind':'parent_recommendation_validation'}
    tables['truth_measurements']=paired[[c for c in ('batch','site','offspring_id','female_id','male_id','trait','truth') if c in paired]].drop_duplicates()
    if not any(c['truth_available'] for c in coverage):return {'needs_information':['所选规则下没有有效真实值可形成推荐，请核对地点、年份、列名和缺失覆盖；没有把缺失值填成低分。']}
    if mode=='compare' and not any(c['paired_available'] for c in coverage):return {'needs_information':['没有同一批次材料/地点的有效预测与真实值配对，不能计算推荐一致性。']}
    audit.update(engine=ENGINE,mode=mode,analysis_kind='parent_recommendation_validation',training_performed=False,coverage=coverage,
                 frozen_transforms=transforms,provenance=provenance,notes=notes)
    identity={'engine':ENGINE,'source':provenance,'rule':rule,'mode':mode,'models':args.get('models'),
        'model_scope':args.get('model_scope','selected'),'keys':args.get('keys'),'columns':columns,
        'truth_options':{k:args.get(k) for k in ('truth_batch','truth_layout','missing_codes','truth_value_column','truth_trait_column')},
        'engine_sha256':digest(Path(__file__).with_name('parent_validation.py')),'service_sha256':digest(__file__)}
    ident=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
    parent=target/'results/followup/parent_validation';parent.mkdir(parents=True,exist_ok=True);dest=parent/ident
    with (parent/'publish.lock').open('a+') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        if (dest/'receipt.json').is_file():result=json.loads((dest/'receipt.json').read_text());result['reused']=True
        else:
            with tempfile.TemporaryDirectory(dir=parent) as temp:
                stage=Path(temp)/'report';stage.mkdir()
                if mode=='compare':tables['matched_phenotypes']=paired;tables['candidate_scores']=scores
                render_report(stage,tables,rule,audit,mode)
                write(stage/'recommendation_rule.json',rule)
                if digest(prediction)!=provenance['prediction_sha256'] or digest(path)!=row['sha256']:raise ValueError('验证期间输入发生变化，请重新核对；原结果保留')
                result={'run':target.name,'revision_id':ident,'report':str((dest/'parent_validation_report.md').relative_to(target)),
                    'report_kind':'parent_recommendation_validation','analysis_kind':'parent_recommendation_validation','mode':mode,'status':'generated',
                    'data_id':row['data_id'],'training_performed':False,'message':'已按同一规则生成真实表型亲本推荐'+('及预测推荐对照。' if mode=='compare' else '；本次未输出预测对照。'),
                    'coverage':coverage,'notes':notes,
                    'truth_parent_preview':tables['parent_recommendations'][(tables['parent_recommendations'].scope=='truth_full') & tables['parent_recommendations'].recommended].head(30).replace({float('nan'):None}).to_dict('records')}
                if mode=='compare':result['recommendation_metrics_preview']=tables['recommendation_metrics'].head(60).replace({float('nan'):None}).to_dict('records')
                write(stage/'receipt.json',result);stage.replace(dest)
    state['run']=target.name;state['parent_validation']=result
    from decision.run_view import folder
    here=folder(state,base)
    if here:write(here/'parent_validation_view.json',result)
    return {**result,'_artifact_path':str(target/result['report'])}


def render_controls(st,root,state,target,ident):
    from decision.data_assets import catalog
    from decision.request_events import read
    target=Path(target)
    if not (target/'selection.json').is_file():return
    settings=json.loads((target/'selection.json').read_text())
    assets=[r for r in catalog(state,Path(__import__('os').getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2')['assets'] if r.get('usage')=='evaluation' and r.get('batch') in settings.get('prediction_batches',[])]
    base=Path(__import__('os').getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
    scope=ident+'_'+target.name+'_parent_validation'
    with st.expander('真实表型亲本推荐与验证',expanded=False):
        st.caption('按同一规则分别用预测和真实子代表型推荐亲本，比较名单；不重训，也不把子代表型冒称亲本直接实测。')
        if not assets:st.info('请上传测试集真实表型，并绑定到本次预测批次的“独立评价”数据版本。已有基因型无需重新登记。')
        else:
            options={r['data_id']:r.get('original_name',r['name'])+' · '+r['batch']+' · v'+str(r['version']) for r in assets}
            json_files={k:r['name'] for k,r in state.get('files',{}).items() if r.get('name','').lower().endswith('.json')}
            parent_files={k:r['name'] for k,r in state.get('files',{}).items() if any(t in r.get('name','').lower() for t in ('match','pedigree','parent'))}
            with st.form(scope):
                selected=st.selectbox('测试真实值版本',list(options),format_func=options.get,key=scope+'_truth')
                mode=st.selectbox('本次目标',['compare','truth_only'],format_func=lambda x:'预测推荐与真实推荐对照' if x=='compare' else '只生成真实表型亲本推荐',key=scope+'_mode')
                rule_file=st.selectbox('推荐规则来源',['current',*json_files],format_func=lambda x:'沿用当前已保存规则' if x=='current' else json_files[x],key=scope+'_rule')
                require=st.checkbox('原报告使用综合评分，必须沿用综合评分规则',value=False,key=scope+'_composite')
                pedigree=st.selectbox('亲本对应表',['current',*parent_files],format_func=lambda x:'沿用运行或真实表型中的亲本对应关系' if x=='current' else parent_files[x],key=scope+'_pedigree')
                models=st.selectbox('模型范围',['selected','all'],format_func=lambda x:'原训练CV已选策略' if x=='selected' else '每个已有模型分别验证',key=scope+'_models')
                submit=st.form_submit_button('生成真实推荐与验证报告')
            if submit:
                args={'run':target.name,'data_id':selected,'mode':mode,'require_composite':require,'model_scope':models}
                if rule_file!='current':args['rule_source']={'name':'rule.json','source':'attachment','file':rule_file}
                if pedigree!='current':args['pedigree_source']={'name':'parents.tsv','source':'attachment','file':pedigree}
                try:
                    result=generate(root,state,base,args)
                    if result.get('report'):st.success(result['message'])
                    else:
                        for issue in result.get('needs_information',[]):st.info(issue)
                except (ValueError,OSError,KeyError) as error:st.error('验证未完成：'+str(error)+'；已有数据和报告保留。')
        from decision.run_view import folder
        here=folder(state,base);chosen=read(here/'parent_validation_view.json') if here else {}
        if chosen.get('run')==target.name:
            path=(target/chosen['report']).resolve()
            if path.is_relative_to(target.resolve()) and path.is_file():
                st.caption('当前验证模式：'+('仅真实值推荐' if chosen.get('mode')=='truth_only' else '预测与真实推荐对照'))
                for file in path.parent.iterdir():
                    if file.is_file() and file.suffix.lower() in ('.md','.tsv','.json','.png','.pdf'):
                        st.download_button('下载 '+file.name,file.read_bytes(),file_name=file.name,key=scope+'_'+path.parent.name+'_'+file.name)
                for name in ('truth_parent_recommendations.png','parent_recommendation_overlap.png'):
                    if (path.parent/name).is_file():st.image(str(path.parent/name))


def load_view(state,name,base=None):
    from decision.run_view import folder
    from decision.request_events import read
    target=folder(state,base)
    value=read(target/'parent_validation_view.json') if target else {}
    if value.get('run')==name and value.get('report_kind')=='parent_recommendation_validation':state['parent_validation']=value;return value
    return None


def render_report_view(st,state,target,ident):
    value=load_view(state,Path(target).name)
    if not value:return
    report=(Path(target)/value['report']).resolve()
    if not report.is_relative_to(Path(target).resolve()) or not report.is_file():return
    st.markdown('**真实表型亲本推荐验证报告**' if value['mode']=='compare' else '**真实表型亲本推荐报告（仅真实值）**')
    st.caption('所选运行 '+value['run']+' · 验证版本 '+value['revision_id'])
    st.download_button('下载亲本推荐验证报告',report.read_bytes(),file_name='亲本推荐验证报告.md',key=ident+'_pv_'+value['revision_id'])
    with st.expander('查看真实推荐与验证报告',expanded=False):
        from decision.report_ui import render
        render(st,report)
