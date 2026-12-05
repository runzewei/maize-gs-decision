"""Result version labels, recycle/restore and incompatible-scope controls."""
import errno
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch

SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from streamlit.testing.v1 import AppTest
from decision.chat_runtime import save_state
from decision.execution_scope_review import offer,CHOICES
from decision.chat_connection import signature

with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{
    'GS_WEB_AUTH_MODE':'local','GS_CONVERSATION_DIR':temporary+'/conversations',
    'GS_KNOWLEDGE_DIR':temporary+'/knowledge','GS_CODE_QUEUE':temporary+'/code_jobs',
}):
    root=Path(temporary)/'source';shutil.copytree(SOURCE,root,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    app=AppTest.from_file(str(root/'decision/chat_app.py'),default_timeout=20)
    config={'base_url':'http://127.0.0.1:1','model':'fixture','api_key':'fixture'}
    app.session_state['mg_api_config']=config;app.session_state['mg_api_verified']=signature(config)
    app.run()
    assert not app.exception,list(app.exception)
    sid=app.session_state['chat_session'];base=Path(temporary)/'conversations/chat_v2'
    for name,models in [('old-six',['G','GE','GXE','RKHS','GD','DOM']),('new-eight',['G','GE','GXE','RKHS','GD','DOM','GP','FULL'])]:
        folder=root/'runs'/name;folder.mkdir(parents=True)
        selection={'train_batch':'T','prediction_batches':['P'],'traits':['YD_6500'],'model_variants':models}
        (folder/'selection.json').write_text(json.dumps(selection));(folder/'config.json').write_text(json.dumps({'models':models}))
        (folder/'run_version.json').write_text(json.dumps({'session':sid,'run':name,'models':models,'version_id':name}))
        table=folder/'results/08_prediction/predictions/predictions_all.tsv';table.parent.mkdir(parents=True)
        table.write_text('batch\tsite\ttrait\toffspring_id\tmodel\tprediction\nP\tA\tYD_6500\tS1\tG\t1\n')
    state={'_session_id':sid,'files':{},'run':'old-six','runs':['old-six']}
    save_state(base/sid/'state.json',state)
    app.session_state['mg_right_panel']='results';app.run()
    assert not app.exception,list(app.exception)
    options=app.selectbox(key='mg_results_run_'+sid).options
    assert any('配置6模型' in label for label in options),options
    assert any('配置8模型' in label for label in options),options
    app.selectbox(key='mg_results_run_'+sid).select('new-eight').run()
    assert not app.exception,list(app.exception)
    assert json.loads((base/sid/'run_view.json').read_text())['name']=='new-eight'
    assert any('GP' in item.value and 'FULL' in item.value for item in app.caption)
    app.run();assert app.selectbox(key='mg_results_run_'+sid).value=='new-eight'
    save_state(base/sid/'state.json',state);app.run()
    assert app.selectbox(key='mg_results_run_'+sid).value=='new-eight'
    app.session_state['mg_right_panel']='monitor';app.run()
    assert app.selectbox(key='mg_monitor_run_'+sid).value=='new-eight'
    app.session_state['mg_right_panel']='workspace';app.run()
    app.session_state['mg_right_panel']='results';app.run()
    assert app.selectbox(key='mg_results_run_'+sid).value=='new-eight'
    app.selectbox(key='mg_results_run_'+sid).select('old-six').run()
    replace=os.replace
    def fail_selected(source,destination):
        if Path(source)==root/'runs/old-six':raise OSError(errno.EXDEV,'fixture mount failure')
        return replace(source,destination)
    with patch('decision.run_history.os.replace',side_effect=fail_selected):
        app.button(key='trash_run_'+sid+'_old-six').click().run()
    assert not app.exception,list(app.exception)
    assert (root/'runs/old-six').is_dir()
    app.run();assert any('fixture mount failure' in item.value for item in app.error)
    app.button(key='trash_run_'+sid+'_old-six').click().run()
    assert not app.exception,list(app.exception)
    assert not (root/'runs/old-six').exists()
    assert (root/'runs/new-eight').is_dir()
    assert app.selectbox(key='run_trash_'+sid).options
    app.button(key='restore_run_'+sid).click().run()
    assert not app.exception,list(app.exception)
    assert (root/'runs/old-six').is_dir()
    state=json.loads((base/sid/'state.json').read_text());assert state['run']=='old-six'
    offer(root,state,base,{'train':'T','predictions':['P'],'traits':['YD_6500'],
        'requested_stages':['09_decision_report'],'excluded_stages':['08_prediction'],
        'request':'按现有预测结果重新生成报告'})
    save_state(base/sid/'state.json',state);app.run()
    assert not app.exception,list(app.exception)
    buttons={b.label for b in app.button}
    assert set(CHOICES)<=buttons,buttons
    print('PASS: recovered run discovery, persistent selection across stale state/refresh/panels, visible failed action, actual trash/restore, and scope controls')
