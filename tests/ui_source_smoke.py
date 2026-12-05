"""AppTest: asking for an existing script yields its download, not old plots."""
import hashlib,json,os,sys,tempfile,threading,time,uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.chat_connection import signature
from decision.code_common import artifacts,write
from decision.chat_requests import snapshot

job=uuid.uuid4().hex
def call(name,args):return {'role':'assistant','content':None,'tool_calls':[{'id':uuid.uuid4().hex,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
class Model(BaseHTTPRequestHandler):
    count=0
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']));Model.count+=1
        if Model.count==1:message=call('list_code_jobs',{})
        elif Model.count==2:message=call('code_status',{'job_id':job})
        elif Model.count==3:message=call('read_code_script',{'job_id':job})
        else:message={'role':'assistant','content':'已提供当时保存的原始脚本文件，可直接下载。'}
        data=json.dumps({'choices':[{'message':message,'finish_reason':'stop'}]}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Model);threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);os.environ.update(GS_WEB_AUTH_MODE='local',GS_CONVERSATION_DIR=tmp+'/conversations',GS_KNOWLEDGE_DIR=tmp+'/knowledge',GS_CODE_QUEUE=tmp+'/code_jobs')
        config={'base_url':f'http://127.0.0.1:{server.server_port}','model':'test','api_key':'fake'}
        app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=15)
        app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config);app.run()
        assert not app.exception,[e.value for e in app.exception]
        ident=app.session_state['chat_session'];folder=root/'code_jobs'/job;(folder/'code').mkdir(parents=True);output=folder/'output';output.mkdir()
        original='# 原始运行脚本，必须原样交付\r\nprint("fixture")\r\n'.encode()
        (folder/'code/script.py').write_bytes(original)
        import matplotlib;matplotlib.use('Agg');import matplotlib.pyplot as plt
        plt.plot([1,2,3],[2,1,4]);plt.savefig(output/'old_plot.png');plt.close()
        write(folder/'request.json',{'id':job,'session_id':ident,'language':'python','title':'原始对照绘图','created_epoch':time.time(),
              'inputs':[],'script_sha256':hashlib.sha256(original).hexdigest(),'expected_outputs':['old_plot.png']})
        write(folder/'status.json',{'state':'completed','exit_code':0,'artifacts':artifacts(output)})
        app.chat_input[0].set_value('可以提供你生成的自定义脚本文件吗').run()
        until=time.monotonic()+15
        while time.monotonic()<until:
            record=snapshot(root/'conversations/chat_v2',ident)
            if record.get('state') in ('finished','failed','paused'):break
            time.sleep(.1)
        assert record.get('state')=='finished',record
        app.run();assert not app.exception,[e.value for e in app.exception]
        labels=[b.label for b in app.get('download_button')]
        assert '下载原始脚本 原始对照绘图.py' in labels,labels
        assert not any('old_plot' in label for label in labels),labels
        assert len(app.get('imgs'))+len(app.get('image'))==0,'Source retrieval replayed an old image'
        text='\n'.join(str(m.value) for m in app.markdown)
        assert '原始脚本文件' in text,text[-2000:]
        assert len(list((root/'code_jobs').glob('*/request.json')))==1,'Source retrieval created a new execution job'
        assert (folder/'code/script.py').read_bytes()==original
        print('PASS: exact source request -> original script download, delivered status, no old image replay, no new execution')
finally:server.shutdown();server.server_close()
