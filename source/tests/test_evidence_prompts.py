"""Location and yield wording retrieves the relevant evidence without invented claims."""
import tempfile
import unittest
from pathlib import Path

from decision.agent import _evidence


class EvidencePromptTest(unittest.TestCase):
    def test_yangling_yield_pathways_and_climate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            tables=root/'results/08_prediction/explanation/gene_annotation'
            tables.mkdir(parents=True)
            (tables/'candidate_gene_summary.tsv').write_text(
                'trait\tmodel\tgene_id\tmax_abs_effect\nYD_6500\tG\tGeneY\t2\nPH_6500\tG\tGeneP\t3\n')
            (tables/'go_enrichment.tsv').write_text(
                'trait\tmodel\tterm\tterm_name\tfdr_bh\nYD_6500\tG\tGO:1\tflowering time\t0.04\n')
            (tables/'kegg_enrichment.tsv').write_text(
                'trait\tmodel\tterm\tterm_name\tfdr_bh\nYD_6500\tG\tko00190\tOxidative phosphorylation\t0.03\n')
            climate=root/'results/08_prediction/explanation/YD_6500/G'
            climate.mkdir(parents=True)
            (climate/'2024_v1_environment_SHAP.tsv').write_text(
                'site\toffspring_id\tS1_tmean\tS1_precip\nYaL\tA\t4\t1\nAnY\tB\t100\t1\n')
            answer,sources=_evidence('杨凌地区产量性状的候选基因富集到哪些通路，温度影响如何？',root)
            self.assertIn('不能用全局模型富集替代',answer)
            self.assertIn('S1_tmean',answer)
            self.assertIn('4',answer)
            self.assertNotIn('100',answer)
            self.assertNotIn('results/08_prediction/explanation/gene_annotation/go_enrichment.tsv', sources)
            self.assertNotIn('results/08_prediction/explanation/gene_annotation/kegg_enrichment.tsv', sources)

    def test_site_trait_model_evidence_kept_separate(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            base=root/'results/08_prediction'
            (base/'explanation/gene_annotation').mkdir(parents=True)
            (base/'selection').mkdir(parents=True)
            (base/'explanation/environment_shap_by_site.tsv').write_text(
                'batch\tsite\ttrait\tmodel\tfeature\tn\tmean_absolute_shap\tmean_signed_shap\tstage_basis\n'
                '2024_v1\tYaL\tYD_6500\tGE\tS5_hot32_days\t20\t29.87\t2\tfraction_of_cumulative_GDD\n'
                '2024_v1\tAnY\tYD_6500\tGE\tS2_precip_sum\t20\t999\t2\tfraction_of_cumulative_GDD\n'
                '2024_v1\tYaL\tPH_6500\tGE\tS1_tmean\t20\t888\t2\tfraction_of_cumulative_GDD\n'
                '2024_v1\tYaL\tYD_6500\tG\tS1_tmean\t20\t777\t2\tfraction_of_cumulative_GDD\n')
            (base/'selection/cv_selected_strategy.tsv').write_text(
                'batch\tsite\tmodel\n2024_v1\tYaL\tGE\n')
            (base/'explanation/gene_annotation/gwas_site_gene_summary.tsv').write_text(
                'batch\tsite\ttrait\tgwas_model\tgene_id\tgene_name\tmin_p_value\tbest_marker\tbonferroni_p\n'
                '2024_v1\tYaL\tYD_6500\tFarmCPU\tGeneY\tYield gene\t1e-8\tchr1:100\t1e-6\n'
                '2024_v1\tAnY\tYD_6500\tFarmCPU\tGeneOther\tOther\t1e-9\tchr2:200\t1e-6\n')
            climate,_=_evidence('杨凌地区产量性状哪个气候因子更重要？',root)
            self.assertIn('S5_hot32_days',climate)
            self.assertNotIn('999',climate)
            self.assertNotIn('888',climate)
            self.assertNotIn('777',climate)
            self.assertIn('GDD',climate)
            genes,_=_evidence('杨凌地区产量性状最显著 SNP 对应哪些候选基因？',root)
            self.assertIn('GeneY',genes)
            self.assertNotIn('GeneOther',genes)
            (base/'explanation/gene_annotation/gwas_site_gene_summary.tsv').write_text(
                'batch\tsite\ttrait\tgwas_model\tgene_id\tmin_p_value\n'
                '2024_v1\tAnY\tYD_6500\tFarmCPU\tGeneOther\t1e-9\n')
            missing,_=_evidence('杨凌地区产量性状最显著 SNP 对应哪些候选基因？',root)
            self.assertIn('没有所问地点',missing)
            self.assertNotIn('GeneOther',missing)

    def test_all_eight_prompt_types_route_to_evidence(self):
        questions = [
            '当前运行完成到哪一步？',
            '杨凌地区 YD_6500 哪个模型表现最好？依据哪些评价指标？',
            '杨凌地区 YD_6500 的最显著 GWAS 标记对应哪些候选基因？',
            '杨凌地区 YD_6500 的显著 GWAS 候选基因富集到哪些 GO 或 KEGG 通路？',
            '杨凌地区 YD_6500 哪个气候因子对预测最敏感？',
            '杨凌地区 YD_6500 的模型、候选基因和气候结果能共同提示什么机制？',
            '如何在杨凌验证开花时间、温度与 YD_6500 之间的关系？',
            '后续如何改进杨凌地区 YD_6500 的材料选择和田间试验？',
        ]
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            for question in questions:
                answer,_=_evidence(question,root)
                self.assertTrue(answer.strip(), question)
                self.assertNotIn('可询问运行状态、训练批次', answer, question)

    def test_legacy_environment_reads_beyond_eight_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            folder=root/'results/08_prediction/explanation/YD_6500/GE'
            folder.mkdir(parents=True)
            for index in range(9):
                (folder/f'batch_{index}_environment_SHAP.tsv').write_text(
                    f'site\toffspring_id\tS1_tmean\nYaL\tA\t{index+1}\n')
            answer,sources=_evidence('杨凌地区 YD_6500 的环境 SHAP 有哪些？',root)
            self.assertIn('batch_8',answer)
            self.assertEqual(len(sources),9)


if __name__=='__main__':
    unittest.main()
