"""Frozen, field-check anchored joint decisions. No fitting to test labels."""
import json
import math
import re
from pathlib import Path
import numpy as np
import pandas as pd

VERSION='field-check-joint-v1'
CELL=['batch','year','site','density']
UNKNOWN={'','nan','None','unknown','未登记','未确认'}


def family(traits):
    groups={t.rsplit('_',1)[0]:t for t in traits if re.fullmatch(r'(YD|PH|EH)_[1-9][0-9]*',t)}
    if set(groups)!={'YD','PH','EH'} or len(traits)!=3 or len({t.rsplit('_',1)[1] for t in traits})!=1:
        raise ValueError('联合对照筛选需要同一密度的YD、PH、EH三个性状；请明确选择一组目标')
    return groups


def canonical_predictions(predictions, target, settings):
    p=predictions.copy();p=p[p.batch.astype(str).isin(settings['prediction_batches'])].copy()
    required=['batch','site','density','trait','offspring_id','model','backend','prediction']
    if any(k not in p for k in required):raise ValueError('预测表缺少联合筛选关联键')
    for key in ['batch','site','trait','offspring_id','model','backend']:
        p[key]=p[key].astype(str).str.strip()
        if p[key].isin(UNKNOWN).any():raise ValueError('预测关联键为空：'+key)
    p['density']=pd.to_numeric(p.density,errors='raise').astype(float)
    if (~np.isfinite(p.density) | (p.density<=0) | (p.density%1!=0)).any():raise ValueError('预测密度无效')
    p['density']=p.density.astype(int)
    if 'year' not in p:p['year']=''
    p['year']=p.year.fillna('').astype(str).str.replace(r'\.0+$','',regex=True)
    for batch,z in p.groupby('batch'):
        raw=Path(target)/'00_input/phenotype'/batch/'phenotype_raw.tsv'
        audit=Path(target)/'00_input/phenotype'/batch/'upload_audit.json'
        years={}
        if raw.is_file():
            data=pd.read_csv(raw,sep='\t',dtype=str).fillna('')
            if {'site','year'}<=set(data):
                for site,g in data.groupby('site'):
                    found=set(g.year.str.replace(r'\.0+$','',regex=True))-UNKNOWN
                    if len(found)>1:raise ValueError('同地点包含多个年份，预测表必须明确year以防混用')
                    if found:years[str(site)]=next(iter(found))
        meta=json.loads(audit.read_text()) if audit.is_file() else {}
        for site,g in z.groupby('site'):
            value=years.get(site,str(meta.get('sample_year') or settings.get('sample_year') or ''))
            idx=g.index[p.loc[g.index,'year'].isin(UNKNOWN)]
            p.loc[idx,'year']=value
    if not p.year.str.fullmatch(r'(?:19|20|21)\d{2}').all():raise ValueError('预测材料年份未明确，不能自动与田间对照跨年比较')
    if p.duplicated(CELL+['trait','model','backend','offspring_id']).any():raise ValueError('预测同一材料/地点/年份/策略有重复，不能重复投票或笛卡尔拼接')
    return p


def summarize(controls, cells, traits, policy):
    """Mean within cultivar, then equal cultivar weight. Never mix trait extrema."""
    f=family(traits);checks=controls.copy()
    keys=CELL+['trait','check_name','value','unit']
    if set(keys)-set(checks):raise ValueError('对照需含batch/year/site/density/trait/check_name/value/unit')
    checks['year']=checks.year.astype(str).str.replace(r'\.0+$','',regex=True)
    density=pd.to_numeric(checks.density,errors='raise')
    if (~np.isfinite(density) | (density<=0) | (density%1!=0)).any():raise ValueError('对照密度须为正整数')
    checks['density']=density.astype(int)
    checks['value']=pd.to_numeric(checks.value,errors='raise')
    if not np.isfinite(checks.value).all():raise ValueError('对照含无效数值')
    if (checks.value<=0).any():raise ValueError('YD/PH/EH对照须为正数，不能以0代表缺失')
    if policy.get('same_scale_confirmed') is not True:raise ValueError('请确认预测与对照的单位、计算口径和田间条件可比')
    units=policy.get('units',{})
    if any(not isinstance(units.get(t),str) or units[t].strip() in UNKNOWN for t in traits):raise ValueError('请明确三个目标性状与原值一致的单位')
    if units[f['PH']]!=units[f['EH']]:raise ValueError('PH/EH需要相同单位，先明确换算，不自动混用')
    for t in traits:
        registered=set(checks.loc[checks.trait==t,'unit'].astype(str))
        # ORIGINAL means explicitly confirmed original scale in the legacy adapter.
        from decision.field_controls import ORIGINAL
        if registered-{units[t],ORIGINAL}:raise ValueError(t+' 对照单位与确认单位不一致')
    reference=policy.get('reference','equal_mean');names=policy.get('check_names',[])
    if reference not in ('equal_mean','single'):raise ValueError('对照基准只支持指定CK或对照品种等权均值')
    if not isinstance(names,list) or any(not isinstance(n,str) or not n.strip() for n in names) or len(names)!=len(set(names)):raise ValueError('对照名称须为无重复文字列表')
    if reference=='single' and len(names)!=1:raise ValueError('指定CK时请明确一个真实对照品种')
    summaries=[]
    for cell,z in checks.groupby(CELL+['trait','check_name'],dropna=False):
        types=set(z.record_type.astype(str)) if 'record_type' in z else {'replicate'}
        if types=={'summary'}:
            if len(z)!=1 or 'n' not in z:raise ValueError('每品种/地点/性状只能有一条汇总均值，并提供原始重复数n；多个汇总请明确合并方式')
            if str(z.iloc[0]['n']).strip() in UNKNOWN:raise ValueError('汇总均值缺少原始重复数n')
            count=float(z.iloc[0]['n'])
            if not math.isfinite(count) or count<1 or count%1:raise ValueError('汇总表n必须为正整数，不伪造重复')
            mean=float(z.iloc[0].value);raw_sd=z.iloc[0].get('sd',np.nan);std=float(raw_sd) if str(raw_sd).strip() not in UNKNOWN else np.nan
            if not np.isnan(std) and (not math.isfinite(std) or std<0):raise ValueError('对照标准差sd无效')
            basis='reported_summary'
        elif types=={'replicate'}:
            mean=float(z.value.mean());count=len(z);std=float(z.value.std());basis='raw_replicates'
        else:raise ValueError('同一组对照不能混合重复记录和汇总均值；record_type须为replicate或summary')
        summaries.append({**dict(zip(CELL+['trait','check_name'],cell)),'mean':mean,'count':int(count),'std':std,'evidence_basis':basis})
    means=pd.DataFrame(summaries)
    means['small_control_sample']=means['count']<3
    rows=[]
    for _,cell in cells.iterrows():
        local=means.copy()
        for k in CELL:local=local[local[k].astype(str)==str(cell[k])]
        available=set(local.check_name);selected=names or sorted(available)
        if not selected or set(selected)-available:raise ValueError(str(dict(cell))+' 缺少指定对照；不会改用其他地点或年份')
        chosen=local[local.check_name.isin(selected)]
        for n in selected:
            missing=set(traits)-set(chosen[chosen.check_name==n].trait)
            if missing:raise ValueError(str(dict(cell))+' 的同一组对照 '+n+' 缺少 '+', '.join(sorted(missing))+' 实测值；请明确排除该CK或补齐，不逐性状换对照')
        for t in traits:
            z=chosen[chosen.trait==t]
            rows.append({**dict(cell),'trait':t,'unit':units[t],'reference_value':float(z['mean'].mean()),
                         'reference':reference,'check_names':' | '.join(selected),'cultivars':len(selected),
                         'replicates':int(z['count'].sum()),'minimum_n':int(z['count'].min()),
                         'control_mean_min':float(z['mean'].min()),'control_mean_max':float(z['mean'].max()),
                         'range_status':'descriptive_only_not_agronomic_bounds'})
    return means,pd.DataFrame(rows)


def validate_policy(policy, cells, traits):
    f=family(traits)
    allowed={'reference','check_names','units','same_scale_confirmed','yield_margin_percent','bounds','top_n','ranking'}
    if not isinstance(policy,dict) or set(policy)-allowed:raise ValueError('联合规则有未知字段')
    if policy.get('ranking','yield_first') not in ('yield_first','pareto_first'):raise ValueError('联合排序须为yield_first或pareto_first')
    margin=policy.get('yield_margin_percent',0)
    if isinstance(margin,bool) or not isinstance(margin,(int,float)) or not math.isfinite(margin) or margin<0:raise ValueError('产量增益门槛应为非负有限百分数')
    top=policy.get('top_n',20)
    if type(top) is not int or not 1<=top<=100:raise ValueError('Top N须为1到100整数')
    bounds=policy.get('bounds',[])
    if not isinstance(bounds,list):raise ValueError('区间须逐地点/年份/批次/密度列出')
    mapping={}
    for row in bounds:
        if set(row)!=set(CELL+[f['PH'],f['EH']]):raise ValueError('每条区间须含batch/year/site/density及PH/EH区间')
        key=tuple(str(row[k]) for k in CELL)
        if key in mapping:raise ValueError('同一田间条件区间重复')
        for t in (f['PH'],f['EH']):
            v=row[t]
            if not isinstance(v,list) or len(v)!=2 or any(type(x) not in (int,float) or not math.isfinite(x) for x in v) or not 0<v[0]<v[1]:raise ValueError(t+'区间须为两个正的有限递增数')
        if row[f['EH']][0]>=row[f['PH']][1]:raise ValueError('区间不可能满足穗位低于株高')
        mapping[key]=row
    required={tuple(str(row[k]) for k in CELL) for _,row in cells.iterrows()}
    if set(mapping)!=required:raise ValueError('PH/EH合理区间必须完整对应本次批次、年份、地点和密度；先预览规则再确认')
    return mapping


def select_strategy(p, strategies, traits):
    """Use only the frozen training-CV choice; fail on ambiguous or missing cells."""
    frames=[]
    for keys,z in p[p.trait.isin(traits)].groupby(CELL+['trait'],sort=True):
        match=strategies.copy()
        for k,v in zip(CELL+['trait'],keys):
            if k in match:
                if k=='density':match=match[pd.to_numeric(match[k],errors='coerce')==float(v)]
                elif k=='year':match=match[match[k].astype(str).str.replace(r'\.0+$','',regex=True)==str(v)]
                else:match=match[match[k].astype(str)==str(v)]
        if len(match)!=1:raise ValueError('训练CV已选策略缺失或不唯一：'+str(keys))
        r=match.iloc[0];selected=z[(z.model==str(r.model))&(z.backend==str(r.backend))]
        if selected.empty:raise ValueError('已选策略没有对应预测值：'+str(keys))
        frames.append(selected)
    if not frames:raise ValueError('没有可用于联合推荐的预测值')
    selected=pd.concat(frames,ignore_index=True)
    # A pedigree assignment belongs to an offspring, not to a model or a trait.
    for col in ['female_id','male_id']:
        if col in selected:
            known=selected[~selected[col].fillna('').astype(str).isin(UNKNOWN|{'UNRECORDED'})]
            if known.groupby(['batch','offspring_id'])[col].nunique().gt(1).any():raise ValueError('材料亲本关系冲突：'+col)
    return selected


def pareto_flags(values):
    """Three-objective frontier in O(n log n), preserving all exact ties."""
    v=np.asarray(values,float)
    if not len(v):return np.zeros(0,bool)
    if not np.isfinite(v).all():raise ValueError('Pareto输入不能含缺失或无穷')
    # Negate to minimize all three coordinates; query the prefix minimum of z.
    unique,inverse=np.unique(-v,axis=0,return_inverse=True)
    ys=sorted(set(unique[:,1]));ranks={y:i+1 for i,y in enumerate(ys)}
    tree=[math.inf]*(len(ys)+1);flags=np.zeros(len(unique),bool)
    for i,(_,y,z) in enumerate(unique):
        index=ranks[y];q=index;best=math.inf
        while q>0:best=min(best,tree[q]);q-=q&-q
        flags[i]=best>z
        while index<len(tree):tree[index]=min(tree[index],z);index+=index&-index
    return flags[inverse]


def decide(p, strategies, references, policy, traits):
    f=family(traits);cells=p[CELL].drop_duplicates();bounds=validate_policy(policy,cells,traits)
    selected=select_strategy(p,strategies,traits)
    wide=selected.pivot(index=CELL+['offspring_id'],columns='trait',values='prediction').reset_index()
    for t in traits:
        if t not in wide:wide[t]=np.nan
        wide[t]=pd.to_numeric(wide[t],errors='coerce')
    for col in ['female_id','male_id']:
        if col in selected:
            known=selected[~selected[col].fillna('').astype(str).isin(UNKNOWN|{'UNRECORDED'})]
            parent=known[['batch','offspring_id',col]].drop_duplicates()
            wide=wide.merge(parent,on=['batch','offspring_id'],how='left',validate='many_to_one')
        else:wide[col]=''
    wide['evaluable']=np.isfinite(wide[traits]).all(axis=1)&(wide[traits]>0).all(axis=1)&(wide[f['EH']]<wide[f['PH']])
    wide['passed']=False;wide['pareto']=False
    for keys,idx in wide.groupby(CELL).groups.items():
        b=bounds[tuple(str(v) for v in keys)];ref=references.copy()
        for k,v in zip(CELL,keys):ref=ref[ref[k].astype(str)==str(v)]
        y=ref[ref.trait==f['YD']]
        if len(y)!=1:raise ValueError('同条件产量对照基准不唯一')
        threshold=float(y.iloc[0].reference_value)*(1+policy.get('yield_margin_percent',0)/100)
        z=wide.loc[idx]
        wide.loc[idx,'yield_threshold']=threshold
        wide.loc[idx,'yield_pass']=z[f['YD']]>=threshold
        for base in ['PH','EH']:
            t=f[base];lo,hi=b[t]
            wide.loc[idx,base+'_low']=lo;wide.loc[idx,base+'_high']=hi
            wide.loc[idx,base+'_pass']=z[t].between(lo,hi,inclusive='both')
        passing=wide.loc[idx,'evaluable']&wide.loc[idx,'yield_pass']&wide.loc[idx,'PH_pass']&wide.loc[idx,'EH_pass']
        wide.loc[idx,'passed']=passing
        feasible=wide.loc[idx][passing]
        if len(feasible):wide.loc[feasible.index,'pareto']=pareto_flags(feasible[[f['YD'],f['PH'],f['EH']]].to_numpy()*[1,-1,-1])
    wide['EH_PH']=np.where(wide.evaluable,wide[f['EH']]/wide[f['PH']],np.nan)
    wide['decision_reason']=np.select([~wide.evaluable,~wide.yield_pass.astype(bool),~wide.PH_pass.astype(bool),~wide.EH_pass.astype(bool)],['missing_or_invalid_trait','yield_below_check','PH_outside_range','EH_outside_range'],default='eligible')
    extra=['pareto'] if policy.get('ranking','yield_first')=='pareto_first' else []
    wide=wide.sort_values(CELL+['passed']+extra+[f['YD'],f['PH'],f['EH'],'offspring_id'],ascending=[True]*4+[False]*(1+len(extra))+[False,True,True,True]).reset_index(drop=True)
    wide['candidate_rank']=wide.groupby(CELL).cumcount()+1
    # Nonpassing rows have no recommendation rank.
    wide.loc[~wide.passed,'candidate_rank']=np.nan
    return wide,selected


def parent_summary(decisions):
    results=[];total=decisions.groupby('batch')[['year','site','density']].apply(lambda z:len(z.drop_duplicates())).to_dict()
    for role,col in [('female','female_id'),('male','male_id')]:
        known=decisions[~decisions[col].fillna('').astype(str).isin(UNKNOWN|{'UNRECORDED'})]
        for (batch,parent),z in known.groupby(['batch',col]):
            rates=[]
            for _,local in z.groupby(['year','site','density']):
                valid=local[local.evaluable].drop_duplicates('offspring_id')
                if len(valid):rates.append(float(valid.passed.mean()))
            n=int(z[z.evaluable].offspring_id.nunique())
            results.append(dict(batch=batch,role=role,parent=parent,unique_offspring=n,
                passing_offspring=int(z[z.passed].offspring_id.nunique()),
                equal_site_pass_rate=float(np.mean(rates)) if rates else np.nan,
                evaluated_sites=len(rates),expected_sites=total[batch],complete_site_coverage=len(rates)==total[batch],
                evidence='limited_n_lt_5' if n<5 else 'descriptive_only',
                interpretation='observed_cross_offspring_support_not_parent_phenotype_or_GCA'))
    cols=['batch','role','parent','unique_offspring','passing_offspring','equal_site_pass_rate','evaluated_sites','expected_sites','complete_site_coverage','evidence','interpretation']
    out=pd.DataFrame(results,columns=cols)
    if not out.empty:out=out.sort_values(['batch','role','complete_site_coverage','equal_site_pass_rate','unique_offspring','parent'],ascending=[True,True,False,False,False,True])
    return out
