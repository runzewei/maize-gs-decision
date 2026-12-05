"""Objective-aware candidates. Comparable training CV alone selects strategies."""
from pathlib import Path
import json
import math
import numpy as np
import pandas as pd
from decision.breeding_objectives import VERSION, policies, order, validate_predictions, architecture


def cv_scores(metrics, train, trait):
    if not {'batch','site','trait','model','backend','evaluation_set','pearson'} <= set(metrics):return pd.Series(dtype=float),0
    z = metrics[(metrics.batch.astype(str)==str(train)) & (metrics.trait==trait) &
                (metrics.site!='pooled') & (metrics.evaluation_set=='common')].copy()
    if 'job' in z:z = z[z.job.astype(str).str.startswith('repeat_')]
    z['pearson'] = pd.to_numeric(z.pearson,errors='coerce')
    z = z[np.isfinite(z.pearson) & z.pearson.between(-1,1)]
    cells = ['site']+(['job'] if 'job' in z else [])
    if z.duplicated(['model','backend']+cells).any():raise ValueError('训练CV评价单元重复；不能重复加权选择模型')
    if z.empty:return pd.Series(dtype=float),0
    groups = list(z.groupby(['model','backend'],sort=True))
    common = set.intersection(*[set(map(tuple,v[cells].to_numpy())) for _,v in groups])
    if not common:return pd.Series(dtype=float),0
    z = z[[tuple(row) in common for row in z[cells].to_numpy()]]
    scores = z.groupby(['model','backend','site']).pearson.mean().groupby(['model','backend']).mean()
    return scores.sort_values(ascending=False,kind='stable'),len(common)


def rank_all(predictions, metrics, train, traits, top_n=20, objectives=None, fixed_strategies=None):
    if isinstance(top_n,bool) or not isinstance(top_n,int) or not 1<=top_n<=100:raise ValueError('Top N 须为1到100的整数')
    validate_predictions(predictions[predictions.batch.astype(str)!=str(train)])
    objectives = objectives or policies(Path('.'),traits)
    ranked=[];chosen=[];strategies=[];states=[]
    for trait in traits:
        rule = objectives[trait]
        f=predictions[(predictions.batch.astype(str)!=str(train)) & (predictions.trait==trait)].copy()
        f['prediction']=pd.to_numeric(f.prediction,errors='coerce')
        invalid=~np.isfinite(f.prediction)
        if trait.startswith(('PH_','EH_')):invalid |= f.prediction<=0
        if trait.startswith('YD_'):invalid |= f.prediction<0
        rejected=int(invalid.sum());f=f[~invalid]
        scores,cells=cv_scores(metrics,train,trait)
        states.append({'trait':trait,'prediction_rows':len(f),'rejected_prediction_rows':rejected,
                       'cv_strategies':len(scores),'common_cv_cells':cells,'objective_status':rule['status'],
                       'status':'missing_prediction' if f.empty else 'no_valid_training_cv' if scores.empty else rule['status'] if rule['status']!='ready' else 'available'})
        if fixed_strategies is not None and trait in set(fixed_strategies.trait) and not f.empty:
            states[-1]['cv_basis']='reused_frozen_strategy'
            if states[-1]['status']=='no_valid_training_cv':states[-1]['status']='historical_strategy_reused'
        local=[]
        for _,z in f.groupby(['batch','site','density','model','backend'],sort=True):
            z=order(z,rule);k=max(1,math.ceil(len(z)*.2))
            z['predicted_top20']=(z['rank']<=k).astype('boolean');z['predicted_bottom20']=(z['rank']>len(z)-k).astype('boolean')
            measured=pd.to_numeric(z.get('observed',pd.Series(np.nan,index=z.index)),errors='coerce');measured=measured.where(np.isfinite(measured))
            observed=order(z.assign(prediction=measured).dropna(subset=['prediction']),rule);ok=max(1,math.ceil(len(observed)*.2))
            for name,ids in [('observed_top20',set(observed[observed['rank']<=ok].offspring_id)),('observed_bottom20',set(observed[observed['rank']>len(observed)-ok].offspring_id))]:
                z[name]=z.offspring_id.isin(ids).astype('boolean');z.loc[measured.isna() | (rule['status']!='ready'),name]=pd.NA
            local.append(z);ranked.append(z)
        if not local:continue
        full=pd.concat(local,ignore_index=True)
        for (batch,site,density),z in full.groupby(['batch','site','density'],sort=True):
            available=set(zip(z.model,z.backend));pick=next((key for key in scores.index if key in available),None)
            fixed=None
            if fixed_strategies is not None:
                match=fixed_strategies[(fixed_strategies.batch.astype(str)==str(batch)) & (fixed_strategies.site.astype(str)==str(site)) & (fixed_strategies.trait==trait)]
                if 'density' in match:match=match[pd.to_numeric(match.density,errors='coerce')==float(density)]
                if len(match)>1:raise ValueError('旧运行已选策略不唯一')
                fixed=match.iloc[0] if len(match)==1 else None
                pick=(str(fixed.model),str(fixed.backend)) if fixed is not None else None
                if pick not in available:pick=None
            if pick is None:continue
            score=float(scores.loc[pick]) if pick in scores.index else float(fixed.get('cv_mean_site_pearson',fixed.get('cv_score',float('nan'))))
            selected=z[(z.model==pick[0]) & (z.backend==pick[1]) & (z['rank']<=top_n)].copy()
            selected['selection_rule']='train_CV_common_cells_equal_site_Pearson_per_trait';selected['cv_score']=score;chosen.append(selected)
            strategies.append({'batch':batch,'site':site,'density':density,'trait':trait,'model':pick[0],'backend':pick[1],
                               'cv_mean_site_pearson':score,'common_cv_cells':cells,'rule':'reuse frozen CV-selected strategy' if fixed_strategies is not None else 'training CV only; common cells; equal site weight'})
    empty=predictions.head(0).copy()
    for col in ('rank','predicted_top20','predicted_bottom20','observed_top20','observed_bottom20'):empty[col]=pd.Series(dtype=float)
    return (pd.concat(ranked,ignore_index=True) if ranked else empty,pd.concat(chosen,ignore_index=True) if chosen else empty,
            pd.DataFrame(strategies,columns=['batch','site','density','trait','model','backend','cv_mean_site_pearson','common_cv_cells','rule']),pd.DataFrame(states))


def save_rankings(root, traits=None, top_n=20, preserve_strategy=False):
    root=Path(root);settings=json.loads((root/'selection.json').read_text());base=root/'results/08_prediction'
    p=pd.read_csv(base/'predictions/predictions_all.tsv',sep='\t',dtype={'batch':str,'offspring_id':str,'female_id':str,'male_id':str})
    m=pd.read_csv(base/'evaluation/metrics.tsv',sep='\t',dtype={'batch':str})
    traits=traits or settings.get('traits') or list(p.trait.unique());rules=policies(root,traits,settings)
    strategy_path=base/'selection/cv_selected_strategy.tsv'
    fixed=pd.read_csv(strategy_path,sep='\t',dtype={'batch':str}) if preserve_strategy and strategy_path.is_file() else None
    ranked,best,strategy,status=rank_all(p,m,settings['train_batch'],traits,top_n,rules,fixed)
    dest=base/'selection';dest.mkdir(parents=True,exist_ok=True)
    shapes=architecture(p[p.batch.isin(settings['prediction_batches'])],rules,settings.get('height_units_equal') is True)
    yields=ranked[ranked.trait.str.startswith('YD_')].copy()
    chosen_keys=['batch','site','density','trait','model','backend']
    yields=yields.merge(strategy[chosen_keys],on=chosen_keys,validate='many_to_one')
    keys=['batch','site','density','model','backend','offspring_id']
    for extra in ('job','year'):
        if extra in yields and extra in shapes:keys.append(extra)
    side=[c for c in ('PH_prediction','EH_prediction','EH_PH','ratio_status') if c in shapes]
    yields=yields.merge(shapes[keys+side],on=keys,how='left',validate='one_to_one')
    from decision.breeding_objectives import utility
    yields['PH_target_status']='needs_target_range';yields['PH_in_target_range']=pd.array([pd.NA]*len(yields),dtype='boolean')
    yields['PH_interval_distance']=np.nan
    for trait,idx in yields.groupby('trait').groups.items():
        ph='PH_'+trait.rsplit('_',1)[-1];r=rules.get(ph)
        if r and r['direction']=='target_range' and r['status']=='ready':
            u=utility(yields.loc[idx,'PH_prediction'],r)
            yields.loc[idx,'PH_interval_distance']=-u
            yields.loc[idx,'PH_in_target_range']=(u==0).where(u.notna(),pd.NA).astype('boolean')
            yields.loc[idx,'PH_target_status']='ready'
    height_subset=yields[yields.PH_in_target_range.fillna(False)].copy()
    for name,table in [('height_interval_yield_candidates',height_subset),('ranked_observed_crosses',ranked),('best_crosses',best),('cv_selected_strategy',strategy),('trait_result_status',status),('architecture_predictions',shapes),('yield_candidates',yields)]:table.to_csv(dest/(name+'.tsv'),sep='\t',index=False)
    ranked[ranked['rank']<=top_n].to_csv(dest/'top_crosses.tsv',sep='\t',index=False)
    (dest/'breeding_objectives.json').write_text(json.dumps({'engine':VERSION,'objectives':rules,'selection':'per_trait; no weights; ties ordered by offspring_id','height_units_equal':settings.get('height_units_equal') is True},ensure_ascii=False,indent=2))
    return status
