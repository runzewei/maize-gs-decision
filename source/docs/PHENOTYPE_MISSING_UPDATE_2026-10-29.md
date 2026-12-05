# 表型缺失值导入修复

适用：已经应用芯片模式更新的 `/hdd3/wrz/maizegs-development/source`。

## 处理规则

性状单元格中无法解析为有限数值的内容统一记为NA，包括Excel错误（#DIV/0!、#VALUE!、#N/A）、任意未知字符串、缺测标记、NaN及正负无穷。0和负数保留；标准科学计数法及千分位数字可识别。字符串里的单位、百分号不会被猜测换算，例如15cm、15%均记缺失，原值保留在审计中。

只有性状列应用该规则。样本ID、地点、亲本、年份、批次、HapMap等仍按各自规则校验。分隔符或记录列数错误仍报错，不把表结构破坏误当成缺失。

自动发现性状时，部分单元格含文本不再导致整列被排除。带数字密度后缀的全缺失性状也会显示，供用户检查；纯文本分类列不自动作为性状。全部选中性状均无有效观测的训练批次仍不能登记。个别全缺失性状可保留并显示提示，但建模前应取消选择，不能凭空补出实测值。

登记后在`dev-data/00_input/phenotype/<批次名>/`保存：

- `phenotype_raw.tsv`：供现有流水线读取的规范化数据，错误单元格为NA。
- `phenotype_uploaded.tsv`或`.csv`：原始导入表的完整字节副本；预测表由系统生成时则保存生成表，已有metadata_generated字段记录这一来源。
- `phenotype_missing_values.tsv`：缺失单元格的原始值、记录行号、样本、地点、性状与分类。
- `phenotype_import_summary.json`：逐性状有效值/缺失/无法解析/非有限值数量、全缺失列清单。
- `upload_audit.json`：登记信息，含导入汇总及原表文件名。

登记成功提示会显示缺失数量和强制转缺失数量。原始输入不覆盖；已有成功登记的批次也不自动重写。

## 服务器操作

上传`maizegs-phenotype-missing-update.zip`到开发目录，等分析任务结束后执行：

```bash
cd /hdd3/wrz/maizegs-development
7z x -y maizegs-phenotype-missing-update.zip -o./phenotype-missing-update
docker compose stop app
python phenotype-missing-update/apply_missing_update.py --source ./source

docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app \
  env -u GS_CONVERSATION_DIR -u GS_TRAIT_DICTIONARY \
  python -m unittest discover -s tests -v

docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app \
  python scripts/verify_frozen.py
```

全部通过后启动日常网页：

```bash
docker compose up -d --no-build --pull never app
```

沿用原SSH连接与http://127.0.0.1:18508/，刷新网页。失败的登记不会发布批次目录，可以保留正确的批次名并重新选择原表型文件、确认性状字段后再次登记。若已成功登记过同名批次，应另建批次，不覆盖原数据。

更新器按旧指纹核验并备份，不修改dev-data、dev-home、原项目或镜像；不需要构建或push。

## 验证

新增测试覆盖Excel错误/任意字符串/非有限值转NA、0与有效数字保留、含字符串列继续识别、全缺失列、原始字节和审计留存、样本身份校验、格式错误拒绝。

已只读使用本地2023原始表型数据（1400行）试验：共9个无法解析的值转为缺失。HWG_5000中1392个有效值、4个已知缺失标记、4个未知字符串；原始文件不变。规范化试验输出仅位于本机临时目录，不会自动同步到服务器。

完整Docker测试及真实分析仍需在服务器执行上述命令验收。本轮不改变下游插补方法，缺失识别和缺失填补是两个独立步骤。
