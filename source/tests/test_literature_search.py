from io import BytesIO
import json
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import patch
from decision import online_literature as net
from decision.knowledge import prepare_answer,finalize_answer
from decision.citation_ui import linked_answer,source_pdf,highlight_pdf
from decision.conversations import new_session,save_session,get_session

class OnlineSearch(unittest.TestCase):
    def row(self):return net._record('pubmed',title='Maize density study',year='2025',text='High density yield is a measured trait.',text_kind='abstract',pmid='1',url='https://pubmed.ncbi.nlm.nih.gov/1/')
    def test_pubmed_parses_real_fields_and_keeps_fulltext_separate(self):
        xml=b'<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>1</PMID><Article><ArticleTitle>Maize <i>density</i> study</ArticleTitle><Journal><Title>Plant J</Title><JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue></Journal><Abstract><AbstractText Label="Results">Original measured result.</AbstractText></Abstract><AuthorList><Author><LastName>Li</LastName><Initials>W</Initials></Author></AuthorList></Article></MedlineCitation><PubmedData><ArticleIdList><ArticleId IdType="doi">10.1/x</ArticleId></ArticleIdList></PubmedData></PubmedArticle></PubmedArticleSet>'
        with patch.object(net,'get_bytes',side_effect=[b'{"esearchresult":{"idlist":["1"]}}',xml]),patch.object(net,'europepmc',return_value=[]),patch.object(net.time,'sleep'):
            r=net.pubmed('maize',2,2020,2026)[0]
        self.assertEqual(r['title'],'Maize density study');self.assertEqual(r['pmid'],'1');self.assertEqual(r['text_kind'],'abstract')
        self.assertEqual(r['pdf_url'],'');self.assertEqual(r['author'],'Li W')
    def test_services_dedup_and_fail_independently(self):
        a=self.row();b={**a,'provider':'europepmc','pdf_url':'https://example.org/a.pdf'}
        with patch.object(net,'pubmed',return_value=[a]),patch.object(net,'europepmc',return_value=[b]),patch.object(net,'wos',side_effect=ValueError('missing key')):
            r=net.discover('maize',['pubmed','europepmc','wos'],2,2020,2026)
        self.assertEqual(len(r['records']),1);self.assertEqual(len(r['records'][0]['providers']),2)
        self.assertEqual(r['status']['wos']['status'],'unavailable');self.assertTrue(r['records'][0]['pdf_url'])
    def test_wos_and_scholar_adapters_use_credentials_without_persisting_them(self):
        payload={'hits':[{'title':'Maize trial','source':{'publishYear':2025,'sourceTitle':'J'},'names':{'authors':[{'displayName':'Li W'}]},'links':{'record':'https://www.webofscience.com/x'}}]}
        with patch.object(net,'get_json',return_value=payload) as get:
            rows=net.wos('maize',2,2020,2026,'SECRET')
            self.assertEqual(get.call_args.args[2],{'X-ApiKey':'SECRET'});self.assertNotIn('SECRET',json.dumps(rows))
        with patch.object(net,'get_json',return_value={'organic_results':[{'title':'Study','link':'https://example.org/a','snippet':'Search excerpt','resources':[{'file_format':'PDF','link':'https://example.org/a.pdf'}]}]}):
            r=net.scholar('maize',2,2020,2026,'SECRET')
        self.assertEqual(r[0]['text_kind'],'search_snippet');self.assertEqual(net.evidence_rows({'records':r}),[])
    def test_unconfigured_services_and_private_urls_are_explicit(self):
        with self.assertRaisesRegex(ValueError,'未配置'):net.wos('q',2,2020,2026,None)
        for url in ['file:///etc/passwd','http://localhost/secret','http://169.254.169.254/x']:
            with patch.object(socket,'getaddrinfo',return_value=[(2,1,6,'',('127.0.0.1',80))]):
                with self.assertRaises(ValueError):net.public_url(url)
    def test_import_abstract_keeps_provenance_and_rejects_search_snippet(self):
        from decision.libraries import storage
        with tempfile.TemporaryDirectory() as tmp,patch.dict('os.environ',{'GS_KNOWLEDGE_DIR':tmp}):
            root=Path(tmp);doc=net.stage_record(root,self.row())
            raw=(storage(root)/'objects'/(doc['id']+doc['suffix'])).read_text()
            self.assertIn('Evidence scope: abstract only',raw)
            self.assertEqual(json.loads((storage(root)/'provenance'/(doc['id']+'.json')).read_text())['pmid'],'1')
            with self.assertRaises(ValueError):net.stage_record(root,{**self.row(),'text_kind':'search_snippet'})
            with patch.object(net,'get_bytes',return_value=b'<html>login</html>'):
                with self.assertRaisesRegex(ValueError,'未返回 PDF'):net.stage_record(root,{**self.row(),'pdf_url':'https://example.org/a.pdf'},'pdf')
    def test_empty_library_can_answer_with_authenticated_model_and_end_notice(self):
        cfg={'base_url':'https://example.org','api_key':'x','model':'m'}
        with tempfile.TemporaryDirectory() as tmp,patch('decision.knowledge.index_status',return_value={'ready':False,'message':'empty'}):
            r=prepare_answer('何为GS',Path(tmp),True,cfg,library_ids=[])
        self.assertEqual(r['mode'],'rag_llm');self.assertEqual(r['evidence'],[])
        answer=finalize_answer('通用解释。',[])
        self.assertTrue(answer.startswith('通用解释。'));self.assertIn('未检索到或未引用',answer.split('\n\n')[-1])
        self.assertEqual(finalize_answer(answer,[]),answer)
    def test_online_abstract_reaches_prompt_even_without_index(self):
        result={'records':[self.row()], 'status':{'pubmed':{'status':'ok','count':1}}}
        with tempfile.TemporaryDirectory() as tmp,patch('decision.knowledge.index_status',return_value={'ready':False}),patch.object(net,'discover',return_value=result):
            r=prepare_answer('最新文献',Path(tmp),True,None,library_ids=[],online=True)
        self.assertIn('[P1]',r['messages'][-1]['content']);self.assertIn('Online abstract',r['evidence'][0]['section'])
    def test_anchors_are_message_scoped_and_code_is_untouched(self):
        answer='Claim [P1]. Unknown [P9]. `example [P1]`'
        self.assertIn('#cite-a-1',linked_answer(answer,[self.row()],'a'))
        self.assertNotIn('#cite-a-9',linked_answer(answer,[self.row()],'a'))
        self.assertIn('`example [P1]`',linked_answer(answer,[self.row()],'a'))
        self.assertNotIn('#cite-a-1',linked_answer(answer,[self.row()],'b'))
    def test_saved_conversation_retains_original_passage_and_no_credentials(self):
        with tempfile.TemporaryDirectory() as tmp,patch.dict('os.environ',{'GS_CONVERSATION_DIR':tmp}):
            root=Path(tmp);ident=new_session(root,'knowledge')
            save_session(root,'knowledge',ident,[{'role':'assistant','content':'Claim [P1]','citation_id':'abc','evidence':[{**self.row(),'api_key':'SECRET'}]}])
            message=get_session(root,'knowledge',ident)['messages'][0]
            self.assertEqual(message['evidence'][0]['text'],self.row()['text'])
            self.assertNotIn('SECRET',json.dumps(message));self.assertEqual(message['citation_id'],'abc')
    def test_pdf_path_cannot_escape_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'outside.pdf').write_bytes(b'%PDF-')
            self.assertIsNone(source_pdf(root,{'source':'../../outside.pdf'}))
    def test_pdf_highlights_real_passage_without_changing_original(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/'paper.pdf';doc=fitz.open();page=doc.new_page()
            sentence='Genomic selection uses genome wide markers to predict breeding values in maize.'
            page.insert_text((50,70),sentence,fontsize=10);doc.save(path);doc.close()
            before=path.read_bytes();r=highlight_pdf(path,{'section':'Page 1','text':'Page 1\n'+sentence})
            self.assertGreater(r['matched'],0);self.assertEqual(r['page'],1);self.assertEqual(before,path.read_bytes())
            with fitz.open(stream=r['pdf'],filetype='pdf') as highlighted:self.assertTrue(list(highlighted[0].annots()))

if __name__=='__main__':unittest.main()
