import unittest
from pathlib import Path
import numpy as np
from pipeline.prior_policy import prior_permission,scalar_weights
from pipeline.chip_policy import configure_prediction,guard_stages

class FormatParity(unittest.TestCase):
    def test_documented_literal_markers_allow_all_existing_models(self):
        selection={'analysis_mode':'chip','marker_namespace':'tassel','coordinate_version':'v3','coordinate_evidence':'source v3 coordinates'}
        c={'models':['G','GE','GP','FULL'],'prior_reference_version':'v3','prior_variants':'same_prior.tsv'}
        configure_prediction(c,selection)
        self.assertEqual(c['models'],['G','GE','GP','FULL'])
        self.assertEqual(c['prior_variants'],'same_prior.tsv')
        guard_stages(selection,['02_genotype_statistics','07_gwas'])
    def test_unknown_or_mismatched_coordinates_do_not_enable_wrong_priors(self):
        for info in ({'analysis_mode':'chip'}, {'analysis_mode':'chip','coordinate_version':'v4','coordinate_evidence':'v4'}):
            c={'models':['G','GP','FULL'],'prior_reference_version':'v3','prior_variants':'v3.tsv'}
            info['marker_namespace']='tassel'
            configure_prediction(c,info)
            self.assertEqual(c['models'],['G']);self.assertIsNone(c['prior_variants'])
    def test_scalar_priors_match_ref_alt_swaps_but_not_complements(self):
        original=['1:3497:G:A','chr1:10:C:T']
        converted=['1:3497:A:G','1:10:T:C']
        a,_,_=scalar_weights(original,[('1:3497:G:A',2.)])
        b,_,_=scalar_weights(converted,[('1:3497:G:A',2.)])
        self.assertEqual(a,b);self.assertEqual(a,[2.,1.])
        _,unmatched,matched=scalar_weights(['1:3497:C:T'],[('1:3497:G:A',2.)])
        self.assertFalse(matched);self.assertTrue(unmatched)
    def test_counted_allele_swap_preserves_weighted_relationship(self):
        m=np.asarray([[0,0,2],[1,2,1],[2,1,0],[1,0,1]],float)
        flipped=m.copy();flipped[:,[0,2]]=2-flipped[:,[0,2]]
        def kernel(x):
            z=(x-x.mean(0))/x.std(0)
            return (z*np.asarray([2,1,3]))@z.T
        np.testing.assert_allclose(kernel(m),kernel(flipped),atol=1e-12)
    def test_conflicting_swapped_prior_weights_are_rejected(self):
        with self.assertRaisesRegex(ValueError,'权重冲突'):
            scalar_weights(['1:10:A:G'],[('1:10:A:G',2),('1:10:G:A',3)])


    def test_prediction_entry_point_does_not_disable_gp_again(self):
        import importlib.util,json,sys,tempfile
        from types import SimpleNamespace
        from unittest.mock import patch
        root=Path(__file__).resolve().parents[1]
        script=root/'pipeline/scripts/08_prediction/core.py'
        with tempfile.TemporaryDirectory() as tmp:
            c=json.loads((script.parent/'config/config.json').read_text())
            c.update(analysis_mode='chip',coordinate_version='v3',coordinate_evidence='source v3',reference_version='unverified',weather_mode='environmental')
            path=Path(tmp)/'config.json';path.write_text(json.dumps(c))
            with patch.object(sys,'path',[str(script.parent),*sys.path]):
                spec=importlib.util.spec_from_file_location('prediction_entry',script);core=importlib.util.module_from_spec(spec);spec.loader.exec_module(core)
                loaded=core.load(SimpleNamespace(config=str(path),root=tmp))
            self.assertIn('GP',loaded['models']);self.assertIn('FULL',loaded['models'])
            self.assertTrue(loaded['prior_variants'])

if __name__=='__main__':unittest.main()

