# 重新生成 B73 RefGen v3 的 GO/KEGG 注释表

以下命令在 Linux 服务器的项目目录执行。先把本版本的
`scripts/build_reference_functional_tables.py` 上传到服务器对应路径；旧脚本只支持 v4/v5。
保留 `00_input/reference/` 根目录里的 `B73_RefGen_v3.fa` 和
`geno_annotation_v3.gff3`：目前程序仍按这两个路径寻找 v3 参考文件。
`B73v3/` 可作为统一保存原始参考文件的目录。

## 1. 核对输入和 eggNOG 数据库

```bash
cd /hdd3/wrz/maize_gs_decision
REF=00_input/reference
test -s "$REF/B73v3/Zea_mays.AGPv3.22.pep.all.fa"
test -s "$REF/B73v3/geno_annotation_v3.gff3"
test -s "$REF/B73v3/B73_RefGen_v3.fa"
grep -m 3 '^>' "$REF/B73v3/Zea_mays.AGPv3.22.pep.all.fa"
/home/wangy/miniforge3/envs/eggnog_mapper/bin/emapper.py --version
test -s /hdd3/wrz/runze_v6/07.GWAS_analysis/eggnog_data_v5/eggnog.db
test -s /hdd3/wrz/runze_v6/07.GWAS_analysis/eggnog_data_v5/eggnog_proteins.dmnd
```

蛋白 FASTA 应为 B73 AGPv3/RefGen v3，同一版本的 GFF3 应包含对应的
`GRMZM…` 和 `AC…_FG…` 等基因 ID。不能把基因组 DNA FASTA 作为蛋白输入。
建议使用之前成功运行的“每基因最长蛋白”注释结果；它对应的 GFF3 仍须是 v3。
全部蛋白异构体也可注释，转换时会合并同一基因的术语，但运行成本更高，
与最长蛋白产物的术语集合可能不同。两者不要混用。

## 2. 运行 eggNOG-mapper

```bash
mkdir -p "$REF/functional_annotation/eggnog_v3"
/home/wangy/miniforge3/envs/eggnog_mapper/bin/emapper.py \
  -i "$REF/B73v3/Zea_mays.AGPv3.22.pep.all.fa" \
  --itype proteins -m diamond --cpu 8 \
  --data_dir /hdd3/wrz/runze_v6/07.GWAS_analysis/eggnog_data_v5 \
  -o B73v3 --output_dir "$REF/functional_annotation/eggnog_v3"
grep -m 1 '^#query' "$REF/functional_annotation/eggnog_v3/B73v3.emapper.annotations"
```

若 `B73v3.emapper.annotations` 已存在，先换一个输出前缀或目录，避免混用旧产物。
中断后只有 `.emapper.hits` 完整存在时才可用 `--resume`；否则换前缀重新运行。
本次服务器尝试全异构体时 DIAMOND 在 `Masking reference` 阶段发生 segfault，
降低线程、块大小也没有解决；这不是 GO/KEGG 转换脚本的错误。
已成功的 v3 注释路径为
`/hdd3/wrz/runze_v6/07.GWAS_analysis/functional_annotation_eggnog/eggnog_mapper/B73_RefGen_v3.emapper.annotations`。
若该文件确实来自同版蛋白，可直接用于下一步，无须重跑 DIAMOND。

## 3. 下载官方名称表

GO 名称、BP/MF/CC 分类来自 Gene Ontology 的 `go-basic.obo`：

```bash
mkdir -p "$REF/functional_annotation/ontology"
wget -c -O "$REF/functional_annotation/ontology/go-basic.obo" \
  https://current.geneontology.org/ontology/go-basic.obo
```

KEGG 名称由项目现有 `scripts/fetch_kegg_names.py` 按所需编号调用 KEGG REST
`list/ko` 与 `list/pathway` 取得；这个步骤需要服务器能访问 `rest.kegg.jp`。
名称表只负责显示，不改变基因与术语的对应关系或富集 P 值。
先按第 4 节完成第一遍无名称表构建。若 KEGG REST 读取超时，可以从原有 KEGG 表提取**新表全部需要的通路名称**；
必须核对覆盖率，不能用一个未完成的名称文件继续构建。脚本如下：

```bash
STAGE="$REF/functional_annotation/eggnog_v3/staged_tables"
python - "$REF/functional_annotation/GENE2KEGG_RefGen_v3.tsv" \
  "$STAGE/GENE2KEGG_RefGen_v3.tsv" "$STAGE/KEGG_ID_TO_NAME.tsv" <<'PY'
import csv, sys
from pathlib import Path
old, new, output = map(Path, sys.argv[1:])
with old.open(encoding='utf-8', newline='') as f:
    names = {}
    for row in csv.DictReader(f, delimiter='\t'):
        ident, name = row['PathwayID'].strip(), row['PathwayName'].strip()
        if ident and name:
            if ident in names and names[ident] != name:
                raise SystemExit(f'名称冲突：{ident}')
            names[ident] = name
with new.open(encoding='utf-8', newline='') as f:
    needed = {r['PathwayID'].strip() for r in csv.DictReader(f, delimiter='\t') if r['PathwayID'].strip()}
missing = needed - names.keys()
if missing:
    raise SystemExit(f'缺少 {len(missing)} 个通路名称：{sorted(missing)[:5]}')
with output.open('w', encoding='utf-8', newline='') as f:
    writer = csv.writer(f, delimiter='\t')
    writer.writerows((ident, names[ident]) for ident in sorted(needed))
print(f'已核对 {len(needed)} 个通路名称')
PY
```

本次实际核对结果为 399 个通路名称，构建审计为 GFF3 基因 39,475、
蛋白行 34,130、映射率 1.0、GO 基因 14,845、KEGG 基因 16,347、
GO 名称 10,408、KEGG 通路名称 399。每次换输入都须重新核对审计，
不能把这些数字当成固定通过条件。

## 4. 先生成表，再补 KEGG 名称并重新生成

```bash
STAGE="$REF/functional_annotation/eggnog_v3/staged_tables"
ANNOT=/hdd3/wrz/runze_v6/07.GWAS_analysis/functional_annotation_eggnog/eggnog_mapper/B73_RefGen_v3.emapper.annotations
test -s "$ANNOT"
mkdir -p "$STAGE"
python scripts/build_reference_functional_tables.py \
  --reference-version v3 \
  --annotations "$ANNOT" \
  --gff "$REF/B73v3/geno_annotation_v3.gff3" \
  --go-obo "$REF/functional_annotation/ontology/go-basic.obo" \
  --output-dir "$STAGE"

# 联网可用时运行；超时则执行上一节的离线核对脚本，两者选一。
python scripts/fetch_kegg_names.py \
  --mapping "$STAGE/GENE2KEGG_RefGen_v3.tsv" \
  --out "$STAGE/KEGG_ID_TO_NAME.tsv"

python scripts/build_reference_functional_tables.py \
  --reference-version v3 \
  --annotations "$ANNOT" \
  --gff "$REF/B73v3/geno_annotation_v3.gff3" \
  --go-obo "$REF/functional_annotation/ontology/go-basic.obo" \
  --kegg-name-map "$STAGE/KEGG_ID_TO_NAME.tsv" \
  --output-dir "$STAGE"
cat "$STAGE/GENE2FUNCTION_RefGen_v3.audit.json"
head -n 3 "$STAGE/GENE2GO_RefGen_v3.tsv"
head -n 3 "$STAGE/GENE2KEGG_RefGen_v3.tsv"
```

应检查 `mapping_rate`、`go_genes`、`kegg_genes`、`go_terms_named`、
`kegg_pathways_named`，并确认未匹配例子符合预期。转换脚本在蛋白到同版本
GFF3 基因的映射率低于 80% 或没有 GO/KEGG 注释时会停止，不发布表。

## 5. 核对并发布

确认审计结果后再备份旧表，复制新表。`KEGG_ID_TO_NAME.tsv` 供图表显示 KO 名称。

```bash
BACKUP="$REF/functional_annotation/backup_v3_before_rebuild"
mkdir -p "$BACKUP"
cp -a "$REF/functional_annotation/GENE2GO_RefGen_v3.tsv" "$BACKUP/"
cp -a "$REF/functional_annotation/GENE2KEGG_RefGen_v3.tsv" "$BACKUP/"
cp -a "$STAGE/GENE2GO_RefGen_v3.tsv" "$REF/functional_annotation/"
cp -a "$STAGE/GENE2KEGG_RefGen_v3.tsv" "$REF/functional_annotation/"
cp -a "$STAGE/KEGG_ID_TO_NAME.tsv" "$REF/functional_annotation/"
```

这些表只会影响之后执行的基因注释与富集。已有结果图和 TSV 不会自动重算；
需要对目标运行重新执行分析的基因注释/富集阶段。若某账号使用的是旧表的
独立副本而非公共参考目录链接，也要更新该账号工作区的副本。

例如本次 `test` 账号的两份表是 10 月 2 日复制的独立文件，
`readlink -f` 指向账号目录本身，因此公共目录更新不会传播。确认该账号
当前没有运行分析后，备份账号旧表并同步新表：

```bash
USER_REF=/hdd3/wrz/maizegs_users/test/app/00_input/reference/functional_annotation
sudo -u maizegs_demo mkdir -p "$USER_REF/backup_before_v3_refresh"
sudo -u maizegs_demo cp -a "$USER_REF/GENE2GO_RefGen_v3.tsv" "$USER_REF/GENE2KEGG_RefGen_v3.tsv" "$USER_REF/backup_before_v3_refresh/"
sudo install -o maizegs_demo -g maizegs_demo -m 0644 "$REF/functional_annotation/GENE2GO_RefGen_v3.tsv" "$USER_REF/GENE2GO_RefGen_v3.tsv"
sudo install -o maizegs_demo -g maizegs_demo -m 0644 "$REF/functional_annotation/GENE2KEGG_RefGen_v3.tsv" "$USER_REF/GENE2KEGG_RefGen_v3.tsv"
sudo cmp "$REF/functional_annotation/GENE2GO_RefGen_v3.tsv" "$USER_REF/GENE2GO_RefGen_v3.tsv"
sudo cmp "$REF/functional_annotation/GENE2KEGG_RefGen_v3.tsv" "$USER_REF/GENE2KEGG_RefGen_v3.tsv"
```

GO/KEGG 表给出的是基因与术语的映射；GO 名称来自 `go-basic.obo`，
KEGG 名称来自经过核对的通路名称表。系统用模型可映射的背景基因做
超几何检验和 BH 校正。随附课程 PDF 展示的 clusterProfiler 工作流也使用
前景、背景、`TERM2GENE`、`TERM2NAME`、BH 校正与气泡图概念，
但默认运行脚本并未调用 R clusterProfiler；两种软件包的过滤阈值、
背景定义和数据库版本必须一致才可比较 P 值。
