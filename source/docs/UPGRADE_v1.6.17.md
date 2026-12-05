# v1.6.17：任务状态与按分析功能启动

## 界面标识更新

欢迎区原来的星形图标已换成“玉米穗 + 分子节点”的 SVG 标识。首页横幅、侧栏和会话标题统一使用该标识；横幅改为深蓝紫渐变、暖金色玉米籽粒与淡紫色节点，减少整页绿色占比。SVG 为源码内的静态矢量图，不依赖外部图片服务。

## 为什么日志停止后仍显示运行中

日志最后一行只能表明最后一次输出时间。BGLR 子任务可能继续计算、卡住或等待资源。旧界面以运行锁为删除依据：只要主运行或其进程仍持锁，删除就会被阻止。只看日志不能判定进程已经结束。主进程意外退出后，阶段 JSON 也可能继续保留 `running`。

新界面在任务监控和“管理当前运行”显示经过命令与进程组核验的 PID、日志停更时间；提供“停止当前任务”（SIGTERM）和确认后的“强制停止”（SIGKILL）。主进程和锁都消失时，残留的 `running` 阶段会标为 `interrupted`，可删除或重新启动。若锁仍被持有但主 PID 无法核实，页面不会向未知进程发送信号，须管理员检查。

在旧版本部署上，先查看当前任务的 `runs/<运行名>/ui_job.json`，然后用 `ps -o pid,ppid,pgid,stat,etime,args -p <PID>` 核实进程。确认其属于该账号、该运行目录后再停止。日志停止超过数小时并不自动证明进程退出，也不应直接删除锁文件或运行目录。

## 新的运行设置

选择“基因型统计、群体结构、遗传力分析、GWAS、基因组预测与决策报告”中的一项或多项。必要的质控会自动加入，顺序固定：

| 分析功能 | 自动包含的必要阶段 |
| --- | --- |
| 基因型统计 | 01 基因型质控、02 基因型统计 |
| 群体结构 | 01 基因型质控、03 群体结构 |
| 遗传力分析 | 01 基因型质控、04 表型质控、06 遗传力 |
| GWAS | 01 基因型质控、04 表型质控、07 GWAS |
| 基因组预测与决策报告 | 01 基因型质控、04 表型质控、05 环境质控、08 预测、09 报告 |

单独运行 GWAS 或遗传力只需训练批次和性状；基因型统计与群体结构可不指定性状。预测批次仅在选择基因组预测时必填。已有自然语言计划仍可使用，模型生成的计划是草案，用户必须审阅结构化配置并手动启动。已完成且输入与所依赖阶段未变化的结果按签名续用。

终端也可以直接指定目标阶段，例如：

```bash
python run.py check --train 2023 --predict '' --traits YD_6500 --selection-trait YD_6500 --stages 07_gwas
python run.py run   --train 2023 --predict '' --traits YD_6500 --selection-trait YD_6500 --stages 07_gwas
```

`--stages 08_prediction` 会自动加入第 01、04、05 阶段；网页选择预测功能还会运行第 09 阶段。旧的 `--from-stage` / `--to-stage` 参数仍受支持，也会补齐依赖。

## 证据智能体地点与性状修复

运行设置现在默认同时选择 GWAS 和基因组预测，所选阶段仍可手动调整。八个提示问题上方可选择当前运行中的地点和性状；提示会带入该上下文。只执行预测时，模型评价和环境敏感度仍可回答，但地点性显著 SNP、候选基因及富集没有 GWAS 证据，智能体会明确告知缺失。

08 阶段的解释步骤新增 `results/08_prediction/explanation/environment_shap_by_site.tsv`，对每个批次、地点、性状、模型分别保存环境 SHAP 的样本数、平均绝对值、平均有符号值和原始环境特征均值。问答不再只读取前八个解释文件，也不再把多个模型或地点的 SHAP 混合排序。所选策略仅适用于配置的组合排序性状。S1–S5 是累计生长度日的五等分窗口，不是实测开花期；环境 SHAP 不构成因果效应。

08 阶段的 SNP→基因注释还会读取本次 07 阶段已完成的逐地点 GWAS 原始关联表，以当次实际测试 SNP 数计算 Bonferroni 阈值。新增 `gwas_site_snp_gene_annotation.tsv`、`gwas_site_gene_summary.tsv`、`gwas_site_go_enrichment.tsv` 和 `gwas_site_kegg_enrichment.tsv`。富集背景是同一地点、性状和 GWAS 模型实际测试 SNP 可映射的基因；按该检验单独计算 BH-FDR。无显著位点或富集时输出空表并说明，不借用全局模型解释结果。显著 SNP 附近的基因仍只是候选，不能直接判为因果基因。

已有运行不会自动补齐这些结果。保留现有 08 阶段模型、特征和 07 阶段关联表时，可在服务器对应 Python 环境中对**同一个运行目录**依次执行：

```bash
python pipeline/scripts/08_prediction/08_explain.py /path/to/app/runs/RUN_ID --config pipeline/scripts/08_prediction/config/config.json
python pipeline/scripts/08_prediction/09_annotate_genes.py /path/to/app/runs/RUN_ID --config pipeline/scripts/08_prediction/config/config.json
```

若该运行未做 07 GWAS，须先通过运行设置执行 GWAS；其完成后再运行上述注释脚本。更新源包后还需让个人服务加载新代码，旧会话中的既有回答不会自动改写。

## 部署与核查

先安全停止旧版仍在运行的任务。在服务器将 `deployment/local_server/.env` 的 `GS_SOURCE_ARCHIVE` 指向 `release/maize_gs_decision_source_v1.6.17.zip`，重启本地服务，并在 JupyterHub Home 停止、重新启动个人服务。部署流程和账号目录权限见 `docs/LOCAL_SERVER_DEPLOYMENT.md`。源包更新不会自动改写已经运行的个人服务进程。

本地验证包含阶段依赖、无需预测批次的 GWAS 配置、陈旧阶段状态修复、PID 身份拒绝逻辑和既有界面/留存测试。真实服务器上的 BGLR 停滞原因须结合 PID 状态、内存、内核日志和对应子任务日志确认；本次代码无法从截图判定根因。
