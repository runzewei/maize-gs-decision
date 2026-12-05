"""Coordinate-aware scalar SNP priors, independent of input file format."""
import csv,gzip,re
from pathlib import Path


def prior_permission(config, selection=None):
    info=selection or config
    if info.get('analysis_mode')=='chip':
        version=info.get('coordinate_version') if str(info.get('coordinate_evidence','')).strip() else None
    else:version=info.get('reference_version','v3')
    if not version or version not in ('v3','v4','v5'):return False,'坐标版本未声明，无法关联先验位点'
    prior_version=config.get('prior_reference_version','v3')
    if version!=prior_version:return False,f'先验版本{prior_version}与数据坐标{version}不同'
    return True,'同版本双等位SNP权重按位点及无序等位基因对匹配；不依赖FASTA REF标签'


def prior_resource(config,root):
    key='prior_weights' if config.get('prior_weights') else 'prior_variants'
    value=config.get(key)
    if not value:return {'available':False,'reason':'原配置没有先验文件路径','kind':key}
    path=Path(str(value).replace('{root}',str(root)))
    if not path.is_absolute():path=Path(root)/path
    if not path.is_file() or path.stat().st_size==0:return {'available':False,'reason':'原配置的先验文件缺失或为空','kind':key,'file':str(path)}
    opener=gzip.open if path.suffix=='.gz' else open
    try:
        with opener(path,'rt',encoding='utf-8-sig',newline='') as f:
            first=f.readline();f.seek(0);header=next(csv.reader(f,delimiter='\t' if '\t' in first else ','),[])
        needed={'marker','weight'} if key=='prior_weights' else {'CHROM','POS','REF','ALT'}
        if not needed<=set(header):return {'available':False,'reason':'先验表缺少实际计算所需列：'+str(sorted(needed-set(header))),'kind':key,'file':str(path)}
    except (OSError,UnicodeError) as error:return {'available':False,'reason':'无法读取已配置的先验表：'+type(error).__name__,'kind':key,'file':str(path)}
    return {'available':True,'reason':'检测到原配置的先验文件，可直接复用','kind':key,'file':str(path),'columns':header}


def configure_priors(config, selection=None, root=None):
    allowed,reason=prior_permission(config,selection)
    resource=prior_resource(config,root) if root is not None else None
    if allowed and resource is not None and not resource['available']:allowed=False;reason=resource['reason']
    config['prior_policy']={'eligible':allowed,'reason':reason,'reference_version':config.get('prior_reference_version','v3'),
                            'allele_matching':'same coordinate + unordered allele pair; no complement or liftover'}
    if resource:config['prior_policy']['resource']=resource
    if not allowed:
        required=set((selection or {}).get('model_variants',[]))
        if required&{'GP','FULL'}:raise ValueError('请求的先验模型不可运行：'+reason)
        config['prior_weights']=None;config['prior_variants']=None
        config['models']=[m for m in config['models'] if m not in ('GP','FULL')]
    return config


def marker_key(value):
    fields=str(value).strip().split(':')
    if len(fields)!=4:raise ValueError('先验marker须为CHROM:POS:REF:ALT')
    chrom,pos,ref,alt=fields
    chrom=re.sub(r'^chr','',chrom,flags=re.I)
    if chrom.isdigit():chrom=str(int(chrom))
    if not pos.isdigit() or int(pos)<=0:raise ValueError('先验坐标必须为正整数')
    ref,alt=ref.upper(),alt.upper()
    if not ref or not alt or ref==alt:raise ValueError('先验须有两个不同的等位基因')
    a,b=sorted((ref,alt))
    return f'{chrom}:{int(pos)}:{a}:{b}'


def scalar_weights(markers, records, default=1.):
    """Accept REF/ALT swaps for unsigned SNP weights, never allele complements."""
    keys=[marker_key(m) for m in markers]
    if len(set(keys))!=len(keys):raise ValueError('共同SNP有重复的等价位点')
    mapping={}
    for marker,weight in records:
        key=marker_key(marker)
        if key in mapping and mapping[key]!=weight:raise ValueError('同一先验位点的权重冲突')
        mapping[key]=weight
    unknown=set(mapping)-set(keys)
    return [mapping.get(k,default) for k in keys],unknown,set(mapping)&set(keys)
