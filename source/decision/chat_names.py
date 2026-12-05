"""Human-readable task labels and collision-free export names."""
import datetime
import json
import os
from pathlib import Path
import re

FILES={
 'pedigree_audit':'亲本与样本核对报告','candidate_rankings':'候选材料_亲本关系修订排名',
 'revision_sources':'报告修订_来源与校验','receipt':'操作回执',
 'chat_methods':'材料与方法_运行配置','decision_report':'育种决策报告','selection':'数据与性状选择',
 'reviewed_plan':'分析计划','ui_job':'任务启动记录','task_fingerprint':'任务配置校验','trait_dictionary':'性状说明',
 'launcher':'任务运行日志','job_exit':'任务结束记录','job_process':'任务进程记录',
 'train_cv_metrics':'训练交叉验证_模型指标','external_prediction_metrics':'外部预测_评价指标',
 'cv_selected_strategy':'各性状_已选模型','best_crosses':'候选材料_预测排名','training_status':'模型训练记录',
 'auxiliary_coverage':'低密度辅助表型_覆盖情况','trait_result_status':'各性状_结果状态',
 'filter_summary':'标记质控统计','marker_qc_overview':'标记质控概览',
 'Marker_Density.SNP_density_1Mb':'SNP密度图_每1Mb','source_manifest':'结果来源记录',
 'field_control_summary':'田间对照_比较结果','field_control_report':'田间对照_分析报告',
 'missingness_by_site_trait':'各地点各性状_缺失统计','imputation_summary':'表型填补统计',
 'snp_heritability_by_site_trait':'各地点各性状_SNP遗传力','snp_heritability_heatmap':'SNP遗传力热图',
 'gwas_summary_by_site_trait_model':'各地点各性状_GWAS汇总','run_manifest_all':'GWAS执行记录',
 'environment_file_audit':'环境文件核对','factor_descriptive_statistics':'气象变量描述统计',
 'batch_metric_summary':'各批次_基因型统计','PCA_group_summary':'群体结构_分组统计',
 'parent_report':'亲本分析报告','parent_summary':'亲本分析汇总','parent_combinations':'亲本组合',
}
FOLDERS={'followup':'后续核对与修订','audits':'核对报告','reports':'报告版本','results':'分析结果','figures':'图片','tables':'表格','logs':'日志','evaluation':'模型评价',
 'selection':'候选选择','predictions':'预测值','models':'模型','explanation':'模型解释',
 'common_filtered':'共同标记质控','cmplot_snp_density':'SNP密度图',
 '01_genotype_qc':'基因型质控','02_genotype_statistics':'基因型统计','03_population_pca':'群体结构',
 '04_phenotype_qc':'表型质控','05_environment_qc':'环境质控','06_heritability':'遗传力',
 '07_gwas':'GWAS关联分析','08_prediction':'基因组预测','09_decision_report':'育种决策报告'}
TRAITS={'YD':'产量','PH':'株高','EH':'穗位高','HWG':'百粒重','ED':'穗粗','EL':'穗长',
 'FL':'结实长','RNPE':'穗行数','KPR':'行粒数'}


def load(path):
    try:
        value=json.loads(Path(path).read_text())
        return value if isinstance(value,dict) else {}
    except (OSError,ValueError):
        return {}


def safe_name(text):
    text=re.sub(r'[\\/:*?"<>|\x00-\x1f]','_',str(text)).strip(' ._') or '结果'
    while len(text.encode('utf8'))>180:
        text=text[:-1]
    return text


def trait_name(value):
    match=re.fullmatch(r'([A-Za-z]+)_(\d+)',str(value))
    return f'{TRAITS.get(match[1],match[1])}（{match[2]}）' if match else str(value)


def batch_name(value):
    value=re.sub(r'^s[0-9a-f]{8,32}_','',str(value))
    match=re.fullmatch(r'(train|test|predict|validation)_(\d+)(?:_\d+)?',value)
    if match:
        return {'train':'训练集','test':'预测集','predict':'预测集','validation':'验证集'}[match[1]]+match[2]
    return clean(value)


def clean(value):
    value=re.sub(r's[0-9a-f]{8,32}_','',str(value))
    value=re.sub(r'(?<![A-Za-z0-9])[0-9a-f]{8,64}(?![A-Za-z0-9])','',value)
    value=value.replace('_to_',' → ')
    for key,label in FOLDERS.items():
        if value==key:return label
    value=re.sub(r'(?<![A-Za-z])([A-Z]+_\d+)(?!\d)',lambda m:trait_name(m[1]),value)
    return re.sub(r'[_\s]+',' ',value).strip(' -_') or '分析任务'


def metadata(folder):
    from decision.run_paths import launcher_directory,output_directory
    owner=launcher_directory(folder)
    output=output_directory(owner)
    merged={**load(owner/'reviewed_plan.json'),**load(output/'selection.json')}
    return merged,owner


def task_label(folder):
    folder=Path(folder)
    data,owner=metadata(folder)
    train=data.get('train_batch');predictions=data.get('prediction_batches') or []
    if train:
        title=batch_name(train)
        if predictions:title+=' → '+'、'.join(batch_name(v) for v in predictions)
    else:
        title=clean(folder.name)
    traits=data.get('traits') or []
    if traits:title+=' · '+'、'.join(trait_name(v) for v in traits)
    try:
        stamp=(owner/'ui_job.json').stat().st_mtime
        title+=' · '+datetime.datetime.fromtimestamp(stamp).strftime('%m-%d %H:%M')
    except OSError:
        pass
    return title


def task_labels(root,names,custom_folder=None):
    result={}
    for name in names:
        custom=load(custom_folder/(name+'.json')).get('label') if custom_folder else None
        result[name]=clean(custom) if isinstance(custom,str) and custom.strip() else task_label(Path(root)/'runs'/name)
    groups={}
    for name in sorted(names):groups.setdefault(result[name],[]).append(name)
    for label,members in groups.items():
        if len(members)>1:
            for number,name in enumerate(members,1):result[name]=f'{label} · 第{number}次'
    return result


def file_name(relative):
    path=Path(relative)
    return safe_name(FILES.get(path.stem,clean(path.stem)))+path.suffix


def export_names(paths):
    result={};used=set()
    for relative in sorted(paths):
        proposed=file_name(relative)
        if proposed.casefold() in used:
            stage=next((FOLDERS[p] for p in Path(relative).parts if re.match(r'^\d\d_',p)), '结果')
            proposed=safe_name(stage+'_'+Path(proposed).stem)+Path(proposed).suffix
        number=2
        stem=Path(proposed).stem;suffix=Path(proposed).suffix
        while proposed.casefold() in used:
            proposed=safe_name(stem+f'_第{number}份')+suffix
            number+=1
        result[relative]=proposed;used.add(proposed.casefold())
    return result


def readable_methods(folder,text):
    data,_=metadata(folder)
    text=text.replace(Path(folder).name,task_label(folder))
    for batch in [data.get('train_batch'),*(data.get('prediction_batches') or [])]:
        if batch:text=text.replace(batch,batch_name(batch))
    for key,label in {'population_structure':'群体结构','genotype_statistics':'基因型统计',
                      'heritability':'遗传力','gwas':'GWAS关联分析','prediction':'基因组预测'}.items():
        text=text.replace(key,label)
    return text


def download_content(folder,path):
    if Path(path).name=='chat_methods.md':
        return readable_methods(folder,Path(path).read_text(encoding='utf8')).encode('utf8')
    return Path(path).read_bytes()


def answer_text(root,text):
    """Use task titles in prose and preserve executable fenced code verbatim."""
    runs=Path(root)/'runs'
    if not runs.is_dir():return text
    names=[p.name for p in runs.iterdir() if p.is_dir() and not p.is_symlink() and p.name in text]
    labels=task_labels(root,names)
    parts=re.split(r'(```[\s\S]*?```)',text)
    for i in range(0,len(parts),2):
        for name in sorted(names,key=len,reverse=True):parts[i]=parts[i].replace(name,labels[name])
    return ''.join(parts)
