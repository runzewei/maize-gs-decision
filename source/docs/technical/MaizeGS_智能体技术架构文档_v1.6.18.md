# 玉米耐密基因组选择智能决策系统技术架构文档

当前源码版本 v1.6.18  |  2026 年 10 月 16 日

本文说明当前实现的智能体分工、LangGraph 运行规划、文献检索、结果证据问答、分析流水线、依赖库和服务器部署边界。面向课题组研究人员、开发维护者与服务器管理员。其重点是说明哪些决策由模型建议、哪些由程序验证、哪些必须由用户批准。

| 范围 | 当前实现 |
|---|---|
| 网页与账户 | Streamlit 个人应用；Linux 服务器可由 JupyterHub 认证并代理。 |
| 运行规划 | LangGraph 状态图；四项只读调查；逐步暂停和审查；SQLite 检查点。 |
| 科研问答 | 本地文献索引检索 + 可选的外部大模型整理。 |
| 结果解释 | 当前运行的结构化结果检索 + 可选大模型综合。 |
| 计算执行 | run.py 调度 01 至 09 阶段；启动独立于规划图。 |

![system_architecture](system_architecture.png)

*系统架构图：登录、网页、三类问答与分析任务处于不同职责层。*

## 一 设计原则与功能边界

系统把“提出计划”“执行分析”“解释证据”分开。模型在运行设置中选择只读调查工具并形成建议；程序对批次、性状、阶段与模型能力做白名单校验；用户逐步批准调查结果，采用草案后还需单独点击启动按钮。LangGraph 不直接拥有 shell、文件写入或运行提交工具。

目前 LangGraph 只用于运行规划。知识问答与证据智能体沿用项目自身的检索与回答逻辑，并非用 LangChain AgentExecutor 或 LangGraph 多智能体协作。外部语言模型通过 urllib 发起 OpenAI 兼容 Chat Completions 请求；LangGraph 负责状态、分支、人工中断与恢复。

## 二 多步运行规划的状态图

![planning_graph](planning_graph.png)

*运行规划状态图：select → inspect → review 循环，完成后 finalize；真正的计算另行提交。*

用户描述研究目标后，select 节点从允许的只读工具中选择下一项；inspect 节点取得结构化结果；review 节点调用 interrupt 暂停。用户批准时以 Command(resume=True) 恢复；停止时记录取消状态。四项调查都完成后，finalize 调用现有规划器生成草案。每一步使用独立 thread_id 写入当前账号的 SQLite 检查点。刷新网页不会丢失待审步骤。

| 只读工具 | 返回数据 | 主要用途 |
|---|---|---|
| cohort_inventory | 批次角色、性状、地点、参考版本、对齐关系 | 判断真实可用的数据范围。 |
| input_compatibility | 训练和预测批次的共同性状及校验结果 | 避免批次或参考版本误配。 |
| stage_dependencies | 每项分析所需阶段及上游质控 | 使起止阶段与实际执行清单可核对。 |
| model_catalog | 当前后端与配置模型、待实现模型 | 避免把 rrBLUP 或 XGBoost 当作已可运行。 |

模型给出的工具名必须落在白名单中；无效选择退回确定性顺序。模型关闭或 API 失败时，规划仍可按固定顺序完成只读调查。多性状请求优先采用用户明确写出的性状代码，排序性状默认采用首个点名性状；推荐数量与线程数没有明确要求时分别为 20 与 8。

## 三 知识问答与证据智能体

### 3.1 文献知识问答

知识库预先解析 PDF 并分块，使用本地 BGE-M3 向量化，保存到 Chroma。提问时可扩写复合问题，向量检索多个片段并融合排序；可选 FlagEmbedding 重排。回答包含文献标题、来源与可核查片段，生成步骤可调用用户配置的大模型 API。索引缺失时不能把模型一般知识冒充为已检索文献。

### 3.2 当前运行证据问答

证据智能体读取所选运行 results/ 中的评价指标、策略、候选基因、GO/KEGG 富集、地点环境 SHAP 和决策报告。提问中的地点、性状与模型用于筛选本地结果；外部模型只能在这些证据范围内综合说明。回答应区分训练内部验证与预测批次外部评价、模型高效应 SNP 与 GWAS 显著位点、富集名义 P 值与 FDR、环境 SHAP 敏感度与因果效应。

| 问题类型 | 本地证据示例 | 解释边界 |
|---|---|---|
| 模型表现 | metrics.tsv、cv_selected_strategy.tsv | 按批次、地点和评价集合报告。 |
| 候选基因与通路 | gwas_site_gene_summary.tsv、GO/KEGG 表 | 地点分层、背景集与 FDR 须匹配。 |
| 环境因素 | environment_shap_by_site.tsv | SHAP 不是改变温度后的因果效应。 |
| 材料推荐 | best_crosses.tsv、亲本对应表 | 只排序已有子代基因型；亲本关系需核实。 |

## 四 分析流水线与数据输入流

![data_flow](data_flow.png)

*数据流图：第 08 阶段读取前序质控产物；所选阶段会补齐必需的上游步骤。*

| 阶段 | 功能 | 关键产物或输入关系 |
|---|---|---|
| 01 | 基因型质控 | 过滤 VCF；预测阶段使用该 VCF。 |
| 02 | 基因型统计 | 在质控基因型上统计。 |
| 03 | 群体结构 | PCA 等群体结构分析。 |
| 04 | 表型质控 | 观测表型 TSV；预测阶段使用该文件。 |
| 05 | 环境质控 | 逐日天气和环境特征。 |
| 06 | 遗传力 | 需要基因型和表型质控。 |
| 07 | GWAS | 需要基因型和表型质控。 |
| 08 | 基因组预测 | 读取质控基因型、观测表型与天气；训练折内填补缺失辅助性状。 |
| 09 | 决策报告 | 汇总预测与证据结果。 |

运行设置可以按分析功能选择，也可指定起始和结束阶段。范围模式会执行区间内阶段并自动加入必需的上游依赖；例如 08→08 包含预测所需质控，但不自动加入第 09 阶段。运行前可执行输入与环境检查。分析进程与规划检查点分开管理，任务状态由运行目录中的记录、日志与进程核验支持。

## 五 依赖库与工具清单

下表记录仓库配置文件声明的直接依赖。版本范围以 v1.6.18 的清单为准；Conda 未锁定精确版本的包，应在部署时保存环境导出文件以便复现。Python 标准库（json、csv、sqlite3、urllib、subprocess、pathlib、fcntl 等）随解释器提供，不另列安装版本。

| 层次 | 库或工具 | 用途与版本约束 |
|---|---|---|
| 网页与规划 | Python、Streamlit、pandas | Python 3.11；Streamlit 1.64.0；pandas ≥1.5,<3。 |
| 状态图 | langgraph、langgraph-checkpoint-sqlite | LangGraph ≥1.2,<2；SQLite checkpointer ≥3.1,<4。 |
| 文献检索 | chromadb、sentence-transformers | Chroma ≥0.5,<2；SentenceTransformers ≥3,<6。 |
| 文献解析 | PyMuPDF、huggingface_hub | PyMuPDF ≥1.24,<2；HF Hub ≥0.34。 |
| 可选检索 | FlagEmbedding、MinerU | 神经重排与版面解析为可选组件，默认不强制。 |
| 数值与建模 | NumPy、SciPy、scikit-learn、Matplotlib | Conda 配置；随机森林辅助性状填补使用 scikit-learn。 |
| 分析工具 | PLINK2、SAMtools、PopLDDecay、GCTA | 基因型处理、统计与遗传力。 |
| R 分析 | R、BGLR、missForest、ggplot2、data.table、circlize、CMplot、plotly | Conda 的 R 包；部分 GWAS 另需 GAPIT 源码和依赖。 |
| 账户部署 | JupyterHub、NativeAuthenticator、server proxy | JupyterHub 5.3.0；认证组件 ≥1.3,<2；代理 ≥4,<5。 |
| 辅助 | tqdm、tabulate、PyYAML、socksio | 进度、表格、配置；socksio 在 SOCKS 代理时使用。 |

## 六 运行环境与容量规划

| 项目 | 已知部署条件 | 规划与核验要点 |
|---|---|---|
| 服务器系统 | Linux；容器构建目标为 linux/amd64。 | ARM Linux 未完成全工具链验证。 |
| 解释器与包 | Conda Python 3.11；requirements-ui 与 requirements-rag 另装。 | 部署后记录 conda list 与 pip freeze。 |
| 账户入口 | HTTPS JupyterHub 代理各账号 Streamlit 进程。 | 每账号独立系统用户、私有工作目录；共享参考文件只读。 |
| 浏览器 | 现代桌面浏览器访问 HTTPS 入口。 | 图片和动态模块由代理提供；检查证书和网络策略。 |
| 外部连接 | 大模型生成需可访问 OpenAI 兼容 API。 | 检索模型和向量索引可本地保存；密钥不写入会话或检查点。 |
| CPU、内存、磁盘 | 仓库未记录服务器实测规格或性能基准。 | 依 VCF、样本数、并发与文献库规模压测；为 R/BGLR 和索引留足内存与磁盘。 |
| GPU | 当前源码未要求 GPU 为必需条件。 | 向量模型在 GPU 上可能加速；需按实际部署验证。 |

硬件建议：以单账号试运行为起点，可先准备多核 x86_64 CPU、32 GB 以上内存和足够容纳输入、每次运行结果、论文与索引的独立磁盘空间，再用真实 VCF 大小和并发任务测量峰值。该数字是容量规划起点，不是通过性能测试确认的最低配置。JupyterHub 的本机进程模式本身不提供严格 CPU/内存限额；对不受信任用户应增加配额或容器隔离。

## 七 安全、可恢复性与扩展

会话 JSON 与 LangGraph SQLite 文件位于每账号 .maizegs_conversations；目录权限为 0700，检查点文件为 0600。API Key 只在请求配置中传递，不写入检查点。规划结果必须经过批次、性状、参考版本和阶段检查，再由用户采用和启动。运行结果删除受当前账号、运行状态与锁保护。

扩展 rrBLUP 或 XGBoost 时，应先实现适配器的训练、预测、模型保存、交叉验证与评价，再定义与现有模型相同的数据输入和结果格式，并完成复现测试。随后才能把模型标记为可执行，允许规划器建议。当前 model_catalog 仅列出已实现的 bglr 与 kernel_ridge 后端，并将 rrBLUP、XGBoost 标注为未实现。LangGraph 的工具选择不等于自动选择未验证的统计模型。

## 八 源码与核验索引

| 主题 | 主要源码或配置 |
|---|---|
| 网页与交互 | decision/app.py；decision/ui.css；decision/conversations.py |
| 状态图与计划 | decision/plan_graph.py；decision/planner.py；pipeline/workflow.py |
| 知识问答 | decision/knowledge.py；scripts/build_knowledge_base.py |
| 结果证据 | decision/agent.py；decision/report.py |
| 运行与选择 | run.py；pipeline/selection.py；decision/dashboard.py；decision/job_control.py |
| 依赖与部署 | environment.yml；requirements-ui.txt；requirements-rag.txt；deployment/local_server/requirements.txt |
| 测试 | tests/test_plan_graph.py；tests/test_ui.py；tests/test_conversations.py |

复核方式：在目标 Conda 环境安装界面与检索依赖后，执行 python -m unittest tests.test_plan_graph tests.test_ui tests.test_conversations -q；使用 python run.py check --stages 08_prediction 检查计算环境时，仍需按实际批次传入训练、预测与性状参数。不同阶段依赖的外部程序和参考文件由预检列出。

官方机制参考：LangGraph Graph API https://docs.langchain.com/oss/python/langgraph/graph-api；Interrupts https://docs.langchain.com/oss/python/langgraph/interrupts；Persistence https://docs.langchain.com/oss/python/langgraph/persistence；Streamlit Session State https://docs.streamlit.io/develop/concepts/architecture/session-state。文档中的实现细节以本项目 v1.6.18 源码为准。
