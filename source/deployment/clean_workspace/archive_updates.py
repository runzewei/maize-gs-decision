"""Move historical update kits to one archive; never delete code, data or backups."""
from datetime import datetime
import json
from pathlib import Path

DIRECTORIES={'chip-mode-update','controls-multitrait-fix','expert-controls-fix','hapmap-upload-compat-fix',
 'input-compatibility-fix','knowledge-update','knowledge-update-r2','literature-search-fix','parent-evidence-update-v2',
 'parent-evidence-update-v3','parent-validation-update','payload','phenotype-missing-update','vcf-upload-compat-fix',
 'weather-batch-update','workbench-ux-update','workflow-traits-fix'}
FILES={'apply_chip_update.py','apply_parent_update.py','apply_traits_update.py','bootstrap.py','update_manifest.json'}


def archive(root,apply=False):
    root=Path(root).resolve()
    if not all((root/n).exists() for n in ('source','compose.yaml','dev-data','dev-home')):raise ValueError('请指定原 maizegs-development 工作区')
    names=sorted(p.name for p in root.iterdir() if not p.is_symlink() and
        (p.name in DIRECTORIES or p.name in FILES or (p.is_file() and p.name.startswith('maizegs-') and p.suffix=='.zip')))
    print(('将归档：' if apply else '仅预览，可归档：')+'\n'+'\n'.join(names))
    if not apply or not names:return names
    from deployment.clean_workspace.manager import compose
    config=json.loads(compose(root,'config','--format','json',capture=True))
    mounts=[Path(v['source']).resolve() for service in config.get('services',{}).values() for v in service.get('volumes',[]) if v.get('type')=='bind']
    for name in names:
        candidate=(root/name).resolve()
        if any(candidate.is_relative_to(p) or p.is_relative_to(candidate) for p in mounts):raise ValueError('归档项目被compose挂载，停止归档：'+name)
    dest=root/'archive'/('updates-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'));dest.mkdir(parents=True)
    moved=[]
    try:
        for name in names:(root/name).rename(dest/name);moved.append(name)
        (dest/'archive_manifest.json').write_text(json.dumps({'files':names,'original_directory':str(root)},ensure_ascii=False,indent=2))
    except Exception:
        for name in reversed(moved):(dest/name).rename(root/name)
        raise
    print('PASS: 已移动到 '+str(dest)+'；没有删除文件。')
    return names
