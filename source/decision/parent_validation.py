"""Independent validation of decisions from offspring phenotype, never refitting."""
from pathlib import Path
import json
import math
import numpy as np
import pandas as pd
from decision.breeding_objectives import utility

ENGINE='parent-validation-v1'
UNKNOWN={'','NA','N/A','NAN','NONE','NULL','UNKNOWN','UNRECORDED','.'}


def read_table(path):
    from decision.phenotype_io import table_reader
    with table_reader(path) as (headers,records,_):
        if not headers or len(headers)!=len(set(headers)):raise ValueError('表头为空或重复')
        rows=[]
        for i,row in enumerate(records):
            if i>=200000:raise ValueError('单次验证表超过20万行，请限定预测运行/模型范围')
            if None in row or any(v is None for v in row.values()):raise ValueError('记录列数与表头不同')
            rows.append(row)
    return pd.DataFrame(rows,columns=headers).fillna('').astype(str)


def known(v):return str(v).strip().upper() not in UNKNOWN


def rule_valid(rule):
    if not isinstance(rule,dict):raise ValueError('需要已保存的推荐规则对象')
    allowed={'schema','kind','objectives','components','top_n','parent_top_n','parent_rank_by','aggregation','sites','height_units_equal','label','selection_kind','selection_fraction','parent_selection'}
    if set(rule)-allowed:raise ValueError('推荐规则包含未知字段：'+', '.join(sorted(set(rule)-allowed)))
    r=json.loads(json.dumps(rule,allow_nan=False));r.setdefault('kind','per_trait')
    if r['kind'] not in ('per_trait','composite'):raise ValueError('规则kind须为per_trait或composite')
    for name,default in [('top_n',20),('parent_top_n',10)]:
        r.setdefault(name,default)
        if type(r[name]) is not int or not 1<=r[name]<=100:raise ValueError(name+'须为1至100的整数')
    r.setdefault('selection_kind','top_n');r.setdefault('parent_selection','rank_top_n')
    if r['selection_kind'] not in ('top_n','fraction') or r['parent_selection'] not in ('rank_top_n','positive_support'):raise ValueError('候选或亲本入选规则无效')
    if r['selection_kind']=='fraction' and (type(r.get('selection_fraction')) not in (int,float) or not 0<r['selection_fraction']<=1):raise ValueError('入选比例须在0到1之间')
    r.setdefault('aggregation','per_site');r.setdefault('parent_rank_by','selected_proportion')
    if r['aggregation'] not in ('per_site','equal_sites'):raise ValueError('地点汇总方式无效')
    if r['parent_rank_by'] not in ('selected_proportion','selected_count'):raise ValueError('亲本排序指标须为入选比例或入选数量')
    if r['aggregation']=='equal_sites' and (not isinstance(r.get('sites'),list) or not r['sites'] or any(not isinstance(s,str) or not s.strip() for s in r['sites']) or len(set(r['sites']))!=len(r['sites'])):
        raise ValueError('跨地点等权推荐须明确并固定完整地点清单')
    if type(r.get('height_units_equal',False)) is not bool:raise ValueError('高度单位确认须为布尔值')
    specs=r.get('components') if r['kind']=='composite' else [dict(v,trait=k) for k,v in (r.get('objectives') or {}).items()]
    if not isinstance(specs,list) or not specs:raise ValueError('未找到逐性状或综合评分规则，请读取原报告的规则文件')
    seen=set()
    for s in specs:
        if not isinstance(s,dict) or not isinstance(s.get('trait'),str) or not s['trait'].strip() or s['trait'] in seen:raise ValueError('评分性状必须非空且不重复')
        seen.add(s['trait'])
        if s.get('direction') not in ('higher','lower','target_range','unspecified'):raise ValueError('性状优化方向无效')
        if s['direction']=='target_range':
            by_site=s.get('target_ranges_by_site')
            if by_site is not None and (not isinstance(by_site,dict) or not by_site or any(not isinstance(k,str) or not k.strip() for k in by_site)):
                raise ValueError(s['trait']+'地点适宜区间须明确地点与原报告冻结区间')
            intervals=list(by_site.values()) if by_site is not None else [s.get('target_range')]
            if any(not isinstance(a,list) or len(a)!=2 or any(type(v) not in (int,float) or not math.isfinite(v) for v in a) or a[0]>=a[1] for a in intervals):
                raise ValueError(s['trait']+'缺少已确认适宜区间；不能用真实值重新估计区间')
            if not s.get('unit') or s['unit']=='未登记':raise ValueError(s['trait']+'适宜区间缺少单位')
        if r['kind']=='composite':
            if type(s.get('weight')) not in (int,float) or not math.isfinite(s['weight']) or s['weight']<=0:raise ValueError('综合评分权重须为有限正数')
            if s.get('normalization') not in ('prediction_minmax','fixed') or s['direction']=='unspecified':raise ValueError('综合评分须明确标准化方式和所有方向')
            if s['normalization']=='fixed':
                bounds=s.get('utility_bounds')
                if not isinstance(bounds,list) or len(bounds)!=2 or not all(type(v) in (int,float) and math.isfinite(v) for v in bounds) or bounds[0]>=bounds[1]:raise ValueError('固定效用尺度须提供递增的utility_bounds')
    if r['kind']=='composite' and not math.isclose(sum(s['weight'] for s in specs),1.,abs_tol=1e-8):raise ValueError('综合评分权重之和须为1；不自动改写旧权重')
    units={s['trait']:s.get('unit') for s in specs}
    for s in specs:
        if not s['trait'].startswith('EH_PH_'):continue
        density=s['trait'].rsplit('_',1)[-1]
        a,b=units.get('EH_'+density),units.get('PH_'+density)
        if a and b and a!=b:raise ValueError('PH与EH声明单位冲突，不能直接计算穗位系数')
    if r['kind']=='composite':
        densities={s['trait'].rsplit('_',1)[-1] for s in specs if s['trait'].rsplit('_',1)[-1].isdigit()}
        if len(densities)>1:raise ValueError('单个耐密综合评分不能混合不同密度的表型；请按原报告分别定义密度规则')
    return r


def filter_batch(frame,batch,aliases=(),column='batch',label='预测'):
    if column not in frame:return frame.copy(),0
    mask=frame[column].isin({str(batch),*[str(x) for x in aliases if x]})
    if not mask.any():raise ValueError(label+'文件没有所选批次的记录；请核对实际运行与真值绑定批次')
    return frame.loc[mask].copy(),int((~mask).sum())


def pair(prediction,truth,batch,columns,keys=None,aliases=(),sample_year=None,pedigree=None,truth_aliases=()):
    """Select a batch before checking years, duplicates, and traits."""
    p,dropped_p=filter_batch(prediction,batch,aliases,label='预测')
    t,dropped_t=filter_batch(truth,batch,(*aliases,*truth_aliases),label='真实值')
    keys=dict(keys or {'offspring_id':'offspring_id','site':'site'})
    if not {'offspring_id','site'}<=set(keys) or len(set(keys.values()))!=len(keys):raise ValueError('按材料和地点匹配，需要offspring_id与site键')
    if not set(keys)<=set(p) or not set(keys.values())<=set(t):raise ValueError('真实值或预测值缺少匹配键，请确认实际ID和地点列名')
    t=t.rename(columns={v:k for k,v in keys.items()})
    if 'year' in p and 'year' in t and 'year' not in keys:keys['year']='year'
    keycols=list(keys)
    for f in (p,t):
        for k in keycols:
            if f[k].map(lambda x:not known(x) or str(x)!=str(x).strip()).any():raise ValueError('匹配键为空或含首尾空白，请核对后再验证')
        if 'year' in f and sample_year is not None:
            years={str(v) for v in f.year if known(v)}
            if years-{str(sample_year),str(sample_year)+'.0'}:raise ValueError('所选预测批次与真实值年份不一致')
            f['year']=f.year.astype(str).str.replace(r'\.0$','',regex=True)
    if t.duplicated(keycols).any():raise ValueError('真实值匹配键重复；请明确重复试验的聚合方式，不能多对多连接')
    for col,default in [('backend','unspecified'),('model','unspecified')]:
        if col not in p:p[col]=default
    required=set(columns)
    if not {'trait','prediction'}<=set(p):raise ValueError('预测表需要trait与prediction列')
    p=p[p.trait.isin(required)].copy()
    if set(columns)-set(p.trait):raise ValueError('当前运行缺少请求性状的预测值：'+', '.join(sorted(set(columns)-set(p.trait))))
    if not set(columns.values())<=set(t):raise ValueError('真实表型没有对应实测列：'+', '.join(sorted(set(columns.values())-set(t))))
    identity=keycols+['trait','model','backend']
    if p.duplicated(identity).any():raise ValueError('同一材料、地点与策略有重复预测；须先选择某次重复或确认聚合规则')
    # Pedigree must be a function of offspring ID; repeated site rows are allowed.
    sources=[p,t]
    if pedigree is not None:sources.insert(0,pedigree)
    mapping={}
    for frame in sources:
        if not {'offspring_id','female_id','male_id'}<=set(frame):continue
        for child,female,male in frame[['offspring_id','female_id','male_id']].itertuples(index=False,name=None):
            if not known(female) or not known(male):continue
            relation=(str(female),str(male))
            if child in mapping and mapping[child]!=relation:raise ValueError('同一子代存在冲突亲本关系：'+str(child))
            mapping[child]=relation
    p['female_id']=p.offspring_id.map(lambda c:mapping.get(c,('',''))[0]);p['male_id']=p.offspring_id.map(lambda c:mapping.get(c,('',''))[1])
    if p.female_id.eq('').any() or p.male_id.eq('').any():raise ValueError('部分预测材料缺少核实的亲本关系，请提供offspring_id/female_id/male_id对应表')
    rows=[]
    for trait,col in columns.items():
        z=p[p.trait==trait].merge(t[keycols+[col]].rename(columns={col:'truth'}),on=keycols,how='left',validate='many_to_one',indicator=True)
        z['prediction']=pd.to_numeric(z.prediction,errors='coerce');z['truth']=pd.to_numeric(z.truth,errors='coerce')
        z['truth_matched']=z['_merge']=='both';rows.append(z.drop(columns='_merge'))
    return pd.concat(rows,ignore_index=True),{'ignored_prediction_rows_other_batches':dropped_p,'ignored_truth_rows_other_batches':dropped_t,
        'truth_keys_without_prediction':len(set(map(tuple,t[keycols].to_numpy()))-set(map(tuple,p[keycols].to_numpy()))),
        'keys':keycols,'prediction_rows':len(p),'truth_rows':len(t),'matched_rows':sum(r.truth_matched.sum() for r in rows)}


def components(rule):
    return rule['components'] if rule['kind']=='composite' else [dict(v,trait=k) for k,v in rule['objectives'].items() if v['direction']!='unspecified']


def valid_trait(values,trait):
    good=np.isfinite(values)
    if trait.startswith(('PH_','EH_')):good &= values>0
    if trait.startswith('YD_'):good &= values>=0
    return good


def scored(pair_table,rule):
    """Freeze transforms on the full prediction population before reading truth."""
    r=rule_valid(rule);candidates=[];transforms=[];coverage=[]
    ids=['offspring_id','female_id','male_id']
    for (site,model,backend),g in pair_table.groupby(['site','model','backend'],sort=True):
        if r.get('sites') and site not in r['sites']:continue
        wide={}
        for s in components(r):
            trait=s['trait'];ratio=trait.startswith('EH_PH_')
            needed=['EH_'+trait.rsplit('_',1)[-1],'PH_'+trait.rsplit('_',1)[-1]] if ratio else [trait]
            for name in needed:
                if name not in wide:
                    z=g[g.trait==name][ids+['prediction','truth']].copy()
                    if z.duplicated('offspring_id').any():raise ValueError('同地点材料身份不唯一')
                    wide[name]=z.set_index(ids)
            if ratio:
                if not r.get('height_units_equal'):raise ValueError('计算穗位系数前需确认PH与EH同单位')
                a,b=wide[needed[0]].align(wide[needed[1]],join='outer')
                values=pd.DataFrame(index=a.index)
                for src in ('prediction','truth'):
                    good=valid_trait(a[src],needed[0]) & valid_trait(b[src],needed[1]) & (a[src]<b[src])
                    values[src]=(a[src]/b[src]).where(good)
            else:values=wide[trait].copy()
            for src in ('prediction','truth'):values[src]=values[src].where(valid_trait(values[src],trait))
            interval=s.get('target_range')
            if s.get('target_ranges_by_site') is not None:
                if site not in s['target_ranges_by_site']:raise ValueError(trait+'缺少地点'+str(site)+'的原报告冻结区间')
                interval=s['target_ranges_by_site'][site]
            rule_u={'direction':s['direction'],'target_range':interval,'status':'ready'}
            pred_u=utility(values.prediction,rule_u);true_u=utility(values.truth,rule_u)
            bounds=None
            if r['kind']=='composite':
                finite=pred_u[np.isfinite(pred_u)]
                if not len(finite):raise ValueError('该模型/地点缺少完整预测，无法冻结评分尺度')
                bounds=s.get('utility_bounds') if s['normalization']=='fixed' else [float(finite.min()),float(finite.max())]
                lo,hi=bounds
                if hi>lo:pred_u=(pred_u-lo)/(hi-lo);true_u=(true_u-lo)/(hi-lo)
                else:pred_u=pred_u.where(pred_u.isna(),0.);true_u=true_u.where(true_u.isna(),0.)
                transforms.append(dict(site=site,model=model,backend=backend,trait=trait,utility_bounds=bounds,constant_component=hi==lo))
            score=values.assign(prediction_score=pred_u,truth_score=true_u)
            score['panel']='composite' if r['kind']=='composite' else trait
            score['weight']=s.get('weight',1.);score['component']=trait
            candidates.append(score.reset_index().assign(site=site,model=model,backend=backend))
    if not candidates:raise ValueError('所选规则没有可评分的完整记录')
    f=pd.concat(candidates,ignore_index=True)
    keys=['site','model','backend','panel',*ids]
    if r['kind']=='composite':
        rows=[];n=len(components(r))
        for key,g in f.groupby(keys,sort=True):
            z=dict(zip(keys,key))
            for src in ('prediction','truth'):
                ok=len(g)==n and np.isfinite(g[src+'_score']).all()
                z[src+'_score']=float((g[src+'_score']*g.weight).sum()) if ok else np.nan
            rows.append(z)
        s=pd.DataFrame(rows)
    else:s=f[keys+['prediction_score','truth_score']].copy()
    if r['aggregation']=='equal_sites':
        sites=set(r['sites']);rows=[]
        for key,g in s.groupby(['model','backend','panel',*ids],sort=True):
            z=dict(zip(['model','backend','panel',*ids],key));z['site']='ALL_EQUAL'
            for src in ('prediction','truth'):
                z[src+'_score']=float(g[src+'_score'].mean()) if set(g.site)==sites and np.isfinite(g[src+'_score']).all() else np.nan
            rows.append(z)
        s=pd.concat([s,pd.DataFrame(rows)],ignore_index=True)
    for key,g in s.groupby(['site','model','backend','panel'],sort=True):
        coverage.append(dict(zip(['site','model','backend','panel'],key))|{'prediction_available':int(np.isfinite(g.prediction_score).sum()),
            'truth_available':int(np.isfinite(g.truth_score).sum()),'paired_available':int((np.isfinite(g.prediction_score)&np.isfinite(g.truth_score)).sum()),'prediction_unique_scores':int(g.prediction_score.nunique()),'truth_unique_scores':int(g.truth_score.nunique())})
    return s,transforms,coverage,f


def ranking(g,column,k):
    z=g[np.isfinite(g[column])].sort_values([column,'offspring_id'],ascending=[False,True],kind='stable').copy()
    z['rank']=np.arange(1,len(z)+1);z['tie_rank']=z[column].rank(method='average',ascending=False)
    z['selected']=z['rank']<=min(k,len(z));z['percentile_rank']=z.tie_rank/len(z) if len(z) else np.nan
    return z


def parent_summary(g,column,top_n,rank_by):
    if g.empty:return pd.DataFrame(columns=['role','parent','rank','tie_rank','offspring_count','partner_count','selected_count','selected_proportion','mean_percentile_rank','mean_score','evidence','recommended'])
    rows=[]
    for role in ('female','male','any'):
        a=g.assign(parent=g.female_id,partner=g.male_id);b=g.assign(parent=g.male_id,partner=g.female_id)
        v=a if role=='female' else b if role=='male' else pd.concat([a,b]).drop_duplicates(['offspring_id','parent'])
        for parent,z in v.groupby('parent',sort=True):
            n=z.offspring_id.nunique();partners=z.partner.nunique()
            rows.append(dict(role=role,parent=parent,offspring_count=n,partner_count=partners,selected_count=int(z.selected.sum()),
                selected_proportion=float(z.selected.mean()),mean_score=float(z[column].mean()),mean_percentile_rank=float(z.percentile_rank.mean()),
                evidence='limited' if n<5 or partners<2 else 'descriptive'))
    f=pd.DataFrame(rows).sort_values(['role',rank_by,'mean_percentile_rank','parent'],ascending=[True,False,True,True],kind='stable')
    f['rank']=f.groupby('role').cumcount()+1
    f['tie_rank']=f.groupby(['role',rank_by,'mean_percentile_rank'])['rank'].transform('mean')
    f['recommended']=f['rank']<=top_n
    return f


def overlap(a,b,identity):
    x=set(a.loc[(a.selected if 'selected' in a else a.recommended).fillna(False).astype(bool),identity]);y=set(b.loc[(b.selected if 'selected' in b else b.recommended).fillna(False).astype(bool),identity]);universe=set(a[identity])&set(b[identity]);hit=len(x&y)
    return dict(predicted_selected=len(x),truth_selected=len(y),overlap=hit,precision=hit/len(x) if x else np.nan,
        recall=hit/len(y) if y else np.nan,jaccard=hit/len(x|y) if x|y else np.nan,
        expected_random_overlap=len(x)*len(y)/len(universe) if universe else np.nan,common_entities=len(universe))


def compare(scores,rule,mode='compare'):
    if mode not in ('compare','truth_only'):raise ValueError('验证模式无效')
    groups=['site','model','backend','panel'];candidate=[];parents=[];metrics=[];parent_diffs=[]
    for key,g in scores.groupby(groups,sort=True):
        ctx=dict(zip(groups,key))
        paired=g[np.isfinite(g.prediction_score)&np.isfinite(g.truth_score)]
        scopes=[('truth_full','truth_score',g)] if mode=='truth_only' else [('prediction_full','prediction_score',g),('truth_full','truth_score',g),('prediction_paired','prediction_score',paired),('truth_paired','truth_score',paired)]
        summaries={};ranks={}
        for name,col,pop in scopes:
            count=max(1,math.ceil(np.isfinite(pop[col]).sum()*rule['selection_fraction'])) if rule['selection_kind']=='fraction' else rule['top_n']
            z=ranking(pop,col,count);ps=parent_summary(z,col,rule['parent_top_n'],rule['parent_rank_by'])
            
            if rule['parent_selection']=='positive_support':ps['recommended']=ps.selected_count>0
            candidate.append(z.assign(**ctx,scope=name));parents.append(ps.assign(**ctx,scope=name));summaries[name]=ps;ranks[name]=z
        if mode=='truth_only':continue
        p,t=ranks['prediction_paired'],ranks['truth_paired']
        info=overlap(p,t,'offspring_id');n=len(p)
        rho=float(p.set_index('offspring_id').prediction_score.rank().corr(t.set_index('offspring_id').truth_score.rank())) if n>=2 and p.prediction_score.nunique()>1 and t.truth_score.nunique()>1 else np.nan
        metrics.append(dict(**ctx,level='candidate',role='offspring',n=n,spearman=rho,**info))
        a,b=summaries['prediction_paired'],summaries['truth_paired']
        for role in ('female','male','any'):
            left=a[a.role==role];right=b[b.role==role]
            info=overlap(left,right,'parent')
            joined=left.merge(right,on=['role','parent'],suffixes=('_prediction','_truth'),validate='one_to_one')
            joined['rank_difference']=joined['rank_prediction']-joined['rank_truth']
            joined['selected_count_difference']=joined.selected_count_prediction-joined.selected_count_truth
            joined['selected_proportion_difference']=joined.selected_proportion_prediction-joined.selected_proportion_truth
            joined['recommendation_status']=np.where(joined.recommended_prediction & joined.recommended_truth,'both',np.where(joined.recommended_prediction,'prediction_only',np.where(joined.recommended_truth,'truth_only','neither')))
            parent_diffs.append(joined.assign(**ctx))
            rho=float(joined['tie_rank_prediction'].corr(joined['tie_rank_truth'],method='spearman')) if len(joined)>1 and joined.tie_rank_prediction.nunique()>1 and joined.tie_rank_truth.nunique()>1 else np.nan
            metrics.append(dict(**ctx,level='parent',role=role,n=len(joined),spearman=rho,**info))
    cat=lambda xs:pd.concat(xs,ignore_index=True) if xs else pd.DataFrame()
    return {'candidate_recommendations':cat(candidate).drop(columns=['prediction_score'],errors='ignore') if mode=='truth_only' else cat(candidate),'parent_recommendations':cat(parents),'recommendation_metrics':pd.DataFrame(metrics),'parent_differences':cat(parent_diffs)}


def render_report(destination,tables,rule,audit,mode):
    dest=Path(destination);dest.mkdir(parents=True,exist_ok=True)
    outputs=[]
    for name,table in tables.items():
        if mode=='truth_only' and name in ('recommendation_metrics','parent_differences'):continue
        table.to_csv(dest/(name+'.tsv'),sep='\t',index=False,na_rep='NA');outputs.append(name+'.tsv')
    lines=['# 测试集子代表型的亲本推荐验证','',
        '本报告用测试材料/子代实测表型按相同规则推荐亲本。它验证推荐的一致性，不推断真实亲缘身份；子代表型汇总不是亲本直接表型、育种值或一般配合力。',
        '真实值只在独立验证阶段读取，不用于训练、特征构建、模型选择、权重调整或确定株高区间。','',
        '## 本次规则','',json.dumps(rule,ensure_ascii=False,indent=2),'',
        '预测与实测共用同一规则、固定地点清单、亲本映射和效用尺度；综合评分尺度只在完整预测群体上冻结，实测值越界时不截断。',
        '全可用名单用于独立查看；一致性指标仅比较相同的有效配对材料。缺失真实值不当作低分。全地点等权汇总要求完整地点覆盖。','']
    ps=tables['parent_recommendations'];truth=ps[ps.scope=='truth_full']
    lines+=['## 真实表型推荐的亲本','',truth[truth.recommended].to_markdown(index=False) if not truth.empty else '没有足够的有效真实值和亲本映射生成推荐。']
    if mode=='compare':
        m=tables['recommendation_metrics'];diff=tables['parent_differences']
        lines+=['','## 预测推荐与实测推荐的一致性（同一配对群体）','',m.to_markdown(index=False) if not m.empty else '没有有效配对，不能计算一致性。',
                '','## 亲本名单差异','',diff[diff.recommendation_status!='neither'].to_markdown(index=False) if not diff.empty else '没有可配对亲本名单。']
    lines+=['','## 覆盖与限制','',pd.DataFrame(audit['coverage']).to_markdown(index=False),
            '前N名不足N时以实际可用数量为准。并列以材料/亲本ID稳定展示，不能解释为可区分的生物学优劣；全常数分数下的名单重合不表示预测有效。小样本亲本标记limited，仅为描述证据。',
            '','## 来源','',json.dumps(audit.get('provenance',{}),ensure_ascii=False,indent=2),
            '',*['- '+p for p in outputs]]
    (dest/'parent_validation_report.md').write_text('\n'.join(lines),encoding='utf8')
    (dest/'parent_validation_audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2,default=str),encoding='utf8')
    if mode=='truth_only':
        report=dest/'parent_validation_report.md';report.write_text(report.read_text().replace('预测与实测共用同一规则、固定地点清单、亲本映射和效用尺度；综合评分尺度只在完整预测群体上冻结，实测值越界时不截断。','本次只生成真实值推荐，不输出预测对照。规则仍沿用原报告冻结的方向、尺度、地点及入选方法。'),encoding='utf8')
    # Stable charts need no version-sensitive boxplot labels.
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    if mode=='compare' and not tables['recommendation_metrics'].empty:
        m=tables['recommendation_metrics'];f=m[(m.level=='parent')&(m.role=='any')]
        if not f.empty:
            fig,ax=plt.subplots(figsize=(max(7,min(18,len(f)*.65)),4.5))
            x=np.arange(len(f));ax.bar(x-.18,f.precision,width=.36,label='Parent precision');ax.bar(x+.18,f.recall,width=.36,label='Parent recall')
            ax.set_xticks(x,[str(r.site)+' / '+str(r.model)+' / '+str(r.panel) for r in f.itertuples()],rotation=45,ha='right',fontsize=8);ax.set_ylim(0,1);ax.legend();fig.tight_layout()
            fig.savefig(dest/'parent_recommendation_overlap.png',dpi=240);fig.savefig(dest/'parent_recommendation_overlap.pdf');plt.close(fig)
    if not truth.empty:
        view=truth[(truth.role=='any') & truth.recommended].head(30)
        if not view.empty:
            fig,ax=plt.subplots(figsize=(9,max(4,len(view)*.27)))
            labels=[str(r.parent)+' | '+str(r.site)+' / '+str(r.model)+' / '+str(r.backend)+' / '+str(r.panel) for r in view.itertuples()]
            ax.barh(np.arange(len(view)),view.selected_proportion,color='#2d8e87');ax.set_yticks(np.arange(len(view)),labels,fontsize=8);ax.invert_yaxis();ax.set_xlabel('Fraction of offspring selected by measured phenotypes');fig.tight_layout()
            fig.savefig(dest/'truth_parent_recommendations.png',dpi=240);fig.savefig(dest/'truth_parent_recommendations.pdf');plt.close(fig)
    with (dest/'parent_validation_report.md').open('a',encoding='utf8') as stream:
        for image in ('parent_recommendation_overlap.png','truth_parent_recommendations.png'):
            if (dest/image).is_file():stream.write('\n\n!['+image+']('+image+')\n')
    return outputs
