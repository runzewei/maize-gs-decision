"""Actual chat UI, detached worker, local model and selected-run evidence preload."""
import json,os,shutil,sys,tempfile,threading,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path[:0]=[str(SOURCE),str(Path(__file__).parent)]
from streamlit.testing.v1 import AppTest
from decision.chat_connection import signature
from decision.chat_runtime import save_state
from decision.chat_requests import snapshot
from test_v3820_result_access import Fixture,QUESTION,PREFIX
seen=[]
class Model(BaseHTTPRequestHandler):
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));seen.append(body)
  data=json.dumps({'choices':[{'message':{'role':'assistant','content':'现成的流程没有接入基因注释与富集分析。'},'finish_reason':'stop'}]},ensure_ascii=False).encode()
  self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(data)
 def log_message(self,*args):pass
server=ThreadingHTTPServer(('127.0.0.1',0),Model);threading.Thread(target=server.serve_forever,daemon=True).start()
try:
 with tempfile.TemporaryDirectory() as tmp:
  root=Path(tmp)/'source';shutil.copytree(SOURCE,root,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
  os.environ.update(GS_WEB_AUTH_MODE='local',GS_CONVERSATION_DIR=tmp+'/conversations',GS_KNOWLEDGE_DIR=tmp+'/knowledge',GS_CODE_QUEUE=tmp+'/queue')
  config={'base_url':f'http://127.0.0.1:{server.server_port}','model':'fixture','api_key':'fixture'}
  app=AppTest.from_file(str(root/'decision/chat_app.py'),default_timeout=20)
  app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config);app.run();assert not app.exception,list(app.exception)
  sid=app.session_state['chat_session'];base=Path(tmp)/'conversations/chat_v2'
  # Reuse only the synthetic table builder; this is not the user's biology.
  fixture=Fixture('runTest');fixture.root=root;fixture.target=root/'runs/run1';fixture.target.mkdir(parents=True)
  fixture.write('selection.json',json.dumps({'train_batch':'T','prediction_batches':['P'],'traits':['YD_6500'],'models':['G','FULL'],'coordinate_version':'v3'}))
  fixture.write('run_version.json',json.dumps({'run':'run1','session':sid,'created_at':'2026-12-02T00:00:00+00:00','models':['G','FULL']}))
  fixture.results();reference=fixture.reference();original=reference.read_bytes()
  save_state(base/sid/'state.json',{'_session_id':sid,'files':{},'run':'run1','runs':['run1']});app.run();assert not app.exception,list(app.exception)
  app.chat_input[0].set_value(QUESTION).run();assert not app.exception,list(app.exception)
  deadline=time.monotonic()+20
  while time.monotonic()<deadline:
   record=snapshot(base,sid)
   if record.get('state') in ('finished','failed'):break
   time.sleep(.1)
  assert record.get('state')=='finished',record
  assert len(seen)==1,seen
  text=json.dumps(seen[0]['messages'],ensure_ascii=False)
  assert 'global_gene' in text and 'local_gene' in text and 'v3:gff3' in text
  assert '09_annotate_genes.py' in text
  app.run();assert not app.exception,list(app.exception)
  output='\n'.join(str(m.value) for m in app.markdown)
  assert 'global_gene' in output and 'local_gene' in output and '纠正' in output,output[-2000:]
  assert reference.read_bytes()==original
  assert app.session_state['chat_session']==sid
  print('PASS: exact user question, actual Streamlit UI -> detached worker -> selected-run gene/GO/KEGG preload plus local v3 reference -> one local model response -> false global absence corrected from real fixture tables; no training or reference edits')
finally:server.shutdown();server.server_close()
