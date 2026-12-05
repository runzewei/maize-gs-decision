"""The follow-up controls route valid submissions back to the current request."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
from decision.chat_authorization import enabled
from decision.chat_connection import signature
from decision.chat_followup import APPROVE, DECLINE
from decision.chat_runtime import save_state


with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
    'GS_WEB_AUTH_MODE': 'local', 'GS_CONVERSATION_DIR': folder + '/conversations',
    'GS_KNOWLEDGE_DIR': folder + '/knowledge', 'GS_CODE_QUEUE': folder + '/code_jobs',
}):
    app = AppTest.from_file(str(SOURCE / 'decision/chat_app.py'), default_timeout=15)
    config = {'base_url': 'http://127.0.0.1:1', 'model': 'fixture', 'api_key': 'fixture'}
    app.session_state['mg_api_config'] = config
    app.session_state['mg_api_verified'] = signature(config)
    app.run()
    assert not app.exception, list(app.exception)
    session = app.session_state['chat_session']
    base = Path(folder) / 'conversations/chat_v2'
    assert not enabled(base, session)
    next(button for button in app.sidebar.button if button.label == '授权本会话常用操作').click().run()
    assert not app.exception, list(app.exception)
    assert enabled(base, session)
    next(button for button in app.sidebar.button if button.label == '关闭常用操作授权').click().run()
    assert not app.exception, list(app.exception)
    assert not enabled(base, session)
    state_path = base / session / 'state.json'
    ident = '1' * 32
    save_state(state_path, {'_session_id': session, 'pending_followup': {'id': ident, 'operation': 'analyze'}})
    app.run()
    assert not app.exception, list(app.exception)
    with patch('decision.chat_requests.enqueue') as enqueue:
        for label in (APPROVE, DECLINE):
            next(button for button in app.button if button.label == label).click().run()
            assert not app.exception, list(app.exception)
            assert enqueue.call_args.args[2:4] == (session, label + ' ' + ident)
        save_state(state_path, {'_session_id': session, 'pending_followup': {'id': ident}})
        app.run()
        app.text_input(key='detail_' + ident).set_value('train_350')
        next(button for button in app.button if button.label == '提交并继续').click().run()
        assert not app.exception, list(app.exception)
        assert enqueue.call_args.args[2:4] == (session, '补充信息：' + ident + '：train_350')
    print('PASS: session authorization toggle and one-time approval/skip/clarification controls')
