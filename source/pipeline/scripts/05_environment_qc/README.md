# 第 05 阶段：环境分析与可视化

输入为所选批次每地点一份逐日天气 CSV，默认路径 `00_input/environment/daily/{batch}/weather_{batch}_{site}.csv`。`05_analyze_environment.py` 审核日期、年份、缺失值和原始环境因子，并调用 `05_plot_selected_environment.py` 为所有运行生成统一的参考布局。`05_plot_integrated_environment.py` 提供 16 个衍生因子的计算公式，保留原始参考实现。

## 图和统计

- `figures/derived_environment_integrated.pdf` 及同名 PNG：16 个衍生因子各占一行；每个批次占“日变化曲线＋共享日期 KDE”两列。橙色为该批次所有可用地点共同日期，实线代表该区间内数值，浅虚线代表区间外数值。
- 每个因子的曲线标题标注该批次地点间 Friedman 总体检验的 BH 校正 q 值。KDE 小图内列出显著的地点对及 `*`、`**`、`***`；两两 Wilcoxon 的 p 值在该批次、该因子内用 Holm 方法校正。`ns` 表示未达到 0.05；无配对周或地点不足时显示 `No pairwise test`。
- 检验单位是同一日历周的逐日均值，地点按周配对，至少需要 5 个共同周。总体检验至少需要 3 个地点；只有 2 个地点时仍可做两两检验。KDE 始终只使用各地点均有观测的相同日历**日期**，与检验单位不同。
- `tables/derived_factor_matched_week_friedman.tsv` 保存每批次×因子的总体统计；`tables/derived_factor_matched_week_pairwise.tsv` 保存地点对的样本周数、原始 p 值及 Holm 校正 p 值。
- `figures/derived_factor_mean_heatmap.pdf` 及同名 PNG：各批次、各地点的 16 因子均值 z 分数，数值和可用天数保存于 `tables/derived_factor_site_mean_zscore.tsv`。

检验为探索性：相邻周仍可能相关，星号不能解释为环境因子的因果效应。缺少原始气象列的因子会显示不可用，不填造值。原始环境因子的审核、描述和地点比较表仍在 `tables/`，与上述衍生因子的图表对应不同数据层，不能混用 p 值。

## 单独重跑

已有上游输出时，可通过网页把起止阶段均设为 `05_environment_qc` 并勾选强制重跑。命令行使用与原运行相同的 `--train`、`--predict`、`--traits` 参数，附加 `--from-stage 05_environment_qc --to-stage 05_environment_qc --force`。完整运行需在 Linux 服务器的 `maize_gs_decision` 环境中执行。
