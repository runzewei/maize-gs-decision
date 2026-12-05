"""Actual settings persistence and typo/follow-up form, with zero remote calls."""
import json,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
SOURCE=Path(__file__).resolve().parents[1]/'source';sys.path.insert(0,str(SOURCE));sys.path.insert(0,str(Path(__file__).parent))
from streamlit.testing.v1 import AppTest
from test_v3816_question_recovery import Selection
fixture=Selection('test_actual_followup_corrects_filename_and_resumes_same_goal');fixture.setUp()
try:
    from decision.chat_runtime import turn
    def persist(value):
        (fixture.base/fixture.ident/'state.json').write_text(json.dumps(value))
    with patch('decision.chat_runtime._chat_request',side_effect=AssertionError('typo must ask before model')):
        answer,trace=turn(fixture.root,fixture.state,fixture.base,'请只检查刚上传的trian.vcf，暂不登记或运行分析。',{},[],persist)
    assert 'train.vcf' in answer
    state=json.dumps(fixture.state)
    script=f'''import sys,json
sys.path.insert(0,{str(SOURCE)!r})
import streamlit as st
from pathlib import Path
from decision.request_monitor import render
state=st.session_state.setdefault('state',json.loads({state!r}))
render(st,Path({str(fixture.root)!r}),Path({str(fixture.base)!r}),state,{fixture.ident!r})
st.info(state['pending_followup']['reason'])
st.write(state['pending_followup']['question'])
st.text_input('补充信息',key='correction')
'''
    app=AppTest.from_string(script,default_timeout=15).run();assert not app.exception,list(app.exception)
    next(n for n in app.number_input if n.label.startswith('每轮处理时间预算')).set_value(900)
    next(n for n in app.number_input if n.label.startswith('单次模型接口')).set_value(240)
    next(n for n in app.number_input if n.label.startswith('单次生成token')).set_value(4096)
    next(b for b in app.button if b.label=='保存请求设置').click().run();assert not app.exception,list(app.exception)
    saved=json.loads((fixture.root/'conversations').parent.joinpath('agent_settings.json').read_text())
    assert saved['time_budget_seconds']==900 and saved['model_timeout_seconds']==240 and saved['model_max_output_tokens']==4096
    app.run();assert not app.exception,list(app.exception)
    assert next(n for n in app.number_input if n.label.startswith('单次模型接口')).value==240
    assert not app.error,list(app.error)
    assert any('trian.vcf' in i.value for i in app.info)
    print('PASS: independent request/model/token settings persist across reruns; filename mismatch shown as information with current-session choices, no red error')
finally:fixture.tearDown()
