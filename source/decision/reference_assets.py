"""Read-only, versioned reference resources from configured project locations."""
import gzip,json,os
from pathlib import Path
from pipeline.reference import VERSIONS,paths


def _safe(root,value):
    if not value:return None
    path=Path(str(value)).expanduser()
    path=path if path.is_absolute() else Path(root)/path
    base=(Path(root)/'00_input/reference').resolve()
    # Configured resources outside the reference tree are deliberately not exposed
    # as general host inputs. Their location is diagnosed, not silently copied.
    try:
        if not path.resolve().is_relative_to(base) or base==Path(root).resolve():return None
        if any(p.is_symlink() for p in [path,*path.parents] if p!=base.parent):return None
        return path.resolve()
    except (OSError,RuntimeError):return None


def _configs(root,target=None):
    records=[]
    if target:
        from decision.chat_files import file_index
        index=file_index(target)
        for name in ('results/08_prediction/features/config_used.json','selection.json','results/08_prediction/explanation/gene_annotation/annotation_status.json'):
            path=index.get(name)
            if path:
                try:
                    data=json.loads(path.read_text(encoding='utf8'))
                    if isinstance(data,dict):records.append((name,data))
                except (ValueError,OSError):pass
    path=Path(root)/'pipeline/scripts/08_prediction/config/config.json'
    try:
        value=json.loads(path.read_text(encoding='utf8'))
        if isinstance(value,dict):records.append(('project_prediction_config',value))
    except (ValueError,OSError):pass
    return records


def _entries(root,target=None):
    entries={};notes=[];configs=_configs(root,target)
    for version in VERSIONS:
        for kind,path in paths(Path(root),version).items():
            entries[version+':'+kind]={'resource_id':version+':'+kind,'version':version,'kind':kind,'path':_safe(root,path),'source':'pipeline.reference.paths'}
    selected_versions=[]
    for source,data in configs:
        version=data.get('coordinate_version') or data.get('reference_version')
        if version in VERSIONS and source!='project_prediction_config':selected_versions.append(version)
        if version not in VERSIONS:continue
        annotation=data.get('annotation') if isinstance(data.get('annotation'),dict) else {}
        for kind in ('gff3','gene2go','gene2kegg','kegg_names'):
            value=data.get(kind) if source.endswith('annotation_status.json') else annotation.get(kind)
            if not value:continue
            path=_safe(root,value)
            if path is None:notes.append({'source':source,'kind':kind,'reason':'配置路径不在受支持参考目录内或存在符号链接；未开放主机任意路径'});continue
            rid=version+':'+kind
            # Fixed defaults, project config, run config and exact status resources
            # are listed separately rather than silently overriding one another.
            rid+=':'+('used' if source.endswith('annotation_status.json') else 'configured')
            if rid in entries:continue
            entries[rid]={'resource_id':rid,'version':version,'kind':kind,'path':path,'source':source}
    # Explicit environment references follow the same version labels as the
    # project config; avoid pretending their assembly was inspected from bytes.
    project=next((v for s,v in configs if s=='project_prediction_config'),{})
    version=project.get('coordinate_version') or project.get('reference_version')
    if version in VERSIONS:
        for key,kind in (('GS_GFF3','gff3'),('GS_GENE2GO','gene2go'),('GS_GENE2KEGG','gene2kegg'),('GS_KEGG_NAMES','kegg_names')):
            if os.getenv(key):
                path=_safe(root,os.getenv(key));rid=version+':'+kind+':environment'
                entries[rid]={'resource_id':rid,'version':version,'kind':kind,'path':path,'source':key}
                if path is None:notes.append({'source':key,'reason':'环境配置路径未进入参考目录白名单'})
    return entries,notes,list(dict.fromkeys(selected_versions))


def catalog(root,target=None,version=None):
    if version is not None and version not in VERSIONS:raise ValueError('参考版本请用v3、v4或v5')
    entries,notes,selected=_entries(root,target);rows=[]
    for entry in entries.values():
        if version and entry['version']!=version:continue
        p=entry['path'];exists=bool(p and p.is_file());size=p.stat().st_size if exists else 0
        rows.append({k:v for k,v in entry.items() if k!='path'}|{'path':str(p.relative_to(Path(root).resolve())) if p else None,
            'exists':exists,'bytes':size,'available':exists and size>0,'version_basis':'配置声明；不是由文件名推断或坐标转换'})
    return {'resources':rows,'run_declared_versions':selected,'notices':notes,
        'note':'FASTA、GFF3和GO/KEGG映射是不同资源。已有富集结果可直接读取；重新注释须核对运行坐标与注释版本。先检查本地资源，不因模型未读取就重新下载。'}


def resolve(root,resource_id,target=None):
    entry=_entries(root,target)[0].get(resource_id)
    if not entry or entry['path'] is None or not entry['path'].is_file() or entry['path'].stat().st_size==0:raise ValueError('参考资源不存在、为空或未在白名单；先读取reference_catalog的实际resource_id')
    return entry['path'],{k:v for k,v in entry.items() if k!='path'}


def preview(root,resource_id,target=None,offset=0,limit=10):
    offset=int(offset);limit=min(100,max(1,int(limit)))
    if not 0<=offset<=1000000:raise ValueError('offset须在0至1000000之间')
    p,meta=resolve(root,resource_id,target)
    opener=gzip.open if p.suffix.lower()=='.gz' else open
    lines=[];oversized=False
    with opener(p,'rt',encoding='utf-8-sig',errors='replace') as handle:
        for i in range(offset+limit+1):
            line=handle.readline(16001)
            if not line:break
            if i>=offset:lines.append(line)
            if len(line)>16000 and not line.endswith('\n'):
                oversized=True;break
    text=''.join(lines[:limit]);return {**meta,'text':text[:16000],'text_truncated':len(text)>16000 or oversized,'bytes':p.stat().st_size,
        'offset':offset,'next_offset':offset+min(len(lines),limit),'more':len(lines)>limit or oversized,
        'note':'原文件不变；超长行仅提供前缀，需用脚本按列/区域读取，不据此前缀推断文件为空。' if oversized else '分页读取原资源。'}
