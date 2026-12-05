# 07：YD、PH、EH 的 GAPIT GWAS

在 `pipeline/scripts/07_gwas/` 放置本包的脚本，结果全部写入 `results/07_gwas/`。默认对三批子代分别做 GWAS，各批次按地点、性状（YD/PH/EH）和密度（5000/6500）分析。模型沿用旧流程：`MLM,FarmCPU,Blink`，前三个主成分由 GAPIT 内部计算。仅使用第 04 步的 **observed.tsv** 非缺失实测值；不把随机森林填补值作为 GWAS 性状。默认分析数：2023 四地 4×6×3；2024_v1、2024_v2 各三地 3×6×3，合计 180 次（不足 `MIN_N` 或性状不变者跳过）。

## 前置输入

- `results/01_genotype_qc/common_filtered/{2023,2024_v1,2024_v2}.filtered.vcf.gz`；兼容旧目录 `01_qc/genotype/common_filtered/` 以及 2023 的 `2023_train_plink_filter.vcf.gz`。普通 gzip/BGZF 均可顺序读取。
- `results/04_phenotype_qc/processed/{batch}.observed.tsv`。
- 可选 `00_input/reference/B73_RefGen_v3.fa.fai`，用于环形图染色体物理长度；不存在时用 SNP 最大坐标。
- Python 3 标准库、`Rscript`、R 包 `GAPIT`、`data.table`、`circlize`。随附 `environment.yml` 提供 Python/R 和绘图包的独立环境；GAPIT 可使用已安装的 R 包，或把本地 `gapit_functions.txt` 的路径传给 `GAPIT_SOURCE`。运行时不联网安装。

## 运行

若当前 `vcf_merge` 环境缺少绘图包，可先在服务器上执行 `conda env create -f "$ROOT/pipeline/scripts/07_gwas/environment.yml"`，然后改用 `conda activate runze_gwas`；这只安装基础运行环境，GAPIT 本身仍需已安装或由 `GAPIT_SOURCE` 指向本地源文件。

```bash
ROOT=/hdd3/wrz/runze_v8
conda activate vcf_merge
bash "$ROOT/pipeline/scripts/07_gwas/07_run_gwas.sh" "$ROOT"
```

可以按需设置：

```bash
MODELS=MLM,FarmCPU,Blink PCA_TOTAL=3 MIN_N=30 \
GAPIT_SOURCE=/path/to/gapit_functions.txt \
bash "$ROOT/pipeline/scripts/07_gwas/07_run_gwas.sh" "$ROOT"
```

若已在同一 R 环境安装 `GAPIT`，省略 `GAPIT_SOURCE`。`MODELS=FarmCPU` 可先进行较短的试跑；全量运行时清除这个设置。默认 `FORCE=0`，非空的成功结果文件会复用；输入或参数改变后设置 `FORCE=1` 重跑。圆形 GWAS 图为每个批次、地点和目标性状分别绘制所选模型的轨道；`MODELS` 控制模型轨道。`GAPIT_NATIVE_PLOTS=1` 另可在重新计算时保留 GAPIT 自带图。

## 输出

```
results/07_gwas/
├── input/{batch}/GD.tsv, GM.tsv, sample_id_map.tsv, Y_{site}.tsv
├── associations/{batch}/{site}/{trait_density}/{model}.tsv
├── logs/{batch}.log
├── tables/run_manifest_all.tsv
├── tables/gwas_summary_by_site_trait_model.tsv
├── tables/location_supported_hits.tsv
├── tables/location_support_all_markers.tsv
└── figures/circular/
    ├── gwas_circos__{batch}__{site}__{trait}.png/.pdf
    └── location_support_circos__{batch}.png/.pdf
```

新版只生成上述圆形图。每张 PDF 都有同名 PNG，网页可直接预览。外圈按该批次 `GM.tsv` 的唯一 SNP 在 1 Mb 窗口中的数量着色，包括没有 SNP 的窗口；内圈每个模型保留该地点该性状的全部有效关联点，纵轴是实际 `−log10(P)`，红点和红虚线分别代表达到 Bonferroni 阈值的 SNP 和该阈值。极高的 `−log10(P)` 在图顶端截断至 12，数值仍保留在 association TSV。地点支持图展示全部检验 SNP：浅色小点是未超过阈值的背景，带深色边框的彩色点至少在一个地点超过 Bonferroni 阈值，颜色表示显著地点数。旧版 `manhattan_<model>.pdf` 与 `figures/web_manhattan/` 不再生成且网页不再展示；以前保留在结果目录的旧文件可自行归档。

已有 GWAS association 表时无需重新计算 GAPIT，直接运行：

```bash
Rscript "$ROOT/pipeline/scripts/07_gwas/07_collect_plot_gwas.R" "$ROOT"
Rscript "$ROOT/pipeline/scripts/07_gwas/07_plot_gwas_circular.R" "$ROOT"
```

该脚本会写 `tables/circular_plot_index.tsv`。若某性状没有足够的实测表型，索引中不包含该图。

`location_support_all_markers.tsv` 保留支持数为 0 的检验位点供地点支持圈图绘制背景；候选位点表仍只含支持数大于 0 的位点。`location_supported_hits.tsv` 里的 `LocationSupport` 指 **同一批次内** 某 SNP 对同一性状/密度在几个地点至少由一个模型达到阈值。每个地点、每个模型的阈值为 `0.05 / 当次实际测试 SNP 数`。地点之间共享部分材料和环境结构，不应把这个计数读成独立重复验证；按多个模型择优也未再对模型数做校正，候选位点需要结合独立年份、连锁不平衡区域与功能证据复核。三批结果不会合并为一个总体 p 值。`results/07_gwas/associations/` 保留原始逐位点 p 值，`run_manifest_all.tsv` 记录分析失败或样本不足的组合。

本步骤不依赖 GFF3 注释；如果需要候选基因注释，可在下一步单独利用同一 B73 RefGen_v3 的 GFF3 对候选位点做窗口和基因重叠分析。
