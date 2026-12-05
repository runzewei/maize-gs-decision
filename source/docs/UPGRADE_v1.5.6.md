# v1.5.6 GO/KEGG 英文名称修复

用户提供的 eggNOG 整理表 `GENE2GO_RefGen_v3.tsv` 包含 `TermID, TermName, Ontology`，`GENE2KEGG_RefGen_v3.tsv` 包含 `KO, PathwayID, PathwayName`。旧版只读取 GO 编号而把名称固定为“名称未提供”，因此无中文字体的服务器在图上显示方框并给出 Matplotlib `Glyph missing` 警告。旧版 KEGG 能读取部分通路名称，但 KO 列本身不含 KO 名称，也被填入中文占位符。

新版直接使用原表的英文 GO 名称与 KEGG 通路名称，保留编号和名称的配对关系。KO 名称仍可由可选的 `00_input/reference/functional_annotation/KEGG_ID_TO_NAME.tsv` 补充；没有该对照表时明确显示 `KO name unavailable`。缺少 GO/通路名称时同样使用英文占位文字。上述修复只改变结果表和图片标签，富集集合、P 值及 BH-FDR 算法不变。`annotation_status.json` 新增 `go_names_loaded` 与 `kegg_names_loaded`，便于检查名称覆盖率。

升级源码后，对现有运行目录补算第 08 阶段基因注释即可，不需要重新训练模型：

```bash
PROJECT=/hdd3/wrz/maize_gs_decision
ANALYSIS_ROOT=/hdd3/wrz/maize_gs_decision/runs/<ID>
python "$PROJECT/pipeline/scripts/08_prediction/09_annotate_genes.py" \
  "$ANALYSIS_ROOT" --config "$ANALYSIS_ROOT/config.json"
```

如果结果保存在项目顶层，将 `ANALYSIS_ROOT` 改为项目目录，并按原流程指定配置文件。确保服务器的 `00_input/reference/functional_annotation/` 下有两份原始 TSV。更新后检查 `results/08_prediction/explanation/gene_annotation/go_enrichment.tsv`、`kegg_enrichment.tsv` 以及对应 PNG。图中的动物通路名称是 KEGG 注释标签，解释玉米生物学意义时仍应查看命中的实际基因。
