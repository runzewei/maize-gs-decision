# 已依据实际清单填写v8输入

- 基因型：00_input/genotype/offspring_common/{batch}/genotype.vcf.gz。
- 表型：00_input/phenotype/{batch}/phenotype.tsv，当前目标为YD/PH/EH的6500密度。
- 环境：00_input/environment/daily/{batch}/weather_{2023或2024}_{site}.csv。2024_v1/v2文件名均使用weather_2024，不带_v1/_v2。
- 先验：00_input/prior/mapping/prior_snps_window_10000.tsv，用已经生成的窗口SNP表，不重做映射。
- NASA风格天气日期YYYYMMDD按%Y%m%d解析；参数列使用清单中的准确名称。

完整路径与表头已经逐项比对清单（3个共同VCF、3个表型、10个天气文件与先验表）。这只是文件结构核验，不是实际数据行值核验。

安装：在pipeline/scripts下解压，覆盖旧08_prediction模块，然后进入08_prediction执行bash run_all.sh /hdd3/wrz/runze_v8。

GDD参数仍沿用本包五段比例定义，生育期窗口为空时使用天气CSV全部日期并输出日期范围；实际旧GDD脚本与天气记录未提供，不能声称完全复现旧策略。亲本检查保持严格，若v8的phenotype.tsv仍有跨地点亲本冲突，具体行会导出到results/08_prediction/audit/2023_parent_conflicts.tsv，不能任意覆盖亲本。

本地Python模拟测试使用同样NASA字段/日期格式和上游先验表结构，完整8步通过。R/BGLR与真实数据尚未执行。
