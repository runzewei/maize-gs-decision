# v1.5.5 GWAS 圆图升级

本版参考用户提供的旧 GWAS 绘图脚本，修正 `07_plot_gwas_circular.R`。每个批次、地点、性状生成一张三模型圆形图，而不是把不同地点的关联点叠在同一环。外环按该批次 `GM.tsv` 中唯一 SNP 的 1 Mb 窗口计数着色，零 SNP 的窗口也显示；内环绘制该地点该性状下各模型**全部有效检验 SNP** 的实际 `−log10(P)`。红点表示达到该模型本次测试 SNP 数 Bonferroni 阈值的位点，红虚线表示阈值。超过图形 12 的极高得分只在显示层截断，原始 p 值不变。

本图由已有的标准化 GAPIT association TSV 重绘，不调用 GAPIT 重算模型。每张图均有 PNG 和 PDF，网页优先显示 PNG。运行索引 `results/07_gwas/tables/circular_plot_index.tsv` 新增 `Location` 列。旧的批次级圆图会在补图时清除，网页会展示新图。地点支持圆图继续按批次汇总。

在服务器上升级源码后，对现有运行目录执行：

```bash
PROJECT=/hdd3/wrz/maize_gs_decision
ANALYSIS_ROOT=/hdd3/wrz/maize_gs_decision/runs/<ID>
Rscript "$PROJECT/pipeline/scripts/07_gwas/07_plot_gwas_circular.R" "$ANALYSIS_ROOT"
```

若结果保存在项目顶层，将 `ANALYSIS_ROOT` 改为项目目录。补图要求已有 `results/07_gwas/input/{batch}/GM.tsv`、`tables/run_manifest_all.tsv` 和索引列指向的 association TSV；缺失组合会跳过。正式输出示例：`results/07_gwas/figures/circular/gwas_circos__2023__PuC__YD_6500.png`。

网页的“结果总览 → 九阶段证据 → 07 · GWAS”中可直接预览。绘图环境需安装 `data.table` 和 `circlize`；这一补图命令不需要 GAPIT。若要保留 GAPIT 自带的 `GAPIT.Association.Manhattans_Circular.pdf`，可在**重新计算**时设置 `GAPIT_NATIVE_PLOTS=1`；该设置不会从已保存 association 表恢复 GAPIT 原生文件。
