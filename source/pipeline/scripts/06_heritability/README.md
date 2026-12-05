# 06：子代 SNP 遗传力与热图

按批次读取第 01 步过滤后的共同 SNP VCF，转换玉米 `Chr1…Chr10` 为 GCTA 可识别的 `1…10`，用 PLINK2 转换 `bed/bim/fam`，每批次构建一个 GRM。按地点、性状和密度读取第 04 步的 **observed.tsv**，依据 `offspring_id` 严格匹配 GRM 的 FID/IID，GCTA 单性状 REML 估计 SNP 遗传力 `V(G)/Vp` 和标准误。GRM 每批建一次，各地点利用相同 GRM 和本地点实测表型；不会将 2023、2024 子代强行合在同一 GRM 中。也不根据实测高密度表型筛选子代建 GRM。

## 输入

- `results/04_phenotype_qc/processed/{2023,2024_v1,2024_v2}.observed.tsv`；必须有 `batch,site,offspring_id` 和至少一个 `性状_5000` 或 `性状_6500` 数值列。不同地点一行对应一个子代，无观测的表型格子留空或 NA。
- `results/01_genotype_qc/common_filtered/{batch}.filtered.vcf.gz`。也识别旧目录 `01_qc/genotype/common_filtered/`；2023 还识别 `2023_train_plink_filter.vcf.gz`。输入可以是 BGZF 或普通 gzip，因为用 Python 顺序读取。
- 可执行程序 `plink2`、`gcta64`；Python 包 `pandas, numpy, matplotlib`。依赖提前装在同一 conda 环境里，运行时不自动联网安装。

## 命令

```bash
ROOT=/hdd3/wrz/runze_v8
conda activate vcf_merge
bash "$ROOT/pipeline/scripts/06_heritability/06_run_gcta_heritability.sh" "$ROOT"
```

环境变量 `PLINK2`、`GCTA` 可指定可执行程序路径；`THREADS=8`、`MIN_N=30` 可调。额外传 `--rebuild-grm` 可强制重建 PLINK 文件和 GRM（例如输入 VCF 更新后）；不传则复用已生成文件。中途失败可直接重跑，所有 REML 任务仍会重新计算。中间文件放在 `results/06_heritability/work/`，日志放在 `logs/`。

## 输出与判读

- `results/06_heritability/tables/snp_heritability_by_site_trait.tsv`：每个批次×地点×性状的 `n_observed`、`h2`、`se`、`n_gcta`、状态与日志提示；缺数据、不收敛或不合理的估计不会补一个看似正常的值。
- `results/06_heritability/figures/snp_heritability_heatmap.pdf` 与同名 300 dpi PNG：三批分面，行是性状与密度，列是地点；每格是 **h²（标准误）**，颜色统一固定在 0–1；灰格为未得到有效估计。适合论文排版的矢量 PDF 可直接用作初稿图。
- `results/06_heritability/pheno/`：写给 GCTA 的无表头三列表型 `FID IID value`；`reml/` 保存原始 `.hsq`，便于复核。

**解释边界：**这估计的是特定地点、特定密度下、当前基因型标记 GRM 解释的 SNP 遗传力，不能直接称为跨环境广义遗传力，也不能据此推断密度处理的因果效应。若对已填补表型计算遗传力，会把随机森林的预测结构引入方差估计，因此此脚本仅用实测值。结果表的 `lrt_p` 若 GCTA 输出，仅保留原始数值；热图不把 `h²/SE` 当显著性检验。样本数 150 的 2024_v2 标准误可能较大，应结合标准误一起读。原脚本涉及的双性状遗传相关不在这一步运行。
