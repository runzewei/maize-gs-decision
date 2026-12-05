# 第三步：训练批次与验证批次的群体 PCA

沿用旧流程的“三批样本合并 → LD 剪枝 → PLINK2 PCA → 作图与定量评价”。本项目第一步已对齐、筛选共同 SNP，因此本步骤直接读取 `results/01_genotype_qc/common_filtered/` 的三批 `*.filtered.vcf.gz`，不重复位点求交、不再对验证批次重新做 MAF 过滤。只处理 1–10 号染色体；脚本在严格检查 CHROM/POS/REF/ALT 与顺序后，合并三批样本并给每个样本加批次后缀。`sample_metadata.tsv` 保留原始子代 ID 与训练/验证标签。

## 运行

将本目录脚本解压到 `/hdd3/wrz/runze_v8/pipeline/scripts/03_population_pca/`。在包含 `plink2`、`python3`、`Rscript`、`r-ggplot2` 的环境中运行：

```bash
conda activate vcf_merge
bash /hdd3/wrz/runze_v8/pipeline/scripts/03_population_pca/03_run_population_pca.sh /hdd3/wrz/runze_v8
```

默认训练批次为 2023，验证批次为 2024_v1 与 2024_v2；只分析一个验证批次可设 `VALIDATION_BATCHES=2024_v1`。如果未提供验证批次，`VALIDATION_BATCHES=''` 会跳过 PCA。默认 LD 剪枝 `--indep-pairwise 50 5 0.2`、取 20 个 PC；可设 `THREADS=8 N_PCS=20`。只更新已有 PCA 的图表时可用 `PLOT_ONLY=1`。

## 输出

`results/03_population_pca/` 下：

- `merged/population.vcf.gz`：统一主染色体命名、样本加批次后缀的合并 VCF（普通 gzip，可顺序读取）；
- `plink/ld_pruned.prune.in` 和 `plink/pruned.*`：剪枝位点与 PLINK 数据；
- `pca/population.eigenvec`、`.eigenval`：PC 坐标及特征值；
- `tables/sample_metadata.tsv`、`PCA_scores_with_metadata.tsv`、`PCA_group_summary.tsv`、`PCA_PC_batch_effect.tsv`、`PCA_KNN_mixing_by_batch.tsv` 等：样本映射和定量结果；
- `figures/Figure_01_PCA_overview` 到 `Figure_05_PCA_batch_effect`：概览、批次高亮、PC 分布、scree、批次效应，各有 PDF 与 600 dpi PNG。遵循旧图设计，不画椭圆或凸包。

这里将训练与验证样本合并后共同拟合 PCA，目的是**描述群体结构及覆盖情况**。跨年预测模型若要使用 PC 作为输入特征，应在每个训练折中只用训练数据拟合 PCA，再将验证数据投影到训练轴，不能直接把这里的联合 PCA 分数当作模型特征。样本 PC 分离也可能反映家系结构或技术批次，不能仅凭图推断环境效应。Scree 图显示原始特征值，不把前 20 个特征值误当作全部变异并计算解释率。
