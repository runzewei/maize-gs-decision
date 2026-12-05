# 亲本一致性检查前移

适用：已应用芯片模式、表型缺失值修复的maizegs-development开发源码。不构建或发布镜像。

## 本次发现

本地原始2023表型表有350个材料、1400行；12个材料的48行跨地点亲本记录冲突，36行含U+FFFD编码替换符。例：23PHL-016的PuC父本为KB243×KB102-2，其余三个地点为KB243��KB102-2。原始数据未改写，核对清单另存为maizegs-parent-conflicts-2023-local.tsv。

这说明本地原表存在名称编码损坏，不证明服务器所有差异都等价。服务器日志名称已变为下划线形式，需要检查服务器完整清单及生成基因型时用的子代—母本—父本对应表。

纯基因组预测不直接把亲本名称字符串作为数值特征，但组合归属、亲本报告和本系统的身份一致性检查依赖正确对应关系。尤其基因型由亲本推导时，应核对元数据和生成时的对应表是否一致，不能跳过冲突继续给出亲本推荐。

## 新行为

- 上传表型/样本表后，立即检查每个offspring_id跨地点的母本与父本是否一致。
- 有冲突时显示完整关联行（最多预览200行），提供全部冲突行的TSV下载，并禁用登记按钮。
- 含�的亲本名称另行提示编码问题；只去掉首尾空格，不自动替换×、下划线、斜杠、连字符，不按多数地点选亲本，不合并-1/-2后缀。
- API/CLI登记同样检查，在HapMap转换或FASTA索引之前拒绝冲突，不发布半成品批次。
- 已登记的旧批次在运行预检查时再次检查，避免做完前面阶段才失败；预测阶段原有检查保留。
- 不修改任何原始表、已登记输入或现有运行。

## 应用更新

将maizegs-parent-validation-update.zip上传到服务器开发目录，确认无分析运行后执行：

```bash
cd /hdd3/wrz/maizegs-development
7z x -y maizegs-parent-validation-update.zip -o./parent-validation-update
docker compose stop app
python parent-validation-update/apply_parent_update.py --source ./source

docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app \
  env -u GS_CONVERSATION_DIR -u GS_TRAIT_DICTIONARY \
  python -m unittest discover -s tests -v

docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app \
  python scripts/verify_frozen.py

docker compose up -d --no-build --pull never app
```

更新器核验旧指纹并备份到.source-backups，不修改dev-data/dev-home或原项目；需先通过测试再启动网页。

## 检查服务器现有批次

```bash
cd /hdd3/wrz/maizegs-development
docker compose exec -T app python scripts/check_pedigree.py \
  --phenotype /opt/app/00_input/phenotype/2023_train/phenotype_raw.tsv \
  --output /workspace/data/inbox/2023_train_parent_check.tsv
```

清单在服务器`dev-data/inbox/2023_train_parent_check.tsv`；脚本不修改输入，不覆盖已有清单。需要重跑时更换输出文件名。

原日志所指的预测冲突报告在服务器：

```text
/hdd3/wrz/maizegs-development/dev-data/runs/2023_train_to_2023_test_bb4d692bc5/results/08_prediction/audit/2023_train_parent_conflicts.tsv
```

以生成基因型时的亲本对应表为依据核对48行。确认是命名或编码别名时，再在导入副本里统一名称并保留对照记录；若实际亲本不同，需要检查子代ID或推导基因型是否配错，不能只改名称。没有可靠依据时保留未解决状态。

不要直接编辑results/04_phenotype_qc/processed文件。保留失败运行，修正导入副本后登记新批次，例如2023_train_fixed；其batch列同步为新名字，year仍是2023。原2023_test预测批次绑定旧训练批次，需用原预测输入重新登记为2023_test_fixed，绑定新训练批次，然后启动独立新运行。无需为释放旧批次名而删除历史结果。

## 验证范围

新增测试覆盖编码损坏、真实亲本编号/方向变化、首尾空格、下载内容和记录号、上传指针复位、训练及预测登记在转换前拦截、已有批次运行预检查。完整容器与真实重新登记仍需在服务器执行验证，本机没有运行Docker。
