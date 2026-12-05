"""Arbitrary data and execution scopes have usable UI controls."""
import io
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision import data_assets, chat_authorization
from decision.chat_runtime import save_state
from decision.chat_files import store_upload

with tempfile.TemporaryDirectory() as temporary, patch.dict(os.environ,{
    'GS_WEB_AUTH_MODE':'local','GS_CONVERSATION_DIR':temporary+'/conversations',
    'GS_KNOWLEDGE_DIR':temporary+'/knowledge','GS_CODE_QUEUE':temporary+'/code_jobs',
}):
    app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=15)
    app.run();assert not app.exception,list(app.exception)
    sid=app.session_state['chat_session'];base=Path(temporary)/'conversations/chat_v2'
    for scope in ('code','environment','download'):
        app.checkbox(key='scope_'+scope+'_'+sid).check().run()
        assert not app.exception,list(app.exception)
        assert chat_authorization.scopes(base,sid)[scope]
    state={'_session_id':sid,'files':{}}
    stream=io.BytesIO(b'h5 unknown contents');stream.name='rna.h5'
    ident=store_upload(stream,base,sid,state)
    row=data_assets.save(SOURCE,state,base,{'name':'RNA raw','file':ident,'role':'RNA-seq','usage':'store_only',
                        'metadata':{'condition':'low N'},'tags':['not analyzed']})['data_asset']
    save_state(base/sid/'state.json',state)
    app.session_state['mg_right_panel']='workspace';app.run()
    assert not app.exception,list(app.exception)
    assert any('RNA raw' in label for label in app.selectbox(key='mg_data_asset_'+sid).options)
    assert any(button.label=='下载此数据版本' for button in app.get('download_button'))
    print('PASS: script/environment/download scopes and arbitrary stored data versions visible in workspace')
