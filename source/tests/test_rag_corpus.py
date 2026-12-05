"""Offline corpus and answer-mode contracts; no model download required."""
import tempfile
import unittest
from unittest.mock import patch
from io import BytesIO
import sys
import types
from pathlib import Path
from decision.rag_corpus import chunks, clean_markdown, metadata
from decision.knowledge import index_status, prepare_answer, search_queries, vector_search, cited_sources, safe_title, hide_unverified_doi_links
from decision.knowledge import _model, RagUnavailable
from decision.llm_stream import stream_chat
from scripts.build_knowledge_base import choose_embedding_model


class CitationTitleSafety(unittest.TestCase):
    def test_doi_url_is_not_presented_as_article_title(self):
        title = safe_title('2 https://doi.org/10.1093/g3journal/jkab440G3', '35100364.pdf')
        self.assertIn('题名未核实', title)
        self.assertNotIn('doi.org', title)
        self.assertEqual(safe_title('Genomic selection in maize breeding', 'paper.pdf'),
                         'Genomic selection in maize breeding')
        cleaned = hide_unverified_doi_links('[https://doi.org/10.1093/g3journal/jkab440G3](https://doi.org/10.1093/g3journal/jkab440G3)')
        self.assertNotIn('doi.org', cleaned)

class RagCorpus(unittest.TestCase):
    def test_structure_abstract_overlap_and_reference_removal(self):
        text = '# Maize selection\n\n## Abstract\n' + 'Marker prediction across sites. ' * 15
        text += '\n\n## Results\n' + 'Genotype environment interaction matters. ' * 180
        text += '\n\n## References\nThis citation list must not be indexed.'
        parts = chunks(text, max_words=100, overlap=10)
        self.assertEqual(sum(bool(part['is_abstract']) for part in parts), 1)
        self.assertGreater(len(parts), 4)
        self.assertTrue(all('citation list' not in part['text'] for part in parts))
        self.assertIn('Genotype environment interaction matters.', parts[-1]['text'])

    def test_no_index_is_explicit_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root/'knowledge').mkdir()
            (root/'knowledge/GS_METHODS.md').write_text('# GWAS\nGenomic selection predicts breeding value.\n')
            self.assertFalse(index_status(root)['ready'])
            result = prepare_answer('GWAS', root, False, None)
            self.assertEqual(result['mode'], 'lexical_fallback')
            self.assertIn('不是文献 RAG', result['answer'])
            self.assertIn('[K1]', result['answer'])

    def test_unknown_bibliography_fields_stay_blank(self):
        data = metadata('# Genomic selection under density\n\n## Abstract\nStudy.', Path('paper.pdf'))
        self.assertEqual(data['year'], '')
        self.assertEqual(data['doi'], '')
        self.assertEqual(data['journal'], '')

    def test_openai_compatible_sse_is_streamed(self):
        class Response(BytesIO):
            def __enter__(self): return self
            def __exit__(self, *unused): self.close()
        events = ('data: {"choices":[{"delta":{"content":"玉米"}}]}\n\n'
                  'data: {"choices":[{"delta":{"content":"育种"}}]}\n\n'
                  'data: [DONE]\n\n').encode('utf-8')
        config = {'base_url':'https://example.org/v1','model':'test','api_key':'secret','temperature':0}
        with patch('urllib.request.urlopen', return_value=Response(events)) as opened:
            self.assertEqual(''.join(stream_chat([{'role':'user','content':'问题'}], config)), '玉米育种')
            self.assertEqual(opened.call_args.args[0].full_url, 'https://example.org/v1/chat/completions')

    def test_online_embedding_load_is_local_only(self):
        calls = []
        module = types.SimpleNamespace(SentenceTransformer=lambda *args, **kwargs: calls.append((args,kwargs)) or object())
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {'sentence_transformers':module}):
            _model.cache_clear()
            _model(directory)
            self.assertTrue(calls[0][1]['local_files_only'])
            with self.assertRaises(RagUnavailable):
                _model(str(Path(directory)/'missing'))
        _model.cache_clear()

    def test_builder_prefers_installed_model_and_preserves_index_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            local = root/'models/bge-m3'; local.mkdir(parents=True)
            self.assertEqual(choose_embedding_model(None, {}, root), str(local.resolve()))
            self.assertEqual(choose_embedding_model(None, {'embedding_model':'BAAI/bge-m3'}, root), 'BAAI/bge-m3')

    def test_compound_gs_question_keeps_model_and_gwas_evidence(self):
        query = '基因组选择有哪些模型，与 GWAS 有什么不同？'
        expanded = search_queries(query, 'GWAS and genomic selection')
        self.assertIn(query, expanded)
        self.assertTrue(any('GBLUP' in item for item in expanded))
        class FakeModel:
            def encode(self, queries, **unused):
                return type('Vectors', (), {'tolist': lambda self: [[float(i)] for i in range(len(queries))]})()
        class FakeCollection:
            def count(self): return 4
            def query(self, query_embeddings, **unused):
                ids = [['gwas', 'gwas2'], ['gwas'], ['gs_def'], ['gs_model'], ['gwas']]
                assert len(query_embeddings) == len(expanded)
                table = {'gwas': ('GWAS methods', 'gwas.pdf'),
                         'gwas2': ('GWAS methods 2', 'gwas.pdf'),
                         'gs_def': ('Genomic selection definition', 'selection.pdf'),
                         'gs_model': ('GBLUP and RR-BLUP models', 'models.pdf')}
                return {'ids': ids,
                        'documents': [[table[i][0] for i in part] for part in ids],
                        'metadatas': [[{'source': table[i][1], 'title': table[i][0]} for i in part] for part in ids],
                        'distances': [[0.1] * len(part) for part in ids]}
        fake_db = types.SimpleNamespace(PersistentClient=lambda **unused:
                                        types.SimpleNamespace(get_collection=lambda name: FakeCollection()))
        with tempfile.TemporaryDirectory() as directory, patch.dict(sys.modules, {'chromadb': fake_db}), \
                patch('decision.knowledge.index_status', return_value={'ready': True, 'model': 'local', 'reranker_model': ''}), \
                patch('decision.knowledge._model', return_value=FakeModel()):
            hits = vector_search(query, Path(directory), limit=4, queries=expanded)
        self.assertEqual({row['source'] for row in hits}, {'gwas.pdf', 'selection.pdf', 'models.pdf'})
        self.assertEqual(len({row['id'] for row in hits}), len(hits))

    def test_classification_answer_prompt_uses_evidence_and_model_knowledge(self):
        question = '什么是基因组选择，基因组选择会分成哪些类别？'
        self.assertTrue(any('classification' in q for q in search_queries(question)))
        row = {'title':'Genomic selection review', 'author':'A', 'year':'2020',
               'journal':'J', 'doi':'', 'source':'review.pdf', 'section':'Abstract',
               'text':'Genomic selection predicts breeding values from genome-wide markers.'}
        with tempfile.TemporaryDirectory() as directory, \
                patch('decision.knowledge.index_status', return_value={'ready':True}), \
                patch('decision.knowledge.rewrite_query', return_value=question), \
                patch('decision.knowledge.vector_search', return_value=[row]):
            result = prepare_answer(question, Path(directory), True,
                                    {'base_url':'https://example.org','api_key':'x','model':'test'})
        self.assertEqual(result['mode'], 'rag_llm')
        system = result['messages'][0]['content']
        self.assertIn('模型知识补充', system)
        self.assertIn('不要逐篇复述', system)
        self.assertIn('不得把 GWAS 研究当作 GS 模型分类的证据', system)
        self.assertIn('[P1]', result['messages'][-1]['content'])

    def test_no_retrieval_hits_still_allows_llm_answer_without_fake_citations(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch('decision.knowledge.index_status', return_value={'ready':True}), \
                patch('decision.knowledge.vector_search', return_value=[]):
            result = prepare_answer('基因组选择是什么？', Path(directory), True, None)
        self.assertEqual(result['mode'], 'rag_llm')
        self.assertEqual(result['evidence'], [])
        self.assertIn('没有检索到可引用的文献片段', result['messages'][-1]['content'])

    def test_display_only_cited_literature_and_detect_unknown_identifiers(self):
        cited, unknown = cited_sources('GS 使用标记 [P2]；分类见 [P1][P2]。误引 [P9]。',
                                       [{'title':'A'}, {'title':'B'}])
        self.assertEqual([number for number, _ in cited], [1, 2])
        self.assertEqual(unknown, [9])

if __name__ == '__main__':
    unittest.main()
