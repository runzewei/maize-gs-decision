"""Actual report form submission, no provider or scientific job required."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE));sys.path.insert(0,str(Path(__file__).parent))
from streamlit.testing.v1 import AppTest
from test_v3814_breeding import prediction,metrics

with tempfile.TemporaryDirectory() as temporary,patch.dict(os.environ,{'GS_CONVERSATION_DIR':temporary+'/conversations'}):
    root=Path(temporary);target=root/'runs/report-current';target.mkdir(parents=True)
    ident='1'*32
    settings={'train_batch':'T','prediction_batches':['P'],'traits':['YD_6500','PH_6500','EH_6500'],'selection_trait':'YD_6500'}
    (target/'selection.json').write_text(json.dumps(settings));(target/'run_version.json').write_text(json.dumps({'session':ident,'run':target.name}))
    dest=target/'results/08_prediction';(dest/'predictions').mkdir(parents=True);(dest/'evaluation').mkdir()
    prediction().to_csv(dest/'predictions/predictions_all.tsv',sep='\t',index=False);metrics().to_csv(dest/'evaluation/metrics.tsv',sep='\t',index=False)
    original=dest/'predictions/predictions_all.tsv';before=original.read_bytes()
    script=f'''import sys
sys.path.insert(0,{str(SOURCE)!r})
import streamlit as st
from pathlib import Path
from decision.chat_run_report import render
state=st.session_state.setdefault('fixture',{{'_session_id':{ident!r},'run':'report-current','runs':['report-current'],'files':{{}}}})
render(st,Path({str(root)!r}),state,'fixture')
'''
    app=AppTest.from_string(script,default_timeout=20).run()
    assert not app.exception,list(app.exception)
    next(b for b in app.button if b.label=='生成新版报告，保留原结果').click().run()
    assert not app.exception,list(app.exception)
    reports=list((target/'results/followup/reports').glob('breeding_*/receipt.json'))
    assert len(reports)==1
    first=json.loads(reports[0].read_text());assert first['objective_status']['PH_6500']=='needs_target_range'
    app.checkbox(key='fixture_report-current_PH_6500range').check()
    app.number_input(key='fixture_report-current_PH_6500low').set_value(210.)
    app.number_input(key='fixture_report-current_PH_6500high').set_value(270.)
    app.text_input(key='fixture_report-current_PH_6500unit').set_value('cm')
    app.text_input(key='fixture_report-current_EH_6500unit').set_value('cm')
    app.checkbox(key='fixture_report-current_same_height_units').check()
    next(b for b in app.button if b.label=='生成新版报告，保留原结果').click().run()
    assert not app.exception,list(app.exception)
    reports=list((target/'results/followup/reports').glob('breeding_*/receipt.json'));assert len(reports)==2
    app.run();assert not app.exception,list(app.exception)
    pointer=json.loads((root/'conversations/chat_v2'/ident/'report_views.json').read_text())['report-current']
    assert pointer['objective_status']['PH_6500']=='ready'
    assert original.read_bytes()==before
    assert any('新版育种决策报告' in m.value for m in app.markdown)
    print('PASS: explicit report UI generated two independent versions, kept prediction bytes and persisted selected report across rerun')
