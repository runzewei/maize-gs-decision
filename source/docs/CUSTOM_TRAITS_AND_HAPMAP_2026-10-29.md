# 自定义性状与 HapMap 参考核对更新

适用：已安装 P0 开发包、通过测试的 `/hdd3/wrz/maizegs-development/source`。不适用于直接更新旧版原项目或公开发布镜像。

## 本次修改

- 登记批次不再指定本次分析目标。上传训练表型后自动识别数值字段，用户可排除数字编号等非性状列；登记后再选择分析目标。
- 支持 `TKW`、`Flowering_days`、`ASI_7500` 等自定义字段。列名以英文字母开头，仅含字母、数字、下划线，不得与身份字段重名。中文全称、英文全称、单位、方法与优化方向可单独登记。
- 不允许仅输入不存在的性状名来生成表型。新增实测性状需要在原始表型表中有对应列，已有批次不被自动覆盖。
- 预测批次继承训练批次字段，未测表型记为 NA。训练批次登记要求所登记字段有实测值；建模时仍检查有效样本数。
- 同步修改表型质控、性状发现、遗传力字段读取和 GWAS 展示。无数字后缀的字段不推断密度；末尾 `_7500` 表示密度7500。其它数字编码建议避免与密度后缀混淆。
- 原有5000/6500配对检验保留；本更新没有将配对检验自动扩展为任意密度间的比较。
- GD/FULL仍要求6500目标和配套5000辅助实测表型；其它性状明确跳过这两个模型，其它模型按自身输入条件执行。本更新不宣称完成所有自定义性状的真实科学分析验证。
- 修复深色页面中白底表格文字不清晰的问题。
- 保留 HapMap 的同版本参考校验，增加只读参考兼容性诊断脚本。

## 已检查的数据

只读对比用户本地2023年的 `genotype.vcf` 和 `genotype.hmp.txt`：33664个位点、350个样本顺序相同，无坐标、等位基因集合或基因型差异。相位信息不作为 HapMap 一致性检查项，未对DS字段作保真承诺。

第一个位点原始VCF即为 `1:3497 REF=G ALT=A`。网页报容器FASTA为C，说明需要核对输入坐标和FASTA来源；这不证明TASSEL转换错误，也不能仅凭一个位点判定具体参考版本。不要直接跳过校验或按单个位点翻转链。

## 在服务器应用

将 `maizegs-custom-traits-update.zip` 上传到服务器开发目录。先等当前分析任务完成，再执行：

```bash
cd /hdd3/wrz/maizegs-development
7z x -y maizegs-custom-traits-update.zip -o./custom-traits-update
docker compose stop app
python custom-traits-update/apply_traits_update.py --source ./source
```

更新器先核对所有旧文件指纹再写入，拒绝覆盖不一致的手动修改；原文件备份到 `.source-backups/`。不修改 `dev-data`、`dev-home` 或公开镜像。

运行检查：

```bash
docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app \
  env -u GS_CONVERSATION_DIR -u GS_TRAIT_DICTIONARY \
  python -m unittest discover -s tests -v

docker compose -f compose.yaml -f compose.test.yaml run --rm --no-deps app \
  Rscript tests/test_phenotype_density.R

docker compose up -d --no-build --pull never app
docker compose logs --tail=100 app
```

网页仍使用原有SSH转发的18508地址，不需要构建镜像或push。不要用 `compose.test.yaml` 启动日常网页。

## 核对HapMap参考

先在个人电脑终端把HapMap复制到服务器开发数据目录：

```bash
scp /Users/weirunze/Desktop/decision_system/runze_v8/00_input/genotype/offspring_raw/2023/genotype.hmp.txt \
  wangy@10.129.19.254:/hdd3/wrz/maizegs-development/dev-data/inbox/genotype.hmp.txt
```

然后在服务器执行：

```bash
cd /hdd3/wrz/maizegs-development
docker compose exec -T app python deployment/development/check_genotype_reference.py \
  --hapmap /workspace/data/inbox/genotype.hmp.txt \
  > hapmap_reference_check.json
cat hapmap_reference_check.json
```

输出整体兼容数量和前10个不匹配例子，不登记批次、不修改数据。即使显示互补链兼容，也不意味着可以未经确认自动翻链；应进一步核对变异检测所用的原始参考FASTA及其来源。

## 验证范围

本地81项可运行Python测试通过；另有3个测试模块因本机缺少langgraph/sklearn未执行，须以上述服务器容器命令补全。R绘图回归通过，覆盖原5000/6500、自定义无密度字段和7500密度字段。Python编译、R语法和70项冻结源码指纹检查通过。

本地没有运行Docker、missForest插补或完整自定义性状GWAS/预测流程；这些仍需服务器容器验证。尚未解决原数据与容器FASTA的不匹配，不应将本更新直接发布为通过真实数据验收的新镜像。
