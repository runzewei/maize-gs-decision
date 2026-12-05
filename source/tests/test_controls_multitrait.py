import json
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import numpy as np
import pandas as pd
from decision.ranking import rank_all,save_rankings
from decision.field_controls import normalize,store,snapshot
from pipeline.genotype_audit import compare_exports,audit_reference
from pipeline.hapmap import HEADER


class ControlsAndTraits(unittest.TestCase):
    def predictions(self):
        return pd.DataFrame([dict(batch='pred',site='S',trait=trait,density=6500,model=model,backend='bglr',
             offspring_id='candidate',female_id='F',male_id='M',prediction=11.,observed=np.nan)
             for trait in ['EH_6500','PH_6500','YD_6500'] for model in ['G','DOM']])
    def metrics(self):
        return pd.DataFrame([dict(batch=batch,site='S',trait=trait,model=model,backend='bglr',evaluation_set='common',pearson=score)
            for trait in ['EH_6500','PH_6500','YD_6500'] for batch,model,score in [('train','G',.8),('train','DOM',.3),('pred','DOM',.99)]])
    def test_all_traits_rank_and_external_cannot_choose_model(self):
        ranked,best,strategies,status=rank_all(self.predictions(),self.metrics(),'train',['EH_6500','PH_6500','YD_6500'])
        self.assertEqual(set(best.trait),{'EH_6500','YD_6500'})
        self.assertEqual(set(strategies.model),{'G'})
        self.assertEqual(len(strategies),3)
        self.assertEqual(set(status.status),{'available','needs_target_range'})
    def test_missing_yield_is_explicit_not_fabricated(self):
        p=self.predictions();p=p[p.trait!='YD_6500']
        _,best,_,status=rank_all(p,self.metrics(),'train',['EH_6500','PH_6500','YD_6500'])
        self.assertNotIn('YD_6500',set(best.trait))
        self.assertEqual(status[status.trait=='YD_6500'].iloc[0].status,'missing_prediction')
    def controls(self):
        return pd.DataFrame([dict(year='2023',batch='raw_2023',site='S',offspring_id=f'check{i}',female_id='SD609',male_id='SD609',YD_6500=value) for i,value in enumerate([8,12])])
    def test_phenotypes_only_no_genotype_and_no_scale_guess(self):
        with self.assertRaisesRegex(ValueError,'单位'):normalize(self.controls(),['pred'])
        c=normalize(self.controls(),['pred'],same_scale=True)
        self.assertEqual(list(c.value),[8,12]);self.assertEqual(set(c.batch),{'pred'})
        self.assertEqual(set(c.source_batch),{'raw_2023'})
    def test_explicit_unit_conflict_is_not_overridden(self):
        with self.assertRaisesRegex(ValueError,'单位冲突'):
            normalize(self.controls().assign(unit='kg/mu'),['pred'],True,{'YD_6500':'kg/ha'})

    def make_run(self,root):
        base=root/'results/08_prediction';(base/'predictions').mkdir(parents=True);(base/'evaluation').mkdir()
        self.predictions().to_csv(base/'predictions/predictions_all.tsv',sep='\t',index=False)
        self.metrics().to_csv(base/'evaluation/metrics.tsv',sep='\t',index=False)
        (root/'selection.json').write_text(json.dumps(dict(train_batch='train',prediction_batches=['pred'],traits=['EH_6500','PH_6500','YD_6500'],selection_trait='EH_6500')))
        meta=root/'00_input/phenotype/pred';meta.mkdir(parents=True)
        pd.DataFrame([dict(offspring_id='candidate',site='S',year='2023')]).to_csv(meta/'phenotype_raw.tsv',sep='\t',index=False)
        (root/'trait_dictionary.json').write_text(json.dumps({'traits':[dict(trait=t,unit='未登记') for t in ['EH_6500','PH_6500','YD_6500']]}))
        save_rankings(root)
    def test_report_has_all_traits_and_check_mean_with_plot(self):
        from decision.report import main
        with TemporaryDirectory() as tmp:
            root=Path(tmp);self.make_run(root)
            record=store(root,self.controls(),['pred'],same_scale=True);snapshot(root,root,record)
            main(root);dest=root/'results/09_decision_report'
            s=pd.read_csv(dest/'parent_summary.tsv',sep='\t');self.assertEqual(s.trait.nunique(),3)
            f=pd.read_csv(dest/'field_control_summary.tsv',sep='\t');self.assertEqual(f.iloc[0].check_mean,10)
            self.assertEqual(f.iloc[0].difference,1)
            self.assertTrue(list((dest/'figures/field_controls').glob('*.png')))
            report=(dest/'decision_report.md').read_text();self.assertIn('预测候选与实测耐密对照',report)
            self.assertIn('YD_6500',report)
    def test_year_mismatch_excludes_comparison(self):
        from decision.parent_evidence import generate
        with TemporaryDirectory() as tmp:
            root=Path(tmp);self.make_run(root)
            controls=self.controls().assign(year='2024');r=store(root,controls,['pred'],True);snapshot(root,root,r)
            tables,_=generate(root);self.assertTrue(tables['check_comparisons'].empty)
    def test_snapshot_integrity_and_before_process_launch(self):
        from decision.dashboard import _launch_registered
        with TemporaryDirectory() as tmp:
            root=Path(tmp);record=store(root,self.controls(),['pred'],True);target=root/'runs/test'
            def popen(*a,**k):
                self.assertTrue((target/'field_checks.tsv').is_file())
                self.assertTrue((target/'control_phenotypes_uploaded.tsv').is_file())
                return SimpleNamespace(pid=12345,wait=lambda:0)
            with patch('decision.dashboard.subprocess.Popen',side_effect=popen),patch('decision.job_control.process_start_ticks',return_value=1):
                _launch_registered(root,target,['python','run.py'],2,'title',20,{'traits':['YD_6500'],'field_controls':record},'hash',{'stages':[]},'')
            path=root/'00_input/field_controls'/record['id']/'field_checks.tsv';path.write_text('changed')
            with self.assertRaisesRegex(ValueError,'已改变'):snapshot(root,target,record)


class GenotypeAudit(unittest.TestCase):
    def fixture(self,root):
        vcf=root/'a.vcf';hmp=root/'a.hmp.txt'
        vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\ts\n1\t1\tm\tG\tA\t.\t.\t.\tGT\t0|1\n')
        hmp.write_text('\t'.join(HEADER+('s',))+'\n'+'\t'.join(('m','G/A','1','1','+','NA','NA','NA','NA','NA','NA','R'))+'\n')
        fasta=root/'a.fa';fasta.write_text('>1\nC\n');fai=root/'a.fai';fai.write_text('1\t1\t3\t1\t2\n')
        return vcf,hmp,fasta,fai
    def test_conversion_equal_can_still_mismatch_fasta(self):
        with TemporaryDirectory() as tmp:
            v,h,f,i=self.fixture(Path(tmp));self.assertTrue(compare_exports(v,h)['equivalent_unphased_genotypes'])
            for p in (v,h):
                self.assertEqual(audit_reference(p,f,i)['counts']['complement_possible_but_not_verified'],1)
            self.assertIn('G/A',h.read_text())
    def test_conversion_difference_is_detected(self):
        with TemporaryDirectory() as tmp:
            v,h,_,_=self.fixture(Path(tmp));h.write_text(h.read_text().replace('\tR\n','\tG\n'))
            self.assertFalse(compare_exports(v,h)['equivalent_unphased_genotypes'])


class IntakeRegression(unittest.TestCase):
    def test_vcf_reference_registration_rejects_same_mismatch_as_hapmap(self):
        from tests.test_hapmap_registration import HapMapRegistrationTests
        from decision.uploads import register_cohort
        with TemporaryDirectory() as tmp:
            root=Path(tmp);helper=HapMapRegistrationTests();files=helper.fixture(root)
            reference=root/'00_input/reference/B73_RefGen_v3.fa';reference.write_text('>1\nCTCGATCGATCG\n')
            vcf=root/'source.vcf';vcf.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\ta\tb\tc\td\te\n1\t1\tm\tG\tA\t.\t.\t.\tGT\t0/0\t0/1\t1/1\t0/0\t1/1\n')
            with patch('pipeline.genotype_audit.subprocess.run',side_effect=helper.indexing):
                with self.assertRaisesRegex(ValueError,'原始VCF也与所选FASTA不符'):
                    register_cohort(root,'train','train',vcf,files[1],[files[2]],['YD_6500'],genotype_format='vcf',vcf_reference_policy='strict')
            self.assertFalse((root/'00_input/phenotype/train').exists())
    def test_controls_are_uploaded_before_start_in_workbench(self):
        from streamlit.testing.v1 import AppTest
        with TemporaryDirectory() as tmp:
            script=f"""import streamlit as st
from pathlib import Path
from unittest.mock import patch
from tests.test_workspace import COHORTS
from decision.workspace_ui import render_workspace
with patch('decision.workspace_ui.inventory',return_value=COHORTS),patch('decision.workspace_ui.get_session',return_value={{'messages':[]}}):
    render_workspace(Path({tmp!r}),st,lambda zh,en:zh,None,'test','zh',lambda *args:None)
"""
            app=AppTest.from_string(script).run()
            self.assertFalse(app.exception)
            labels=[e.proto.label for e in app.get('file_uploader')]
            self.assertIn('对照实测表型 CSV/TSV',labels)

if __name__=='__main__':unittest.main()

