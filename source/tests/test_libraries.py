"""Library transactions, isolation and retrieval scope without network/model weights."""
from io import BytesIO
import json
import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from decision import libraries as lib
from decision.knowledge import prepare_answer, index_status, library_search, search_queries
from deployment.development.apply_knowledge_update import apply, merge_ignore


class Array(list):
    def tolist(self):
        return list(self)


class Model:
    def __init__(self):
        self.calls = []

    def encode(self, texts, **kwargs):
        self.calls.extend(texts)
        return Array([[1.0, float(len(text) % 5 + 1)] for text in texts])


class Collection:
    def __init__(self, name):
        self.name, self.rows = name, {}

    def count(self):
        return len(self.rows)

    def add(self, ids, documents, metadatas, embeddings):
        for ident, text, meta, vector in zip(ids, documents, metadatas, embeddings):
            self.rows[ident] = (text, meta, vector)

    def get(self, offset=0, limit=1000, **kwargs):
        ids = [ident for ident in self.rows if all(self.rows[ident][1].get(k)==v for k,v in kwargs.get('where',{}).items())][offset:offset+limit]
        return dict(ids=ids, documents=[self.rows[i][0] for i in ids],
                    metadatas=[self.rows[i][1] for i in ids], embeddings=[self.rows[i][2] for i in ids])

    def query(self, **kwargs):
        return {'ids': [list(self.rows)[:1]]}


class Database:
    def __init__(self):
        self.collections = {}

    def create_collection(self, name, **kwargs):
        self.collections[name] = Collection(name)
        return self.collections[name]

    def get_collection(self, name):
        return self.collections[name]

    def delete_collection(self, name):
        del self.collections[name]


class Libraries(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.model = Model()
        self.db = Database()
        self.environment = patch.dict('os.environ', {'GS_KNOWLEDGE_DIR': str(self.root/'managed')})
        self.environment.start()
        self.client_patch = patch.object(lib, '_client', return_value=self.db)
        self.client_patch.start()
        self.model_patch = patch.object(lib, '_embedding', return_value=self.model)
        self.model_patch.start()

    def tearDown(self):
        self.model_patch.stop(); self.client_patch.stop(); self.environment.stop()
        self.temporary.cleanup()

    def document(self, name='paper.md', text=None):
        return lib.stage_upload(self.root, name, BytesIO((text or
            '# Genomic selection study\n\nMarker prediction under high planting density. '*10).encode()))

    def build(self, documents=(), library='density', remove=()):
        ident = lib.submit(self.root, library, list(documents), remove=remove, background=False)
        result = lib.build_job(self.root, ident)
        self.assertEqual(result['status'], 'succeeded', result)
        return result

    def test_same_name_distinct_documents_incremental_dedup_and_namespace(self):
        a = self.document()
        first = self.build([a])
        original_vectors = len(self.model.calls)
        duplicate = self.build([dict(a, filename='different-name.md')])
        self.assertEqual(duplicate['added'], 0)
        self.assertEqual(duplicate['version'], first['version'])
        self.assertEqual(len(self.model.calls), original_vectors)
        b = self.document(text='# Rice salinity\n\nSalt tolerance in rice is important. '*20)
        second = self.build([b])
        state = lib.current(self.root, 'density')
        self.assertEqual(set(state['documents']), {a['id'], b['id']})
        self.assertEqual(len(self.model.calls), original_vectors + state['documents'][b['id']]['chunks'])
        self.assertEqual(len(lib.current(self.root, 'workspace')), 0)
        self.assertEqual(len(lib.versions(self.root, 'density')), 2)
        self.assertNotEqual(first['version'], second['version'])

    def test_bad_pdf_entire_batch_keeps_old_release(self):
        self.build([self.document()])
        before = lib.current(self.root, 'density')
        pdf = lib.stage_upload(self.root, 'scan.pdf', BytesIO(b'%PDF-1.4\nnot a readable document'))
        ident = lib.submit(self.root, 'density', [pdf], background=False)
        with patch.object(lib, '_parse', side_effect=ValueError('scanned PDF needs OCR')):
            result = lib.build_job(self.root, ident)
        self.assertEqual(result['status'], 'failed')
        self.assertIn('OCR', result['message'])
        self.assertEqual(lib.current(self.root, 'density'), before)
        self.assertEqual(len(self.db.collections), 1)

    def test_failed_publication_does_not_expose_partial_snapshot(self):
        self.build([self.document()])
        before = lib.current(self.root, 'density')
        b = self.document(text='# Different study\n\nDifferent trait prediction. '*20)
        ident = lib.submit(self.root, 'density', [b], background=False)
        write = lib._write_json
        def fail_pointer(path, value):
            if path.name == 'current.json':
                raise OSError('disk full')
            return write(path, value)
        with patch.object(lib, '_write_json', side_effect=fail_pointer):
            result = lib.build_job(self.root, ident)
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(lib.current(self.root, 'density'), before)
        self.assertEqual(len(lib.versions(self.root, 'density')), 1)

    def test_remove_to_empty_and_rollback_preserves_old_vectors(self):
        doc = self.document()
        first = self.build([doc])
        calls = len(self.model.calls)
        self.build(remove=[doc['id']])
        self.assertFalse(lib.current(self.root, 'density')['documents'])
        self.assertEqual(len(self.model.calls), calls)
        lib.rollback(self.root, 'density', first['version'])
        self.assertIn(doc['id'], lib.current(self.root, 'density')['documents'])

    def test_existing_gs_is_read_only_and_duplicate_is_skipped(self):
        doc = self.document()
        manifest = self.root/'knowledge/vector_db/build_manifest.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text(json.dumps({'documents': {'old.md': {'sha256': doc['id']}}}))
        before = manifest.read_bytes()
        result = self.build([doc], library='gs')
        self.assertEqual(result['added'], 0)
        self.assertEqual(self.model.calls, [])
        self.assertEqual(manifest.read_bytes(), before)

    def test_corrupt_object_or_model_config_cannot_replace_active_index(self):
        self.build([self.document()])
        before = lib.current(self.root, 'density')
        doc = self.document(text='# Other study\n\nA long description of another experiment. '*20)
        (lib.storage(self.root)/'objects'/(doc['id']+doc['suffix'])).write_text('corrupted')
        ident = lib.submit(self.root, 'density', [doc], background=False)
        self.assertEqual(lib.build_job(self.root, ident)['status'], 'failed')
        self.assertEqual(lib.current(self.root, 'density'), before)
        with patch.dict(lib.CONFIG, {'chunker': 'different-chunker'}):
            ident = lib.submit(self.root, 'density', [doc], background=False)
            self.assertIn('配置', lib.build_job(self.root, ident)['message'])

    def test_no_library_scope_does_not_leak_legacy_or_documentation(self):
        self.build([self.document()])
        self.assertTrue(index_status(self.root, ['density'])['ready'])
        self.assertFalse(index_status(self.root, ['workspace'])['ready'])
        with patch('decision.knowledge.vector_search') as vector:
            answer = prepare_answer('GS', self.root, True, {}, library_ids=[])
        self.assertEqual(answer['mode'], 'no_hits')
        vector.assert_not_called()

    def test_same_paper_in_two_libraries_is_returned_once_with_both_provenances(self):
        doc = self.document()
        self.build([doc], library='density')
        self.build([doc], library='workspace')
        row = dict(id='chunk1', text='Evidence passage', document_id=doc['id'], source='paper.md', score=0.8)
        calls = []
        def search(question, root, **kwargs):
            calls.append(kwargs['_target']['library'])
            return [row]
        with patch('decision.knowledge.vector_search', side_effect=search):
            hits = library_search('density', self.root, ['density', 'workspace'])
        self.assertEqual(calls, ['density', 'workspace'])
        self.assertEqual(len(hits), 1)
        self.assertEqual({s['library'] for s in hits[0]['library_sources']}, {'density', 'workspace'})
        self.assertTrue(all(s['version'] for s in hits[0]['library_sources']))

    def test_path_boundaries_upload_validation_and_pending_job_lock(self):
        with self.assertRaises(ValueError):
            lib.stage_upload(self.root, 'not.pdf', BytesIO(b'not pdf'))
        with self.assertRaises(ValueError):
            lib.current(self.root, '../escape')
        with self.assertRaises(ValueError):
            lib.job_status(self.root, '../escape')
        doc = self.document('../../paper.md')
        self.assertEqual(doc['filename'], 'paper.md')
        lib.submit(self.root, 'density', [doc], background=False)
        with self.assertRaisesRegex(ValueError, '已有'):
            lib.submit(self.root, 'workspace', [doc], background=False)

    def test_question_crop_is_preserved_in_query_expansion(self):
        queries = search_queries('水稻基因组选择有哪些模型？')
        self.assertFalse(any('maize' in query for query in queries))
        self.assertTrue(any('rice' in query for query in queries))

    def test_totals_include_bundled_corpus_and_cross_library_files_once(self):
        doc=self.document()
        baseline=self.root/'knowledge/vector_db/build_manifest.json'
        baseline.parent.mkdir(parents=True)
        baseline.write_text(json.dumps({'indexed_documents':2,'indexed_chunks':5,'documents':{
            'old.md':{'sha256':doc['id']},'other.md':{'sha256':'b'*64}}}))
        self.build([doc],library='density')
        rows=lib.catalog(self.root)
        self.assertEqual(rows[0]['documents'],2)
        self.assertEqual(rows[0]['base_documents'],2)
        self.assertEqual(rows[1]['documents'],1)
        self.assertEqual(lib.library_totals(self.root)['documents'],2)
        preview=lib.preview_documents(self.root,'workspace',[doc,doc])
        self.assertEqual(preview[0]['status'],'other_library')
        self.assertEqual(set(preview[0]['libraries']),{'gs','density'})
        self.assertEqual(preview[1]['status'],'batch_duplicate')
        self.assertEqual(lib.preview_documents(self.root,'density',[doc])[0]['status'],'already_here')

    def test_cross_library_membership_reuses_vectors_without_loading_model(self):
        first=self.document()
        second=self.document(text='# A distinct paper\n\nOther evidence and experimental conditions. '*20)
        self.build([first,second],library='density')
        before=len(self.model.calls)
        with patch.object(lib,'_embedding',side_effect=AssertionError('must not load weights')):
            job=self.build([second],library='workspace')
        self.assertEqual(job['reused'],1)
        self.assertEqual(len(self.model.calls),before)
        state=lib.current(self.root,'workspace')
        self.assertEqual(set(state['documents']),{second['id']})
        self.assertTrue(all(r[1]['document_id']==second['id'] for r in self.db.get_collection(state['collection']).rows.values()))

    def test_server_folder_import_stays_inside_inbox_and_skips_published_files(self):
        folder=self.root/'data/inbox/papers'
        folder.mkdir(parents=True)
        content=b'%PDF-1.4\n'+b'synthetic text '*10
        (folder/'first.pdf').write_bytes(content)
        batch=lib.folder_batch(self.root,'papers','density')
        self.assertEqual(len(batch['documents']),1)
        with patch.object(lib,'_parse',return_value='# Extracted paper\n\n'+'Text of a scientific paper. '*30):
            self.build(batch['documents'])
        self.assertEqual(lib.folder_batch(self.root,'papers','density')['documents'],[])
        with self.assertRaisesRegex(ValueError,'inbox'):
            lib.folder_batch(self.root,'../../','density')

    def test_interrupted_worker_with_reused_pid_does_not_block_new_jobs(self):
        doc = self.document()
        ident = lib.submit(self.root, 'density', [doc], background=False)
        job = lib.read_json(lib._job_path(self.root, ident))
        job.update(status='running', pid=123, process_token='old-process-start-time')
        lib._write_json(lib._job_path(self.root, ident), job)
        with patch.object(lib, '_process_token', return_value='new-process-start-time'):
            self.assertEqual(lib.job_status(self.root, ident)['status'], 'interrupted')
            self.assertTrue(lib.submit(self.root, 'workspace', [doc], background=False))

    def test_symlinked_model_paths_share_one_model_instance(self):
        import types
        import sys
        from decision.knowledge import _model
        weights = self.root/'model'; weights.mkdir()
        alias = self.root/'alias'; alias.symlink_to(weights, target_is_directory=True)
        calls = []
        module = types.SimpleNamespace(SentenceTransformer=lambda *a, **k: calls.append(a) or object())
        _model.cache_clear()
        try:
            with patch.dict(sys.modules, {'sentence_transformers': module}):
                self.assertIs(_model(str(weights)), _model(str(alias)))
            self.assertEqual(len(calls), 1)
        finally:
            _model.cache_clear()


class UpdateInstaller(unittest.TestCase):
    def test_ignore_rules_preserve_custom_content_and_are_idempotent(self):
        for original in (b'', b'custom-results/\n', b'custom/\r\n!knowledge/**\r\n',
                         b'knowledge/managed/\n!knowledge/**', b'# note without newline'):
            with self.subTest(original=original):
                merged = merge_ignore(original)
                self.assertTrue(merged.startswith(original))
                self.assertIn(b'/knowledge/managed/', merged)
                self.assertEqual(merge_ignore(merged), merged)

    def test_custom_and_missing_ignore_files_merge_but_core_drift_still_blocks_all(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/'source'; source.mkdir()
            (source/'run.py').write_text('# development source')
            original = b'local-experiment/\n!knowledge/**\n'
            (source/'.gitignore').write_bytes(original)
            (source/'core.py').write_bytes(b'local edit')
            kit = root/'kit'; (kit/'payload').mkdir(parents=True)
            entries = {}
            for name, content in [('.gitignore', b'template'), ('.dockerignore', b'template'),
                                  ('core.py', b'new core')]:
                (kit/'payload'/name).write_bytes(content)
                entries[name] = {'old_sha256':hashlib.sha256(b'old core').hexdigest(),
                                 'new_sha256':hashlib.sha256(content).hexdigest()}
            (kit/'update_manifest.json').write_text(json.dumps(entries))
            with self.assertRaisesRegex(ValueError, 'core.py'):
                apply(source, kit)
            self.assertEqual((source/'.gitignore').read_bytes(), original)
            self.assertFalse((source/'.dockerignore').exists())
            (source/'core.py').write_bytes(b'old core')
            apply(source, kit, check=True)
            self.assertFalse((source/'.dockerignore').exists())
            apply(source, kit)
            self.assertEqual((source/'.gitignore').read_bytes(), merge_ignore(original))
            backup = next((root/'.source-backups').iterdir())
            self.assertEqual((backup/'.gitignore').read_bytes(), original)
            apply(source, kit)
            self.assertEqual(len(list((root/'.source-backups').iterdir())), 1)

    def test_drift_rejection_dry_run_application_and_repeat(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root/'source'; source.mkdir()
            (source/'run.py').write_text('# existing development source')
            (source/'old.py').write_text('before')
            kit = root/'kit'; (kit/'payload').mkdir(parents=True)
            entries = {}
            for name, before in [('old.py', b'before'), ('new.py', None)]:
                content = ('updated '+name).encode()
                (kit/'payload'/name).write_bytes(content)
                entries[name] = {'old_sha256': hashlib.sha256(before).hexdigest() if before else None,
                                 'new_sha256': hashlib.sha256(content).hexdigest()}
            (kit/'update_manifest.json').write_text(json.dumps(entries))
            apply(source, kit, check=True)
            self.assertFalse((source/'new.py').exists())
            (source/'old.py').write_text('local edit')
            with self.assertRaisesRegex(ValueError, '未写入'):
                apply(source, kit)
            self.assertFalse((source/'new.py').exists())
            (source/'old.py').write_text('before')
            apply(source, kit)
            self.assertEqual((source/'old.py').read_text(), 'updated old.py')
            self.assertEqual((source/'new.py').read_text(), 'updated new.py')
            apply(source, kit)
            self.assertEqual(len(list((root/'.source-backups').iterdir())), 1)


if __name__ == '__main__':
    unittest.main()
