# 第一步：训练集 SNP 过滤与密度分布

## 运行前

1. 已完成三批 VCF 样本及 SNP 顺序核对；输入使用 `00_input/genotype/offspring_common/{2023,2024_v1,2024_v2}/genotype.vcf.gz`。
2. 使用 `00_input/reference/B73_RefGen_v3.fa`；脚本每次先用 `samtools faidx` 从 FASTA 重建 `.fai`，校验后覆盖此前复制的旧索引。要确认 VCF 与它使用同一参考基因组版本。`geno_annotation_v3.gff3` 留待后续基因注释/先验分析，此步骤不使用。
3. 环境中有 `samtools`、`plink2`、`python3`、`Rscript`。先在 `vcf_merge` 中安装一次 R 包 `CMplot`；`bgzip` 可选：不存在时使用 Python 内置的普通 gzip。

```bash
bash 00_setup_R.sh vcf_merge
conda activate vcf_merge
```

安装完成后可用 `Rscript -e 'packageVersion("CMplot")'` 检查；R 表达式须交给 `Rscript -e`，不能直接粘贴到 zsh。分析脚本不在运行时安装软件包。

```bash
mkdir -p /hdd3/wrz/runze_v8/00_input/reference
bash 01_filter_genotypes.sh /hdd3/wrz/runze_v8
```

若 FASTA 在别的位置：

```bash
FASTA=/path/to/the_matching_reference.fa bash 01_filter_genotypes.sh /hdd3/wrz/runze_v8
```

如果已经得到 `snp_positions.tsv`，只重建参考索引并补绘图片，不重复运行 PLINK2：

```bash
PLOT_ONLY=1 bash 01_filter_genotypes.sh /hdd3/wrz/runze_v8
```

## 方法与输出

PLINK2 在**2023 训练材料**的共同 SNP VCF 上执行 `--snps-only --maf 0.05 --geno 0.2`。然后按 `CHROM:POS:REF:ALT` 从三批**原始共同 VCF**中取同一套位点，保留它们原来的样本与等位基因编码。若安装了 `bgzip` 输出 BGZF；否则输出普通 gzip，仍可被 PLINK2 顺序读取，但不能直接建立 tabix 索引。压缩类型记录在 `filter_summary.json`。

输出目录 `results/01_genotype_qc/common_filtered/`：

- `2023.filtered.vcf.gz`、`2024_v1.filtered.vcf.gz`、`2024_v2.filtered.vcf.gz`：模型阶段输入，三个文件的位点和排列顺序一致；
- `filter_summary.json`：每批过滤前后位点数及样本数；
- `snp_positions.tsv`：最终位点坐标；
- `cmplot_snp_density/`：CMplot 1 Mb 窗口 PDF/PNG 与绘图输入；
- `2023_train_plink_filter.log` 和同名前缀的 VCF：PLINK2 原始筛选记录。

旧流程 `bcftools view -v snps`、`tabix`、`bcftools query` 是从 VCF 获取 SNP 坐标的一种方式。这里的 `snp_positions.tsv` 由已经通过 PLINK2 筛选、并在三批共同 VCF 中核对顺序的位点直接写出；绘完整密度图不需要随机访问 VCF，因此不需要先建立 tabix 索引。普通 gzip 输出如果将来要按区间随机查询，再转 BGZF 并建立索引。`samtools faidx --fai-idx` 需要支持此参数的 samtools 版本。

不分别在两批 2024 测试集重新做 MAF/缺失率筛位点，否则会得到不同 SNP 特征列，并在确定输入特征时引入测试集信息。原始子代 VCF 保存在 `00_input/genotype/offspring_raw/`，此步骤不覆盖原始文件。
