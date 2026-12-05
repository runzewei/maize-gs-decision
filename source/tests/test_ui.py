"""UI contract tests; synthetic outputs never enter the source release."""
import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from decision.dashboard import STAGES, command, stage_states, key_files, tail, stage_assets
from decision.knowledge import search, ask_knowledge
from decision.uploads import register_cohort
from decision.biomart import enrich as enrich_biomart, read_crosswalk
from decision.planner import draft as draft_run_plan, repair_saved_draft
from decision.language import reply_language
from decision.agent import ask as ask_evidence
import pandas as pd
from pipeline.selection import inventory, validate
from pipeline.workflow import resolve_stages

ROOT = Path(__file__).resolve().parents[1]

class Contracts(unittest.TestCase):
    def test_command_preserves_pipeline_interface(self):
        selection = {'train_batch':'2023', 'prediction_batches':['2024_v1'], 'traits':['YD_6500'], 'selection_trait':'YD_6500'}
        args = command(ROOT, selection, list(STAGES)[0], list(STAGES)[-1])
        self.assertEqual(args[2], 'run')
        self.assertEqual(args[args.index('--predict')+1], '2024_v1')
        self.assertNotIn('--force', args)
        with self.assertRaises(ValueError): command(ROOT, selection, list(STAGES)[-1], list(STAGES)[0])

    def test_partial_state_and_export_boundary(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            state = root/'results/.state'; state.mkdir(parents=True)
            (state/'08_prediction.json').write_text('{', encoding='utf-8')
            self.assertEqual(len(stage_states(root)), 9)
            prediction = root/'results/08_prediction'
            (prediction/'selection').mkdir(parents=True)
            (prediction/'selection/best_crosses.tsv').write_text('rank\n1\n', encoding='utf-8')
            (prediction/'private_model.pkl').write_bytes(b'private')
            (root/'launcher.log').write_text('finished', encoding='utf-8')
            self.assertEqual([p.name for p in key_files(root)], ['best_crosses.tsv'])
            self.assertEqual(tail(root/'launcher.log'), 'finished')

    def test_knowledge_without_api(self):
        rows = search('GWAS 与基因组选择', ROOT)
        self.assertTrue(rows)
        result = ask_knowledge('如何避免验证泄漏', ROOT)
        self.assertIn('[K1]', result['answer'])
        self.assertTrue(result['evidence'])

    def test_stage_assets_are_scoped_to_stage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stage = root/'results/04_phenotype_qc'
            (stage/'figures').mkdir(parents=True)
            (stage/'tables').mkdir()
            (stage/'figures/phenotype.png').write_bytes(b'png')
            (stage/'figures/phenotype.pdf').write_bytes(b'pdf')
            (stage/'tables/missingness_by_site_trait.tsv').write_text('trait\tn\nYD_6500\t5\n')
            assets = stage_assets(root, '04_phenotype_qc')
            self.assertEqual([p.name for p in assets['figures']], ['phenotype.png'])
            self.assertEqual([p.name for p in assets['tables']], ['missingness_by_site_trait.tsv'])

    def test_gwas_prefers_new_circular_png_and_hides_legacy_manhattan(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            figures = root/'results/07_gwas/figures'
            (figures/'circular').mkdir(parents=True)
            (figures/'web_manhattan').mkdir()
            (figures/'manhattan_FarmCPU.pdf').write_bytes(b'old')
            (figures/'location_support_circos.pdf').write_bytes(b'old')
            (figures/'web_manhattan/old.png').write_bytes(b'old')
            for suffix in ('.png','.pdf'):
                (figures/'circular'/('gwas_circos__2023__PuC__YD_6500'+suffix)).write_bytes(b'image')
            found = stage_assets(root, '07_gwas')['figures']
            self.assertEqual([p.name for p in found], ['gwas_circos__2023__PuC__YD_6500.png'])

    def test_prediction_upload_aligns_and_binds_training_batch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            def vcf(path, sample, flipped=False):
                lines = ['##fileformat=VCFv4.2', '#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t'+sample]
                for pos in range(1, 13):
                    ref, alt = ('G','A') if flipped and pos == 1 else ('A','G')
                    lines.append(f'1\t{pos}\t.\t{ref}\t{alt}\t.\tPASS\t.\tGT\t0/1')
                path.write_text('\n'.join(lines)+'\n')
            train_vcf = root/'train.vcf'; pred_vcf = root/'predict.vcf'
            vcf(train_vcf, 'T1'); vcf(pred_vcf, 'P1', True)
            train_tsv = root/'train.tsv'; pred_tsv = root/'predict.tsv'
            train_tsv.write_text('offspring_id\tsite\tfemale_id\tmale_id\tYD_6500\n' + ''.join(f'T1\tS{i}\tF\tM\t{i}\n' for i in range(1, 6)))
            pred_tsv.write_text('offspring_id\tsite\tfemale_id\tmale_id\nP1\tS1\tF\tM\n')
            weather = root/'daily_S1.csv'
            weather.write_text(','.join(sorted(__import__('decision.uploads', fromlist=['WEATHER_COLUMNS']).WEATHER_COLUMNS))+'\n')
            weather_files = [weather]
            for index in range(1, 6):
                (root/f'daily_S{index}.csv').write_text(weather.read_text())
            register_cohort(root, '2025_train', 'train', train_vcf, train_tsv,
                            [root/f'daily_S{i}.csv' for i in range(1, 6)], ['YD_6500'])
            audit = register_cohort(root, '2026_trial', 'predict', pred_vcf, pred_tsv,
                                    weather_files, ['YD_6500'], '2025_train')
            self.assertEqual(audit['matched_markers'], 12)
            self.assertEqual(audit['flipped_alleles'], 1)
            only_vcf = register_cohort(root, '2025_only_vcf', 'predict', pred_vcf, None,
                                       [], ['YD_6500'], '2025_train')
            self.assertTrue(only_vcf['metadata_generated'])
            self.assertEqual(only_vcf['sites'], [f'S{i}' for i in range(1, 6)])
            generated = (root/'00_input/phenotype/2025_only_vcf/phenotype_raw.tsv').read_text()
            self.assertEqual(generated.count('UNRECORDED'), 10)
            self.assertEqual(generated.count('\tNA\n'), 5)
            self.assertTrue((root/'00_input/environment/daily/2025_only_vcf/weather_2025_only_vcf_S1.csv').is_file())
            parents = root/'parents.tsv'
            parents.write_text('offspring_id\tfemale_id\tmale_id\nP1\tF1\tM1\n')
            mapped = register_cohort(root, '2025_with_parents', 'predict', pred_vcf, None,
                                     [], ['YD_6500'], '2025_train', parent_file=parents)
            self.assertTrue(mapped['pedigree_known'])
            self.assertTrue(mapped['parent_map_uploaded'])
            mapped_rows = (root/'00_input/phenotype/2025_with_parents/phenotype_raw.tsv').read_text()
            self.assertIn('P1\tF1\tM1\tNA', mapped_rows)
            self.assertNotIn('UNRECORDED', mapped_rows)
            parents.write_text('offspring_id\tfemale_id\tmale_id\nwrong\tF1\tM1\n')
            with self.assertRaisesRegex(ValueError, '一一对应'):
                register_cohort(root, '2025_bad_parents', 'predict', pred_vcf, None,
                                [], ['YD_6500'], '2025_train', parent_file=parents)
            csv_parents = root/'parents.csv'
            csv_parents.write_text('offspring_id,female_id,male_id\nP1,F1,M1\n')
            csv_train = root/'train.csv'
            csv_train.write_text(train_tsv.read_text().replace('\t', ','))
            register_cohort(root, '2025_csv_train', 'train', train_vcf, csv_train,
                            [root/f'daily_S{i}.csv' for i in range(1, 6)], ['YD_6500'])
            csv_audit = register_cohort(root, '2025_csv_parents', 'predict', pred_vcf, None,
                                        [], ['YD_6500'], '2025_train', parent_file=csv_parents)
            self.assertTrue(csv_audit['pedigree_known'])
            tsv_weather = root/'daily_S1.tsv'
            tsv_weather.write_text(weather.read_text().replace(',', '\t'))
            register_cohort(root, '2026_tsv_weather', 'predict', pred_vcf, pred_tsv,
                            [tsv_weather], ['YD_6500'], '2025_train')
            normalized_weather = root/'00_input/environment/daily/2026_tsv_weather/weather_2026_tsv_weather_S1.csv'
            self.assertIn(',', normalized_weather.read_text().splitlines()[0])
            with self.assertRaisesRegex(ValueError, '样本 ID 与训练批次重复'):
                register_cohort(root, '2025_duplicate', 'predict', train_vcf, None,
                                [], ['YD_6500'], '2025_train')
            cohorts = inventory(root)
            self.assertEqual(validate(cohorts, '2025_train', ['2026_trial'], ['YD_6500'])['batches'], ['2025_train','2026_trial'])
            with self.assertRaisesRegex(ValueError, '仅用于预测'):
                validate(cohorts, '2026_trial', ['2025_train'], ['YD_6500'])

    def test_biomart_requires_explicit_cross_assembly_mapping(self):
        candidates = pd.DataFrame({'gene_id':['gene:GRMZM2G1'], 'trait':['YD_6500']})
        snps = pd.DataFrame({'gene_id':['gene:GRMZM2G1'], 'chromosome':['1'],
                             'gene_start':[100], 'gene_end':[200], 'strand':['+']})
        mart = pd.DataFrame({'Gene stable ID':['Zm00001eb001'], 'Chromosome/scaffold name':['2'],
                             'Gene start (bp)':['300'], 'Gene end (bp)':['400'], 'Gene name':['alias'],
                             'Strand':['1'], 'Gene description':['kinase'], 'Gene type':['protein_coding']})
        unmatched = enrich_biomart(candidates, snps, mart, 'NAM-5.0')
        self.assertEqual(unmatched.loc[0, 'biomart_match_status'], 'unmatched')
        mapping = pd.DataFrame({'source_gene_id':['GRMZM2G1'], 'biomart_gene_id':['Zm00001eb001']})
        matched = enrich_biomart(candidates, snps, mart, 'NAM-5.0', mapping)
        self.assertEqual(matched.loc[0, 'biomart_description'], 'kinase')
        self.assertEqual(matched.loc[0, 'refgen_v3_chromosome'], '1')
        self.assertEqual(matched.loc[0, 'biomart_chromosome'], '2')

    def test_raw_maizegdb_crosswalk_preserves_ambiguous_ids(self):
        import io
        raw = io.BytesIO(b'OLD1\tZm00001eb001\nOLD2\tZm00001eb002,Zm00001eb003\n'
                         b'OLD3\tZm00001eb004\nOLD4\tZm00001eb004\n')
        mapping, ambiguous = read_crosswalk(raw)
        self.assertEqual(mapping.to_dict('records'), [{'source_gene_id':'OLD1','biomart_gene_id':'Zm00001eb001'}])
        self.assertEqual(ambiguous, {'OLD2','OLD3','OLD4'})

    def test_natural_plan_is_review_only_and_uses_registered_values(self):
        cohorts = {'2023':{'traits':['YD_6500'], 'role':None},
                   '2023_candidates':{'traits':['YD_6500'], 'role':'predict'}}
        plan, issues = draft_run_plan('用2023训练，预测2023_candidates的YD_6500，选20个组合',
                                      cohorts, list(STAGES))
        self.assertEqual(plan['prediction_batches'], ['2023_candidates'])
        self.assertEqual(plan['top_n'], 20)
        self.assertEqual(plan['selection_trait'], 'YD_6500')
        self.assertTrue(issues)  # local extraction must be reviewed
        self.assertIn('### 材料', plan['explanation'])
        english, _ = draft_run_plan('Train on 2023, predict YD_6500 for 2023_candidates and rank 20 offspring',
                                    cohorts, list(STAGES), language='en')
        self.assertEqual(english['top_n'], 20)
        self.assertIn('### Materials', english['explanation'])
        self.assertEqual(reply_language('How is the run progressing?', 'zh'), 'en')
        with tempfile.TemporaryDirectory() as directory:
            answer = ask_evidence('What is the run status?', root=Path(directory))
            self.assertIn('No run records yet', answer['answer'])
            self.assertNotIn('尚无运行记录', answer['answer'])

    def test_explicit_traits_override_broad_model_draft_and_choose_primary_trait(self):
        cohorts = {'2023': {'traits': ['YD_6500', 'EH_6500', 'PH_6500'], 'role': None},
                   '2024_v1': {'traits': ['YD_6500', 'EH_6500', 'PH_6500'], 'role': 'predict'},
                   '2024_v2': {'traits': ['YD_6500', 'EH_6500', 'PH_6500'], 'role': 'predict'}}
        candidate = {'train_batch': '2023', 'prediction_batches': ['2024_v1', '2024_v2'],
                     'traits': ['YD_6500', 'EH_6500', 'PH_6500'], 'selection_trait': '',
                     'top_n': 1, 'threads': 1, 'analyses': ['prediction']}
        with patch('decision.planner._chat_request', side_effect=[json.dumps(candidate), '短说明']):
            plan, issues = draft_run_plan('用2023训练，预测2024_v1、2024_v2的YD_6500和EH_6500性状',
                                          cohorts, list(STAGES),
                                          config={'base_url': 'https://example.invalid', 'model': 'test', 'api_key': 'x'})
        self.assertEqual(plan['traits'], ['YD_6500', 'EH_6500'])
        self.assertEqual(plan['selection_trait'], 'YD_6500')
        self.assertEqual(plan['top_n'], 20)
        self.assertEqual(plan['threads'], 8)
        self.assertFalse(any('排序' in issue for issue in issues))

    def test_prediction_range_stops_before_report_but_keeps_qc(self):
        stages = resolve_stages(['08_prediction'])
        self.assertIn('01_genotype_qc', stages)
        self.assertIn('04_phenotype_qc', stages)
        self.assertNotIn('09_decision_report', stages)
        selection = {'train_batch': '2023', 'prediction_batches': ['2024_v1'],
                     'traits': ['YD_6500'], 'selection_trait': 'YD_6500'}
        args = command(ROOT, selection, stages=stages)
        self.assertIn('--stages', args)
        self.assertNotIn('09_decision_report', args[args.index('--stages') + 1])

    def test_request_from_stage_08_to_08_keeps_the_requested_end(self):
        cohorts = {'2023': {'traits': ['YD_6500'], 'role': None},
                   '2024_v1': {'traits': ['YD_6500'], 'role': 'predict'}}
        plan, _ = draft_run_plan('用2023训练，预测2024_v1的YD_6500，从08到08', cohorts, list(STAGES))
        self.assertEqual(plan['stage_mode'], 'range')
        self.assertEqual((plan['from_stage'], plan['to_stage']), ('08_prediction', '08_prediction'))
        self.assertIn('01_genotype_qc', plan['resolved_stages'])
        self.assertNotIn('09_decision_report', plan['resolved_stages'])

    def test_saved_draft_with_blank_ranking_trait_is_repaired(self):
        cohorts = {'2023': {'traits': ['YD_6500', 'EH_6500'], 'role': None}}
        old = {'train_batch': '2023', 'prediction_batches': [],
               'traits': ['YD_6500', 'EH_6500'], 'selection_trait': '',
               'top_n': 1, 'threads': 1, 'analyses': ['gwas'],
               'from_stage': '01_genotype_qc', 'to_stage': '07_gwas'}
        new, issues = repair_saved_draft(old, ['请指定用于组合排序的目标性状。'],
                                         '分析2023的YD_6500和EH_6500', cohorts)
        self.assertEqual(new['selection_trait'], 'YD_6500')
        self.assertEqual((new['top_n'], new['threads']), (20, 8))
        self.assertEqual(issues, [])

if __name__ == '__main__': unittest.main()
