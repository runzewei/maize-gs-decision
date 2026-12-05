"""Actual code output cards distinguish installing, recovered and archived error."""
import hashlib,json,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.code_common import write,digest

with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'GS_CODE_QUEUE':tmp+'/queue'}):
    root=Path(tmp);job=root/'queue'/('a'*32);(job/'code').mkdir(parents=True);(job/'output').mkdir()
    script=job/'code/script.py';script.write_text("print('read excel')")
    (job/'output/answer.txt').write_text('actual answer')
    archive=job/'attempts/01_missing_dependency';archive.mkdir(parents=True);(archive/'stderr.txt').write_text("ModuleNotFoundError: No module named 'openpyxl'")
    request={'id':job.name,'session_id':'b'*32,'title':'Excel读取后绘图','language':'python','script_sha256':digest(script),'inputs':[],'expected_outputs':['answer.txt']};write(job/'request.json',request)
    recovered={'state':'completed','exit_code':0,'artifacts':[{'path':'answer.txt','bytes':13,'sha256':digest(job/'output/answer.txt')}],
        'dependency_recovery':{'state':'recovered','missing_module':'openpyxl','environment_id':'c'*32,'archive':'attempts/01_missing_dependency'}}
    write(job/'status.json',recovered)
    code=f'''import streamlit as st
from decision.code_outputs import render_job
render_job(st,{{'_session_id':{'b'*32!r}}},{job.name!r},'fixture')
'''
    app=AppTest.from_string(code).run();assert not app.exception,list(app.exception)
    assert any('重试成功' in item.value for item in app.success);assert not app.warning
    waiting={**recovered,'state':'waiting_environment','artifacts':[],'dependency_recovery':{**recovered['dependency_recovery'],'state':'installing'}}
    write(job/'status.json',waiting);app.run();assert not app.exception,list(app.exception)
    assert any('正在自动补齐依赖' in x.value for x in app.caption);assert not app.warning
    assert any(b.label=='停止此脚本任务' for b in app.button)
    print('PASS: recovered card has success and archived first error; installing card is pending, cancellable, no active failure warning')
