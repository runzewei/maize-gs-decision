"""Regression: stable session identity across old/new Streamlit reruns and workers."""
import json,os,sys,tempfile,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.chat_connection import signature
from decision.chat_requests import snapshot
from decision.conversations import _locked,_write,get_session,save_session,rename_session,list_sessions
from decision.chat_navigation import PICKER,queue_prompt
import streamlit
A='a'*32;B='b'*32
release_b=threading.Event();started_b=threading.Event()
class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        text=json.dumps(body,ensure_ascii=False)
        is_b='测试后台乙' in text
        if is_b:
            started_b.set();release_b.wait(20)
        data=json.dumps({'choices':[{'message':{'role':'assistant','content':'乙会话专属回答' if is_b else '甲会话专属回答'},'finish_reason':'stop'}]},ensure_ascii=False).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass

def check(app):
    assert not app.exception,[e.value for e in app.exception]

def submit(app,text):
    # Streamlit 1.49 AppTest cannot serialize file-enabled chat inputs. Use the
    # actual session-scoped shortcut path into the same production enqueue code.
    if tuple(map(int,streamlit.__version__.split('.')[:2]))<(1,50):
        queue_prompt(app.session_state,app.session_state['chat_session'],text);app.run()
    else:app.chat_input[0].set_value(text).run()
    check(app)

def rendered(app):return '\n'.join(str(m.value) for m in app.markdown)
def finished(base,ident):
    deadline=time.monotonic()+20
    while time.monotonic()<deadline:
        record=snapshot(base,ident)
        if record.get('state') in ('finished','failed'):
            assert record['state']=='finished',record
            return
        time.sleep(.1)
    raise AssertionError('Background request did not finish: '+str(record))
server=ThreadingHTTPServer(('127.0.0.1',0),Model)
threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(GS_WEB_AUTH_MODE='local',GS_CONVERSATION_DIR=tmp+'/conversations',GS_KNOWLEDGE_DIR=tmp+'/knowledge',GS_CODE_QUEUE=tmp+'/queue')
        base=Path(tmp)/'conversations/chat_v2'
        history=[{'role':role,'content':f'旧记录 {i} {role}'} for i in range(30) for role in ('user','assistant')]
        with _locked(SOURCE,'chat_v2') as path:
            _write(path,[{'id':B,'title':'最近的乙会话','messages':[{'role':'user','content':'乙会话起始'}]},
                         {'id':A,'title':'之前的甲会话','messages':history}])
        config={'base_url':f'http://127.0.0.1:{server.server_port}','model':'test','api_key':'fixture'}
        def new_app():
            app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=20)
            app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config)
            return app
        app=new_app().run();check(app)
        assert app.session_state['chat_session']==B
        app.selectbox(key=PICKER).select(A).run();check(app)
        save_session(SOURCE,'chat_v2',A,history+[{'role':'user','content':'甲会话继续提问','request_id':'1'*32}])
        app.run();check(app)
        assert app.session_state['chat_session']==A
        assert app.selectbox(key=PICKER).value==A
        assert list_sessions(SOURCE,'chat_v2')[0]['id']==A
        assert get_session(SOURCE,'chat_v2',A)['title']=='之前的甲会话'
        # Exercise actual rename form and its widget-label change on rerender.
        next(w for w in app.text_input if w.label=='会话名称').set_value('自定义甲会话')
        next(w for w in app.button if w.label=='保存会话名称').click().run();check(app)
        assert app.session_state['chat_session']==A
        assert get_session(SOURCE,'chat_v2',A)['title']=='自定义甲会话'
        # An additional conversation elsewhere cannot steal this browser's focus.
        from decision.dataset_dialogue import fresh_session
        c=fresh_session(SOURCE)
        app.run();check(app)
        assert app.session_state['chat_session']==A
        # Browser refresh restores the validated ID in the URL; other tabs stay independent.
        refreshed=new_app();refreshed.query_params['chat']=A;refreshed.run();check(refreshed)
        assert refreshed.session_state['chat_session']==A
        other=new_app();other.query_params['chat']=B;other.run();check(other)
        assert other.session_state['chat_session']==B
        # Start B, navigate to A, then submit A while B still runs.
        app.selectbox(key=PICKER).select(B).run();check(app)
        submit(app,'你好，测试后台乙，介绍一下基因组选择。')
        assert started_b.wait(10)
        app.selectbox(key=PICKER).select(A).run();check(app)
        submit(app,'你好，测试后台甲，解释一下育种。')
        finished(base,A)
        app.run();check(app)
        assert app.session_state['chat_session']==A
        assert '甲会话专属回答' in rendered(app)
        release_b.set();finished(base,B)
        app.run();check(app)
        assert app.session_state['chat_session']==A
        assert app.selectbox(key=PICKER).value==A
        assert '乙会话专属回答' not in rendered(app)
        assert any('有新回复' in x and '乙会话' in x for x in app.selectbox(key=PICKER).options),app.selectbox(key=PICKER).options
        app.selectbox(key=PICKER).select(B).run();check(app)
        assert '乙会话专属回答' in rendered(app)
        assert '甲会话专属回答' not in rendered(app)
        assert not any('有新回复' in x and '乙会话' in x for x in app.selectbox(key=PICKER).options)
        assert get_session(SOURCE,'chat_v2',A)['title']=='自定义甲会话'
        # Explicit archive and restore are navigation actions, with file data intact.
        attachment=base/B/'attachment.keep';attachment.write_text('preserved')
        app.button(key='mg_archive_session').click().run();check(app)
        assert app.session_state['chat_session']!=B
        app.button(key='mg_restore_session').click().run();check(app)
        assert app.session_state['chat_session']==B
        assert attachment.read_text()=='preserved'
        next(w for w in app.button if w.label=='＋ 开启新对话').click().run();check(app)
        assert app.session_state['chat_session'] not in (A,B,c)
        assert other.session_state['chat_session']==B
        print('PASS: actual app navigation, recency, rename, query restore, two browser states, concurrent detached replies, unread badge, archive/restore, new session')
        # Streamlit cleans unrendered widget state: business identity must survive it.
        script='''\nimport streamlit as st\nfrom decision.chat_navigation import render_picker\nrows=[{'id':'a','title':'甲','messages':[]},{'id':'b','title':'乙','messages':[]}]\nif st.checkbox('显示列表',value=True):render_picker(st,st.session_state,rows)\nst.write(st.session_state.get('chat_session'))\n'''
        mini=AppTest.from_string(script).run();check(mini)
        mini.selectbox(key=PICKER).select('b').run();check(mini)
        mini.checkbox[0].uncheck().run();check(mini)
        assert mini.session_state['chat_session']=='b'
        mini.checkbox[0].check().run();check(mini)
        assert mini.selectbox(key=PICKER).value=='b'
        print('PASS: hidden widget cleanup retains browser-local active conversation')
finally:
    release_b.set();server.shutdown();server.server_close()
