# v1.6.14：基因参考表与富集图升级

## 内置 BioMart 表

内置 `knowledge/reference/B73v5_Ensembl_Plants_BioMart.tsv`，来自用户在 2026-10-14 提供的 Ensembl Plants 玉米 `Zm-B73-REFERENCE-NAM-5.0` 导出，共 44,303 个唯一 Gene stable ID。字段是 Gene stable ID、Gene start/end (bp)、Chromosome/scaffold name、Gene name、Strand、Gene description、Gene type。页面在“结果总览 → 08_prediction → SNP → 候选基因”默认使用此表。取消勾选可上传其他 UTF-8 CSV、TSV 或 TXT；TXT 必须是带同样表头的逗号或制表符分隔文本。

v3/v4 分析只用官方 MaizeGDB v3/v4→v5 ID 表中的双向唯一关联连接 v5 BioMart 信息；歧义 ID 仍保持未匹配。此关联不会转换 SNP 坐标，也不会改变按原版本 GFF3 和 GO/KEGG 表计算的富集。

## 富集图

脚本仍以实际保留 SNP 可映射的基因为背景，执行超几何检验与 BH 校正。图改为气泡图：横轴为前景命中比例，点大小为命中基因数，颜色为 `-log10(BH-FDR)`。仅绘制 FDR ≤ 0.05、命中数和背景有效的前 15 项；无显著项时不生成图，完整统计仍写入 TSV。KO 的关联通路保留在 `linked_pathways` 列，不再塞入图的纵轴标签。PNG 为 300 dpi，PDF 为矢量图。

附带的《富集分析》课件展示 clusterProfiler 的 `enricher`/`dotplot` 思路。当前默认脚本没有调用 R clusterProfiler；因此图的外观采用其常见气泡图编码，但 P 值来自平台现有检验。若用 clusterProfiler 复核，须固定相同的前景、背景、`TERM2GENE`、`TERM2NAME`、最小命中数及 BH 参数；包默认的基因集大小过滤可能改变结果。

## 服务器升级与已有运行

按 [服务器部署指南](LOCAL_SERVER_DEPLOYMENT.md) 上传并解压 v1.6.14 源码 ZIP、更新 `.env` 的 `GS_SOURCE_ARCHIVE`、重启 `maizegs-localhub`，然后在 JupyterHub Home 停止并重新启动已有个人服务。旧结果中的 BioMart 附加表和 GO/KEGG 图片不会因为更新源码自动重算。

先按 [B73 v3 功能注释重建指南](REBUILD_B73V3_FUNCTIONAL_ANNOTATION.md) 确认公共与目标账号工作区的两张基因级表已经同步。在目标账号没有分析任务运行时，可在账号工作区重新执行基因注释与富集；将 `<RUN_ID>` 换成下拉列表中的运行目录名：

```bash
APP=/hdd3/wrz/maizegs_users/test/app
RUN="$APP/runs/<RUN_ID>"
# 使用该账号个人服务所用的 Python 环境和系统身份执行，不要在公共项目根目录混用结果。
sudo runuser -u maizegs_demo -- \
  /home/wangy/miniforge3/envs/maize_gs_decision/bin/python3.11 \
  "$APP/pipeline/scripts/08_prediction/09_annotate_genes.py" "$RUN" \
  --config "$RUN/config.json"
```

若该运行的配置不在 `RUN/config.json`，先检查 `ls "$RUN"` 并使用实际配置路径。运行后核对 `results/08_prediction/explanation/gene_annotation/annotation_status.json`、GO/KEGG TSV 和新 PNG/PDF。网页中已有的 BioMart 附加表需要再次点击“核对 ID 并附加基因信息”，才会读取内置表并规范旧坐标显示。
