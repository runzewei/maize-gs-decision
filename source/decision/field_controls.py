"""Phenotype-only field controls captured before launch, with traceable comparisons."""
from pathlib import Path
import hashlib
import json
import re
import numpy as np
import pandas as pd

ORIGINAL='original scale (user confirmed)'
UNKNOWN_UNITS={'','未登记','未确认','nan','None'}


def read_table(source):
    """Handle Excel UTF-8 BOM, whitespace headers and numeric-year exports."""
    frame=pd.read_csv(source,sep=None,engine='python',dtype=str,encoding='utf-8-sig').fillna('')
    names={'年份':'year','年度':'year','地点':'site','批次':'batch'}
    frame.columns=[names.get(str(c).strip().lstrip('\ufeff').strip(),str(c).strip().lstrip('\ufeff').strip()) for c in frame.columns]
    if frame.columns.duplicated().any():raise ValueError('表头规范化后列名重复')
    if 'year' in frame:
        frame['year']=frame.year.str.strip().str.replace(r'\.0+$','',regex=True)
    return frame.loc[~frame.astype(str).apply(lambda col:col.str.strip()).eq('').all(axis=1)].copy()


def normalize(frame, targets, same_scale=False, units=None, comparison_mode='matched'):
    if comparison_mode not in ('matched','historical'):raise ValueError('未知对照比较方式')
    units=units or {};frame=frame.fillna('');records=[]
    frame.columns=[str(c).strip().lstrip('\ufeff').strip() for c in frame.columns]
    for _,r in frame.iterrows():
        year=str(r.get('year','')).strip();site=str(r.get('site','')).strip()
        if not site:raise ValueError('对照每行须有site地点；请核对表头和空行')
        if comparison_mode=='matched' and not re.fullmatch(r'(?:19|20|21)\d{2}',year):
            raise ValueError(f'同年比较缺少年份：year={year!r}；可填写真实年份，或选择历史基准比较')
        name=str(r.get('check_name','')).strip()
        if not name:
            female=str(r.get('female_id','')).strip();male=str(r.get('male_id','')).strip()
            if female and female==male:name=female
        if not name:raise ValueError('对照须有check_name，或相同的female_id/male_id品种标签')
        values=[(str(r['trait']),r.get('value',''))] if 'trait' in frame and 'value' in frame else [(c,r[c]) for c in frame if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*_[1-9][0-9]*',c)]
        for trait,raw in values:
            if str(raw).strip().lower() in ('','na','n/a','nan','null','none','.','-'):continue
            try:value=float(raw)
            except (ValueError,TypeError):raise ValueError(f'{name} {trait}对照值不是数值：{raw}')
            if not np.isfinite(value):raise ValueError('对照值不能为无穷或NaN')
            match=re.fullmatch(r'(.+)_([1-9][0-9]*)',trait)
            density=int(match[2]) if match else int(r.get('density',0) or 0)
            if density<=0:raise ValueError('每个对照性状须明确密度，例如YD_6500')
            if r.get('source','observed') not in ('','observed'):raise ValueError('本入口仅接收田间实测表型，不把预测数值当作实测对照')
            unit=str(r.get('unit','')).strip() or units.get(trait,'')
            registered=units.get(trait,'')
            if registered not in UNKNOWN_UNITS and unit not in UNKNOWN_UNITS and registered!=unit:
                raise ValueError(f'{trait}单位冲突：候选登记为{registered}，对照为{unit}；不自动换算')
            if unit in UNKNOWN_UNITS:
                if not same_scale:raise ValueError('部分单位未登记，请确认同量纲、同计算口径后启用原始数值比较，或登记单位')
                unit=ORIGINAL
            for batch in targets:
                records.append({'comparison_mode':comparison_mode,'batch':batch,'source_batch':str(r.get('batch','')),'year':year,'site':site,'density':density,'trait':trait,
                    'check_name':name,'offspring_id':str(r.get('offspring_id','')),'source':'observed','value':value,'unit':unit,
                    'block':str(r.get('block','')),'replicate':str(r.get('replicate','')),'aliases':str(r.get('aliases',''))})
    if not records:raise ValueError('对照文件没有可用的实测数值')
    result=pd.DataFrame(records)
    for trait,group in result.groupby('trait'):
        if group.unit.nunique()!=1:raise ValueError(f'{trait}对照混有多种单位，不自动混合')
    keys=['batch','year','site','density','trait','check_name','offspring_id','block','replicate']
    if result.duplicated(keys).any():raise ValueError('对照记录重复，请检查子代编号、地点、密度和重复编号')
    return result


def store(root, frame, targets, same_scale=False, units=None, comparison_mode='matched'):
    table=normalize(frame,targets,same_scale,units,comparison_mode)
    text=table.to_csv(sep='\t',index=False)
    raw=frame.to_csv(sep='\t',index=False)
    record={'source_sha256':hashlib.sha256(raw.encode()).hexdigest(),'comparison_mode':comparison_mode,'schema':1,'same_scale_confirmed':bool(same_scale),'targets':list(targets),'table_sha256':hashlib.sha256(text.encode()).hexdigest()}
    key=hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()
    folder=Path(root)/'00_input/field_controls'/key;folder.mkdir(parents=True,exist_ok=True)
    (folder/'source_phenotypes.tsv').write_text(raw)
    (folder/'field_checks.tsv').write_text(text);(folder/'settings.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))
    return {'id':key,**record}


def load_record(root,key):
    """Resolve the content-addressed record for GUI and reproducible CLI launches."""
    if not isinstance(key,str) or not re.fullmatch(r'[0-9a-f]{64}',key):
        raise ValueError('对照记录标识无效，请重新上传对照表型')
    base=Path(root)/'00_input/field_controls';folder=base/key
    if not folder.resolve().is_relative_to(base.resolve()):raise ValueError('对照记录路径无效')
    record=json.loads((folder/'settings.json').read_text())
    if hashlib.sha256(json.dumps(record,sort_keys=True).encode()).hexdigest()!=key:
        raise ValueError('对照设置校验失败，请重新上传对照表型')
    data=(folder/'field_checks.tsv').read_bytes()
    if hashlib.sha256(data).hexdigest()!=record['table_sha256']:raise ValueError('对照数据已改变，请重新生成计划')
    raw=folder/'source_phenotypes.tsv'
    if hashlib.sha256(raw.read_bytes()).hexdigest()!=record['source_sha256']:raise ValueError('对照原始表型快照校验失败')
    return {'id':key,**record}


def snapshot(root,target,record):
    import shutil
    if load_record(root,record['id'])!=record:raise ValueError('对照设置已改变，请重新生成计划')
    folder=Path(root)/'00_input/field_controls'/record['id'];raw=folder/'source_phenotypes.tsv'
    previous=Path(target)/'field_checks_settings.json'
    if previous.is_file() and json.loads(previous.read_text())!=record:
        raise ValueError('运行已保存另一份对照，请新建运行，保留原结果')
    shutil.copy2(raw,Path(target)/'control_phenotypes_uploaded.tsv')
    shutil.copy2(folder/'field_checks.tsv',Path(target)/'field_checks.tsv')
    (Path(target)/'field_checks_settings.json').write_text(json.dumps(record,ensure_ascii=False,indent=2))


def generate_report(root, comparisons, top_n=20):
    root=Path(root);dest=root/'results/09_decision_report'
    import shutil
    (dest/'field_control_summary.tsv').unlink(missing_ok=True)
    (dest/'field_control_report.md').unlink(missing_ok=True)
    old_figures=dest/'figures/field_controls'
    if old_figures.is_dir():shutil.rmtree(old_figures)
    if not (root/'field_checks.tsv').is_file():return ''
    note='候选为模型预测，对照为田间实测。按实际登记年份、地点、密度、性状与量纲匹配，内部数据批次名称可不同。高密度预测超对照仅为待验证候选证据，不是已经实测超产或耐密机制证明。'
    if 'comparison_mode' in comparisons and comparisons.comparison_mode.eq('historical').any():
        note=note.replace('按实际登记年份、地点、密度、性状与量纲匹配','历史基准按地点、密度、性状与量纲匹配；年份只保留来源，不作匹配门槛')
    lines=['## 预测候选与实测耐密对照','',note,'']
    p=comparisons[comparisons.candidate_source=='prediction'].copy() if not comparisons.empty else comparisons
    if p.empty:
        lines+=['没有满足匹配条件的对照比较。请核对候选登记年份、地点、密度和单位；历史天气情景预测不等于未来田间实测。']
        (dest/'field_control_report.md').write_text('\n'.join(lines));return '\n'.join(lines)
    if not p.empty and 'comparison_mode' in p and p.comparison_mode.eq('historical').any():
        lines+=['历史基准比较：允许缺少年份或跨年，仅作探索性参考，不控制年际环境差异，不是同年试验对照或显著性检验。','']
    keys=['batch','year','site','trait','density','offspring_id','check_name','unit']
    if 'check_year' in p:keys+=['check_year']
    summary=p.groupby(keys,dropna=False).agg(prediction=('candidate_value','first'),check_mean=('check_value','mean'),
        check_min=('check_value','min'),check_max=('check_value','max'),check_records=('check_value','size')).reset_index()
    summary['difference']=summary.prediction-summary.check_mean
    summary['difference_percent']=np.where(summary.check_mean!=0,100*summary.difference/summary.check_mean.abs(),np.nan)
    summary['evidence']='predicted candidate versus observed control; descriptive only'
    summary.to_csv(dest/'field_control_summary.tsv',sep='\t',index=False)
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    folder=dest/'figures/field_controls';folder.mkdir(parents=True,exist_ok=True)
    from decision.breeding_objectives import policies,order
    settings=json.loads((root/'selection.json').read_text())
    rules=policies(root,list(summary.trait.unique()),{**settings,'decision_objectives':{k:v for k,v in settings.get('decision_objectives',{}).items() if k in set(summary.trait)}})
    for index,(group,z) in enumerate(summary.groupby(['batch','year','site','trait','density'])):
        candidates=order(z[['offspring_id','prediction']].drop_duplicates(),rules[group[3]]).head(top_n)
        candidates.to_csv(dest/f'field_control_candidates_{index+1:03d}.tsv',sep='\t',index=False)
        suffix='按育种目标' if rules[group[3]]['status']=='ready' else '仅展示：目标未指定'
        controls=z[['check_name','check_mean','check_min','check_max','check_records']+(['check_year'] if 'check_year' in z else [])].drop_duplicates()
        fig,ax=plt.subplots(figsize=(max(8,len(candidates)*.4),5))
        ax.bar(np.arange(len(candidates)),candidates.prediction,color='#4c78a8',label='Candidate prediction')
        for j,(_,c) in enumerate(controls.iterrows()):
            ax.axhline(c.check_mean,color=['#2ca02c','#e15759','#f28e2b','#b07aa1','#555555'][j%5],linestyle='--',linewidth=1.5,
                       label=f'{c.check_name} observed mean (year={c.get("check_year","unknown") or "unknown"}, n={int(c.check_records)})')
        ax.set_xticks(np.arange(len(candidates)),candidates.offspring_id,rotation=65,ha='right',fontsize=7)
        ax.set(ylabel='Original trait scale (no conversion)',title=f'{group[0]} | {group[1]} | {group[2]} | {group[3]}')
        ax.legend(fontsize=7);ax.spines[['top','right']].set_visible(False);fig.tight_layout()
        stem=f'field_controls_{index+1:03d}'
        for ext in ('png','pdf'):fig.savefig(folder/(stem+'.'+ext),dpi=300,bbox_inches='tight')
        plt.close(fig)
        lines+=['',f'### {group[0]} / {group[2]} / {group[3]} · {suffix}','',f'![Predictions versus observed controls](figures/field_controls/{stem}.png)','']
    lines+=['完整差值、比例和实测对照数量见 field_control_summary.tsv。比较按每个品种全部已提供实测记录的均值，不选择最低的对照值。']
    text='\n'.join(lines);(dest/'field_control_report.md').write_text(text);return text
