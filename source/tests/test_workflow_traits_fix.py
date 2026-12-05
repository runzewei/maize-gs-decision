import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET
from decision.workspace import create_plan
from decision.traits import describe
from tests.test_workspace import COHORTS,SELECTED

ROOT=Path(__file__).resolve().parents[1]

class RegressionTests(unittest.TestCase):
    def test_all_user_traits_named(self):
        names={'ED':'穗粗','EL':'穗长','FL':'结实长','RNPE':'穗行数','KPR':'行粒数','HWG':'百粒重'}
        for trait,name in names.items():
            for density in (5000,6500):
                row=describe(f'{trait}_{density}')
                self.assertEqual(row['name_zh'],name)
                self.assertNotEqual(row['method'],'未登记')
        self.assertEqual(describe('HWG_6500')['unit'],'未登记')
        self.assertEqual(describe('ED_5000')['unit'],'cm')
        self.assertEqual(describe('CUSTOM_5000')['name_zh'],'CUSTOM')
    def plan(self,cohorts,scope,request='预测YD_6500'):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'config').mkdir();(root/'config/traits.json').write_bytes((ROOT/'config/traits.json').read_bytes())
            return create_plan(root,request,cohorts,dict(SELECTED,traits=['YD_6500'],workflow_scope=scope))
    def test_documented_complete_is_nine_stages(self):
        p=self.plan(COHORTS,'complete');self.assertEqual(len(p['resolved_stages']),9);self.assertFalse(p['workspace_blockers'])
    def test_unknown_coordinates_keep_heritability_not_physical_analysis(self):
        c=copy.deepcopy(COHORTS)
        for row in c.values():row.update(analysis_mode='chip',marker_namespace='chip',reference_version='unverified')
        p=self.plan(c,'complete');self.assertFalse(p['workspace_blockers'])
        self.assertIn('06_heritability',p['resolved_stages']);self.assertIn('03_population_pca',p['resolved_stages'])
        self.assertNotIn('07_gwas',p['resolved_stages']);self.assertEqual(len(p['resolved_stages']),7)
        self.assertTrue(p['workspace_warnings'])
    def test_chip_with_documented_coordinates_is_nine_stages(self):
        c=copy.deepcopy(COHORTS)
        for row in c.values():row.update(analysis_mode='chip',marker_namespace='chip',reference_version='unverified',coordinate_version='v3',coordinate_evidence='delivery manifest')
        p=self.plan(c,'complete');self.assertEqual(len(p['resolved_stages']),9);self.assertFalse(p['workspace_blockers'])
    def test_fast_and_explicit_exclusions(self):
        self.assertEqual(len(self.plan(COHORTS,'fast')['resolved_stages']),5)
        p=self.plan(COHORTS,'complete','不要GWAS，预测YD_6500');self.assertNotIn('07_gwas',p['resolved_stages']);self.assertIn('06_heritability',p['resolved_stages'])
        self.assertEqual(len(self.plan(COHORTS,'complete','只预测YD_6500')['resolved_stages']),5)
    def test_coordinate_free_svg_is_valid_and_escapes_labels(self):
        script=ROOT/'pipeline/scripts/01_genotype_qc/01_plot_marker_qc.py';spec=importlib.util.spec_from_file_location('plot',script);m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);b=root/'results/01_genotype_qc/common_filtered';b.mkdir(parents=True)
            (b/'filter_summary.json').write_text(json.dumps({'cohorts':{'train&x':{'input_markers':4,'retained_markers':3,'samples':5}}}))
            (b/'snp_positions.tsv').write_text('Chromosome\tPosition\n1\t10\n1\t20\nunknown&x\t30\n')
            counts=m.draw(root)
            self.assertEqual(counts['1'],2)
            ET.parse(root/'results/01_genotype_qc/figures/marker_qc_overview.svg')
            self.assertFalse(json.loads((b/'plot_status.json').read_text())['physical_density_eligible'])
