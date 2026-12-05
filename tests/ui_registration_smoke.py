"""Run directly: actual Streamlit rendering of registration status and legacy null receipt."""
from pathlib import Path
from streamlit.testing.v1 import AppTest

source=Path(__file__).resolve().parents[1]/'source'
script='''
import sys
from pathlib import Path
from unittest.mock import patch
import streamlit as st
sys.path.insert(0,SOURCE)
from decision.chat_libraries import render_answer
with patch('decision.citation_ui.render_message',side_effect=lambda root,st,message,ident:st.markdown(message['content'])):
    render_answer(Path('/tmp'),st,{'content':'350和150两批已核实','task_status':{'mode':'register','state':'registered','receipt':{'batches':['T','P']}}},'new')
    render_answer(Path('/tmp'),st,{'content':'旧回执保留','task_status':{'mode':'register','state':'not_submitted','receipt':None}},'legacy')
'''.replace('SOURCE',repr(str(source)))
app=AppTest.from_string(script).run()
assert not app.exception,[e.value for e in app.exception]
assert any('登记已核实完成' in str(e.value) for e in app.success)
assert any('登记目标尚未完成' in str(e.value) for e in app.warning)
assert not any('尚未提交分析任务' in str(e.value) for e in app.warning)
print('PASS: 登记成功显示、登记未完成提示和旧 null 回执的实际 Streamlit 渲染')
