# 使用流程

## 逐步演示

1. 配置并测试模型 API，询问系统支持的功能及数据条件。
2. 上传基因型、表型及所需天气。请求先核对实际唯一材料数、ID 差异、地点、年份和缺失字段。
3. 确认训练或预测用途并登记，记录回执。按真实来源声明 SNP 坐标版本。
4. 请求检查 YD_6500、PH_6500、EH_6500 的模型可运行性，核对天气、共同 SNP、先验和辅助性状。
5. 选择并提交计算，在任务面板查看科学计算的实际阶段状态。
6. 完成后选择运行，查看预测、模型解释、注释与 GO/KEGG 表。
7. 上传田间标准对照，确认年份、地点、密度、单位和重复数。先预览对照统计，确认 PH/EH 农艺上下限后生成推荐。
8. 若有预测材料真实表型，用相同规则单独评价推荐结果。

## 对话示例

知识问答

> 玉米耐密育种中产量、株高和穗位高应怎样共同考虑？请结合已入库文献解释，并标明来源。

附件核对

> 请仅核对本次上传文件，统计唯一材料数、表型地点、年份、性状有效值与ID差异，返回核对表。

运行前核对

> 使用我已登记的训练批次 train_demo，预测 predict_demo 的 YD_6500、PH_6500、EH_6500。请先检查各模型的实际运行条件并返回可用组合。

复用结果

> 请复用当前会话已完成的预测结果，读取我上传的田间标准对照。先核对各地点的对照均值、实际重复数和单位，再给出需要确认的 PH/EH 区间；等待确认后筛选。

这些批次名仅为说明，执行时使用真实登记名称。

## 知识库

在应用中查看库版本、文献数和入库状态。专题文献可通过上传入库，或由部署者把有权使用的 PDF 放入 dev-data/inbox/density_papers 后执行

```bash
docker compose exec -d app python -m decision.knowledge_batch   --folder density_papers --library density --wait-seconds 7200

docker compose exec -T app python -m decision.knowledge_batch   --library density --status
```

基础库与自建专题库分别管理。初次新建的专题库需要导入自己的资源。

## 持久化目录

source/ 保存运行代码。dev-data/ 保存工作区输入与分析运行。dev-home/ 保存会话、上传附件、知识库与自定义脚本任务。私人 .env 保存接口设置。

## 常用命令

```bash
python3 manage.py status
docker compose logs --tail 100 app code-runner
python3 manage.py stop
python3 manage.py start
```

## 数据可用性

当前发布仅提供软件。使用者需提供自己的基因型、表型、天气与亲缘关系数据。重现某篇论文的数值结果还需要对应论文公开的数据、参数、种子及数据处理记录。
