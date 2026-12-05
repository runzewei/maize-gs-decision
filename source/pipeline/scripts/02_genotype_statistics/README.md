# 第二步：子代基因型统计与 LD 衰减

读取第一步的 `results/01_genotype_qc/common_filtered/{2023,2024_v1,2024_v2}.filtered.vcf.gz`，仅分析三批子代，不读取亲本。

如果第一步使用旧版脚本把结果写在 `01_qc/genotype/common_filtered/`，先建立 `results/01_genotype_qc/` 并将整个 `common_filtered/` 目录移到这里；过滤后的 VCF 无需重新计算。旧的第二步残留结果也可以移到 `results/02_genotype_statistics/`，然后重新运行本步骤。

## 安装与运行

在 `vcf_merge` 环境中一次性安装 PopLDdecay 和 R 的 `ggplot2`（环境内还需 `python3`、`Rscript`）：

```bash
conda activate vcf_merge
conda install -n vcf_merge -c bioconda -c conda-forge poplddecay r-ggplot2
cd /hdd3/wrz/runze_v8/pipeline/scripts/02_genotype_statistics
bash 02_run_genotype_statistics.sh /hdd3/wrz/runze_v8
```

将本目录四个脚本和 README 复制到 `pipeline/scripts/02_genotype_statistics/`（与 `pipeline/scripts/01_genotype_qc/` 同级），或者在解压目录中直接运行。可通过 `MAX_DIST_KB=500 THREADS=8` 调节 LD 距离与线程。若还没有 PopLDdecay，`SKIP_LD=1 bash 02_run_genotype_statistics.sh /hdd3/wrz/runze_v8` 可先得到 MR、MAF、PIC、Div 图。

若统计表与 PopLDdecay 的三个 `.stat.gz` 已经生成，只替换脚本并重新出图：

```bash
PLOT_ONLY=1 bash 02_run_genotype_statistics.sh /hdd3/wrz/runze_v8
```

默认 LD 图参照旧图使用 `r²=0.25` 水平虚线；可用 `R2_THRESHOLD=0.20` 调整。LD 曲线依 SNP 对数量加权、平滑并作单调下降展示；绘图时对支持 SNP 对很少的末端窗口做过滤。未经平滑的 `ld_decay_10kb.tsv` 保留，可用于核对真实 LD 数据。没有亲本 VCF 时不绘制亲本曲线。

## 输出

- `results/02_genotype_statistics/tables/{batch}.markers.tsv`：每个二等位 SNP 的缺失率 MR、MAF、PIC、Div；`{batch}.samples.tsv`：样本 MR；`batch_metric_summary.tsv`：三批汇总。
- `results/02_genotype_statistics/figures/marker_metric_distributions.pdf/.png`：参照旧图绘制三批子代四项指标分面箱线图，PNG 为 600 dpi。
- `results/02_genotype_statistics/ld/{batch}.stat.gz`：PopLDdecay 原始距离统计；`ld_decay_10kb.tsv`：按 10 kb 窗口、依 SNP 对数量加权的曲线数据。
- `results/02_genotype_statistics/figures/ld_decay_three_batches.pdf/.png`：三批子代 LD 曲线分面图；`ld_decay_three_batches_overlay.pdf/.png`：三批叠加比较；`ld_decay_{batch}.pdf/.png`：单批图；PNG 均为 600 dpi。
- `results/02_genotype_statistics/logs/{batch}_ld.log`：各批 LD 原始日志。

MR 指未调用的基因型比例，MAF 是二等位 SNP 中较小的等位基因频率；Div 定义为期望杂合度 `2pq`，PIC 为 `2pq - 2p²q²`。统计脚本跳过非 A/C/G/T 二等位 SNP 和无 GT 字段的记录，并在 `{batch}.summary.json` 中计数。原始 VCF 已填补、第一步又筛过缺失，MR 接近零是预期现象。第一步的 MAF 门槛按 2023 训练集确定，所以两个 2024 批次可出现 MAF 小于 0.05 或单态位点；LD 软件按各批的 `LD_MAF=0.05`、`LD_MISS=0.20` 再决定哪些位点参与每批 LD 计算，因此三批 LD 图不能简单解释为完全相同位点的 LD 差异。未对亲本做统计。
