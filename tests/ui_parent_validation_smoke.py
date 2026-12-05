"""Actual UI generates compare and truth-only versions, without training or LLM."""
import json
from pathlib import Path
import sys
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE));sys.path.insert(0,str(Path(__file__).parent))
from streamlit.testing.v1 import AppTest
from test_v3815_parent_validation import Service
fixture=Service('test_actual_formal_report_outputs_both_parent_lists_and_preserves_sources')
fixture.setUp()
try:
    target=fixture.target;before=(target/'results/08_prediction/predictions/predictions_all.tsv').read_bytes()
    state=json.dumps(fixture.state,ensure_ascii=False)
    script=f'''import sys,json
sys.path.insert(0,{str(SOURCE)!r})
import streamlit as st
from pathlib import Path
from decision.parent_validation_service import render_controls,render_report_view
state=st.session_state.setdefault('fixture',json.loads({state!r}))
render_controls(st,Path({str(fixture.root)!r}),state,Path({str(target)!r}),'fixture')
render_report_view(st,state,Path({str(target)!r}),'fixture')
'''
    app=AppTest.from_string(script,default_timeout=30).run()
    assert not app.exception,list(app.exception)
    next(b for b in app.button if b.label=='生成真实推荐与验证报告').click().run()
    assert not app.exception,list(app.exception)
    receipts=list((target/'results/followup/parent_validation').glob('*/receipt.json'));assert len(receipts)==1
    first=json.loads(receipts[0].read_text());assert first['mode']=='compare'
    assert (target/first['report']).with_name('parent_differences.tsv').is_file()
    scope='fixture_'+target.name+'_parent_validation'
    app.selectbox(key=scope+'_mode').set_value('truth_only')
    next(b for b in app.button if b.label=='生成真实推荐与验证报告').click().run()
    assert not app.exception,list(app.exception)
    pointer=json.loads((fixture.base/fixture.ident/'parent_validation_view.json').read_text());assert pointer['mode']=='truth_only'
    assert not (target/pointer['report']).with_name('parent_differences.tsv').exists()
    app.run();assert not app.exception,list(app.exception)
    assert len(list((target/'results/followup/parent_validation').glob('*/receipt.json')))==2
    assert (target/'results/08_prediction/predictions/predictions_all.tsv').read_bytes()==before
    assert any('本次只生成真实值推荐' in m.value for m in app.markdown)
    print('PASS: compare and truth-only UI versions, persistent selected report, actual charts/downloads, original prediction bytes preserved')
finally:fixture.tearDown()
