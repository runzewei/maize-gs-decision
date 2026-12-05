# 日期解析、进度与输出补丁

## 日期问题

第05步代码支持紧凑YYYYMMDD、数值日期末尾.0清理、普通日期字符串，以及YEAR+MM+DD和YEAR+DOY。08旧代码误把日期固定按%Y%m%d解析，且把日期无效和重复合为一个错误。仅凭旧日志不能确定实际文件是格式问题还是重复日期。

本补丁采用与第05步兼容的解析策略，并支持混合紧凑/普通日期。读取UTF-8失败时同第05步一样尝试GB18030。无效日期/重复日期分别计数，并保存audit/{batch}_{site}_weather_date_errors.tsv（原值、CSV行号、解析结果）。真正重复记录不会被偷偷删除。控制台打印实际使用的日期列和日期范围。

## 安装

在pipeline/scripts目录解压本补丁覆盖文件，进入08_prediction：

```bash
python -m pip install -r requirements.txt
bash run_all.sh /hdd3/wrz/runze_v8
```

补丁不会覆盖config/config.json，不改写原始输入，保留乘号乱码的证据式修复。脚本位置仍是用户后来确定的pipeline/scripts/08_prediction，结果仍在results/08_prediction。

## 进度与日志

安装tqdm后使用真实tqdm：VCF读取计数/速度、模型训练总任务进度、预测模型进度、解释模型进度。未安装时明确提示并使用逐行进度日志，不把模拟输出称为tqdm。BGLR原有verbose迭代输出保留。run_all.sh的tee持续保存标准输出与标准错误到logs/run_时间.log。记录缺失覆盖、跳过模型、训练状态和失败退出。

## 已实现的功能范围

|功能|实现与边界|
|---|---|
|2023 CV|材料分组10次80/20留出；同一材料全部地点一起划分；不是完整5折CV|
|跨年度|2023全数据训练，2024_v1/v2独立推理；预处理参数只拟合训练集|
|策略|G、GE、GXE、Gaussian RKHS、GD、GP、DOM、FULL；GD=低密度表型辅助，DOM=显性核|
|后端|BGLR核随机效应训练已写入；Python kernel_ridge已执行测试；不是声称两种后端完全等价|
|环境|GDD五段比例、统一字段和训练标准化；缺失天气仍严格报错；未声称复现未提供的旧GDD脚本|
|先验|直接读取上游窗口SNP表；命中共同SNP权重2，其余1；不重复基因映射|
|指标|Pearson/Spearman、RMSE/MAE/Bias、Top5/10/20 recall/precision/F1；分地+pooled；模型共有样本与原覆盖两种集合|
|指标文件|metrics.tsv、cv_summary.tsv，并增加2023_cv_metrics.tsv、2024_prediction_metrics.tsv|
|图|性状×地点柱形图、Pearson热图、YD选择散点图|
|解释|环境条件SHAP（含线性环境核的G×E交互）；加性SNP效应表及PDF；输出镜像到shap目录|
|组合|所有已测基因型子代对应组合按模型/地点排序；best_crosses.tsv由2023 CV的分地平均Pearson选择策略，不用2024目标选择模型|
|缺失功能|没有Gaussian/显性等非线性核的完整SNP SHAP；不能推荐没有子代基因型的新杂交组合|
|验证限制|没有在此环境实际执行R/BGLR，没有拿到真实天气数据行；模拟流程通过不代表真实全流程已经通过|

GD/FULL预测时须有低密度表型；缺失行明确报告并排除。没有有效先验权重差异时GP/FULL明确跳过。所有成功模型的性能比较图用共同评价材料。

指标文件名与图、SHAP输出新增；没有用空文件或打印提示充当功能。best_crosses是已测组合中的模型排序，不是数学意义上的全空间最优保证。

## 验证

- 日期单元测试覆盖紧凑、.0、ISO、斜线、混合、年月日、积年日、无效和重复：通过。
- 3批模拟数据、8个模型策略、2次分组留出、24个训练工件、独立预测、各指标、图和解释：通过。
- 检查分年度指标文件、heatmaps、分批预测、best_crosses、SNP效应PDF存在：通过。
- 本地未安装tqdm，模拟流程验证了逐行回退；真实tqdm分支依赖requirements.txt安装，尚未在本地执行。R后端也未执行。
