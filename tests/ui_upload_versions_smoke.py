"""The workspace gives repeated, identical uploads distinct visible versions."""
import io
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.chat_files import store_upload
from decision.chat_runtime import save_state

with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {
    'GS_WEB_AUTH_MODE':'local','GS_CONVERSATION_DIR':directory+'/conversations',
    'GS_KNOWLEDGE_DIR':directory+'/knowledge','GS_CODE_QUEUE':directory+'/code_jobs',
}):
    app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=15)
    app.run();assert not app.exception,list(app.exception)
    sid=app.session_state['chat_session']
    base=Path(directory)/'conversations/chat_v2'
    state={'_session_id':sid,'files':{}}
    ids=[]
    for _ in range(2):
        upload=io.BytesIO(b'same original data');upload.name='genotype.hmp.txt'
        ids.append(store_upload(upload,base,sid,state))
    save_state(base/sid/'state.json',state)
    app.session_state['mg_right_panel']='workspace'
    app.run();assert not app.exception,list(app.exception)
    selector=app.selectbox(key='mg_ws_file_'+sid)
    assert len(selector.options)==2 and len(set(selector.options))==2,selector.options
    assert all('版本' in label for label in selector.options)
    selector.select(ids[1]).run()
    assert not app.exception,list(app.exception)
    assert any(ids[1] in item.value for item in app.caption)
    print('PASS: identical uploads have separate visible versions and selectable original files')
