import json,os,sys,tempfile,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.chat_connection import signature
from decision.chat_requests import snapshot
class Model(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']))
        time.sleep(.6)
        data=json.dumps({'choices':[{'message':{'role':'assistant','content':'普通聊天已完成，页面刷新没有取消请求。'},'finish_reason':'stop'}]}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data)
    def log_message(self,*a):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Model);threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(GS_WEB_AUTH_MODE='local',GS_CONVERSATION_DIR=tmp+'/conversations',GS_KNOWLEDGE_DIR=tmp+'/knowledge')
        config={'base_url':f'http://127.0.0.1:{server.server_port}','model':'test','api_key':'fake'}
        app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=10)
        app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config)
        app.run()
        assert not app.exception, [e.value for e in app.exception]
        app.chat_input[0].set_value('你好，请解释什么是基因组选择。').run()
        assert not app.exception,[e.value for e in app.exception]
        ident=app.session_state['chat_session']
        # Explicitly rerender while the detached request is in flight.
        app.run()
        assert not app.exception,[e.value for e in app.exception]
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            record=snapshot(Path(tmp)/'conversations/chat_v2',ident)
            if record.get('state') in ('finished','failed'):break
            time.sleep(.1)
        assert record.get('state')=='finished',record
        app.run()
        assert not app.exception,[e.value for e in app.exception]
        text='\n'.join(str(m.value) for m in app.markdown)
        assert '页面刷新没有取消请求' in text,text[-3000:]
        app.button(key='mg_toggle_monitor').click().run()
        assert not app.exception,[e.value for e in app.exception]
        assert any('智能体请求' in str(t.label) for t in app.tabs)
        next(n for n in app.number_input if '每轮处理时间预算' in n.label).set_value(660)
        next(b for b in app.button if b.label=='保存请求设置').click().run()
        assert not app.exception,[e.value for e in app.exception]
        assert json.loads((Path(tmp)/'agent_settings.json').read_text())['time_budget_seconds']==660
        # Test HOME uses a unique directory so per-workspace settings are isolated.
        (Path(tmp)/'agent_settings.json').unlink()
        print('PASS: Streamlit AppTest: detached request, rerender, persisted answer, universal monitor and budget settings')
finally:
    server.shutdown();server.server_close()
