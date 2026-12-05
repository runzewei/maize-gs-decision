# 父本乘号乱码修复补丁

检查用户提供的48行冲突报告：12个offspring_id的female_id一致。每个材料PuC的male_id中有完整×，其余XuY/YaL/YuL对应位置为两个U+FFFD替换字符，其余字母、数字和-1/-2后缀完全相同。

只在同一个offspring_id的完整标签能够精确证明“× -> 两个U+FFFD”时修复内存中的父母本标签，不改写任何原始输入、不删除样本、不按多数票选亲本、不把-1/-2当成相同。缺少完整证据或出现实际编号差异时保留原冲突检查。

这份报告经测试会修复36行，12个材料都通过一致性检查。运行时写入results/08_prediction/audit/2023_parent_encoding_repairs.tsv，保留原值与修复值。

本补丁只更新core.py，不覆盖config/config.json。安装：在pipeline/scripts目录解压本补丁并覆盖，然后进入08_prediction继续执行bash run_all.sh /hdd3/wrz/runze_v8。

遗传力脚本06_gcta_heritability.py未做父母本一致性比较；只以offspring_id对齐GRM和观测表型，写给GCTA的是FID/IID/value。因此乘号文本问题不阻止该遗传力步骤，不需要因为这个父本标签修复重新计算遗传力。

同时注意它读取results/04_phenotype_qc/processed/{batch}.observed.tsv，而当前08读取00_input/phenotype/{batch}/phenotype.tsv，输入位置不同。本补丁仅处理已确认的编码问题，不擅自更换表型来源。

Python端模拟流程和真实报告编码修复测试通过；R/BGLR仍未在本环境执行。
