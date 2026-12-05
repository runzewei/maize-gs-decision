# 第四步：表型缺失检查、missForest 填补及观测值分析

默认输入：`00_input/phenotype/{2023,2024_v1,2024_v2}/phenotype_raw.tsv`，即各地点原始 CSV 合并后的表型。要求 `year`、`batch`、`site`、`offspring_id`、`female_id`、`male_id` 和至少一个 `性状_5000` / `性状_6500` 表型列。脚本按各批次、各地点分别运行随机森林填补；不填补亲本 ID，不把不同地点的数据合在一起训练。参数沿用旧脚本 `ntree=100`、`maxiter=10`、`variablewise=TRUE`、`parallelize="no"`，随机种子固定。整列全缺失仍保留 NA。原始文件中 `-`、`/`、`未测` 等显式缺失标记视为 NA；无法识别的非数值文本也记为 NA，并在审计表中逐条保留原值和行号。

## 输入数据

本步骤直接读取 `00_input/phenotype/{batch}/phenotype_raw.tsv`，不再包含复制原始 CSV 的脚本。已有的 `phenotype.tsv` 可使用 `INPUT_FILE=phenotype.tsv` 单独重跑。`phenotype_raw.tsv` 应包含批次、地点、子代和亲本列，以及需要分析的 `_5000`、`_6500` 性状列；原始 CSV 合并步骤属于输入数据准备，不由该 QC 入口重复执行。合并脚本 `04_merge_raw_phenotypes.py` 仅供已将逐地点 CSV 放入 `raw_sites/` 的情况手动使用。

运行设置中的 `GS_TRAITS` 指下游建模目标。第 04 步按这些目标的性状名选择列，但自动纳入原始输入中同一性状的 5000 和 6500 两种密度：例如只选 `ED_6500` 建模，若原始表有 `ED_5000`，质控仍会处理两列并计算配对 Wilcoxon 检验。未测得伴随密度时只绘已有密度，分面注明无法进行配对检验；绝不从填补值或其他批次构造不存在的实测配对。

若同一地点的同一子代在原始数据中重复，脚本停止并报告，避免配对检验重复计数或丢失重复测量。

## 依赖与运行

一次性在 `vcf_merge` 环境中安装 `missForest` 与 `ggplot2`（此步骤不需要 doParallel，因为填补参数明确设置为 `parallelize="no"`）：

```bash
conda activate vcf_merge
conda install -n vcf_merge -c conda-forge r-missforest r-ggplot2
mkdir -p /hdd3/wrz/runze_v8/pipeline/scripts/04_phenotype_qc
unzip -o runze_v8_step04_phenotype_qc.zip -d /hdd3/wrz/runze_v8/pipeline/scripts/04_phenotype_qc
bash /hdd3/wrz/runze_v8/pipeline/scripts/04_phenotype_qc/04_run_phenotype_qc.sh /hdd3/wrz/runze_v8
```

使用更新后的脚本必须完整运行一次（不要设 `PLOT_ONLY=1`），覆盖旧的零缺失统计。`tables/phenotype_source.txt` 记录本次分析的输入文件名。只重新出图和检验可设 `PLOT_ONLY=1`；调节 `NTREE`、`MAXITER` 或切换输入时需完整重跑。

## 输出

`results/04_phenotype_qc/processed/` 每批有三个 TSV：

- `{batch}.observed.tsv`：原始观测值，性状列统一为数值，原始缺失保留 NA；
- `{batch}.imputed.tsv`：仅填原先缺失的性状格子，不改实测值；
- `{batch}.missing_mask.tsv`：相同顺序的键列与性状列，1 表示原始缺失，0 表示真实观测。整列全缺失的格子仍为 1，填补结果保持 NA。

`tables/non_numeric_phenotype_values.tsv` 记录原始非数字内容（区分显式缺失标记与异常文本），包含批次、地点、子代、来源文件、原始输入行号、性状和原值；请检查 `classification=unrecognized_text` 的条目，以免把错误录入的实测值当作缺失。`tables/` 还有地点×性状缺失率、各地点填补前后缺失数与耗时、`missForest` 返回的逐列 OOB 估计值、两密度配对 Wilcoxon 检验和同批次跨地点配对 Wilcoxon 检验。两类配对 Wilcoxon 检验分别在各批次内用 Holm 法校正；新增 `site_friedman_observed.tsv` 用完整配对的子代比较同批次多个地点的总体差异。配对单位均为同一 `offspring_id`，只用未填补的实测值。OOB 是填补误差估计，不是下游预测模型的准确率。

同一子代在不同地点出现不同亲本时，原始 `female_id`、`male_id` 均保留；冲突行写入 `tables/parent_conflicts.tsv`，每个子代的状态写入 `tables/parent_link_status.tsv`。这不会阻断表型填补，但**冲突子代不能直接用于亲本组合推荐**，须核对来源后再确定组合。未自动选择某一行的亲本。

`figures/` 按批次输出原始缺失率热图（计数与百分比）、每个性状的密度比较箱线图、按地点分面的双密度核密度图、按密度分面的跨地点核密度图；标注 Wilcoxon 或 Friedman 的 Holm 校正 p 值，PDF 和 300 dpi PNG 同时输出。性状从输入列名自动识别：如果只有 PH、EH、YD，只为这三个性状绘图。旧版图文件不会自动删除，请以 `raw_missing_rate_*`、`observed_density_box_*`、`density_distribution_*` 和 `site_distribution_*` 为准。

**建模约束：**本步骤填补了不同表型列，属于表型描述和数据整理。验证集的高密度产量/其他目标性状，即使已填补，也不能作为跨年预测评分的真实标签；评价必须使用 `observed.tsv` 中的非缺失值。训练集交叉验证同样不能在拆分之前用全数据的填补结果作为验证标签或特征。G+D 的低密度表型输入也要区分真实已测和填补值；若使用填补值，填补模型需在每个训练折中单独训练，避免高密度目标及验证标签进入特征构造。
