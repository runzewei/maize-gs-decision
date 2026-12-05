"""Conversation identity, scoped controls and metadata compatibility regressions."""
import copy
import datetime
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock,patch
from decision import chat_navigation as nav
from decision.conversations import _locked,_read,_write,get_session,list_sessions,save_session,rename_session,recent_sessions

A='a'*32;B='b'*32;C='c'*32

def rows():return [dict(id=B,title='newer',messages=[]),dict(id=A,title='older',messages=[])]


class Navigation(unittest.TestCase):
    def test_option_reordering_and_title_change_preserve_active_id(self):
        state={nav.ACTIVE:A};data=rows();self.assertEqual(nav.resolve(state,data),A)
        data.reverse();data[0]['title']='new title'
        self.assertEqual(nav.resolve(state,data),A)
    def test_widget_default_cannot_change_active_without_user_callback(self):
        state={nav.ACTIVE:A,nav.PICKER:B};self.assertEqual(nav.resolve(state,rows()),A)
        nav.select(state);self.assertEqual(state[nav.ACTIVE],B)
    def test_only_missing_conversation_selects_fallback(self):
        state={nav.ACTIVE:A};self.assertEqual(nav.resolve(state,rows()),A)
        self.assertEqual(nav.resolve(state,[rows()[0]]),B)
    def test_empty_list_never_uses_invalid_index(self):
        with self.assertRaisesRegex(ValueError,'没有可用会话'):nav.resolve({},[])
    def test_manual_change_clears_unsent_shortcut_without_touching_requests(self):
        state={nav.ACTIVE:A,'jobs':{A:['queued']}};nav.queue_prompt(state,A,'confirmed action');nav.activate(state,B)
        self.assertNotIn('mg_prompt',state);self.assertEqual(state['jobs'],{A:['queued']})
    def test_prompt_delivery_is_bound_to_origin_conversation(self):
        state={nav.ACTIVE:A};nav.queue_prompt(state,A,'原任务确认');self.assertIsNone(nav.take_prompt(state,B))
        nav.queue_prompt(state,A,'原任务确认');self.assertEqual(nav.take_prompt(state,A),'原任务确认');self.assertIsNone(nav.take_prompt(state,A))
    def test_unbound_legacy_shortcut_is_not_sent_into_another_session(self):
        self.assertIsNone(nav.take_prompt({'mg_prompt':'old unbound command'},B))
    def test_new_answer_badge_does_not_change_selection_and_clears_when_opened(self):
        state={nav.ACTIVE:A};data=rows();nav.labels(state,data,A)
        data[0]['messages']=[dict(role='assistant',content='B answer',request_id='1'*32)]
        self.assertIn('有新回复',nav.labels(state,data,A)[B]);self.assertEqual(state[nav.ACTIVE],A)
        self.assertNotIn('有新回复',nav.labels(state,data,B)[B])
    def test_existing_history_not_misreported_as_new_reply(self):
        state={};data=rows();data[0]['messages']=[dict(role='assistant',content='old answer')]
        self.assertNotIn('有新回复',nav.labels(state,data,A)[B])
    def test_new_reply_not_marked_read_while_settings_are_visible(self):
        state={};data=rows();nav.labels(state,data,A);data[1]['messages']=[dict(role='assistant',content='A new')]
        self.assertIn('有新回复',nav.labels(state,data,None)[A])
    def test_duplicate_names_still_distinguishable_by_id(self):
        data=rows();data[0]['title']=data[1]['title']='same';labels=nav.labels({},data,A)
        self.assertNotEqual(labels[A],labels[B]);self.assertIn(A[:8],labels[A])
    def test_query_restores_valid_session_when_browser_state_lost(self):
        state={};query={'chat':A,'other':'keep'};st=Mock()
        self.assertEqual(nav.render_picker(st,state,rows(),query=query),A)
        self.assertEqual(st.selectbox.call_args.kwargs['index'],1);self.assertEqual(query['other'],'keep')
    def test_query_does_not_override_manual_choice_or_reference_foreign_session(self):
        state={nav.ACTIVE:B};query={'chat':A};nav.render_picker(Mock(),state,rows(),query=query)
        self.assertEqual(state[nav.ACTIVE],B);self.assertEqual(query['chat'],B)
        query={'chat':C};self.assertEqual(nav.render_picker(Mock(),{},rows(),query=query),B)
    def test_stale_fragment_must_not_refresh_new_session(self):
        state={nav.ACTIVE:B};self.assertFalse(nav.is_current(state,A));self.assertTrue(nav.is_current(state,B))
    def test_temporary_widget_can_be_deleted_without_losing_active(self):
        state={nav.ACTIVE:A,nav.PICKER:A};state.pop(nav.PICKER)
        self.assertEqual(nav.render_picker(Mock(),state,rows()),A)
    def test_history_notification_revision_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'history.json';self.assertIsNone(nav.history_revision(path))
            path.write_text('[]');before=nav.history_revision(path)
            self.assertEqual(before,nav.history_revision(path));self.assertEqual(path.read_text(),'[]')
            path.write_text('[{}]');self.assertNotEqual(before,nav.history_revision(path))


class Histories(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.env=patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(self.root/'conversations')});self.env.start();self.addCleanup(self.env.stop)
        self.data=rows()
        with _locked(self.root,'chat_v2') as path:_write(path,self.data)
    def test_legacy_read_preserves_record_order_without_fabricated_dates(self):
        with _locked(self.root,'chat_v2') as path:before=path.read_bytes()
        self.assertEqual([r['id'] for r in list_sessions(self.root,'chat_v2')],[B,A])
        with _locked(self.root,'chat_v2') as path:self.assertEqual(path.read_bytes(),before)
        self.assertNotIn('created_at',get_session(self.root,'chat_v2',A))
    def test_old_session_promoted_on_question_and_not_on_background_answer(self):
        save_session(self.root,'chat_v2',A,[dict(role='user',content='A Q',request_id='1'*32)])
        a=get_session(self.root,'chat_v2',A);first=a['last_user_activity_at'];self.assertEqual(list_sessions(self.root,'chat_v2')[0]['id'],A)
        save_session(self.root,'chat_v2',B,[dict(role='user',content='B Q',request_id='2'*32)])
        self.assertEqual(list_sessions(self.root,'chat_v2')[0]['id'],B)
        save_session(self.root,'chat_v2',A,a['messages']+[dict(role='assistant',content='A late answer',request_id='1'*32)])
        self.assertEqual(get_session(self.root,'chat_v2',A)['last_user_activity_at'],first)
        self.assertEqual(list_sessions(self.root,'chat_v2')[0]['id'],B)
    def test_legacy_background_answer_does_not_promote_when_history_window_rolls(self):
        h=[dict(role=r,content=f'{i} {r}') for i in range(30) for r in ('user','assistant')]
        save_session(self.root,'chat_v2',A,h+[dict(role='user',content='last legacy question')])
        a=get_session(self.root,'chat_v2',A)
        save_session(self.root,'chat_v2',A,a['messages']+[dict(role='assistant',content='late legacy answer')])
        self.assertEqual(get_session(self.root,'chat_v2',A)['last_user_activity_at'],a['last_user_activity_at'])
    def test_automatic_continuation_and_same_request_id_do_not_promote(self):
        save_session(self.root,'chat_v2',A,[dict(role='user',content='Q',request_id='1'*32)])
        a=get_session(self.root,'chat_v2',A);t=a['last_user_activity_at']
        save_session(self.root,'chat_v2',A,a['messages']+[dict(role='assistant',content='retry answer',request_id='3'*32)])
        self.assertEqual(get_session(self.root,'chat_v2',A)['last_user_activity_at'],t)
    def test_title_remains_stable_after_history_window_rolls(self):
        h=[dict(role=r,content=f'{i} {r}') for i in range(30) for r in ('user','assistant')]
        save_session(self.root,'chat_v2',A,h)
        save_session(self.root,'chat_v2',A,h+[dict(role='user',content='followup',request_id='1'*32)])
        row=get_session(self.root,'chat_v2',A);self.assertEqual(row['title'],'older');self.assertEqual(len(row['messages']),60)
    def test_new_title_generated_once_from_first_question(self):
        from decision.dataset_dialogue import fresh_session
        ident=fresh_session(self.root);save_session(self.root,'chat_v2',ident,[dict(role='user',content='first question')])
        save_session(self.root,'chat_v2',ident,[dict(role='user',content='later question')])
        self.assertEqual(get_session(self.root,'chat_v2',ident)['title'],'first question')
    def test_rename_survives_background_save_and_retains_all_ids(self):
        history=get_session(self.root,'chat_v2',A)['messages'];rename_session(self.root,'chat_v2',A,'2023训练与2024评价')
        save_session(self.root,'chat_v2',A,history+[dict(role='assistant',content='late answer')])
        row=get_session(self.root,'chat_v2',A);self.assertEqual(row['title'],'2023训练与2024评价');self.assertEqual(row['id'],A)
        self.assertEqual({r['id'] for r in list_sessions(self.root,'chat_v2')},{A,B})
    def test_user_named_placeholder_not_overwritten(self):
        rename_session(self.root,'chat_v2',A,'新会话');save_session(self.root,'chat_v2',A,[dict(role='user',content='question')])
        self.assertEqual(get_session(self.root,'chat_v2',A)['title'],'新会话')
    def test_rename_only_changes_title_metadata(self):
        before=get_session(self.root,'chat_v2',A);rename_session(self.root,'chat_v2',A,'  renamed  ');after=get_session(self.root,'chat_v2',A)
        self.assertEqual(after['messages'],before['messages']);self.assertEqual(after['title'],'renamed');self.assertNotIn('last_user_activity_at',after)
    def test_rename_validation_and_absent_id(self):
        for title in ['','   ','bad\nname','a'*81]:
            with self.assertRaises(ValueError):rename_session(self.root,'chat_v2',A,title)
        with self.assertRaises(ValueError):rename_session(self.root,'chat_v2',C,'name')
    def test_archive_restore_retain_title_and_attachment_bytes(self):
        from decision.chat_sessions import archive_session,restore_session
        folder=self.root/'conversations/chat_v2'/A/'files';folder.mkdir(parents=True);file=folder/'input.txt';file.write_text('original')
        rename_session(self.root,'chat_v2',A,'named');self.assertEqual(archive_session(self.root,'chat_v2',A),B)
        self.assertEqual(restore_session(self.root,'chat_v2',A),A);self.assertEqual(get_session(self.root,'chat_v2',A)['title'],'named');self.assertEqual(file.read_text(),'original')
    def test_fresh_session_has_actual_creation_date_and_independent_id(self):
        from decision.dataset_dialogue import fresh_session
        first=fresh_session(self.root);second=fresh_session(self.root)
        self.assertNotEqual(first,second);row=get_session(self.root,'chat_v2',second)
        self.assertIsNotNone(datetime.datetime.fromisoformat(row['created_at']).tzinfo)
    def test_bad_timestamp_falls_back_without_crashing(self):
        data=[dict(id=A,created_at='bad'),dict(id=B,created_at='2026-12-01T01:00:00+00:00')]
        self.assertEqual([r['id'] for r in recent_sessions(data)],[B,A])
