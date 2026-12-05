"""Apply a frozen field-check decision to independent offspring truth, unchanged."""
import copy
import fcntl
import hashlib
import json
from pathlib import Path
import tempfile
import numpy as np
import pandas as pd
from decision import control_breeding as e
from decision.control_breeding_service import sha,markdown


def current(root,state,base,args):
    if any(args.get(k) for k in ('rule','rule_source','rule_job_id')):return None
    from decision.breeding_reports import load_view
    name=args.get('run') or state.get('run')
    if not name:return None
    from decision.run_context import catalog
    rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    matches=[r for r in rows if name in (r['name'],r['label'],r['display_name'],*r['aliases'])]
    if len(matches)!=1:return None
    name=matches[0]['name']
    value=load_view(state,name,base) or state.get('report_revision') or {}
    relative=Path(value.get('report',''))
    if value.get('run')!=name or not relative.parent.name.startswith('control_'):return None
    return value


def generate(root,state,base,args,view):
    from decision.run_context import catalog
    from decision.chat_files import resolve_run
    from decision.data_assets import owned
    from decision.parent_validation import read_table,pair
    from decision.phenotype_io import canonical
    from decision.request_events import write
    from decision.control_breeding_service import verify_artifacts,seal
    rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    if not any(r['name']==view['run'] and r['ownership']=='owned' for r in rows):raise ValueError('对照报告运行不属于当前会话')
    target=resolve_run(root,view['run']);report=(target/view['report']).resolve()
    if not report.is_relative_to(target.resolve()) or report.is_symlink() or not report.is_file():raise ValueError('所选对照报告路径无效')
    folder=report.parent;verify_artifacts(folder)
    frozen=json.loads((folder/'confirmed_rule.json').read_text());policy=copy.deepcopy(frozen['policy'])
    row,path=owned(state,base,args['data_id']);batch=row.get('batch')
    settings=json.loads((target/'selection.json').read_text())
    if row['usage']!='evaluation' or path is None or batch not in settings['prediction_batches']:raise ValueError('真值应为绑定到本预测批次的evaluation版本，不重新登记基因型')
    if args.get('require_composite'):return {'needs_information':['当前报告是对照约束与Pareto筛选，不是加权综合分数；不能将两类规则混用。']}
    if args.get('model_scope','selected')!='selected' or args.get('models') or args.get('path'):
        return {'needs_information':['本对照报告验证须沿用冻结的selected_predictions.tsv和CV策略，不切换模型或预测来源；需要改策略时先生成新报告版本。']}
    if any(args.get(k) for k in ('truth_layout','truth_value_column','truth_trait_column')):
        return {'needs_information':['请先按指定布局将独立真值整理为每材料×地点×年份一行、三个性状列的TSV，再保存evaluation版本；不按行号拼接。']}
    mode=args.get('mode','compare')
    if mode not in ('compare','truth_only'):raise ValueError('验证模式无效')
    p=read_table(folder/'selected_predictions.tsv');p=p[p.batch==batch]
    if p.empty:raise ValueError('本对照报告没有该批次预测')
    frozen_strategies=read_table(folder/'cv_selected_strategy.tsv')
    # A missing prediction of one trait must not erase an available true trait.
    # Expand only the frozen candidate cohort, never arbitrary extra truth IDs.
    grid=p[e.CELL+['offspring_id']].drop_duplicates().assign(_cross=1).merge(
        pd.DataFrame({'trait':settings['traits'],'_cross':1}),on='_cross').drop(columns='_cross')
    missing=grid.merge(p[e.CELL+['offspring_id','trait']],on=e.CELL+['offspring_id','trait'],how='left',indicator=True)
    additions=[]
    for _,r in missing[missing._merge=='left_only'].drop(columns='_merge').iterrows():
        strategy=frozen_strategies.copy()
        for k in ['batch','site','trait','density']:
            if k in strategy:
                if k=='density':strategy=strategy[pd.to_numeric(strategy[k])==float(r[k])]
                else:strategy=strategy[strategy[k]==str(r[k])]
        if len(strategy)!=1:return {'needs_information':['缺失性状对应的冻结CV策略不唯一，不能用真值选择模型。']}
        additions.append({**dict(r),'model':strategy.iloc[0].model,'backend':strategy.iloc[0].backend,'prediction':'','female_id':'','male_id':''})
    if additions:p=pd.concat([p,pd.DataFrame(additions)],ignore_index=True).fillna('')
    truth=read_table(path);aliases=canonical(list(truth));truth=truth.rename(columns={v:k for k,v in aliases.items() if k not in truth})
    if args.get('missing_codes'):truth=truth.replace(args['missing_codes'],'')
    truth_aliases=[]
    if 'batch' in truth:
        values=set(truth.batch)-{''}
        if args.get('truth_batch'):truth=truth[truth.batch==args['truth_batch']];truth_aliases=[args['truth_batch']]
        elif len(values)==1:truth_aliases=list(values)
        elif values-{batch}:return {'needs_information':['真实值有多个batch，请明确truth_batch。']}
    if 'year' not in truth:return {'needs_information':['真实值缺少year，请明确年份后验证；不会跨年匹配。']}
    truth['year']=truth.year.astype(str).str.replace(r'\.0+$','',regex=True)
    if set(truth.year)-set(p.year):return {'needs_information':['独立真值年份与冻结预测不一致，请核对year。']}
    if 'density' in truth:
        densities=set(pd.to_numeric(truth.density,errors='raise').dropna().astype(int))
        if densities!={int(settings['traits'][0].rsplit('_',1)[1])}:return {'needs_information':['真值密度与冻结的三个目标不一致，请选择相同密度。']}
    pedigree=None
    extra={}
    if args.get('pedigree_source'):
        from decision.code_jobs import source
        file,origin=source(root,state,base,args['pedigree_source']);pedigree=read_table(file);extra={'pedigree':{'origin':origin,'sha256':sha(file)}}
    columns=args.get('truth_columns') or {t:t for t in settings['traits']}
    if set(columns)!=set(settings['traits']):return {'needs_information':['真值映射必须正好覆盖冻结的YD、PH、EH三个性状。']}
    try:paired,audit=pair(p,truth,batch,columns,args.get('keys'),pedigree=pedigree,truth_aliases=truth_aliases)
    except ValueError as error:return {'needs_information':[str(error)],'analysis_kind':'parent_recommendation_validation'}
    # Keep all rows and missing values. Both recommendations use the same fixed
    # checks/bounds; common complete cells alone contribute agreement statistics.
    p=paired.copy();p['density']=pd.to_numeric(p.density).astype(int)
    references=pd.DataFrame(frozen['reference_values']);references=references[references.batch==batch]
    policy['bounds']=[b for b in policy['bounds'] if b['batch']==batch]
    strategies=frozen_strategies
    try:
        predicted,_=e.decide(p,strategies,references,policy,settings['traits'])
        observed,_=e.decide(p.assign(prediction=p.truth),strategies,references,policy,settings['traits'])
    except ValueError as error:return {'needs_information':[str(error)],'analysis_kind':'parent_recommendation_validation'}
    key=e.CELL+['offspring_id']
    joined=predicted[key+['passed','evaluable']].merge(observed[key+['passed','evaluable']],on=key,suffixes=('_predicted','_observed'),validate='one_to_one')
    joined['comparable']=joined.evaluable_predicted&joined.evaluable_observed
    common=joined[joined.comparable][key]
    pp=predicted.merge(common,on=key,validate='one_to_one');oo=observed.merge(common,on=key,validate='one_to_one')
    parents=e.parent_summary(observed);tables={'truth_candidates':observed[observed.passed],'truth_decisions':observed,
        'parent_recommendations':parents.assign(scope='truth_frozen_cohort')}
    stats=[]
    if mode=='compare':
        for cell,z in joined.groupby(e.CELL):
            z=z[z.comparable];a=z.passed_predicted;b=z.passed_observed;tp=int((a&b).sum());fp=int((a&~b).sum());fn=int((~a&b).sum())
            stats.append({**dict(zip(e.CELL,cell)),'comparable_cells':len(z),'true_positive':tp,'false_positive':fp,'false_negative':fn,
                'precision':tp/(tp+fp) if tp+fp else np.nan,'recall':tp/(tp+fn) if tp+fn else np.nan,
                'jaccard':tp/(tp+fp+fn) if tp+fp+fn else np.nan,'agreement':float((a==b).mean()) if len(z) else np.nan})
        tables.update(decision_differences=joined,recommendation_metrics=pd.DataFrame(stats),
            predicted_candidates=predicted[predicted.passed],matched_phenotypes=paired)
        tables['parent_recommendations']=pd.concat([tables['parent_recommendations'],
            e.parent_summary(pp).assign(scope='prediction_common'),e.parent_summary(oo).assign(scope='truth_common')],ignore_index=True)
    identity={'source_revision':view['revision_id'],'frozen_rule_sha256':sha(folder/'confirmed_rule.json'),
        'source_artifacts_sha256':sha(folder/'artifacts_sha256.json'),'truth_data_id':row['data_id'],'truth_sha256':row['sha256'],
        'args':args,'engine_sha256':sha(Path(e.__file__)),'service_sha256':sha(Path(__file__)),**extra}
    ident=hashlib.sha256(json.dumps(identity,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
    parent=target/'results/followup/parent_validation';parent.mkdir(parents=True,exist_ok=True);dest=parent/ident
    with (parent/'publish.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (dest/'receipt.json').is_file():verify_artifacts(dest);result={**json.loads((dest/'receipt.json').read_text()),'reused':True}
        else:
            with tempfile.TemporaryDirectory(dir=parent) as temp:
                out=Path(temp)/'report';out.mkdir()
                for name,table in tables.items():table.to_csv(out/(name+'.tsv'),sep='\t',index=False)
                text='# '+('田间对照规则：预测推荐与真实推荐验证' if mode=='compare' else '田间对照规则：只生成真实表型推荐')+'\n\n'
                text+='沿用源报告 '+view['revision_id']+' 的CK参考值、PH/EH上下限和原CV策略；未重训、未使用真值调阈值。真值推荐范围为本报告冻结的候选群体；额外真值材料不混入，缺少某性状预测不会抹去已有真值。真实值是子代表型；亲本推荐表示其后代组合支持，不等于亲本直接实测或真实配合力。\n\n'
                text+='已匹配 '+str(audit['matched_rows'])+' 条性状记录；共同可评价的材料×地点×年份 '+str(len(common))+'，缺失不算不一致。\n\n'
                text+='## 真实值联合入选材料\n\n'+markdown(tables['truth_candidates'])+'\n\n## 真实表型亲本推荐\n\n'+markdown(parents)+'\n\n'
                if mode=='compare':text+='## 同规则入选一致性\n\n'+markdown(tables['recommendation_metrics'])+'\n\n完整预测/真值共同覆盖亲本列表见parent_recommendations.tsv，按scope区分。\n'
                text+='\nPH/EH过低仍不合格。不同地点重复不增加独立子代数；亲本样本不足5个仍标记证据有限。\n'
                (out/'parent_validation_report.md').write_text(text)
                write(out/'confirmed_rule.json',frozen);write(out/'validation_sources.json',identity)
                if sha(path)!=row['sha256']:raise ValueError('生成期间真值文件变化，未发布，原报告保留')
                result={'run':target.name,'revision_id':ident,'report':str((dest/'parent_validation_report.md').relative_to(target)),
                    'report_kind':'parent_recommendation_validation','analysis_kind':'parent_recommendation_validation','mode':mode,'status':'generated',
                    'data_id':row['data_id'],'training_performed':False,'message':'已复用冻结对照规则生成真实值亲本推荐'+('及同覆盖预测对照。' if mode=='compare' else '；仅输出真实值推荐。'),
                    'coverage':{'common_cells':len(common),'truth_evaluable':int(observed.evaluable.sum()),'source_cells':len(observed)},
                    'source_revision':view['revision_id']}
                if mode=='compare':result['recommendation_metrics_preview']=json.loads(tables['recommendation_metrics'].to_json(orient='records'))
                write(out/'receipt.json',result);seal(out);out.replace(dest)
    state['parent_validation']=result
    from decision.run_view import folder as view_folder
    here=view_folder(state,base)
    if here:write(here/'parent_validation_view.json',result)
    return {**result,'_artifact_path':str(target/result['report'])}
