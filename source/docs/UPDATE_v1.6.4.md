# v1.6.4 GWAS 最终绘图修复

失败位置是 `07_plot_gwas_circular.R` 的地点支持圈图。`circlize::circos.points()` 接受 `x/y/pch/col/cex/bg`，不接受 `lwd`；原脚本在显著点上增加 `lwd=0.9` 后抛出 `unused argument`。本版移除该参数，仍使用 `pch=21` 的填充色和边框突出超过地点 Bonferroni 阈值的 SNP。严格参数测试会防止相同错误再次进入发布包。

用户日志显示两个批次的 GAPIT 关联计算（2023 的 36 个、2024_v1 的 27 个）和地点支持表均已完成，因此不用重新计算 GAPIT。更新源码后，最快恢复圈图的方法：

```bash
cd /hdd3/wrz/maize_gs_decision
Rscript pipeline/scripts/07_gwas/07_plot_gwas_circular.R \
  /hdd3/wrz/maize_gs_decision/runs/2023_to_2024_v1_7842a3068e
```

这条命令只修复 PNG/PDF，不修改网页记录的阶段状态。要把第 07 步状态变成完成并继续第 08–09 步，在“运行设置”选择**与原任务完全相同**的训练批次、预测批次和目标性状，设置起始阶段 07、结束阶段 09，保持“强制重跑所选阶段”关闭，再点“启动分析 / 断点续跑”。第 07 步会重新准备和汇总输入，但已有有效 association TSV 将标记 `reused`。请确认页面显示的运行 ID 仍是 `2023_to_2024_v1_7842a3068e`。

日志中的“12 个子代亲本记录冲突”是第 04 步保留原始记录并生成审计表的警告，未导致 GWAS 停止；若后续要按亲本推荐杂交组合，应核对 `results/04_phenotype_qc/tables/parent_conflicts.tsv`。
