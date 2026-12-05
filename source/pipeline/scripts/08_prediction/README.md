# 玉米跨年度基因组预测：实际代码版

本包包含实际读取、训练、预测和评估实现，没有 TODO 占位步骤。
**本地模拟数据验证了 Python kernel_ridge 后端。BGLR R 后端已实现，但本交付环境没有 R，尚未执行验证。没有在你的真实玉米数据上运行。**

## 安装位置与运行

在服务器执行：

```bash
cd /hdd3/wrz/runze_v8/pipeline/scripts
7z x /path/to/08_prediction_final.zip
cd 08_prediction
python -m pip install -r requirements.txt
Rscript -e 'install.packages("BGLR", repos="https://cloud.r-project.org")'
python inspect_inputs.py /hdd3/wrz/runze_v8
# 按检查结果编辑 config/config.json 的输入路径、表头与生育期窗口。
bash run_all.sh /hdd3/wrz/runze_v8
```

压缩包顶层是 `08_prediction/`。旧文件可以保留在原来的 `08_prediction_final/`，无需删除。
本包不会调用该旧目录中的空脚本。
`run_all.sh`支持从任何工作目录执行：第一参数是项目根目录，第二参数可指定自定义JSON配置。

结果始终写入 `{root}/results/08_prediction/`，脚本和输入不被改写。
通过项目根目录的 `python run.py run` 运行时，阶段日志保存在 `results/logs/`，终端同步显示各阶段、模型、样本数、缺失覆盖率和错误。
失败会非零退出，不会在训练未完成时显示 DONE。

## 必须核对的配置

1. 已根据提供的v8_input_inventory.json填写全部输入：offspring_common的共同VCF、整理后的phenotype.tsv、environment/daily的10个天气CSV。只允许从00_input读取，不回退v7。
2. `phenotype_columns`映射ID、site、female_id、male_id；表型要求每个材料每个地点一行。目标性状配置在`traits`。
3. 环境字段已映射到YYYYMMDD/T2M_MAX/T2M_MIN/T2M/PRECTOTCORR/RH2M/ALLSKY_SFC_SW_DWN/WS2M/GWETROOT；日期按%Y%m%d解析。VPD没有直接列，暂不纳入。-999和-9999按缺失哨兵检查。
4. `windows`可按site设置 `["YYYY-MM-DD","YYYY-MM-DD"]`。留空表示整个天气CSV已经是该地生育期；否则必须配置截取时间，不能把全年数据当生育期。
5. **本包GDD默认是累计积温比例的五段 `[0,.2,.4,.6,.8,1]`、基温10℃、上下温度均限到30℃。它不是声称已复用未提供的旧GDD脚本。** 若旧方案不同，应修改基温、温度上限及分段边界后再比较历史结果。`temperature_cap:null`表示不限温。
6. 相同特征列名仅解决结构对齐；NA还可能来自空阶段、缺失天气、缺少辅助表型等。本实现逐项检查，不承诺“同列名一定没有NA”。
7. `backend`默认`bglr`。`kernel_ridge`是可运行、已验证的固定惩罚多核岭回归后端，**不是BGLR，也不是REML估计GBLUP**；输出包含backend，不混淆模型标签。岭惩罚`ridge_alpha`在配置中预先固定，没有测试集调参。
8. BGLR默认12000次迭代、4000次burn-in、thin=5。正式分析应查看保留的方差链并增加独立链检查收敛；本包不自动声称MCMC已收敛。

## 模型定义

|标签|核与辅助信息|
|---|---|
|G|线性加性基因组核 A|
|GE|A + 环境线性核 E（环境为随机主效应）|
|GXE|A + E + A⊙E|
|RKHS|基因型距离的Gaussian核，带宽仅用训练材料确定|
|GD|A + 同性状低密度表型线性核 L|
|GP|独立先验权重构建的加权加性核 P|
|DOM|A + 群体频率校正的显性核 D|
|FULL|P + E + P⊙E + L + D|

BGLR使用`ETA=list(list(K=..., model="RKHS"),...)`拟合各核的方差分量。
`model="RKHS"`是BGLR的核随机效应接口；G的核仍是线性的，不据此将G称为非线性模型。
FULL使用P替代未加权A，避免重复放入高度共线的两种加性核。
GD的D代表低密度信息，DOM的D核代表dominance；在输出核分量中低密度使用L以避免混淆。

训练使用材料唯一基因型估计频率与填补值，随后扩展到各地点观测。
基因型矩阵在保存模型时按材料压缩，多地点不重复保存同一基因型。
环境标准化用训练集的独立环境；训练均值、标准差、SNP筛选、带宽与核缩放保存在model.pkl。
预测脚本只加载保存模型，计算新观测到训练观测的交叉核，不训练、不读取测试高密度目标值参与预测。
BGLR训练后将后验均值效应投影到核保留特征向量，保存交叉核预测所需系数，并检查训练效应重构误差。

## CV与跨年度

2023按offspring_id重复10次80/20划分，每次同一个材料所有地点都同时进入训练或测试。
这是10次重复留出验证，**不是10次完整5折交叉验证**，与当前对话约定一致。
另用2023全部有效观测训练完整模型，分别预测2024_v1与2024_v2。
没有对2024重新拟合标准化或使用2024高密度目标值选择模型。
G+D/FULL要求预测时已获得低密度表型；缺失行被排除并记录覆盖率。

## 先验权重

已设置prior_variants为上游prior_snps_window_10000.tsv，优先复用已经映射的先验SNP，用CHROM:POS:REF:ALT匹配共同VCF；命中位点权重2，其余1，不重新映射基因。不在共同VCF中的位点只记录审计。仅在prior_weights与prior_variants均未配置或无权重差异时GP/FULL跳过。
如果已经有权重表，设置路径，格式：

```text
marker	weight
1:12345:A:G	2
```

未列出的共同SNP默认权重1。权重必须为正，位点按CHROM:POS:REF:ALT精确匹配。
独立文献候选基因可以用以下程序生成权重：

```bash
python build_prior_weights.py \
  --genes /actual/independent_prior_genes.txt \
  --gff /actual/maize.gff3 \
  --vcf /actual/train_2023.common_qc.vcf.gz \
  --flank 10000 --weight 2 \
  --output /hdd3/wrz/runze_v8/results/08_prediction/prior_weights.tsv
```

随后在config.json设置prior_weights路径。基因列表须与GFF3 gene记录ID或Name一致；染色体名必须与VCF一致，程序不偷偷替换。
先验应来自独立文献/资源。若先用全部2023目标表型做GWAS再用于2023 CV，会泄漏测试标签；这种场景必须逐训练折重做先验，本包未实现折内GWAS。

## 输出

|目录|内容|
|---|---|
|features|输入审计、环境特征、配置记录、三批数据缓存|
|cv|每次留出划分的材料清单|
|models|每个训练任务/性状/模型的预测工件、训练状态；BGLR还保存RDS与方差链|
|predictions|各地点预测、真实值、亲本ID、模型核分量、辅助信息覆盖情况|
|evaluation|分地与pooled的Pearson、Spearman、RMSE、MAE、Bias、Top5/10/20指标；CV均值与SD|
|selection|2024已有子代对应杂交组合的全排序与Top100|
|figures|性状×地点柱形比较图，PDF/SVG/300dpi PNG；YD预测选择散点图|
|explanation|加性SNP效应，以及给定基因型时的环境SHAP表和PDF|
|logs|全部步骤的终端日志|

评价同时提供native（各模型可评价样本）和common（同任务所有成功模型共有有效样本），模型柱形图使用common。
Top-K使用ceil(n×比例)，真实和预测同样取K个，按ID确定性打破并列。因此同K集合的Precision、Recall和F1数值相等；输出三者是定义所致，不是三份独立证据。
pooled排名混合多个环境，育种选择优先查看分地排名。交叉年只有一次预测，不编造误差棒；2023柱形图误差棒是重复留出间SD，并不是95%CI。
亲本选择只在已有子代基因型中排序，不能据此预测所有未测新杂交组合。跨年度评估不自动选择“最优模型”以避免在测试标签上选择后又报告同一测试集性能。

环境SHAP：E、A⊙E、P⊙E对环境特征是线性的，所以在给定基因型条件下可精确计算相对于训练环境边际背景的特征贡献，包括交互项。它不是所有SNP和环境联合博弈的SHAP，不是因果结论。Gaussian核的SNP SHAP未实现，输出的top_additive_snp_effects明确是线性标记效应。
仅4个2023训练环境限制跨年环境泛化，有限非NA预测不代表有足够环境学习能力。

基因注释与富集使用 `00_input/reference/functional_annotation/GENE2GO_RefGen_v3.tsv` 的 `TermID/TermName` 和 `GENE2KEGG_RefGen_v3.tsv` 的 `KO/PathwayID/PathwayName`。英文名称直接来自 eggNOG 整理表，图和结果表不再使用中文缺失占位符。KO 名称不包含在 `GENE2KEGG` 的四列中；若需要 KO 名称，可另提供 `KEGG_ID_TO_NAME.tsv`。缺少该表时显示 `KO name unavailable`，不影响富集统计。已有模型的补图方法见项目根目录 `docs/UPGRADE_v1.5.6.md`。

## 单独运行与测试

```bash
python 03_train_models.py /hdd3/wrz/runze_v8
python 04_predict.py /hdd3/wrz/runze_v8 --dataset all
python 05_evaluate.py /hdd3/wrz/runze_v8
python tests/smoke_test.py /tmp/runze_gs_smoke
```

测试脚本自动生成三批模拟数据、独立先验和天气，使用kernel_ridge跑完8步，检查分组CV、缺失辅助表型、公平比较集合、输出图和标签不泄漏。它不替代真实数据和BGLR验证。
`VERIFICATION.md`与`verification/smoke.log`记录本次实际验证结果。
