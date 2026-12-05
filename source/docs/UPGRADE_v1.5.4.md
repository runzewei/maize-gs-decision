# v1.5.4 升级与补图

完整源码包不包含 00_input、runs、results、models 和文献向量库。升级时保留服务器现有数据和结果，运行 python scripts/verify_frozen.py 检查源码。

## GWAS 圆图

07_collect_plot_gwas.R 继续汇总 GWAS 表，不再绘制旧曼哈顿图。07_plot_gwas_circular.R 读取已有 association TSV，按批次和性状生成每个模型的圆形轨道以及地点支持圆图，每张均有 PNG/PDF 两种格式。网页的 07 阶段只展示新版圆图。

已有 association 表时无需重算 GAPIT。将 ANALYSIS_ROOT 指向结果所在目录；若使用运行配置，则通常是 runs/<ID>：

```bash
PROJECT=/hdd3/wrz/maize_gs_decision
ANALYSIS_ROOT=/hdd3/wrz/maize_gs_decision/runs/<ID>
Rscript "$PROJECT/pipeline/scripts/07_gwas/07_collect_plot_gwas.R" "$ANALYSIS_ROOT"
Rscript "$PROJECT/pipeline/scripts/07_gwas/07_plot_gwas_circular.R" "$ANALYSIS_ROOT"
```

输出位于 results/07_gwas/figures/circular/，索引是 tables/circular_plot_index.tsv。按需设置 GS_BATCHES、GS_TRAITS、MODELS 环境变量。旧版 manhattan_<model>.pdf 与 web_manhattan/ 不再生成或展示；确认新图后可自行归档旧文件。

## GO/KEGG 富集

08 阶段网页在 GO/KEGG 页签展示所选性状、模型和效应分量的 PNG。图用名义 P 值绘制；绿色表示 BH-FDR ≤ 0.05。没有绿色条目时，蓝色条目只是探索性结果。

KEGG TSV 增加 term_id、term_name、term_type 和 term_display。KO 编号（如 K14488）和通路编号（如 ko04723）分开标记；原注释中相邻的编号与名称合并为同一条目。若原表没有名称，显示“名称未提供”。可在 00_input/reference/functional_annotation/KEGG_ID_TO_NAME.tsv 放置制表符分隔的“编号<TAB>名称”文件，或在 annotation.kegg_names/--kegg-names 指定路径。学术用户可在联网服务器手动执行 `python scripts/fetch_kegg_names.py`，使用 KEGG 官方 REST list/ko、list/pathway 接口生成对照表。程序运行不自动联网；接口使用条件见 https://www.kegg.jp/kegg/rest/ 。

补算注释和富集无需重训模型：

```bash
PROJECT=/hdd3/wrz/maize_gs_decision
ANALYSIS_ROOT=/hdd3/wrz/maize_gs_decision/runs/<ID>
python "$PROJECT/pipeline/scripts/08_prediction/09_annotate_genes.py" "$ANALYSIS_ROOT" --config "$ANALYSIS_ROOT/config.json"
```

若运行时有专用配置，将 --config 指向该配置。检查 results/08_prediction/explanation/gene_annotation/annotation_status.json 和 PNG。玉米结果中的动物通路名称只代表同源注释标签，解释时需检查对应基因与生物学适用性。
