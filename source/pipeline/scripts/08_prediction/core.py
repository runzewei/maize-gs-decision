#!/usr/bin/env python3
"""Train-only preprocessing and inductive multi-kernel prediction."""
import argparse, datetime, gzip, hashlib, json, math, pickle, subprocess, sys, re
from pathlib import Path
import numpy as np
import pandas as pd
from progress import tqdm
from weather_dates import parse_weather_dates
sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
from pipeline.density import resolve_auxiliary

MODELS = {'G':['A'], 'GE':['A','E'], 'GXE':['A','E','AE'],
          'RKHS':['R'], 'GD':['A','L'], 'GP':['P'],
          'DOM':['A','D'], 'FULL':['P','E','PE','L','D']}
def log(s):
    print(f'[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {s}',flush=True)
def fail(s):
    raise ValueError(s)
def args():
    p=argparse.ArgumentParser()
    p.add_argument('root')
    p.add_argument('--config',default=str(Path(__file__).parent/'config/config.json'))
    p.add_argument('--dataset',choices=['all','train_cv','external'],default='all')
    return p.parse_args()
def load(a):
    c=json.loads(Path(a.config).read_text())
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    from pipeline.prior_policy import configure_priors
    configure_priors(c,root=Path(a.root))
    if c.get('weather_mode')=='genotype_only':
        c['models']=[model for model in c['models'] if model in ('G','RKHS','DOM','GD','GP')]
        if not c['models']:fail('无天气配置没有满足条件的预测模型')
    c['root']=str(Path(a.root).resolve())
    c['out']=str(Path(a.root)/'results/08_prediction')
    c.setdefault('train_batch','2023')
    c.setdefault('prediction_batches',[batch for batch in c['batches'] if batch != c['train_batch']])
    c.setdefault('selection_trait',c['traits'][0])
    if c['train_batch'] not in c['batches'] or not c['prediction_batches'] or c['train_batch'] in c['prediction_batches']:
        fail('训练批次和预测批次配置不合法')
    if set(c['prediction_batches']) - set(c['batches']) or c['selection_trait'] not in c['traits']:
        fail('预测批次或推荐性状不在本次配置中')
    Path(c['out']).mkdir(parents=True,exist_ok=True)
    return c
def path(c,s):
    if not isinstance(s,str) or not s.strip():fail('输入路径尚未配置。先运行 python inspect_inputs.py 项目根目录，按00_input实际文件修改config/config.json')
    return Path(s.replace('{root}',c['root']))
def validate_input_paths(c):
    if c.get('input_policy')!='qc_outputs_v1':fail('预测阶段要求 input_policy=qc_outputs_v1，并读取质控输出')
    base=Path(c['root'])
    for batch,bc in c['batches'].items():
        for key in ['vcf','phenotype','weather_pattern']:
            if key=='weather_pattern' and c.get('weather_mode')=='genotype_only':continue
            if not bc.get(key):fail(f'{batch}.{key}未配置')
            p=path(c,bc[key])
            if not p.is_absolute():p=Path(c['root'])/p
            import os
            p=Path(os.path.abspath(p))
            expected=(base/'results/01_genotype_qc/common_filtered'/f'{batch}.filtered.vcf.gz' if key=='vcf' else
                      base/'results/04_phenotype_qc/processed'/f'{batch}.observed.tsv' if key=='phenotype' else None)
            if expected is not None and p.resolve()!=expected.resolve():
                fail(f'{batch}.{key}必须读取本次质控结果 {expected}；当前={p}')
            if key=='weather_pattern' and not p.resolve().is_relative_to((base/'00_input/environment').resolve()):
                fail(f'{batch}.weather_pattern必须指向本次项目的原始天气目录，且先通过第05阶段质控；当前={p}')
            bc[key]=str(p)
    for required in (base/'results/01_genotype_qc/common_filtered/filter_summary.json',
                     base/'results/04_phenotype_qc/tables/imputation_summary.tsv',
                     base/'results/05_environment_qc/tables/environment_file_audit.tsv'):
        if not required.is_file() or required.stat().st_size==0:fail(f'缺少上游质控结果，请先完成相应阶段: {required}')
    out(c,'audit/input_manifest.json').write_text(json.dumps({b:{k:{'configured':v,'physical_target':str(Path(v).resolve()) if v else None} for k,v in bc.items() if k in ['vcf','phenotype','weather_pattern']} for b,bc in c['batches'].items()},ensure_ascii=False,indent=2))
def out(c,s):
    p=Path(c['out'])/s;p.parent.mkdir(parents=True,exist_ok=True);return p
def dump(obj,p):
    tmp=p.with_suffix(p.suffix+'.tmp')
    with tmp.open('wb') as f: pickle.dump(obj,f,protocol=4)
    tmp.replace(p)
def read(p):
    with p.open('rb') as f:return pickle.load(f)
def table(p):
    for encoding in ['utf-8-sig','gb18030']:
        try:
            t=pd.read_csv(p,sep=None,engine='python',dtype=str,keep_default_na=False,encoding=encoding)
            break
        except UnicodeDecodeError:
            if encoding=='gb18030':raise
    t.columns=[s.strip().lstrip('\ufeff') for s in t.columns]
    if t.columns.duplicated().any():fail(f'去除BOM/空白后表头重复: {p}')
    return t
def vcf(p):
    op=gzip.open if str(p).endswith('.gz') else open
    ids=None;markers=[];rows=[]
    with op(p,'rt') as f:
        for line in tqdm(f,desc=f'VCF {p.parent.name}',unit='lines',file=sys.stdout,mininterval=2):
            if line.startswith('##'):continue
            if line.startswith('#CHROM'):
                ids=line.rstrip().split('\t')[9:];continue
            if line.startswith('#'):continue
            x=line.rstrip().split('\t')
            if ids is None:fail(f'VCF缺少#CHROM表头: {p}')
            if ',' in x[4]:fail(f'共同SNP必须为双等位: {x[:5]}')
            fmt=x[8].split(':')
            if 'GT' not in fmt:fail(f'VCF缺少GT: {p}')
            gi=fmt.index('GT');row=[]
            for call in x[9:]:
                fields=call.split(':');gt=fields[gi] if gi<len(fields) else '.'
                alleles=gt.replace('|','/').split('/')
                if '.' in alleles:row.append(np.nan)
                elif len(alleles)!=2 or any(v not in ['0','1'] for v in alleles):
                    fail(f'仅支持二倍体双等位GT: {gt}')
                else:row.append(sum(map(int,alleles)))
            if len(row)!=len(ids):fail(f'VCF样本列长度错误: {p}')
            markers.append(f'{x[0]}:{x[1]}:{x[3]}:{x[4]}');rows.append(row)
    if not rows or len(set(ids))!=len(ids) or len(set(markers))!=len(markers):
        fail(f'空VCF或重复样本/位点: {p}')
    return ids,markers,np.asarray(rows,dtype=np.float64).T

def weather(c,batch,site):
    if c.get('weather_mode')=='genotype_only':return {}
    bc=c['batches'][batch];ec=c['environment']
    p=path(c,bc['weather_pattern'].replace('{site}',site))
    if not p.is_file():fail(f'环境文件不存在: {p}')
    w=table(p)
    cols=ec['columns']
    required=[cols[k] for k in ['tmax','tmin']]
    missing=[s for s in required if s not in w]
    if missing:fail(f'{p} 缺少列 {missing}；请修改config.json environment.columns')
    dates,date_source=parse_weather_dates(w,cols.get('date'))
    log(f'日期解析 {batch}/{site}: 来源={date_source}, 无效={dates.isna().sum()}, 重复={dates.duplicated().sum()}')
    if dates.isna().any() or dates.duplicated().any():
        bad=dates.isna()|dates.duplicated(keep=False)
        diagnostic=w.loc[bad].copy();diagnostic.insert(0,'source_csv_row',np.flatnonzero(bad)+2)
        diagnostic['parsed_date']=dates[bad].astype(str)
        dest=out(c,f'audit/{batch}_{site}_weather_date_errors.tsv')
        diagnostic.to_csv(dest,sep='\t',index=False)
        date_cols=[v for v in w if v.upper() in ['YEAR','MM','MO','DD','DY','DOY','YYYYMMDD','DATE','DATETIME','TIME']]
        print(diagnostic[['source_csv_row']+date_cols+['parsed_date']].head(10).to_string(index=False),flush=True)
        fail(f'日期错误：无法解析={int(dates.isna().sum())}, 重复行={int(dates.duplicated(keep=False).sum())}: {p}；原值见{dest}')
    expected_year=c.get('weather_metadata',{}).get(batch,{}).get('weather_year',bc.get('weather_year'))
    if expected_year is None and re.match(r'^20[0-9]{2}(?:_|$)',batch):expected_year=int(batch[:4])
    if expected_year is not None and (dates.dt.year!=int(expected_year)).any():fail(f'天气年份与声明的天气来源年份不一致: {p}')
    if dates.dt.year.nunique()!=1:fail(f'单个天气情景须来自同一年: {p}')
    w.index=dates;w=w.sort_index()
    window=c.get('weather_metadata',{}).get(batch,{}).get('weather_windows',{}).get(site) or bc.get('windows',{}).get(site)
    if window:w=w.loc[window[0]:window[1]]
    log(f'天气日期范围 {batch}/{site}: {w.index.min()} -> {w.index.max()}；'+('已按配置生育期截取' if window else '使用CSV全部日期'))
    if len(w)<5:fail(f'生育期天气不足5天: {p}')
    gap=(w.index.max()-w.index.min()).days+1-len(w)
    if gap:fail(f'天气日期有{gap}个缺口，请补齐日期: {p}')
    values={}
    for key,col in cols.items():
        if key=='date' or col is None:continue
        if col not in w:fail(f'{p} 缺少配置的环境列 {col}')
        v=pd.to_numeric(w[col],errors='coerce').to_numpy(float)
        if not np.isfinite(v).all() or any(np.any(v==sentinel) for sentinel in ec.get('missing_sentinels',[])):fail(f'{p} 的{col}存在缺失/非数值/缺失哨兵；请先完成环境QC')
        values[key]=v
    hi=values['tmax'];lo=values['tmin']
    if np.any(hi<lo):fail(f'Tmax小于Tmin: {p}')
    mean=values.get('tmean',(hi+lo)/2)
    cap=ec.get('temperature_cap')
    gdd=np.maximum(0,((np.minimum(hi,cap)+np.minimum(lo,cap))/2 if cap else mean)-ec['base_temperature'])
    total=gdd.sum()
    if total<=0:fail(f'总GDD为0: {p}')
    boundaries=np.asarray(ec['gdd_fractions'])
    if boundaries[0]!=0 or boundaries[-1]!=1 or np.any(np.diff(boundaries)<=0):fail('gdd_fractions必须从0递增到1')
    fraction=(np.cumsum(gdd)-gdd/2)/total
    groups=np.clip(np.searchsorted(boundaries[1:],fraction,side='right'),0,len(boundaries)-2)
    result={};counts=[]
    for stage in range(len(boundaries)-1):
        mask=groups==stage;counts.append(int(mask.sum()));prefix=f'S{stage+1}_'
        if not mask.any():fail(f'{p} 的S{stage+1}为空，请检查窗口/GDD分段')
        result[prefix+'GDD']=float(gdd[mask].sum())
        result[prefix+'days']=int(mask.sum())
        result[prefix+'DTR_mean']=float((hi-lo)[mask].mean())
        result[prefix+'hot32_days']=int((hi[mask]>32).sum())
        result[prefix+'hot35_days']=int((hi[mask]>35).sum())
        for key,v in values.items():
            result[prefix+key+('_sum' if key=='precip' else '_mean')]=float(v[mask].sum() if key=='precip' else v[mask].mean())
        if 'precip' in values:result[prefix+'dry_days']=int((values['precip'][mask]<ec['dry_threshold']).sum())
    log(f'GDD {batch}/{site}: 天数={len(w)} 总积温={total:.2f} 分段天数={counts}')
    return result

def repair_parent_encoding(ph):
    """Repair only loss of × when an intact label for that offspring proves it.

    No voting, no assignment from another offspring, no suffix stripping.
    The source table is never overwritten.
    """
    ph=ph.copy();repairs=[]
    for offspring,g in ph.groupby('offspring_id',sort=False):
        for column in ['female_id','male_id']:
            intact=set(g[column][~g[column].str.contains('\ufffd',regex=False)])
            for ix,value in g[column].items():
                if '\ufffd' not in value:continue
                candidates=[v for v in intact if '×' in v and v.replace('×','\ufffd\ufffd')==value]
                if len(candidates)!=1:continue
                fixed=candidates[0];ph.loc[ix,column]=fixed
                repairs.append({'offspring_id':offspring,'site':ph.loc[ix,'site'],'column':column,'original':value,'normalized':fixed,'rule':'same_offspring_exact_x_to_two_replacement_chars'})
    return ph,repairs

def prepare(c):
    validate_input_paths(c)
    data={};reference=None;envrows=[];summary=[]
    for batch,bc in c['batches'].items():
        for k in ['vcf','phenotype']:
            if not path(c,bc[k]).is_file():fail(f'输入文件不存在: {path(c,bc[k])}；修改config/config.json')
        log(f'读取 {batch} 基因型: {path(c,bc["vcf"])}')
        ids,markers,M=vcf(path(c,bc['vcf']))
        if reference is None:reference=markers
        if markers!=reference:fail(f'{batch} SNP顺序/REF/ALT与{c["train_batch"]}不一致，不自动重做QC')
        ph=table(path(c,bc['phenotype']));rename={v:k for k,v in c['phenotype_columns'].items()};ph=ph.rename(columns=rename)
        for k in ['offspring_id','site','female_id','male_id']:
            if k not in ph:fail(f'{batch} 表型缺少{k}，修改phenotype_columns')
            ph[k]=ph[k].str.strip()
        if ph[['offspring_id','site','female_id','male_id']].eq('').any().any():fail(f'{batch} 身份/地点/亲本列有空值')
        if ph.duplicated(['offspring_id','site']).any():fail(f'{batch} 同材料同地点有重复行；必须明确重复测量处理')
        ph,repairs=repair_parent_encoding(ph)
        if repairs:
            audit=pd.DataFrame(repairs);audit.insert(0,'batch',batch);audit['source_file']=str(path(c,bc['phenotype']))
            dest=out(c,f'audit/{batch}_parent_encoding_repairs.tsv');audit.to_csv(dest,sep='\t',index=False)
            log(f'亲本乘号乱码修复: {batch}, 行={len(repairs)}, 材料={audit.offspring_id.nunique()}；原始输入不改写；审计={dest}')
        counts=ph.groupby('offspring_id')[['female_id','male_id']].nunique()
        conflicts=counts.index[(counts>1).any(axis=1)]
        if len(conflicts):
            report=ph[ph.offspring_id.isin(conflicts)][['offspring_id','site','female_id','male_id']].copy()
            report.insert(0,'batch',batch);report['source_file']=str(path(c,bc['phenotype']))
            dest=out(c,f'audit/{batch}_parent_conflicts.tsv')
            report.sort_values(['offspring_id','site']).to_csv(dest,sep='\t',index=False)
            log(f'亲本冲突: 材料={len(conflicts)}, 行={len(report)}；详情={dest}')
            print(report.head(12).to_string(index=False),flush=True)
            fail(f'{batch} 同一offspring_id的亲本ID在不同地点不一致；请核对表头映射/输入来源，不能任取一个地点的亲本。详见{dest}')
        if not set(ph.offspring_id)<=set(ids):fail(f'{batch} 表型存在VCF外的ID')
        for tr in c['traits']:
            if tr not in ph:
                if batch == c['train_batch']:
                    fail(f'{batch} 缺少训练目标性状 {tr}')
                # The target is an optional observation in a prediction cohort.
                ph[tr] = np.nan
            ph[tr]=pd.to_numeric(ph[tr],errors='coerce')
            # Preserve all declared density levels; roles are selected per target later.
        from pipeline.trait_schema import split_trait
        for col in ph.columns:
            if split_trait(col)[1] is not None:ph[col]=pd.to_numeric(ph[col],errors='coerce')
        lookup={v:i for i,v in enumerate(ids)};idx=np.asarray([lookup[v] for v in ph.offspring_id])
        env={site:weather(c,batch,site) for site in sorted(ph.site.unique())}
        names=list(next(iter(env.values())))
        if data and names!=data[c['train_batch']]['env_names']:fail('所选批次环境特征列不一致')
        E=np.asarray([[env[s][k] for k in names] for s in ph.site],float)
        ph['batch']=batch;ph['environment']=batch+'_'+ph.site
        data[batch]={'ids':ids,'markers':markers,'M':M,'idx':idx,'ph':ph,'E':E,'env_names':names}
        for s,v in env.items():envrows.append({'batch':batch,'site':s,'environment':batch+'_'+s,**v})
        summary.append({'batch':batch,'vcf_samples':len(ids),'snp_count':len(markers),'phenotype_rows':len(ph),'phenotype_materials':ph.offspring_id.nunique(),'missing_genotype_fraction':float(np.isnan(M).mean())})
        log(f'输入审计 {batch}: 材料={len(ids)}, SNP={len(markers)}, 表型行={len(ph)}')
    weights=np.ones(len(reference));prior=c.get('prior_weights');has_prior=False
    if prior:
        p=path(c,prior)
        if not p.is_file():fail(f'指定的先验权重文件不存在: {p}')
        w=table(p)
        if not {'marker','weight'}<=set(w):fail('先验文件需要marker、weight列；marker为CHROM:POS:REF:ALT')
        if w.marker.duplicated().any():fail('先验权重marker重复')
        from pipeline.prior_policy import scalar_weights
        values=pd.to_numeric(w.weight,errors='coerce')
        weights,unknown,_=scalar_weights(reference,zip(w.marker,values))
        if unknown:fail(f'先验权重包含{len(unknown)}个非共同SNP')
        weights=np.asarray(weights)
        if not np.isfinite(weights).all() or (weights<=0).any():fail('先验权重必须有限且大于0')
        if np.all(weights==weights[0]):fail('先验权重全部相等，GP将与G相同')
        has_prior=True
    elif c.get('prior_variants'):
        p=path(c,c['prior_variants'])
        if not p.is_file():fail(f'上游先验SNP表不存在: {p}')
        v=table(p)
        required=['CHROM','POS','REF','ALT']
        if not set(required)<=set(v):fail(f'先验SNP表需要{required}: {p}')
        numeric=pd.to_numeric(v.POS,errors='coerce')
        if numeric.isna().any() or (numeric!=numeric.astype(int)).any():fail('先验SNP的POS必须为整数')
        keys=v.CHROM.str.strip()+':'+numeric.astype(int).astype(str)+':'+v.REF.str.strip()+':'+v.ALT.str.strip()
        from pipeline.prior_policy import scalar_weights,marker_key
        prior_keys={marker_key(k) for k in keys}
        weight=float(c.get('prior_variant_weight',2.))
        if weight<=0 or weight==1:fail('prior_variant_weight必须为正且不等于1')
        weights,unmatched,matched=scalar_weights(reference,[(k,weight) for k in keys])
        weights=np.asarray(weights)
        pd.DataFrame({'marker':reference,'weight':weights}).to_csv(out(c,'features/prior_weights.tsv'),sep='\t',index=False)
        pd.DataFrame({'marker':sorted(unmatched)}).to_csv(out(c,'audit/prior_variants_not_in_common.tsv'),sep='\t',index=False)
        has_prior=bool(matched and not np.all(weights==weights[0]))
        log(f'复用上游先验: 原表唯一位点={len(prior_keys)}, 命中共同SNP={len(matched)}, 非共同位点={len(unmatched)}')
        if not has_prior:log('先验在共同SNP中没有形成权重差异，GP/FULL将跳过')
    data['weights']=weights;data['has_prior']=has_prior
    digest=hashlib.sha256(json.dumps(c,sort_keys=True).encode()+('|'.join(reference)).encode())
    for batch in c['batches']:
        digest.update(np.ascontiguousarray(data[batch]['M']).tobytes())
        digest.update(np.ascontiguousarray(data[batch]['E']).tobytes())
        digest.update(data[batch]['ph'].to_csv(index=False).encode())
    data['input_signature']=digest.hexdigest()
    dump(data,out(c,'features/data.pkl'))
    pd.DataFrame(envrows).to_csv(out(c,'features/environment_features.tsv'),sep='\t',index=False)
    pd.DataFrame(summary).to_csv(out(c,'features/input_audit.tsv'),sep='\t',index=False)
    out(c,'features/config_used.json').write_text(json.dumps(c,ensure_ascii=False,indent=2))
    log('特征准备完成；填补、标准化参数将在每个训练集内拟合')

def split(c):
    data=read(out(c,'features/data.pkl'));ids=sorted(data[c['train_batch']]['ph'].offspring_id.unique());n=len(ids)
    if n<5:fail('至少需要5个独立材料')
    rows=[]
    for repeat in range(1,c['cv']['repeats']+1):
        rng=np.random.default_rng(c['seed']+repeat);perm=rng.permutation(ids)
        nt=max(1,math.ceil(n*c['cv']['test_fraction']));test=set(perm[:nt])
        if n-nt<3:fail('训练材料不足3个')
        for s in ids:rows.append({'repeat':repeat,'offspring_id':s,'role':'test' if s in test else 'train'})
        log(f'CV {repeat:02}: train={n-nt} test={nt}；同一材料所有地点共享角色')
    pd.DataFrame(rows).to_csv(out(c,'cv/splits.tsv'),sep='\t',index=False)

def preprocess(c,d,rows,trait,weights):
    gi=np.unique(d['idx'][rows]);g=d['M'][gi];means=np.nanmean(g,axis=0)
    if not np.isfinite(means).all():fail('训练集有全部缺失SNP；先检查共同VCF')
    g=np.where(np.isnan(g),means,g);p=means/2
    keep=(p>1e-8)&(p<1-1e-8)
    if not keep.any():fail('训练集中没有多态SNP')
    # Environment scaling gives each distinct observed environment equal weight.
    e=d['E'][rows];e=np.unique(e,axis=0);em=e.mean(0);es=e.std(0);ek=es>1e-10;es=np.where(ek,es,1.)
    try:lows=resolve_auxiliary(trait,list(d['ph']),c.get('auxiliary_traits'))
    except ValueError:lows=[]  # fit() reports ambiguity for GD/FULL; other strategies remain usable.
    vals=np.column_stack([d['ph'].iloc[rows][low].to_numpy(float) if low in d['ph'] else np.full(len(rows),np.nan) for low in lows]) if lows else np.empty((len(rows),0))
    lm=np.nanmean(vals,axis=0) if lows else np.array([]);ls=np.nanstd(vals,axis=0) if lows else np.array([])
    valid=bool(lows and np.isfinite(vals).all() and (ls>1e-10).all())
    return {'means':means,'p':p,'keep':keep,'em':em,'es':es,'ek':ek,'lm':lm,'ls':np.where(ls>1e-10,ls,1.),'low_valid':valid,'low':lows[0] if lows else '__no_density_auxiliary__','low_columns':lows,'weights':weights,'env_names':d['env_names'],'markers':d['markers']}

def transform(d,rows,s,need_low=False):
    gi,g_index=np.unique(d['idx'][rows],return_inverse=True)
    M=d['M'][gi];missing=np.isnan(M);M=np.where(missing,s['means'],M)
    A=(M-s['means'])[:,s['keep']];p=s['p'][s['keep']]
    # Orthogonal frequency-dependent dominance coding.
    H=np.where(missing[:,s['keep']],2*p*(1-p),(M[:,s['keep']]==1).astype(float))
    D=H-2*p*(1-p)-(1-2*p)*A
    E=((d['E'][rows]-s['em'])/s['es'])[:,s['ek']]
    L=np.zeros((len(rows),max(1,len(s.get('low_columns',[])))))
    if need_low:
        lows=s.get('low_columns') or [s['low']]
        if any(low not in d['ph'] for low in lows):fail('预测GD/FULL缺少辅助表型'+str(lows))
        v=d['ph'].iloc[rows][lows].to_numpy(float)
        if not np.isfinite(v).all():fail('预测GD/FULL辅助表型仍有缺失；不使用目标值填补')
        L=(v-s['lm'])/s['ls']
    return {'A':A,'D':D,'E':E,'L':L,'P':A*np.sqrt(s['weights'][s['keep']]),'g_index':g_index}

def auxiliary_features(d, rows, state):
    """Predictors available before the high-density target is measured."""
    rows=np.asarray(rows,dtype=int)
    markers=d['M'][d['idx'][rows]][:,state['markers']]
    markers=np.where(np.isfinite(markers),markers,state['marker_means'])
    env=np.where(np.isfinite(d['E'][rows]),d['E'][rows],state['env_means'])
    parts=[markers,env]
    for name,median in state['other_lows']:
        values=(pd.to_numeric(d['ph'].iloc[rows][name],errors='coerce').to_numpy(float)
                if name in d['ph'] else np.full(len(rows),np.nan))
        missing=~np.isfinite(values)
        parts.extend((np.where(missing,median,values)[:,None],missing.astype(float)[:,None]))
    return np.column_stack(parts)

def train_auxiliary_imputer(c, data, rows, trait, job):
    """Fit on the training partition only; never use any 6500 target as a predictor."""
    from sklearn.ensemble import RandomForestRegressor
    d=data[c['train_batch']];ph=d['ph']
    if c.get('auxiliary_policy')=='observed_only':return None
    try:lows=resolve_auxiliary(trait,list(ph),c.get('auxiliary_traits'))
    except ValueError:return None
    states=[]
    for low in lows:
        if low not in ph:continue
        state=_fit_auxiliary(c,d,rows,trait,job,low,lows)
        if state is not None:states.append(state)
    if not states:return None
    wrapper={'models':states,'low_columns':lows,'trait':trait,'job':job}
    if len(states)==1:wrapper.update(train_missing=states[0]['train_missing'],train_observed=states[0]['train_observed'])
    dump(wrapper,out(c,f'auxiliary/{job}/{trait}.pkl'))
    return wrapper

def _fit_auxiliary(c,d,rows,trait,job,low,lows):
    from sklearn.ensemble import RandomForestRegressor
    ph=d['ph']
    rows=np.asarray(rows,dtype=int)
    y=pd.to_numeric(ph.iloc[rows][low],errors='coerce').to_numpy(float)
    observed=np.isfinite(y)
    if observed.sum()<10 or np.nanstd(y)<1e-10:return None
    genotype=d['M'][d['idx'][rows]]
    variance=np.nanvar(genotype,axis=0)
    selected=np.argsort(np.nan_to_num(variance,nan=-1))[-min(64,len(variance)):]
    means=np.nanmean(genotype[:,selected],axis=0)
    means=np.where(np.isfinite(means),means,0.)
    env_means=np.nanmean(d['E'][rows],axis=0)
    env_means=np.where(np.isfinite(env_means),env_means,0.)
    other=[]
    for name in sorted(col for col in lows if col in ph and col!=low):
        values=pd.to_numeric(ph.iloc[rows][name],errors='coerce').to_numpy(float)
        if np.isfinite(values).any():other.append((name,float(np.nanmedian(values))))
    state={'low':low,'markers':selected,'marker_means':means,'env_means':env_means,'other_lows':other,
           'train_observed':int(observed.sum()),'train_missing':int((~observed).sum()),'job':job,'trait':trait}
    X=auxiliary_features(d,rows,state)
    model=RandomForestRegressor(n_estimators=100,min_samples_leaf=3,random_state=c['seed'],n_jobs=1)
    model.fit(X[observed],y[observed]);state['model']=model
    return state

def complete_auxiliary(d,rows,state):
    if 'models' in state:
        # Each auxiliary estimator reads the original observations, independent of order.
        combined=d['ph'].copy()
        for sub in state['models']:
            completed=complete_auxiliary(d,rows,sub)['ph'];low=sub['low']
            combined[low]=completed[low];combined[low+'_imputed']=completed[low+'_imputed']
        return dict(d,ph=combined)
    low=state['low'];ph=d['ph'].copy()
    if low not in ph:ph[low]=np.nan
    ph[low]=pd.to_numeric(ph[low],errors='coerce')
    ph[low+'_imputed']=False
    rows=np.asarray(rows,dtype=int)
    missing=rows[~np.isfinite(ph.iloc[rows][low].to_numpy(float))]
    if len(missing):
        values=state['model'].predict(auxiliary_features(d,missing,state))
        ph.loc[ph.index[missing],low]=values
        ph.loc[ph.index[missing],low+'_imputed']=True
    return dict(d,ph=ph)

def genetic_cross(x,t,k):
    return (x[k]@t[k].T)[x['g_index']][:,t['g_index']]

def basekern(x,t,s,components):
    needed=set(components)
    if 'AE' in needed:needed.update(['A','E'])
    if 'PE' in needed:needed.update(['P','E'])
    result={k:genetic_cross(x,t,k) for k in ['A','D','P'] if k in needed}
    result.update({k:x[k]@t[k].T for k in ['E','L'] if k in needed})
    if 'AE' in needed:result['AE']=result['A']*result['E']
    if 'PE' in needed:result['PE']=result['P']*result['E']
    if 'R' in needed:
        a=x['A'];b=t['A'];dist=np.maximum(0,(a*a).sum(1)[:,None]+(b*b).sum(1)[None,:]-2*a@b.T)
        result['R']=np.exp(-dist/s['bandwidth'])[x['g_index']][:,t['g_index']]
    return result

def fit(c,data,rows,trait,model,directory):
    d=data[c['train_batch']];ph=d['ph'];rows=np.asarray(rows,dtype=int)
    rows=rows[np.isfinite(ph.iloc[rows][trait].to_numpy(float))]
    if len(rows)<5:fail(f'{trait} 训练有效表型不足5条')
    target_rows=len(rows)
    components=MODELS[model]
    if 'L' in components:
        try:lows=resolve_auxiliary(trait,list(ph),c.get('auxiliary_traits'))
        except ValueError as error:return None,str(error)
        if not lows:return None,'该目标没有明确的较低密度辅助列，请指定auxiliary_traits'
        if any(low not in ph for low in lows):return None,'训练集缺少辅助低密度表型 '+str(lows)
        paired=np.isfinite(ph.iloc[rows][lows].to_numpy(float)).all(axis=1)
        if paired.sum()<5:return None,f'训练集同时有 {trait} 与 {lows} 的记录不足5条'
        rows=rows[paired]
    s=preprocess(c,d,rows,trait,data['weights'])
    if 'L' in components and not s['low_valid']:return None,'训练集辅助低密度表型无变异'
    if 'E' in components and not s['ek'].any():return None,'训练集环境特征无变异'
    if 'P' in components and not data['has_prior']:return None,'未配置独立候选基因先验权重，避免用G冒充GP'
    t=transform(d,rows,s,'L' in components)
    if 'R' in components:
        a=t['A'];dist=np.maximum(0,(a*a).sum(1)[:,None]+(a*a).sum(1)[None,:]-2*a@a.T)
        ds=dist[np.triu_indices(len(a),1)];ds=ds[ds>1e-10]
        if not len(ds):return None,'基因型距离全部为0'
        s['bandwidth']=float(np.median(ds))/c['rkhs_gamma']
    raw=basekern(t,t,s,components);scales={};K={}
    for comp in components:
        z=float(np.trace(raw[comp])/len(rows))
        if z<=1e-12:return None,f'{comp}核无变异'
        scales[comp]=z;K[comp]=raw[comp]/z
    y=ph.iloc[rows][trait].to_numpy(float)
    if np.std(y)<1e-12:return None,'目标训练表型无变异'
    directory.mkdir(parents=True,exist_ok=True)
    backend=c['backend'];beta={}
    if backend=='bglr':
        kd=directory/'bglr';kd.mkdir(exist_ok=True)
        np.savetxt(kd/'y.tsv',y,fmt='%.12g')
        (kd/'components.txt').write_text('\n'.join(components)+'\n')
        for comp in components:np.savetxt(kd/f'{comp}.tsv',K[comp],delimiter='\t',fmt='%.12g')
        command=['Rscript',str(Path(__file__).parent/'train_bglr.R'),str(kd.resolve()),str(c['bglr']['n_iter']),str(c['bglr']['burn_in']),str(c['bglr']['thin']),str(c['seed'])]
        log(f'BGLR启动: n={len(y)} components={components} nIter={c["bglr"]["n_iter"]}')
        subprocess.run(command,check=True)
        mu=float(np.loadtxt(kd/'intercept.tsv'))
        for comp in components:beta[comp]=np.loadtxt(kd/f'{comp}_dual.tsv',ndmin=1)
    elif backend=='kernel_ridge':
        # GLS intercept estimated jointly; alpha fixed in config, no test-label tuning.
        C=sum(K.values())+c['ridge_alpha']*np.eye(len(y))
        sol=np.linalg.solve(C,np.column_stack([y,np.ones(len(y))]));mu=float(sol[:,0].sum()/sol[:,1].sum())
        b=sol[:,0]-mu*sol[:,1];beta={comp:b for comp in components}
    else:fail('backend只能是bglr或kernel_ridge')
    needed=set(components)|{'g_index'}
    if 'AE' in needed:needed.update(['A','E'])
    if 'PE' in needed:needed.update(['P','E'])
    if 'R' in needed:needed.add('A')
    saved={k:v for k,v in t.items() if k in needed}
    imputed_count=int(np.column_stack([ph.iloc[rows].get(low+'_imputed',pd.Series(False,index=ph.iloc[rows].index)).to_numpy(bool) for low in s['low_columns']]).any(axis=1).sum()) if 'L' in components else 0
    obj={'state':s,'train_features':saved,'scales':scales,'components':components,'beta':beta,'mu':mu,'backend':backend,'trait':trait,'model':model,'train_ids':sorted(ph.iloc[rows].offspring_id.unique()),'signature':data['input_signature'],'train_environments':sorted(ph.iloc[rows].environment.unique()),'target_training_records':target_rows,'used_training_records':len(rows),'imputed_auxiliary_training_records':imputed_count}
    dump(obj,directory/'model.pkl')
    return obj,''

def predict(obj,d,rows):
    x=transform(d,np.asarray(rows),obj['state'],'L' in obj['components'])
    raw=basekern(x,obj['train_features'],obj['state'],obj['components']);parts={k:(raw[k]/obj['scales'][k])@obj['beta'][k] for k in obj['components']}
    yp=np.full(len(rows),obj['mu'])+sum(parts.values())
    if not np.isfinite(yp).all():fail('预测包含NA/Inf，停止而不输出伪结果')
    return yp,parts

def jobs(c,data):
    d=data[c['train_batch']];sp=pd.read_csv(out(c,'cv/splits.tsv'),sep='\t',dtype={'offspring_id':str})
    for rep in sorted(sp.repeat.unique()):
        z=sp[sp.repeat==rep];ids=set(z.loc[z.role=='train','offspring_id'])
        yield f'repeat_{rep:02}',np.flatnonzero(d['ph'].offspring_id.isin(ids).to_numpy())
    yield f'full_{c["train_batch"]}',np.arange(len(d['ph']))

def train(c):
    data=read(out(c,'features/data.pkl'));status=[]
    if c['backend']=='bglr':
        subprocess.run(['Rscript','-e',"if(!requireNamespace('BGLR',quietly=TRUE)) stop('缺少BGLR：install.packages(\"BGLR\")'); cat('BGLR version:',as.character(packageVersion('BGLR')),'\\n')"],check=True)
    by_trait = c.get('models_by_trait', {trait: c['models'] for trait in c['traits']})
    combinations = sum(len(names) for names in by_trait.values())
    progress=tqdm(total=(c['cv']['repeats']+1)*combinations,desc='Train models',unit='model',file=sys.stdout,mininterval=2)
    for job,rows in jobs(c,data):
        for trait, model_names in by_trait.items():
            auxiliary=None
            if any('L' in MODELS[model] for model in model_names):
                auxiliary=train_auxiliary_imputer(c,data,rows,trait,job)
            augmented=dict(data)
            if auxiliary is not None:
                augmented[c['train_batch']]=complete_auxiliary(data[c['train_batch']],rows,auxiliary)
            for model in model_names:
                log(f'训练 {job} | {trait} | {model} | backend={c["backend"]}')
                p=out(c,f'models/{job}/{trait}/{model}')
                obj,reason=fit(c,augmented,rows,trait,model,p)
                status.append({'job':job,'trait':trait,'model':model,'status':'trained' if obj else 'skipped','reason':reason,'backend':c['backend'],'target_training_records':obj['target_training_records'] if obj else None,'used_training_records':obj['used_training_records'] if obj else None,'imputed_auxiliary_training_records':obj['imputed_auxiliary_training_records'] if obj else None})
                if reason:log(f'跳过 {model}: {reason}')
                pd.DataFrame(status).to_csv(out(c,'models/training_status.tsv'),sep='\t',index=False)
                progress.update(1)
    progress.close()
    if not any(v['status']=='trained' for v in status):fail('所有请求的模型均未训练成功：'+'；'.join(sorted({str(v['reason']) for v in status})))
    log(f'训练完成: {sum(v["status"]=="trained" for v in status)}个模型')

def deployment_auxiliary_input(c,data,batch,rows,trait,job,lows):
    """Hide validation auxiliary inputs at deployment's missingness, without target values."""
    d=data[batch];ph=d['ph'].copy();rates={}
    for low in lows:
        if c.get('auxiliary_policy')=='estimated':rate=1.
        elif batch==c['train_batch']:
            rates_by_batch=[]
            for name in c['prediction_batches']:
                external=data[name]['ph']
                rates_by_batch.append(1.-float(np.isfinite(external[low].to_numpy(float)).mean()) if low in external else 1.)
            rate=max(rates_by_batch,default=0.)
        else:rate=0.
        rates[low]=rate
        if low not in ph:ph[low]=np.nan
        if rate:
            seed=int(hashlib.sha256((job+'|'+low).encode()).hexdigest()[:8],16)+int(c['seed'])
            chosen=np.random.default_rng(seed).permutation(np.asarray(rows,dtype=int))[:math.ceil(len(rows)*rate)]
            ph.loc[ph.index[chosen],low]=np.nan
    return dict(d,ph=ph),rates

def infer(c,dataset='all'):
    data=read(out(c,'features/data.pkl'));frames=[];status=[]
    sp=pd.read_csv(out(c,'cv/splits.tsv'),sep='\t',dtype={'offspring_id':str})
    records=pd.read_csv(out(c,'models/training_status.tsv'),sep='\t').query("status == 'trained'")
    for rec in tqdm(records.to_dict('records'),desc='Predict models',unit='model',file=sys.stdout,mininterval=2):
        job=rec['job'];trait=rec['trait'];model=rec['model']
        if job==f'full_{c["train_batch"]}':
            if dataset=='train_cv':continue
            targets=[(b,np.arange(len(data[b]['ph']))) for b in c['prediction_batches']]
        else:
            if dataset=='external':continue
            rep=int(job.split('_')[1]);ids=set(sp.loc[(sp.repeat==rep)&(sp.role=='test'),'offspring_id'])
            targets=[(c['train_batch'],np.flatnonzero(data[c['train_batch']]['ph'].offspring_id.isin(ids).to_numpy()))]
        obj=read(out(c,f'models/{job}/{trait}/{model}/model.pkl'))
        if obj['signature']!=data['input_signature']:fail('模型与准备数据配置不一致，请重新训练')
        auxiliary_path=out(c,f'auxiliary/{job}/{trait}.pkl')
        auxiliary=read(auxiliary_path) if 'L' in obj['components'] and auxiliary_path.is_file() else None
        for batch,rows in targets:
            d=data[batch]
            if job!=f'full_{c["train_batch"]}' and set(d['ph'].iloc[rows].offspring_id)&set(obj['train_ids']):fail('CV训练测试材料泄漏')
            # Fill missing auxiliary values using the model fitted on this job's training rows.
            # Target 6500 phenotypes are never inputs to that model or to its features.
            if 'L' in obj['components']:
                lows=obj['state'].get('low_columns') or [obj['state']['low']]
                d,mask_rates=deployment_auxiliary_input(c,data,batch,rows,trait,job,lows)
                if auxiliary is not None:d=complete_auxiliary(d,rows,auxiliary)
                ok=np.isfinite(d['ph'].iloc[rows].reindex(columns=lows).to_numpy(float)).all(axis=1)
                flags=np.column_stack([d['ph'].iloc[rows].get(low+'_imputed',pd.Series(False,index=d['ph'].iloc[rows].index)).to_numpy(bool) for low in lows]);filled=int(flags.any(axis=1).sum())
                status.append({'job':job,'batch':batch,'trait':trait,'model':model,'auxiliary_columns':';'.join(lows),'auxiliary_imputed':filled,'auxiliary_imputed_cells':int(flags.sum()),'validation_mask_rates':json.dumps(mask_rates),'excluded_missing_auxiliary':int((~ok).sum())})
                rows=rows[ok]
            if not len(rows):continue
            yp,parts=predict(obj,d,rows);ph=d['ph'].iloc[rows]
            f=ph[['batch','site','environment','offspring_id','female_id','male_id']].copy()
            f['job']=job;f['trait']=trait;f['density']=trait.rsplit('_',1)[-1] if re.search(r'_[1-9][0-9]*$',trait) else 'unspecified';f['model']=model;f['backend']=obj['backend']
            f['observed']=ph[trait].to_numpy();f['prediction']=yp;f['intercept']=obj['mu']
            if 'L' in obj['components']:
                flags=np.column_stack([ph.get(low+'_imputed',pd.Series(False,index=ph.index)).to_numpy(bool) for low in lows])
                f['auxiliary_source']=np.where(flags.all(axis=1),'imputed',np.where(flags.any(axis=1),'mixed','observed'))
                for low in lows:
                    f['auxiliary_'+low]=ph[low].to_numpy();f['auxiliary_'+low+'_source']=np.where(ph.get(low+'_imputed',pd.Series(False,index=ph.index)).to_numpy(bool),'imputed','observed')
            else:f['auxiliary_source']='not_used'
            for k,v in parts.items():f['component_'+k]=v
            frames.append(f);log(f'预测 {job}/{batch}/{trait}/{model}: n={len(rows)}, finite={np.isfinite(yp).all()}')
    if not frames:fail('没有可预测的已训练模型')
    combined=pd.concat(frames,ignore_index=True)
    combined.to_csv(out(c,f'predictions/predictions_{dataset}.tsv'),sep='\t',index=False)
    for (batch,job,trait,model),z in combined.groupby(['batch','job','trait','model']):
        z.to_csv(out(c,f'predictions/{batch}/{job}/{trait}/{model}/prediction.tsv'),sep='\t',index=False)
    pd.DataFrame(status).to_csv(out(c,'predictions/auxiliary_coverage.tsv'),sep='\t',index=False)

def metric(y,p,ids):
    n=len(y);pear=float(np.corrcoef(y,p)[0,1]) if n>=3 and np.std(y)>0 and np.std(p)>0 else np.nan
    ry=pd.Series(y).rank().to_numpy();rp=pd.Series(p).rank().to_numpy()
    spear=float(np.corrcoef(ry,rp)[0,1]) if n>=3 and np.std(ry)>0 and np.std(rp)>0 else np.nan
    r={'n':n,'pearson':pear,'spearman':spear,'rmse':float(np.sqrt(np.mean((p-y)**2))),'mae':float(np.mean(abs(p-y))),'bias':float(np.mean(p-y))}
    for pct in [5,10,20]:
        k=max(1,math.ceil(n*pct/100));truth=set(np.lexsort((ids,-y))[:k]);pred=set(np.lexsort((ids,-p))[:k]);hit=len(truth&pred)
        r.update({f'top{pct}_k':k,f'top{pct}_hits':hit,f'top{pct}_recall':hit/k,f'top{pct}_precision':hit/k,f'top{pct}_f1':hit/k})
    # The middle 60% is not automatically "poor". Evaluate the lower tail
    # separately and compare observed performance of selected vs unselected lines.
    k=max(1,math.ceil(n*.2));true_low=set(np.lexsort((ids,y))[:k]);pred_low=set(np.lexsort((ids,p))[:k])
    top=set(np.lexsort((ids,-p))[:k]);rest=set(range(n))-top
    r.update(bottom20_k=k,bottom20_hits=len(true_low&pred_low),
             bottom20_recall=len(true_low&pred_low)/k,
             bottom20_precision=len(true_low&pred_low)/k,
             non_top20_observed_median=float(np.median(y[list(rest)])) if rest else np.nan,
             selected_top20_observed_median=float(np.median(y[list(top)])))
    return r

def predictions(c):
    p=out(c,'predictions/predictions_all.tsv')
    if not p.is_file():fail('需要先执行 --dataset all 预测，避免合并旧的分批结果')
    return pd.read_csv(p,sep='\t',dtype={'batch':str,'site':str,'offspring_id':str,'female_id':str,'male_id':str},low_memory=False)

def evaluate(c):
    f=predictions(c);groups=['batch','job','trait','density','model','backend'];rows=[]
    # Same finite evaluation rows across all trained models: fair paired comparison.
    valid=f[np.isfinite(f.observed)&np.isfinite(f.prediction)]
    for keys,g in valid.groupby(['batch','job','trait'],sort=False):
        sets=[set(zip(v.environment.astype(str),v.offspring_id.astype(str))) for _,v in g.groupby(['model','backend'])]
        common=set.intersection(*sets)
        for scope,gg in [('native',g),('common',g[[key in common for key in zip(g.environment.astype(str),g.offspring_id.astype(str))]])]:
            if gg.empty:continue
            for ks,v in gg.groupby(groups,sort=False):
                base=dict(zip(groups,ks));base['evaluation_set']=scope
                for site,z in [('pooled',v)]+list(v.groupby('site')):
                    ids=np.array([json.dumps([env,child],ensure_ascii=False) for env,child in zip(z.environment.astype(str),z.offspring_id.astype(str))])
                    rows.append({**base,'site':site,**metric(z.observed.to_numpy(),z.prediction.to_numpy(),ids)})
    m=pd.DataFrame(rows);m.to_csv(out(c,'evaluation/metrics.tsv'),sep='\t',index=False)
    m[m.batch==c['train_batch']].to_csv(out(c,'evaluation/train_cv_metrics.tsv'),sep='\t',index=False)
    m[m.batch!=c['train_batch']].to_csv(out(c,'evaluation/external_prediction_metrics.tsv'),sep='\t',index=False)
    if c['train_batch']=='2023':
        m[m.batch=='2023'].to_csv(out(c,'evaluation/2023_cv_metrics.tsv'),sep='\t',index=False)
        m[m.batch!='2023'].to_csv(out(c,'evaluation/2024_prediction_metrics.tsv'),sep='\t',index=False)
    cv=m[m.batch==c['train_batch']];keys=['batch','trait','density','model','backend','evaluation_set','site']
    cols=['pearson','spearman','rmse','mae','bias','top5_recall','top10_recall','top20_recall',
          'bottom20_recall','non_top20_observed_median','selected_top20_observed_median']
    summary=cv.groupby(keys)[cols].agg(['mean','std','count']);summary.columns=['_'.join(x) for x in summary.columns]
    summary.reset_index().to_csv(out(c,'evaluation/cv_summary.tsv'),sep='\t',index=False)
    log(f'评估完成: {len(m)}行；native和common两种评价集合；Top-K仅按已观测有效材料计算')

def selection(c):
    sys.path.insert(0,str(Path(__file__).resolve().parents[3]))
    from decision.ranking import save_rankings
    status=save_rankings(Path(c['root']),c['traits'],c['selection_top_n'])
    log('各目标性状分别选择训练CV策略并输出完整候选排序：'+status.to_json(orient='records',force_ascii=False))


def plots(c):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    m=pd.read_csv(out(c,'evaluation/metrics.tsv'),sep='\t',dtype={'batch':str});m=m[m.evaluation_set=='common']
    palette=['#4477AA','#66CCEE','#228833','#CCBB44','#EE6677','#AA3377','#BBBBBB','#000000']
    for batch,sub in m.groupby('batch'):
        for site,z in sub.groupby('site'):
            matrix=z.groupby(['trait','model']).pearson.mean().unstack('model').reindex(columns=c['models'])
            fig,ax=plt.subplots(figsize=(max(6,len(matrix.columns)*.85),max(2.5,len(matrix)*.8)))
            artist=ax.imshow(matrix.to_numpy(),vmin=-1,vmax=1,cmap='RdBu_r',aspect='auto')
            ax.set_xticks(range(len(matrix.columns)),matrix.columns,rotation=35,ha='right');ax.set_yticks(range(len(matrix.index)),matrix.index)
            for i in range(len(matrix)):
                for j in range(len(matrix.columns)):
                    v=matrix.iloc[i,j]
                    if np.isfinite(v):ax.text(j,i,f'{v:.2f}',ha='center',va='center',color='white' if abs(v)>.6 else 'black',fontsize=9)
            ax.set_title(f'{batch} | {site} | Pearson r');fig.colorbar(artist,ax=ax,label='Pearson r');fig.tight_layout()
            fig.savefig(out(c,f'figures/heatmaps/{batch}_{site}_pearson.pdf'),bbox_inches='tight');plt.close(fig)
    for batch in m.batch.unique():
        b=m[m.batch==batch]
        sites=[s for s in b.site.unique() if s!='pooled'];traits=list(b.trait.unique());models=[s for s in c['models'] if s in b.model.unique()]
        for metric_name in ['pearson','rmse','top20_recall','bottom20_recall']:
            fig,axes=plt.subplots(len(traits),len(sites),figsize=(max(6,len(sites)*4.2),max(3,len(traits)*3.1)),squeeze=False)
            for i,tr in enumerate(traits):
                for j,site in enumerate(sites):
                    ax=axes[i,j];z=b[(b.trait==tr)&(b.site==site)].groupby('model')[metric_name].agg(['mean','std'])
                    for k,model in enumerate(models):
                        if model not in z.index:continue
                        row=z.loc[model];err=row['std'] if batch==c['train_batch'] and np.isfinite(row['std']) else None
                        ax.bar(k,row['mean'],color=palette[k%len(palette)],yerr=err,capsize=3,width=.72)
                    ax.set_xticks(range(len(models)),models,rotation=35,ha='right');ax.set_title(f'{tr} | {site}',fontsize=10)
                    ax.set_ylabel({'top20_recall':'Upper-value 20% recall','bottom20_recall':'Lower-value 20% recall'}.get(metric_name,metric_name));ax.spines[['top','right']].set_visible(False);ax.axhline(0,color='#888888',lw=.6)
                    if metric_name in ('top20_recall','bottom20_recall'):ax.set_ylim(0,1)
            fig.suptitle(f'{batch} | common evaluation samples'+(' | mean ± SD across repeated splits' if batch==c['train_batch'] else ''))
            fig.tight_layout()
            for ext in ['pdf','svg','png']:fig.savefig(out(c,f'figures/{batch}_{metric_name}.{ext}'),dpi=300,bbox_inches='tight')
            plt.close(fig)
    log('模型比较图已输出PDF、SVG、300 dpi PNG')
    f=predictions(c);f=f[(f.batch!=c['train_batch'])&f.trait.isin(c['traits'])&np.isfinite(f.observed)]
    from decision.breeding_objectives import policies,order
    rules=policies(Path(c['root']),c['traits'],json.loads((Path(c['root'])/'selection.json').read_text()))
    for (batch,site,trait,model),z in f.groupby(['batch','site','trait','model']):
        z=order(z,rules[trait]);k=max(1,math.ceil(len(z)*.2)) if rules[trait]['status']=='ready' else 0
        fig,ax=plt.subplots(figsize=(4.5,4))
        ax.scatter(z.observed.iloc[k:],z.prediction.iloc[k:],s=14,c='#BBBBBB',alpha=.7,label='Other evaluated crosses')
        ax.scatter(z.observed.iloc[:k],z.prediction.iloc[:k],s=23,c='#EE6677',label='Breeding-objective selected 20%')
        ax.set(xlabel=f'Observed {trait}',ylabel=f'Predicted {trait}',title=f'{batch} | {site} | {model}')
        ax.legend(frameon=False,fontsize=7);ax.spines[['top','right']].set_visible(False);fig.tight_layout()
        fig.savefig(out(c,f'figures/selection/{batch}_{site}_{trait}_{model}.pdf'),bbox_inches='tight');plt.close(fig)

def explain(c):
    data=read(out(c,'features/data.pkl'));rows=[];environment_summary=[]
    status=pd.read_csv(out(c,'models/training_status.tsv'),sep='\t')
    full_job=f'full_{c["train_batch"]}'
    for rec in tqdm(status[(status.job==full_job)&(status.status=='trained')].to_dict('records'),desc='Explain models',unit='model',file=sys.stdout,mininterval=2):
        obj=read(out(c,f'models/{full_job}/{rec["trait"]}/{rec["model"]}/model.pkl'))
        s=obj['state'];t=obj['train_features']
        for comp in ['A','P']:
            if comp not in obj['components']:continue
            aggregated=np.bincount(t['g_index'],weights=obj['beta'][comp],minlength=len(t[comp]))
            effect=t[comp].T@aggregated/obj['scales'][comp]
            if comp=='P':effect*=np.sqrt(s['weights'][s['keep']])
            order=np.argsort(-abs(effect))[:c['explain_top_snps']]
            markers=np.asarray(s['markers'])[s['keep']]
            for ix in order:rows.append({'trait':rec['trait'],'model':rec['model'],'component':comp,'marker':markers[ix],'dosage_effect':effect[ix]})
        # With linear E kernels all E-dependent components are linear in E
        # conditional on genotype. This gives exact environmental Shapley values
        # for a marginal training-environment background, including interactions.
        if any(k in obj['components'] for k in ['E','AE','PE']):
            names=np.asarray(s['env_names'])[s['ek']]
            for batch in c['batches']:
                d=data[batch];ix=np.arange(len(d['ph']));x=transform(d,ix,s,False);z=x['E']
                coef=np.zeros_like(z)
                if 'E' in obj['components']:coef+=t['E'].T@obj['beta']['E']/obj['scales']['E']
                for comp,g in [('AE','A'),('PE','P')]:
                    if comp in obj['components']:
                        coef+=(genetic_cross(x,t,g)*obj['beta'][comp])@t['E']/obj['scales'][comp]
                shap=(z-t['E'].mean(0))*coef
                df=pd.DataFrame(shap,columns=names);df.insert(0,'offspring_id',d['ph'].offspring_id.to_numpy());df.insert(0,'site',d['ph'].site.to_numpy())
                df.to_csv(out(c,f'explanation/{rec["trait"]}/{rec["model"]}/{batch}_environment_SHAP.tsv'),sep='\t',index=False)
                # Keep every site, trait and model separate. A pooled feature ranking
                # cannot answer a question about one location or the selected model.
                for site, indices in d['ph'].groupby('site').indices.items():
                    site_shap=shap[indices]
                    for j,name in enumerate(names):
                        stage=int(name[1]) if len(name)>2 and name[0]=='S' and name[1].isdigit() else 0
                        fractions=c['environment']['gdd_fractions']
                        environment_summary.append({
                            'batch':batch,'site':site,'trait':rec['trait'],'model':rec['model'],
                            'feature':name,'n':len(indices),
                            'mean_absolute_shap':float(np.mean(np.abs(site_shap[:,j]))),
                            'mean_signed_shap':float(np.mean(site_shap[:,j])),
                            'mean_feature_value':float(np.mean(d['E'][indices][:,np.flatnonzero(s['ek'])[j]])),
                            'stage_basis':'fraction_of_cumulative_GDD',
                            'stage_gdd_start':float(fractions[stage-1]) if 1<=stage<len(fractions) else np.nan,
                            'stage_gdd_end':float(fractions[stage]) if 1<=stage<len(fractions) else np.nan,
                        })
                import matplotlib.pyplot as plt
                importance=np.mean(abs(shap),axis=0);order=np.argsort(importance)[-20:]
                fig,ax=plt.subplots(figsize=(6,max(3,len(order)*.23)))
                ax.barh(names[order],importance[order],color='#4477AA');ax.set_xlabel('Mean absolute environmental SHAP');ax.set_title(f'{batch} | {rec["trait"]} | {rec["model"]}',fontsize=10)
                ax.spines[['top','right']].set_visible(False);fig.tight_layout();fig.savefig(out(c,f'explanation/{rec["trait"]}/{rec["model"]}/{batch}_environment_SHAP.pdf'),bbox_inches='tight');fig.savefig(out(c,f'explanation/{rec["trait"]}/{rec["model"]}/{batch}_environment_SHAP.png'),dpi=180,bbox_inches='tight');plt.close(fig)
    pd.DataFrame(rows).to_csv(out(c,'explanation/top_additive_snp_effects.tsv'),sep='\t',index=False)
    pd.DataFrame(environment_summary,columns=['batch','site','trait','model','feature','n',
        'mean_absolute_shap','mean_signed_shap','mean_feature_value','stage_basis',
        'stage_gdd_start','stage_gdd_end']).to_csv(
            out(c,'explanation/environment_shap_by_site.tsv'),sep='\t',index=False)
    if rows:
        import matplotlib.pyplot as plt
        effects=pd.DataFrame(rows)
        for (trait,model),z in effects.groupby(['trait','model']):
            chosen=z.assign(abs_effect=abs(z.dosage_effect)).nlargest(20,'abs_effect').sort_values('abs_effect')
            fig,ax=plt.subplots(figsize=(7,max(3,len(chosen)*.25)))
            ax.barh(chosen.marker,chosen.dosage_effect,color=np.where(chosen.dosage_effect>=0,'#4477AA','#EE6677'))
            ax.set_xlabel('Additive SNP dosage effect');ax.set_title(f'{trait} | {model}');fig.tight_layout()
            fig.savefig(out(c,f'explanation/{trait}/{model}/top_SNP_effect.pdf'),bbox_inches='tight');fig.savefig(out(c,f'explanation/{trait}/{model}/top_SNP_effect.png'),dpi=180,bbox_inches='tight');plt.close(fig)
    import shutil
    source=Path(c['out'])/'explanation'
    shutil.copytree(source,Path(c['out'])/'shap',dirs_exist_ok=True)
    out(c,'explanation/README.txt').write_text('SNP文件是加性/加权加性核的标记效应，不是SHAP。environment_SHAP使用训练记录环境的边际背景；保持基因型、显性和低密度表型不变，精确解释环境主效应和线性E核的G×E交互。它不是所有G和E联合博弈的SHAP，也不是因果效应。FULL/GD不需要高密度目标观测来生成解释。核分量预测值在predictions中。\n')
    if c.get('weather_mode')=='genotype_only':
        out(c,'explanation/README.txt').write_text('本次纯基因型预测不使用天气。仅提供适用模型的标记效应；未计算环境SHAP或气候响应。\n')
        log('解释完成: 纯基因型标记效应；未计算环境SHAP。')
    else:
        log('解释完成: 标记效应、给定基因型时的环境SHAP（含线性E核的G×E交互）')

def main(stage):
    a=args();c=load(a)
    try:
        if any(m not in MODELS for m in c['models']):fail(f'未知模型，只支持{list(MODELS)}')
        log(f'阶段 {stage} | root={c["root"]} | output={c["out"]}')
        {'prepare':prepare,'split':split,'train':train,'predict':lambda c:infer(c,a.dataset),'evaluate':evaluate,'selection':selection,'plot':plots,'explain':explain}[stage](c)
    except Exception as e:
        log(f'ERROR {type(e).__name__}: {e}');raise
