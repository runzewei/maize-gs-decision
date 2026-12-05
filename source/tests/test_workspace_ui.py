"""Execute Streamlit widgets with AppTest; no external API or pipeline processes."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from streamlit.testing.v1 import AppTest
from tests.test_workspace import COHORTS,ROOT


class WorkbenchUI(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory()
        self.root=Path(self.directory.name)
        (self.root/'home').mkdir()
        (self.root/'config').mkdir()
        (self.root/'config/traits.json').write_bytes((ROOT/'config/traits.json').read_bytes())
        self.environment=patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(self.root/'home/conversations'),
                                               'GS_KNOWLEDGE_DIR':str(self.root/'home/knowledge')})
        self.environment.start()

    def tearDown(self):
        self.environment.stop()
        self.directory.cleanup()

    def test_goal_review_single_launch_and_refresh(self):
        script=f'''
from pathlib import Path
import streamlit as st
from decision.workspace_ui import render_workspace
from decision.conversations import new_session
root=Path({str(self.root)!r})
if 'test_session' not in st.session_state:
    st.session_state['test_session']=new_session(root,'planner')
def navigate(page): st.session_state['navigation']=page
render_workspace(root,st,lambda zh,en:zh,None,st.session_state['test_session'],'zh',navigate)
'''
        with patch('decision.workspace_ui.inventory',return_value=COHORTS):
            app=AppTest.from_string(script,default_timeout=20).run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.chat_input),1)
            app.multiselect(key='workspace_predictions').set_value(['pred']).run()
            app.chat_input[0].set_value('预测6500密度的产量，推荐前10名').run()
            self.assertFalse(app.exception)
            self.assertFalse(app.button(key='workspace_start').disabled)
            self.assertFalse(any('批准并继续' in button.label or '填入下方' in button.label for button in app.button))
            def launch(root,target,*args,**kwargs):
                target.mkdir(parents=True,exist_ok=True)
                return 123
            with patch('decision.workspace.launch',side_effect=launch) as launched:
                app.button(key='workspace_start').click().run()
                self.assertFalse(app.exception)
                app.run()
                self.assertTrue(app.button(key='workspace_start').disabled)
                self.assertEqual(launched.call_count,1)
            app.button(key='workspace_progress').click().run()
            self.assertEqual(app.session_state['navigation'],'任务监控')

    def test_library_totals_and_published_legacy_list_render(self):
        baseline=self.root/'knowledge/vector_db/build_manifest.json'
        baseline.parent.mkdir(parents=True)
        baseline.write_text(json.dumps({'indexed_documents':2,'indexed_chunks':10,
                                       'documents':{'one.pdf':{'sha256':'a'*64},'two.pdf':{'sha256':'b'*64}}}))
        script=f'''
from pathlib import Path
import streamlit as st
from decision.library_ui import render_library_panel
render_library_panel(Path({str(self.root)!r}),st,lambda zh,en:zh)
'''
        app=AppTest.from_string(script,default_timeout=20).run()
        self.assertFalse(app.exception)
        self.assertEqual(app.metric[0].value,'2')
        self.assertEqual(app.dataframe[0].value.iloc[0]['总文献 / Total'],2)
        self.assertEqual(app.dataframe[0].value.iloc[0]['原有文献 / Bundled'],2)

    def test_actual_app_defaults_to_workbench_and_expert_is_opt_in(self):
        with patch('decision.workspace_ui.inventory',return_value=COHORTS):
            app=AppTest.from_file(str(ROOT/'decision/app.py'),default_timeout=60).run()
            self.assertFalse(app.exception)
            app.radio(key='workspace_page').set_value('运行设置').run()
            self.assertFalse(app.exception)
            self.assertFalse(app.toggle(key='expert_setup_mode').value)
            self.assertEqual(len(app.chat_input),1)
            self.assertTrue(any('workspace_train'==select.key for select in app.selectbox))
            self.assertFalse(any(select.key=='run_from_stage' for select in app.selectbox))


if __name__=='__main__':
    unittest.main()
