# v1.6.2 图形、KEGG 与知识问答修复

1. KO 是功能同源组，PathwayName 是通路名称；一个 KO 可对应多个通路。现在 KEGG 富集 TSV 新增 `linked_pathways`，列出 KO 所关联的全部通路 ID 与英文名称。若提供独立的 KO 名称表，`term_name` 仍保留真实 KO 名称；未提供时该字段留空，不把通路名误称为 KO 名。图中也展示关联通路。旧的统计与背景集未变。
2. 地点支持圈图现在使用 `location_support_all_markers.tsv`，绘出每个性状已检验的全部 SNP。支持数 0 的点作为浅色背景；至少一个地点达到 Bonferroni 阈值的点有醒目填色与深色描边。`location_supported_hits.tsv` 仍只含显著候选位点。

已有 GAPIT 关联结果和模型解释结果时，可在 Linux 分析环境按顺序重绘，无需重训模型：

```bash
cd /hdd3/wrz/maize_gs_decision
ROOT="$PWD"  # 如果结果保存在 runs/<run_id>，改为该运行目录
Rscript pipeline/scripts/07_gwas/07_collect_plot_gwas.R "$ROOT"
Rscript pipeline/scripts/07_gwas/07_plot_gwas_circular.R "$ROOT"
python pipeline/scripts/08_prediction/09_annotate_genes.py "$ROOT"
```

运行前确认 `ROOT/results/07_gwas/associations/`、`ROOT/results/08_prediction/explanation/top_additive_snp_effects.tsv` 及项目的 `00_input/reference/GENE2KEGG_RefGen_v3.tsv` 均存在。若服务器使用旧源码，应先将 v1.6.2 源码覆盖到项目目录。完整 Docker 镜像必须重新构建，旧镜像不会自动获得修复。

知识问答在已有文献向量库与 DeepSeek API 可用时，按问题组织简洁答案，在有直接文献支持的句子后附 `[P编号]`；检索未覆盖但模型能可靠回答的内容标注“模型知识补充”，不生成虚构引文。没有检索命中时仍可通过已配置的大模型回答。原文、作者、年份和 DOI 可在网页的来源展开区核对。
