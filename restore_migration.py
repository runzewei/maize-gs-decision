#!/usr/bin/env python3
"""Restore exported data on a different host and regenerate host-specific settings."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'source'))
from deployment.clean_workspace.manager import dotenv,write_json,source_resource_links

if not (ROOT/'MIGRATION.json').is_file():raise SystemExit('请在导出的迁移目录运行此脚本')
ROOT.chmod(0o700)
if (ROOT/'maizegs-runtime.tar').is_file():
    subprocess.run(['docker','image','load','--input',str(ROOT/'maizegs-runtime.tar')],check=True)
values=dotenv(ROOT/'.env')
values.update(GS_UID=str(os.getuid()),GS_GID=str(os.getgid()),COMPOSE_PROJECT_NAME='maizegs-'+hashlib.sha256(str(ROOT).encode()).hexdigest()[:10])
path=ROOT/'.env'
lines=[key+"='"+str(value).replace("'","\\'")+"'" for key,value in values.items()]
path.write_text('\n'.join(lines)+'\n');path.chmod(0o600)
for relative in ['dev-home/code_jobs','dev-home/vector_db','dev-home/conversations','dev-home/knowledge','dev-data/00_input','dev-data/runs','dev-data/results','dev-data/inbox','backups']:
    (ROOT/relative).mkdir(parents=True,exist_ok=True)
source_resource_links(ROOT)
write_json(ROOT/'.maizegs-workspace.json',{'schema':1,'restored':True,'image':values.get('GS_IMAGE')})
print('迁移数据已恢复。启动命令为 python3 manage.py start')
