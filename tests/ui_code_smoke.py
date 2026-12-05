"""AppTest against a completed, verified code-job fixture and a tool-calling model."""
import hashlib,json,os,sys,tempfile,threading,time,uuid
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.chat_connection import signature
from decision.code_common import artifacts,write
from decision.chat_requests import snapshot

def call(name,args):return {'role':'assistant','content':None,'tool_calls':[{'id':uuid.uuid4().hex,'type':'function','function':{'name':name,'arguments':json.dumps(args)}}]}
job=uuid.uuid4().hex
class Model(BaseHTTPRequestHandler):
    count=0
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']));Model.count+=1
        message=call('plan_task',{'mode':'code','goal':'预览真实绘图产物','steps':['读取已完成脚本产物','解释图表']}) if Model.count==1 else call('code_status',{'job_id':job}) if Model.count==2 else {'role':'assistant','content':'图表已生成，统计表和脚本可下载。测试图使用模拟数据。'}
        data=json.dumps({'choices':[{'message':message,'finish_reason':'stop'}]}).encode()
        self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data)
    def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Model);threading.Thread(target=server.serve_forever,daemon=True).start()
try:
    with tempfile.TemporaryDirectory() as tmp:
        base=Path(tmp);os.environ.update(GS_WEB_AUTH_MODE='local',GS_CONVERSATION_DIR=tmp+'/conversations',GS_KNOWLEDGE_DIR=tmp+'/knowledge',GS_CODE_QUEUE=tmp+'/code_jobs')
        config={'base_url':f'http://127.0.0.1:{server.server_port}','model':'test','api_key':'fake'}
        app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=15)
        app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config);app.run()
        assert not app.exception,[e.value for e in app.exception]
        ident=app.session_state['chat_session'];folder=base/'code_jobs'/job;output=folder/'output';output.mkdir(parents=True)
        import matplotlib;matplotlib.use('Agg');import matplotlib.pyplot as plt
        plt.bar(['A','B'],[10,12]);plt.axhline(11,color='red',linestyle='--');plt.savefig(output/'对照图.png');plt.close()
        (output/'均值.tsv').write_text('check\tmean\tn\nC\t11\t2\n')
        (folder/'code').mkdir();(folder/'code/script.py').write_text('# fixture script\n')
        write(folder/'request.json',{'id':job,'session_id':ident,'language':'python','title':'模拟数据对照图','inputs':[],'script_sha256':hashlib.sha256((folder/'code/script.py').read_bytes()).hexdigest(),'expected_outputs':['对照图.png','均值.tsv']})
        write(folder/'status.json',{'state':'completed','exit_code':0,'artifacts':artifacts(output)})
        app.chat_input[0].set_value('请根据结果绘制柱形图').run()
        until=time.monotonic()+15
        while time.monotonic()<until:
            record=snapshot(base/'conversations/chat_v2',ident)
            if record.get('state') in ('finished','failed','paused'):break
            time.sleep(.1)
        assert record.get('state')=='finished',(record,json.loads((base/'conversations/chat_v2'/ident/'requests'/record['id']/'result.json').read_text()))
        app.run();assert not app.exception,[e.value for e in app.exception]
        text='\n'.join(str(m.value) for m in app.markdown)
        assert '图表已生成' in text,text[-1000:]
        labels=[b.label for b in app.get('download_button')]
        assert '下载 对照图.png' in labels,labels
        assert '下载 均值.tsv' in labels,labels
        assert len(app.get('imgs'))+len(app.get('image'))>0,'No image preview rendered'
        app.button(key='mg_toggle_monitor').click().run();assert not app.exception,[e.value for e in app.exception]
        assert '自定义脚本' in [t.label for t in app.tabs]
        print('PASS: tool execution receipt, persisted code job, inline plot/table download and universal script monitor')
finally:server.shutdown();server.server_close()
