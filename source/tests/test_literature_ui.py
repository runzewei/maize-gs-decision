from contextlib import ExitStack
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from streamlit.testing.v1 import AppTest
from tests import test_expert_controls as expert_helpers
from tests import test_literature_search as search_helpers

ROOT=Path(__file__).resolve().parents[1]

class LiteratureUI(unittest.TestCase):
    def test_search_panel_calls_service_and_keeps_results_across_rerun(self):
        with TemporaryDirectory() as tmp:
            result={'query':'maize','records':[search_helpers.OnlineSearch().row()],'searched_at':'2026-11-08','status':{'pubmed':{'status':'ok','count':1}}}
            script=f'''from pathlib import Path
import streamlit as st
from decision.online_ui import render
render(Path({tmp!r}),st,lambda zh,en:zh)
'''
            with patch('decision.online_ui.discover',return_value=result) as discover:
                app=AppTest.from_string(script).run();self.assertFalse(app.exception)
                app.button(key='online_search').click().run();self.assertFalse(app.exception)
                discover.assert_called_once();self.assertIn('Maize density study',str(app))
                app.run();self.assertFalse(app.exception);self.assertEqual(discover.call_count,1)
    def test_real_chat_stream_then_reload_keeps_clickable_citations(self):
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);expert_helpers.ExpertControls().workspace(root)
            stack.enter_context(patch.dict('os.environ',{'GS_CONVERSATION_DIR':str(root/'chats'),'GS_KNOWLEDGE_DIR':str(root/'managed'),'GS_WEB_AUTH_MODE':'local','GS_LLM_API_KEY':'test','GS_LLM_MODEL':'test'}))
            row={**search_helpers.OnlineSearch().row(),'source':'paper.pdf','section':'Page 1'}
            result={'mode':'rag_llm','query':'q','evidence':[row],'messages':[]}
            stack.enter_context(patch('decision.knowledge.prepare_answer',return_value=result))
            stack.enter_context(patch('decision.llm_stream.stream_chat',side_effect=lambda *args:iter(['A supported claim [P1].'])))
            code=(ROOT/'decision/app.py').read_text().replace('ROOT = Path(__file__).resolve().parents[1]',f'ROOT = Path({str(root)!r})')
            app=AppTest.from_string(code,default_timeout=20);app.session_state['workspace_page']='知识问答';app.run();self.assertFalse(app.exception)
            app.chat_input[0].set_value('解释基因组选择').run();self.assertFalse(app.exception)
            self.assertTrue(any('#cite-' in e.value for e in app.markdown))
            self.assertTrue(any('大模型知识补充' in e.value for e in app.markdown))
            app.chat_input[0].set_value('请再解释一下').run();self.assertFalse(app.exception)
            self.assertGreaterEqual(sum('#cite-' in e.value for e in app.markdown),2)
            app.run();self.assertFalse(app.exception)
            messages=json.loads((root/'chats/knowledge.json').read_text())[0]['messages']
            self.assertTrue(messages[-1]['evidence'][0]['text']);self.assertTrue(messages[-1]['citation_id'])
            self.assertNotIn('api_key',json.dumps(messages))

if __name__=='__main__':unittest.main()
