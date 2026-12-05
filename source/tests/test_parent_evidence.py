import unittest
import pandas as pd
from decision.parent_evidence import summarize,compare_checks,density_response,CHECK_COLUMNS

class EvidenceTests(unittest.TestCase):
    def fixture(self):
        return pd.DataFrame([dict(batch='x',site='A',trait='YD_6500',density=6500,offspring_id=str(i),female_id='P' if i<3 else 'Q',male_id='P' if i==0 else 'R',prediction=10-i,observed=9-i,year='2026',unit='kg') for i in range(5)])
    def test_full_population_and_self_parent_dedup(self):
        s=summarize(self.fixture());r=s[(s.role=='any')&(s.parent=='P')].iloc[0]
        self.assertEqual(r.offspring_count,3)
        self.assertEqual(r.selected_count,1)
        self.assertAlmostEqual(r.selected_proportion,1/3)
    def test_check_sources_and_year(self):
        c=dict.fromkeys(CHECK_COLUMNS,'');c.update(batch='x',year='2026',site='A',density='6500',trait='YD_6500',check_name='SD609',source='observed',value='7',unit='kg')
        checks=pd.DataFrame([c]);out=compare_checks(self.fixture(),checks)
        self.assertEqual(len(out),10)
        self.assertEqual(set(out.candidate_source),{'observed','prediction'})
        checks['year']='2025';self.assertTrue(compare_checks(self.fixture(),checks).empty)
    def test_missing_density_pair_and_response(self):
        f=self.fixture();self.assertTrue(density_response(f).empty)
        low=f.assign(trait='YD_4500',density=4500,prediction=20)
        r=density_response(pd.concat([f,low]));self.assertEqual(len(r),10)
        self.assertAlmostEqual(r[r.source=='prediction'].iloc[0].retention_ratio,.5)
    def test_lower_direction(self):
        s=summarize(self.fixture(),direction='lower');r=s[(s.role=='female')&(s.parent=='Q')].iloc[0]
        self.assertEqual(r.selected_count,1)


class IntegrationTests(unittest.TestCase):
    def make_run(self,root):
        import json
        f=EvidenceTests().fixture().assign(model='G',backend='bglr')
        base=root/'results/08_prediction';(base/'predictions').mkdir(parents=True);(base/'selection').mkdir()
        f.to_csv(base/'predictions/predictions_all.tsv',sep='\t',index=False)
        pd.DataFrame([dict(batch='x',site='A',model='G',backend='bglr')]).to_csv(base/'selection/cv_selected_strategy.tsv',sep='\t',index=False)
        (root/'selection.json').write_text(json.dumps(dict(train_batch='train',prediction_batches=['x'],selection_trait='YD_6500')))
        (root/'trait_dictionary.json').write_text(json.dumps({'traits':[dict(trait='YD_6500',unit='kg')]}))
        return root
    def test_generate_exports_and_selected_strategy(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from decision.parent_evidence import generate
        with TemporaryDirectory() as tmp:
            root=self.make_run(Path(tmp));tables,text=generate(root,focus='P')
            self.assertEqual(len(tables['parent_combinations']),5)
            self.assertIn('重点亲本 P',text)
            self.assertTrue((root/'results/09_decision_report/parent_source_manifest.json').is_file())
    def test_ui_modes(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from streamlit.testing.v1 import AppTest
        from decision.parent_evidence import generate
        with TemporaryDirectory() as tmp:
            root=self.make_run(Path(tmp));generate(root)
            script=f'import streamlit as st\nfrom pathlib import Path\nfrom decision.parent_ui import render\nrender(Path({str(root)!r}),st)'
            app=AppTest.from_string(script).run()
            self.assertFalse(app.exception)
            self.assertEqual(len(app.file_uploader),0)
            self.assertEqual(len(app.text_input),0)
            app.radio[0].set_value('专业用户').run()
            self.assertEqual(app.text_input[0].value,'')
            self.assertFalse(app.exception)

    def test_checks_report_and_total_report(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from decision.parent_evidence import generate
        from decision.report import main
        with TemporaryDirectory() as tmp:
            root=self.make_run(Path(tmp))
            meta=root/'00_input/phenotype/x';meta.mkdir(parents=True)
            self.make_metadata(meta)
            c=dict.fromkeys(CHECK_COLUMNS,'');c.update(batch='x',year='2026',site='A',density='6500',trait='YD_6500',check_name='SD609',source='observed',value='7',unit='kg')
            tables,_=generate(root,pd.DataFrame([c]))
            self.assertEqual(len(tables['check_comparisons']),10)
            self.assertFalse(tables['parent_check_summary'].empty)
            base=root/'results/08_prediction';(base/'evaluation').mkdir()
            pd.DataFrame([dict(batch='x',evaluation_set='common',site='pooled',trait='YD_6500')]).to_csv(base/'evaluation/metrics.tsv',sep='\t',index=False)
            self.fixture_crosses(base)
            self.assertEqual(main(root),0)
            self.assertIn('亲本表现与田间对照报告',(root/'results/09_decision_report/decision_report.md').read_text())
    def make_metadata(self,meta):
        EvidenceTests().fixture()[['offspring_id','site','year']].to_csv(meta/'phenotype_raw.tsv',sep='\t',index=False)
    def fixture_crosses(self,base):
        EvidenceTests().fixture().to_csv(base/'selection/best_crosses.tsv',sep='\t',index=False)

if __name__=='__main__':unittest.main()
