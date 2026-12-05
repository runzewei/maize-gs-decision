"""Real PDF and Chroma persistence with a tiny test encoder, not BGE quality."""
from io import BytesIO
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


@unittest.skipUnless(importlib.util.find_spec('chromadb') and importlib.util.find_spec('pymupdf'),
                     'Requires Chroma and PyMuPDF; run inside the RAG container')
class ChromaTransactions(unittest.TestCase):
    def test_pdf_publish_copy_across_libraries_query_and_rollback(self):
        import numpy as np
        import pymupdf
        from decision import libraries as lib
        from decision.knowledge import vector_search
        class Encoder:
            def encode(self,texts,**kwargs):
                vectors=np.asarray([[1.0,1.0+text.lower().count('density'),1.0+text.lower().count('rice')] for text in texts])
                return vectors/np.linalg.norm(vectors,axis=1)[:,None]
        model=Encoder()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            with patch.dict(os.environ,{'GS_KNOWLEDGE_DIR':str(root/'managed'),'ANONYMIZED_TELEMETRY':'False'}), \
                 patch('decision.libraries._embedding',return_value=model), \
                 patch('decision.knowledge._model',return_value=model):
                pdf=pymupdf.open()
                page=pdf.new_page()
                page.insert_text((40,60),'Maize density tolerance\n'+'Density affects yield and lodging.\n'*10)
                document=lib.stage_upload(root,'paper.pdf',BytesIO(pdf.tobytes()))
                pdf.close()
                first=lib.build_job(root,lib.submit(root,'density',[document],background=False))
                self.assertEqual(first['status'],'succeeded',first)
                second=lib.build_job(root,lib.submit(root,'workspace',[document],background=False))
                self.assertEqual(second['status'],'succeeded',second)
                self.assertEqual(second['reused'],1)
                self.assertEqual(lib.library_totals(root)['documents'],1)
                results=vector_search('density',root,library_ids=['density','workspace'])
                self.assertEqual(len(results),1)
                self.assertEqual({s['library'] for s in results[0]['library_sources']},{'density','workspace'})
                self.assertIn('Page 1',results[0]['section'])
                removed=lib.build_job(root,lib.submit(root,'workspace',[],remove=[document['id']],background=False))
                self.assertEqual(removed['status'],'succeeded',removed)
                lib.rollback(root,'workspace',second['version'])
                self.assertEqual(lib.current(root,'workspace')['version'],second['version'])


if __name__=='__main__':
    unittest.main()
