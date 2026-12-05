"""Actual results-panel review: preview, edit bounds, confirm, immutable report."""
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE));sys.path.insert(0,str(Path(__file__).parent))
from streamlit.testing.v1 import AppTest
from test_v3818_control_dependency import predictions,controls,strategies,TRAITS

with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ,{'GS_CONVERSATION_DIR':tmp+'/conversations'}):
    root=Path(tmp);target=root/'runs/current';target.mkdir(parents=True);session='1'*32
    settings={'train_batch':'T','prediction_batches':['P'],'traits':TRAITS}
    (target/'selection.json').write_text(json.dumps(settings));(target/'run_version.json').write_text(json.dumps({'session':session,'run':target.name}))
    pred=target/'results/08_prediction/predictions';pred.mkdir(parents=True)
    predictions().to_csv(pred/'predictions_all.tsv',sep='\t',index=False);original=(pred/'predictions_all.tsv').read_bytes()
    selected=target/'results/08_prediction/selection';selected.mkdir();strategies().to_csv(selected/'cv_selected_strategy.tsv',sep='\t',index=False)
    controls().to_csv(target/'field_checks.tsv',sep='\t',index=False)
    script=f'''import streamlit as st
from pathlib import Path
from decision.control_breeding_service import render_controls
state=st.session_state.setdefault('state',{{'_session_id':{session!r},'run':'current','files':{{}}}})
render_controls(st,Path({str(root)!r}),state,Path({str(target)!r}),'fixture')
'''
    app=AppTest.from_string(script,default_timeout=25).run();assert not app.exception,list(app.exception)
    for t,unit in zip(TRAITS,['kg/mu','cm','cm']):app.text_input(key='ck_fixture_current_'+t+'unit').set_value(unit)
    app.checkbox(key='ck_fixture_current_scale').check().run();assert not app.exception,list(app.exception)
    assert len(app.dataframe)==1
    for widget in app.number_input:
        if widget.label=='PH_6500合理下限':widget.set_value(200.)
        if widget.label=='PH_6500合理上限':widget.set_value(260.)
        if widget.label=='EH_6500合理下限':widget.set_value(70.)
        if widget.label=='EH_6500合理上限':widget.set_value(100.)
    next(b for b in app.button if b.label=='确认规则并生成对照联合报告').click().run()
    assert not app.exception,list(app.exception)
    assert not list(target.glob('results/followup/reports/control_*/receipt.json'))
    next(c for c in app.checkbox if c.label.startswith('确认以上CK选择')).check()
    next(b for b in app.button if b.label=='确认规则并生成对照联合报告').click().run();assert not app.exception,list(app.exception)
    records=list(target.glob('results/followup/reports/control_*/receipt.json'));assert len(records)==1
    result=json.loads(records[0].read_text());assert result['candidate_rows']==3,result
    assert (pred/'predictions_all.tsv').read_bytes()==original
    app.run();assert not app.exception,list(app.exception)
    print('PASS: real control preview, editable bounds, explicit review, 3 eligible candidates, immutable report and inputs')
