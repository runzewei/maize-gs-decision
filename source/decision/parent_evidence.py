"""Parent summaries and descriptive field-check comparisons; no model fitting."""
from pathlib import Path
import json
import math
import numpy as np
import pandas as pd

KEYS = ['batch', 'site', 'trait', 'density']
UNKNOWN = {'', 'UNRECORDED', 'UNKNOWN', 'nan', 'None', 'NA', 'N/A'}
CHECK_COLUMNS = ['batch','year','site','density','trait','check_name','offspring_id','source','value','unit','block','replicate','aliases']


def read(path):
    return pd.read_csv(path, sep='\t', dtype=str).fillna('')


def selected_predictions(root):
    """Use the full candidate population, never the truncated best_crosses table."""
    root = Path(root)
    base = root/'results/08_prediction'
    f = read(base/'predictions/predictions_all.tsv')
    strategies = read(base/'selection/cv_selected_strategy.tsv')
    settings = json.loads((root/'selection.json').read_text())
    f = f[f.batch.isin(settings['prediction_batches'])].copy()
    # Select only the CV-chosen strategy. Auxiliary traits use that same strategy.
    keys = ['batch','site','model','backend']
    if 'trait' in strategies:keys.append('trait')
    if 'density' in strategies:
        f['density']=pd.to_numeric(f.density,errors='raise');strategies['density']=pd.to_numeric(strategies.density,errors='raise');keys.append('density')
    chosen = strategies[keys].drop_duplicates()
    if chosen.duplicated(['batch','site']+(['trait'] if 'trait' in chosen else [])+(['density'] if 'density' in chosen else [])).any():
        raise ValueError('同一批次地点存在多个已选策略')
    f = f.merge(chosen, on=keys, validate='many_to_one')
    for col in ('prediction','observed','density'):
        if col in f: f[col] = pd.to_numeric(f[col], errors='coerce')
    valid=np.isfinite(f.prediction)
    valid &= ~(f.trait.str.startswith(('PH_','EH_')) & (f.prediction<=0))
    valid &= ~(f.trait.str.startswith('YD_') & (f.prediction<0))
    f = f[valid].copy()
    for column in ('female_id','male_id'):
        if column not in f: f[column]='UNRECORDED'
        f[column]=f[column].fillna('UNRECORDED')
    identity = KEYS + ['offspring_id']
    if f.duplicated(identity).any():
        raise ValueError('候选材料环境记录重复，不能重复计入亲本统计')
    return f


def compare_checks(f, checks):
    rows = []
    for _, c in checks.iterrows():
        if c['source'] not in ('observed','prediction'):
            raise ValueError('对照 source 须为 observed 或 prediction')
        value = float(c['value'])
        if not np.isfinite(value) or not c['unit'] or (not c['year'] and c.get('comparison_mode','matched')!='historical'):
            raise ValueError('对照须登记有限数值、年份及单位')
        mask = pd.Series(True, index=f.index)
        for key in KEYS:
            mask &= (pd.to_numeric(f[key], errors='coerce') == float(c[key])) if key == 'density' else f[key].astype(str).eq(str(c[key]))
        for _, r in f[mask].iterrows():
            # Unknown year/unit cannot establish a comparable field environment.
            if (c.get('comparison_mode','matched')!='historical' and str(r.get('year','')) != str(c['year'])) or str(r.get('unit','')) != str(c['unit']):
                continue
            for source in ('observed','prediction'):
                candidate = pd.to_numeric(r.get(source), errors='coerce')
                if not np.isfinite(candidate): continue
                rows.append({**{k:r[k] for k in KEYS}, 'offspring_id':r.offspring_id,
                    'check_name':c['check_name'], 'candidate_source':source, 'check_source':c['source'],
                    'candidate_value':candidate, 'check_value':value, 'difference':candidate-value,
                    'difference_percent':100*(candidate-value)/abs(value) if value else np.nan,
                    'unit':c['unit'], 'year':str(r.get('year','')), 'check_year':c['year'], 'comparison_mode':c.get('comparison_mode','matched'), 'block':c.get('block',''),
                    'replicate':c.get('replicate',''), 'interpretation':'描述性差异，非显著性检验'})
    return pd.DataFrame(rows, columns=KEYS+['offspring_id','check_name','candidate_source','check_source','candidate_value','check_value','difference','difference_percent','unit','year','check_year','comparison_mode','block','replicate','interpretation'])


def summarize(f, fraction=.2, direction='auto', objectives=None):
    if not 0 < fraction <= 1: raise ValueError('入选比例须在0到1之间')
    if direction not in ('higher','lower','auto'): raise ValueError('亲本排序方向无效')
    from decision.breeding_objectives import policies, order
    objectives = objectives or policies(Path('.'), list(f.trait.unique()))
    rows=[]
    for keys, g in f.groupby(KEYS, dropna=False):
        g=g.copy();g['prediction']=pd.to_numeric(g.prediction,errors='coerce')
        g=g[np.isfinite(g.prediction)]
        if str(keys[2]).startswith(('PH_','EH_')):g=g[g.prediction>0]
        if g.empty:continue
        rule=objectives[keys[2]] if direction=='auto' else dict(direction=direction,status='ready',target_range=None)
        g=order(g,rule)
        ready=rule['status']=='ready'
        g['selected']=(np.arange(len(g)) < max(1,math.ceil(len(g)*fraction))) if ready else pd.NA
        g['percentile_rank']=g.objective_utility.rank(method='average',ascending=False)/len(g)
        for role in ('female','male','any'):
            a=g.assign(parent=g.female_id,partner=g.male_id,original_role='female')
            b=g.assign(parent=g.male_id,partner=g.female_id,original_role='male')
            z=a if role=='female' else b if role=='male' else pd.concat([a,b]).drop_duplicates(['offspring_id','parent'])
            z=z[~z.parent.isin(UNKNOWN)]
            for parent,v in z.groupby('parent'):
                rows.append({**dict(zip(KEYS,keys)), 'role':role,'parent':parent,
                    'offspring_count':v.offspring_id.nunique(), 'partner_count':v.loc[~v.partner.isin(UNKNOWN),'partner'].nunique(),
                    'prediction_mean':v.prediction.mean(),'prediction_median':v.prediction.median(),
                    'prediction_min':v.prediction.min(),'prediction_max':v.prediction.max(),
                    'objective_status':rule['status'],'objective_direction':rule['direction'],
                    'selected_count':int(v.selected.sum()) if ready else pd.NA,'selection_fraction':fraction,
                    'selected_proportion':v.selected.mean() if ready else float('nan'),'mean_percentile_rank':v.percentile_rank.mean(),
                    'evidence':'证据有限' if v.offspring_id.nunique()<5 or v.partner.nunique()<2 else '描述性统计'})
    return pd.DataFrame(rows)


def density_response(f):
    z=f.copy(); z['base_trait']=z.trait.str.replace(r'_[0-9]+$','',regex=True)
    rows=[]
    for keys,g in z.groupby(['batch','site','offspring_id','base_trait']):
        g=g.dropna(subset=['density']).sort_values('density')
        for i in range(len(g)):
            for j in range(i+1,len(g)):
                lo,hi=g.iloc[i],g.iloc[j]
                if hi.density==lo.density or hi.unit!=lo.unit or hi.unit=='未登记': continue
                for source in ('prediction','observed'):
                    lv=pd.to_numeric(lo.get(source),errors='coerce');hv=pd.to_numeric(hi.get(source),errors='coerce')
                    if not np.isfinite(lv) or not np.isfinite(hv):continue
                    rows.append(dict(zip(['batch','site','offspring_id','base_trait'],keys))|{'source':source,'low_density':lo.density,'high_density':hi.density,'difference':hv-lv,'retention_ratio':hv/lv if lv else np.nan,'unit':hi.unit})
    return pd.DataFrame(rows)


def generate(root, checks=None, fraction=.2, direction='auto', focus=''):
    from decision.traits import describe
    root=Path(root);f=selected_predictions(root)
    settings=json.loads((root/'selection.json').read_text())
    # Year is taken from registered metadata; never inferred from batch names.
    for batch in f.batch.unique():
        p=root/'00_input/phenotype'/batch/'phenotype_raw.tsv'
        if p.is_file():
            meta=read(p)
            if {'offspring_id','site','year'} <= set(meta):
                years=meta[['offspring_id','site','year']].drop_duplicates()
                if years.duplicated(['offspring_id','site']).any():raise ValueError('材料地点年份不唯一')
                mapping=years.set_index(['offspring_id','site']).year.to_dict()
                f.loc[f.batch==batch,'year']=[mapping.get((r.offspring_id,r.site),'') for _,r in f[f.batch==batch].iterrows()]
    dictionary=root/'trait_dictionary.json'
    definitions=json.loads(dictionary.read_text()).get('traits',[]) if dictionary.is_file() else []
    if isinstance(definitions,dict): definitions=[dict(v,trait=k) for k,v in definitions.items()]
    units={r['trait']:r.get('unit','未登记') for r in definitions}
    f['unit']=[units.get(t,describe(t)['unit']) for t in f.trait]
    target=f[f.trait.isin(settings.get('traits') or [settings['selection_trait']])].copy()
    if target.empty:
        dest=root/'results/09_decision_report';dest.mkdir(parents=True,exist_ok=True)
        text='# 亲本表现与田间对照报告\n\n没有可用于亲本筛选的完整已选模型候选；请查看 trait_result_status.tsv 与预测记录。未将无效数据当作推荐。'
        (dest/'parent_report.md').write_text(text)
        return {},text
    from decision.breeding_objectives import policies, utility
    objectives=policies(root,list(target.trait.unique()),settings)
    parents=summarize(target,fraction,direction,objectives)
    if checks is None:
        path=root/'field_checks.tsv';checks=read(path) if path.is_file() else pd.DataFrame(columns=CHECK_COLUMNS)
    checks=checks.copy().fillna('')
    for column in ('block','replicate','aliases','offspring_id'):
        if column not in checks:checks[column]=''
    missing=set(CHECK_COLUMNS)-set(checks)
    if missing:raise ValueError('对照表缺少列：'+','.join(sorted(missing)))
    control_settings=root/'field_checks_settings.json'
    if control_settings.is_file() and json.loads(control_settings.read_text()).get('same_scale_confirmed'):
        from decision.field_controls import ORIGINAL,UNKNOWN_UNITS
        for trait in f.trait.unique():
            supplied=checks.loc[checks.trait==trait,'unit'].dropna().unique()
            unit=supplied[0] if len(supplied)==1 else ORIGINAL
            f.loc[(f.trait==trait) & (f.unit.isna() | f.unit.isin(UNKNOWN_UNITS)),'unit']=unit
    comparisons=compare_checks(f,checks)
    response=density_response(f)
    check_response=pd.DataFrame()
    if not checks.empty:
        cg=checks.copy();cg['value']=pd.to_numeric(cg.value,errors='raise');cg['density']=pd.to_numeric(cg.density,errors='raise')
        cg=cg.groupby(['batch','year','site','density','trait','check_name','source','unit'],dropna=False).value.mean().reset_index()
        cg['offspring_id']=cg.check_name+'@'+cg.year.astype(str)
        cg['prediction']=cg.value.where(cg.source=='prediction')
        cg['observed']=cg.value.where(cg.source=='observed')
        # Keep sources separate so paired densities cannot mix observed and predicted records.
        check_response=pd.concat([density_response(v) for _,v in cg.groupby('source')],ignore_index=True)

    dest=root/'results/09_decision_report';dest.mkdir(parents=True,exist_ok=True)
    tables={'parent_summary':parents,'parent_combinations':target,'check_comparisons':comparisons,'density_response':response,'check_density_response':check_response}
    # Each check is a separate comparator; repeated plots are averaged per candidate
    # for descriptive proportions, never treated as independent offspring.
    exceed=[]
    if not comparisons.empty:
        paired=comparisons[comparisons.trait.isin(target.trait.unique())].merge(
            target[KEYS+['offspring_id','female_id','male_id']],on=KEYS+['offspring_id'],validate='many_to_one')
        for role in ('female','male','any'):
            a=paired.assign(parent=paired.female_id);b=paired.assign(parent=paired.male_id)
            z=a if role=='female' else b if role=='male' else pd.concat([a,b]).drop_duplicates(KEYS+['offspring_id','parent','check_name','candidate_source','check_source','block','replicate'])
            z=z[~z.parent.isin(UNKNOWN)]
            group=KEYS+['parent','check_name','candidate_source','check_source']
            z=z.copy();z['objective_difference']=float('nan')
            for trait,idx in z.groupby('trait').groups.items():
                rule=objectives[trait] if direction=='auto' else dict(direction=direction,status='ready',target_range=None)
                z.loc[idx,'objective_difference']=utility(z.loc[idx,'candidate_value'],rule)-utility(z.loc[idx,'check_value'],rule)
            means=z.groupby(group+['offspring_id'],dropna=False).objective_difference.mean().reset_index()
            for keys,v in means.groupby(group,dropna=False):
                valid=v.objective_difference.dropna();favorable=valid.gt(0)
                exceed.append(dict(zip(group,keys))|{'role':role,'comparable_offspring':len(valid),'favorable_count':int(favorable.sum()) if len(valid) else pd.NA,'favorable_proportion':favorable.mean()})
    tables['parent_check_summary']=pd.DataFrame(exceed)
    if not parents.empty:
        tables['parent_stability']=parents.groupby(['batch','trait','density','role','parent'],dropna=False).agg(environment_count=('site','nunique'),mean_environment_percentile=('mean_percentile_rank','mean'),worst_environment_percentile=('mean_percentile_rank','max')).reset_index()
    else:tables['parent_stability']=pd.DataFrame()
    parent_preview=parents
    if not parents.empty:
        parent_preview=parents[parents.role=='any'].sort_values(['trait','site','selected_proportion'],ascending=[True,True,False]).groupby(['trait','site'],dropna=False).head(10)
    comparison_preview=comparisons
    if not comparisons.empty:
        comparison_preview=comparisons.groupby(KEYS+['check_name','candidate_source','check_source'],dropna=False).agg(
            comparable_candidates=('offspring_id','nunique'),mean_descriptive_difference=('difference','mean')).reset_index()
    lines=['# 亲本表现与田间对照报告' ,'',f'目标性状：{", ".join(settings.get("traits") or [settings["selection_trait"]])}；入选比例：{fraction:.0%}；方向：{direction}。',
        '统计使用训练验证选定策略的全部候选材料，按批次、地点、性状和密度分组。母本、父本与任一亲本分别统计，任一亲本视图按子代去重。',
        '亲本参与组合的描述均值不等于亲本自身产量、育种值或一般配合力。跨地点汇总按环境等权，仅在相同批次、性状与密度内比较。',
        '各性状按其目标方向计算入选比例；目标区间未声明时保留描述统计，入选比例为空。前20%与前20名不同；边界并列按材料编号确定，不能据此解释生物学优劣。小样本或配对单一时证据有限。','', '## 亲本总览','每个性状、地点展示任一亲本视图的前10条汇总；所有角色与全部明细保存在TSV。','',parent_preview.to_markdown(index=False) if not parents.empty else '无已核实亲本关系。']
    if focus:
        view=target[(target.female_id==focus)|(target.male_id==focus)]
        lines+=['','## 重点亲本 '+focus,'',view.to_markdown(index=False) if not view.empty else '当前候选无该亲本记录。']
    lines+=['','## 田间对照','',comparison_preview.to_markdown(index=False) if not comparisons.empty else '无可比较对照。请登记同批次、年份、地点、密度、性状和单位的记录。',
        '实测与预测来源分别列出，每条重复记录保留，不将预测差异解释为显著超产。配对密度不足时不生成响应指标。',
        '', '## 育种建议','优先复核入选比例较高且跨环境排名稳定的亲本参与组合，并结合配对数及实测同环境对照安排重复试验。高密度高产只能作为耐密待验证证据；不推断未测新组合。',
        '', '## 可追溯明细',*[f'- {name}.tsv' for name in tables]]
    for name,table in tables.items():table.to_csv(dest/(name+'.tsv'),sep='\t',index=False)
    import hashlib
    inputs=[root/'selection.json',root/'results/08_prediction/predictions/predictions_all.tsv',root/'results/08_prediction/selection/cv_selected_strategy.tsv']
    inputs += [p for p in [root/'trait_dictionary.json', *[root/'00_input/phenotype'/b/'phenotype_raw.tsv' for b in f.batch.unique()]] if p.is_file()]
    (dest/'parent_source_manifest.json').write_text(json.dumps({str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs},indent=2))
    from decision.field_controls import generate_report
    field_text=generate_report(root,comparisons)
    if field_text:lines+=['',field_text]
    text='\n'.join(lines);(dest/'parent_report.md').write_text(text)
    (dest/'parent_analysis_settings.json').write_text(json.dumps({'fraction':fraction,'direction':direction,'focus':focus,'checks':checks.to_dict('records')},ensure_ascii=False,indent=2))
    return tables,text
