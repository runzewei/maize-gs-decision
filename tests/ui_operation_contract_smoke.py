"""Actual chat consent controls for an automatically prepared operation."""
import json,os,sys,tempfile
from pathlib import Path
from unittest.mock import Mock,patch
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path[:0]=[str(SOURCE),str(Path(__file__).parent)]
from streamlit.testing.v1 import AppTest
import test_v382_prediction_options as fixtures
from decision.agent_loop import run
from decision.agent_task import Task
from decision.action_permissions import decision
from decision.chat_followup import request,APPROVE
from decision.chat_runtime import save_state
from decision.chat_connection import signature
f=fixtures.CoordinateDeclarationTests('test_conversation_updates_existing_disk_receipts_and_rechecks');f.setUp()
try:
    question='两批vcf文件都是B73 RefGen v3';args={'batches':[f.train,f.prediction],'coordinate_version':'v3'}
    task=Task(question,f.state,lambda:None,catalog=f.tags)
    response={'tool_calls':[{'id':'call','type':'function','function':{'name':'declare_coordinates','arguments':json.dumps(args)}}]}
    run([],lambda *_:response,Mock(side_effect=AssertionError('must await consent')),lambda:None,task=task,
        authorize=lambda name,values:decision(f.root,f.state,question,name,values),
        ask_user=lambda values:request(f.root,f.state,f.root,question,task,values))
    pending=f.state['pending_followup']
    with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{'GS_WEB_AUTH_MODE':'local','GS_CONVERSATION_DIR':folder+'/conversations','GS_KNOWLEDGE_DIR':folder+'/knowledge','GS_CODE_QUEUE':folder+'/queue'}):
        app=AppTest.from_file(str(SOURCE/'decision/chat_app.py'),default_timeout=15)
        config={'base_url':'http://127.0.0.1:1','model':'fixture','api_key':'fixture'}
        app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config)
        app.run();assert not app.exception,list(app.exception)
        sid=app.session_state['chat_session'];base=Path(folder)/'conversations/chat_v2'
        save_state(base/sid/'state.json',{'_session_id':sid,'pending_followup':pending})
        app.run();assert not app.exception,list(app.exception);assert not app.error,list(app.error)
        with patch('decision.chat_requests.enqueue') as enqueue:
            next(b for b in app.button if b.label==APPROVE).click().run()
            assert not app.exception,list(app.exception)
            assert enqueue.call_args.args[2:4]==(sid,APPROVE+' '+pending['id'])
        assert pending['arguments']==args
        print('PASS: automatic policy confirmation appears in actual chat UI and submits the same pending action ID, without a red failure')
finally:f.doCleanups()
