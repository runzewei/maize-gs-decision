"""Exercise both model-option buttons in the Streamlit chat workbench."""
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

SOURCE = Path(__file__).resolve().parents[1] / 'source'
sys.path.insert(0, str(SOURCE))
from decision.analysis_options import CONFIRM, SUPPLEMENT
from decision.chat_connection import signature
from decision.chat_runtime import save_state


with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
    'GS_WEB_AUTH_MODE': 'local', 'GS_CONVERSATION_DIR': folder + '/conversations',
    'GS_KNOWLEDGE_DIR': folder + '/knowledge', 'GS_CODE_QUEUE': folder + '/code_jobs',
}):
    app = AppTest.from_file(str(SOURCE/'decision/chat_app.py'), default_timeout=15)
    config = {'base_url': 'http://127.0.0.1:1', 'model': 'fixture', 'api_key': 'fixture'}
    app.session_state['mg_api_config'] = config
    app.session_state['mg_api_verified'] = signature(config)
    app.run()
    assert not app.exception, list(app.exception)
    session = app.session_state['chat_session']
    state_path = Path(folder) / 'conversations/chat_v2' / session / 'state.json'
    offer = '1' * 32
    save_state(state_path, {'_session_id': session, 'pending_model_selection': {'id': offer, 'offer': {'scope': {'models': ['G']}}}})
    app.run()
    assert not app.exception, list(app.exception)
    with patch('decision.chat_requests.enqueue') as submit:
        for action in (CONFIRM, SUPPLEMENT):
            next(button for button in app.button if button.label == action).click().run()
            assert not app.exception, list(app.exception)
            assert submit.call_args.args[2:4] == (session, action + ' ' + offer), submit.call_args
    print('PASS: both workbench buttons send the current proposal ID to the request worker')
