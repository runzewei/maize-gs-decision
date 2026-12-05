# 玉米耐密基因组选择智能决策系统 v1.0

当前源码开发包为 **v1.6.18**；网页左下角展示的软件版本为 **v1.0**。开发包编号用于区分修订和升级文件，不代表软件已经正式发布。

v1.6.18 将运行设置的自然语言计划改为 LangGraph 多步调查：模型选择只读工具，逐步展示结果并等待用户审查，检查点支持页面刷新后恢复。分析启动仍由用户手动执行。运行设置支持按功能或起止阶段选择，草案优先遵循用户明确点名的性状并补齐多性状排序目标。见 [v1.6.18 升级说明](docs/UPGRADE_v1.6.18.md)。

v1.6.17 增加运行进程核验与停止入口，退出后将残留“运行中”状态标为“已中断”；运行设置改为按目标分析选择，自动纳入质控依赖，GWAS、群体结构和遗传力分析可以单独运行，无须填写预测批次。欢迎区和首页横幅使用玉米穗与分子节点标识，统一为深蓝紫与暖金配色。见 [v1.6.17 升级说明](docs/UPGRADE_v1.6.17.md)。

v1.6.16 将预测输入接到基因型和表型质控结果，并在训练折内拟合随机森林填补 GD/FULL 所需的缺失低密度辅助性状；证据智能体增加 8 个拆分后的科研提示问题。输入来源、填补边界及升级步骤见 [v1.6.16 升级说明](docs/UPGRADE_v1.6.16.md)。

v1.6.15 界面修订：知识问答、运行计划和证据智能体改为统一的对话工作台，提供欢迎提问卡片、底部输入框、新会话与历史会话切换。知识问答和证据问答使用可追溯来源，运行计划仍需人工审核后才会启动。会话历史保存在各账号私有工作区的 `.maizegs_conversations`，Docker 则保存在持久化 `/workspace/.maizegs_conversations`；不会保存 API Key。

v1.6.15 在运行设置增加“管理已上传批次”：只允许删除当前账号通过平台上传、未被运行或其他预测批次引用的数据，删除前要勾选确认；预置示例和未标记的旧数据不能从网页删除。它会删除所选批次在 00_input 下的基因型、表型/样本信息和天气三处文件。详见 [v1.6.15 批次管理说明](docs/UPGRADE_v1.6.15.md)。

v1.6.14 内置 B73 NAM 5.0 Ensembl Plants BioMart 基因参考表；候选基因页默认读取内置表，也可上传自己的 CSV/TSV/TXT 表。染色体和基因组整数坐标不再显示 `.0`。GO/KEGG 富集继续使用现有超几何检验及 BH 校正，绘图改为仅显示显著条目的 300 dpi PNG 与矢量 PDF 气泡图；完整 KO/通路关系仍保留在 TSV。若没有显著条目则不生成空图。v3 eggNOG 转换、KEGG 超时后的离线名称核对及独立账号表同步见 [v3 功能注释重建指南](docs/REBUILD_B73V3_FUNCTIONAL_ANNOTATION.md)。

v1.6.13 增加当前账号的单项运行删除入口。服务器可启用每日定时清理：运行结果在最后写入后满 30 天且没有运行锁时删除；平台新登记的上传批次在满 30 天且不被任何保留运行或预测批次引用时删除。默认示例分析、公共参考文件、论文、账号与凭据不属于清理范围。部署与预览命令见 [无 Docker 服务器部署](docs/LOCAL_SERVER_DEPLOYMENT.md)。大模型设置中的 Temperature 控制回复采样的随机程度；科研解释与计划建议用较低值，调高不会提高预测模型的精度。

本次 v1.6.13 修订还加入了自然语言计划说明：先校验批次、性状和阶段，再按材料、方法、推荐边界及待确认事项解释计划；配置 JSON 收在折叠详情中。启用大模型时会依据校验后的计划生成更详细的说明；未启用或调用失败时显示本地双语说明。英文提问优先得到英文计划和问答，侧栏可将主要界面切换为 English。账号服务器模式的侧栏提供 **JupyterHub home** 和 **Log out / switch account**；本地 Docker 模式不显示这两个链接。切换账号时先点击退出登录，再用新账号登录。语言切换仅影响网页文案与助手回答；已有分析报告、源文件名和原始文献不会自动翻译。更新服务器源码后重启 `maizegs-localhub`，已有用户的单人服务也需要从 Hub 停止并重新启动，或重新登录以加载新代码。

v1.6.12 增加自然语言运行计划草案：用户描述训练批次、预测材料、性状与推荐数量，大模型从已登记数据中生成可审核的计划；用户可以继续对话修改草案，或采用草案后手动修改运行设置，再点击启动。推荐限于已有子代基因型和已核实的亲本关系。训练批次可选择 B73 v3/v4/v5，预测批次继承训练版本，运行时使用同版本参考 FASTA、GFF3 与 GO/KEGG 表；附带 eggNOG 蛋白注释转基因级表脚本。候选基因页可导入 Ensembl Plants BioMart 参考信息，并自动使用内置的 v3/v4→v5 基因 ID 表中明确的一对一关联；歧义关系需人工核实。模型评价新增预测最差 20% 与实测最差 20% 的重合率，以及预测前 20% 与其余材料的实测中位数；仅有实测表型时计算。表型、亲本对应和逐日天气上传均接受 CSV 或 TSV，登记时统一转换为流水线所需格式。证据智能体可以引用新增指标和基因参考表，并根据环境 SHAP 提出待验证的管理假设。

v1.6.11 新增可选的子代、母本、父本对应 TSV（列名 `offspring_id`、`female_id`、`male_id`，每个 VCF 样本恰好一行）。仅上传 VCF 时仍可生成各地点的已测样本预测排序；页面显示前 N 名，下载包含所筛选批次的完整排序。没有可靠亲本信息时不显示为亲本组合。运行设置不再默认勾选所有预测批次，必须明确选择本次批次；旧运行仍保留其原先选择的批次。结果页改用内联表格避免 DataFrame CSS 预加载失败，并使 ZIP 下载按钮在准备后持续显示，其他下载禁用无关的页面重绘。若浏览器仍显示资源下载失败，请按 [校园网部署说明](docs/LOCAL_SERVER_DEPLOYMENT.md) 中的代理与 HTTPS 排查步骤检查服务器。

v1.6.10 将任务监控的九阶段状态改为轻量静态表格，避免每次刷新都加载 DataFrame 专用 CSS；监控自动刷新默认关闭，可按需开启。

v1.6.9 修复服务器已有同名 Linux 用户 `test` 时，演示账号登录后无法启动个人工作空间的问题。网页演示账号仍为 `test`，后台使用独立的 `maizegs_demo` 系统用户，不修改原有 `/home/test`。

v1.6.8 修复预置 test 账号登录时被注册用户名规则误拦截的问题。

v1.6.7 增加无需 Docker 的 Linux 账号部署：JupyterHub 验证 test 账号与邮箱注册账号，每人使用独立系统用户和私有工作目录；163 邮箱通过 SSL/TLS 与客户端授权码发送验证邮件。详细步骤见 [无 Docker 服务器部署](docs/LOCAL_SERVER_DEPLOYMENT.md)。

v1.6.6 增加校园网 IP 上的 HTTPS 登录网关：`test / malab2026` 可先试用；配置 SMTP 后开放邮箱验证注册。每个账号运行独立容器与工作卷。共享 test 账号仅用于演示，不能上传私人数据。部署见 [账号入口指南](docs/DOCKER_DEPLOYMENT.md)。

v1.6.5 支持仅上传预测 VCF：按选定训练批次的 SNP 顺序与 REF/ALT 对齐，自动生成无实测值的样本×地点记录，并在同年份条件下沿用训练批次的地点天气；预测与推荐不再要求用户提供未知的目标表型。没有亲本对应表时只报告样本排序。运行列表可显示自定义任务名称。IP 直连入口没有用户隔离，新版默认阻止在公网或校园网直连模式下上传、查看运行和启动分析；私人数据须通过独立账号容器入口处理。

v1.6.4 修复地点支持圈图调用 circlize 时传入不支持的 lwd 参数，解决 GWAS 在最终绘图阶段退出的问题。v1.6.3 修复了第 04 步只显示高密度性状的问题，并按知识问答、运行设置、任务监控、结果总览的使用顺序调整侧栏。v1.6.2 还优化了知识问答：优先直接回答问题，文献支持处就近引用，模型知识补充单独标识，避免机械的“证据不足”段落。v1.6.1 修复 KEGG KO 与多条通路的展示关系，地点支持圈图显示全部检验 SNP，并描边突出显著位点。v1.6.0 新增本地 Docker 和校园网/VPN 服务器部署文件。Docker 镜像构建必须同时提供完整示例输入、论文 PDF、已完成的 Chroma 向量索引、BGE-M3 模型、GAPIT 源码和功能注释；缺少论文或索引会立即失败。服务器版以邮箱验证注册，按账号启动独立分析容器和工作卷。部署步骤见 [Docker 与服务器部署](docs/DOCKER_DEPLOYMENT.md)。源码 ZIP 仍不包含这些大型数据，**完整镜像**才包含。

本版保留 01–09 阶段的主流程，修正 GD/FULL 训练时部分辅助表型缺失导致整列跳过的问题，并加入九阶段证据预览、用户批次登记与预测 VCF 对齐。版本清单记录本版分析源码的 SHA256。发布包不含原始数据、结果、模型或旧智能体备份。

v1.4.1 修复第 05 阶段自定义批次走简化长时间轴图的问题，恢复逐因子、分批次的曲线和共享日期 KDE 布局，并在每个因子图上标注地点间显著性。详细统计方法见 [第 05 阶段说明](pipeline/scripts/05_environment_qc/README.md)。

v1.5.1 增加针对论文 PDF 的离线文献建库和在线 RAG 问答；补全了服务器实测的 BGE-M3 下载、SOCKS 代理依赖、本地模型校验与增量建库脚本。第 05 阶段绘图修复最初于 v1.4.1 引入；本版沿用该分析源码。

v1.5.2 改进复合 GS/GWAS 问题的分主题文献检索，新增索引覆盖审计，关闭 Streamlit 源码监视器以避免 Transformers 懒加载触发的 torchvision 日志。分析流水线不变。

v1.5.4 整合 v1.5.3 的运行目录适配与 SNP→基因→GO/KEGG 注释，替换旧曼哈顿图为成对 PNG/PDF 的圆形图，网页直接显示富集图；KEGG 表区分编号、名称和 KO/通路。

v1.5.5 参考原 GWAS 绘图脚本修正圆形图：按批次、地点、性状分别出图，外圈改为 1 Mb 窗口 SNP 密度，三个模型内环保留全部非显著关联点并突出显著位点。已有 association 表可直接补图，无需重跑 GAPIT。

v1.5.6 修复 eggNOG GO/KEGG 富集表与图中的名称：直接读取原始 TSV 的英文 `TermName` 和 `PathwayName`，避免中文占位符在无中文字体服务器上显示方框。KO 名称如需显示，可继续提供 `KEGG_ID_TO_NAME.tsv`。

## 已有服务器环境启动

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python -m pip install -r requirements-ui.txt
python scripts/verify_frozen.py
python run.py list-inputs
python run.py check
bash scripts/start_web.sh
```

已有本项目 `00_input/` 不需要复制。尚未准备时：

```bash
mkdir -p 00_input
cp -a /实际源目录/00_input/. ./00_input/
```

首次部署使用 `conda env create -f environment.yml`，激活后安装界面依赖。GAPIT 安装参见 scripts/install_gapit.sh；已有 GAPIT 不必重装。当前 Linux 环境使用 Python 3.11；Windows 支持浏览界面和结果，正式流程运行于 Linux。

SSH 转发后浏览本机页面：

```bash
ssh -N -L 127.0.0.1:18501:127.0.0.1:8501 wangy@10.129.19.254
```

打开 http://127.0.0.1:18501 。完整部署与升级说明见 docs/UI_UPGRADE.md，原流程手册见 docs/USER_MANUAL.md。

## 功能

- 结果总览：九阶段的图表和关键表格可在网页按阶段浏览；08 阶段另有环境因子 SHAP 与 SNP 剂量效应视图。支持筛选和关键结果 ZIP 下载。
- 运行设置：可通过自然语言生成待审核计划，也可手动选择一批训练数据、多批预测数据、性状及排序性状，设置阶段范围、工具线程数、前置检查与断点续跑。
- 知识问答：从本地 Chroma 文献向量库检索 PDF 片段，结合 DeepSeek 等 OpenAI 兼容模型流式生成，附原文来源；向量库未建立时明确显示项目说明词项检索模式。
- 证据智能体：依据当前运行的真实状态、评价、策略、候选基因参考信息与推荐组合回答；环境建议必须结合田间试验验证。
- 任务监控：每 5 秒刷新阶段状态与日志；总进度按阶段计数，08 训练子任务进度见原 tqdm 输出。

API 设置位于侧栏，可填写 DeepSeek 或其他 OpenAI 兼容服务的实际 Base URL、Model 和 Key。填写后“启用大模型回答”默认打开；可手动关闭。密钥仅在会话内使用，也可读取 GS_LLM_API_BASE、GS_LLM_MODEL、GS_LLM_API_KEY。远程调用仅发送问题、少量检索片段和最近三轮对话，不发送整库 PDF。文献复制、依赖安装和建库步骤见 [知识库说明](knowledge/README.md)。

### 在服务器建立文献知识库

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python -m pip install -r requirements-rag.txt
bash scripts/import_literature.sh /hdd3/wrz/runze_v6/GS_literature/papers
bash scripts/install_bge_m3.sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python scripts/build_knowledge_base.py --model "$PWD/models/bge-m3" --offline --parser pymupdf --limit 10
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python scripts/build_knowledge_base.py --model "$PWD/models/bge-m3" --offline --parser pymupdf
```

BGE-M3 main 版本的权重文件是 `models/bge-m3/pytorch_model.bin`；安装脚本验证完整目录。首次先建 10 篇，确认成功后增量处理全部。文献建库与 01–09 分析流水线独立。

先运行 `python scripts/audit_knowledge_base.py` 确认全部文献已索引；若尚有遗漏，重复执行不带 `--limit` 的完整建库命令。

既有 GWAS 结果的补图命令见 [v1.5.5 升级说明](docs/UPGRADE_v1.5.5.md)；GO/KEGG 英文名称补图命令见 [v1.5.6 升级说明](docs/UPGRADE_v1.5.6.md)。

## 命令行原流程

```bash
python run.py check --train 2023 --predict 2024_v1,2024_v2 --traits YD_6500,PH_6500 --selection-trait YD_6500
python run.py run --train 2023 --predict 2024_v1,2024_v2 --traits YD_6500,PH_6500 --selection-trait YD_6500
python run.py status --train 2023 --predict 2024_v1,2024_v2 --traits YD_6500,PH_6500 --selection-trait YD_6500
```

自定义选择保存至 runs/<配置ID>/；无选择参数仍使用原顶层默认配置。断点续跑重复同一选择参数，可添加 --from-stage、--to-stage；--force 重跑所选阶段。跳到后续阶段不会补齐前置输出。

策略只使用训练批次共同评价集选择。外部批次实测表型仅用于外部评价，04 填补表型不作为验证标签。只排序已有子代基因型对应的亲本组合，不生成未经测定的新组合。先验位点需与目标验证标签独立；天气窗口仍沿用原配置，应结合实际生育期解释。

## 登记自己的数据

网页“运行设置”可上传子代 VCF、表型/样本 CSV 或 TSV、亲本对应 CSV 或 TSV，以及每地点一个逐日天气 CSV 或 TSV。训练表至少含 `offspring_id, site, female_id, male_id` 和所选实测目标性状。亲本对应表须含 `offspring_id,female_id,male_id` 三列，每个 VCF 样本一行；在 Excel 中可选择“CSV UTF-8（逗号分隔）”。预测批次可以**只上传 VCF**；系统会从 VCF 表头读取样本 ID，针对训练批次的每个地点生成无实测表型记录。只上传 VCF 时新批次年份须与训练批次相同，天气沿用该训练批次，不能把 2023 年天气当作其他年份的实测环境。若预测年份或地点不同，须提供样本信息表和对应天气。天气文件以 `_地点.csv` 或 `_地点.tsv` 结尾，列需含 `YYYYMMDD,T2M_MAX,T2M_MIN,T2M,PRECTOTCORR,RH2M,ALLSKY_SFC_SW_DWN,WS2M,GWETROOT`。上传时自动识别逗号或制表符，内部统一保存为原流水线格式。大文件可在服务器执行 `python scripts/register_batch.py --help`。

### 自然语言计划与候选基因参考信息

在“运行设置”输入“用 2023 训练，预测 2023_my_candidates 的 YD_6500，推荐 20 个已测组合”，页面显示训练批次、预测批次、目标性状、排序性状、阶段范围、推荐数量和线程数。可以继续输入修改要求，也可以点“采用此计划并填入下方设置”后手动改动。审核命令预览并点击“启动分析 / 断点续跑”才会执行。训练与预测批次必须先登记；未配置大模型时只提取明确提到的批次、性状与数量。分析结束后切换到该运行的“证据智能体”，询问推荐、环境因子或候选基因。当前流程只排序已有子代基因型，不能推算从未测序的新杂交子代。

在“结果总览 → 九阶段证据 → 08_prediction → SNP → 候选基因”展开 BioMart 导入。先在 [Ensembl Plants BioMart](https://plants.ensembl.org/biomart/martview) 选玉米数据集并导出 `Gene stable ID`、`Chromosome/scaffold name`、`Gene start (bp)`、`Gene end (bp)`、`Gene name`、`Strand`、`Gene description`、`Gene type`，保存为 CSV、TSV 或 TXT。默认使用随包提供的 `knowledge/reference/B73v5_Ensembl_Plants_BioMart.tsv`（2026-10-14 用户提供的 B73 NAM 5.0 导出；44,303 条数据行），如需上传其他导出则取消内置表选项。输入 BioMart 的实际参考版本。若导出 NAM 5.0 而当前分析是 v3/v4，平台自动读取随源码提供的 MaizeGDB 基因 ID 表；只自动采用双向唯一的一对一记录。一对多及多对一标记为歧义，可上传两列 `source_gene_id,biomart_gene_id` 的人工核实表覆盖。未匹配的基因保持空值，绝不推断跨版本位置。导出结果为 `candidate_gene_reference.tsv`，可供证据智能体引用。BioMart 的名称和功能描述是参考注释，不代表模型筛出的基因已经获得功能验证。

原始 MaizeGDB `B73v3_to_B73v5.tsv`、`B73v4_to_B73v5.tsv` 已随源码包放在 `config/reference_maps/`，正常使用时**不要再上传到可选 ID 对应输入框**。该输入框现在也识别官方无表头两列 TSV，并保留一对多、多对一的歧义状态；若需对歧义条目指定对应关系，应提供经过人工核实的两列数据。证据智能体对同时询问候选基因、环境 SHAP 与模型策略的问题会分别读取本次运行的候选基因表、SHAP 表、训练模型状态和 `cv_selected_strategy.tsv`；候选基因是模型解释候选，不等同于已验证的因果基因。

模型评价表的 `bottom20_recall` 检验预测最差 20% 中有多少也是实测最差 20%；`selected_top20_observed_median` 和 `non_top20_observed_median` 比较入选前 20% 与其余材料的真实表现。后 80% 包含中等材料，不能直接标为低表现。无实测表型的预测批次不计算这些验证指标。环境 SHAP 反映模型响应，不可直接推断增加灌溉、温度或施肥会提升耐密性。

### B73 v3/v4/v5 参考文件准备（MaizeGDB）

MaizeGDB 提供 [v3→v5](https://download.maizegdb.org/Pan-genes/B73_gene_xref/B73v3_to_B73v5.tsv) 和 [v4→v5](https://download.maizegdb.org/Pan-genes/B73_gene_xref/B73v4_to_B73v5.tsv) 基因模型对照表，见[完整目录](https://download.maizegdb.org/Pan-genes/B73_gene_xref/)。这两张方向正确的表已经内置于源码 ZIP 的 `config/reference_maps/`，**无需用户再上传到 `00_input`**。表格没有表头，左列是源版本基因 ID，右列是逗号分隔的一个或多个 v5 ID。已有 v3 FASTA、GFF3、GO/KEGG 表应继续保留；单纯查看 v5 基因描述时无需整个 v5 基因组。以下 `wget` 仅供管理员核对或更新官方映射文件，正常使用无需执行。

```bash
cd /hdd3/wrz/maize_gs_decision
mkdir -p 00_input/reference/gene_id_map
wget -c -O 00_input/reference/gene_id_map/B73v3_to_B73v5.tsv \
  https://download.maizegdb.org/Pan-genes/B73_gene_xref/B73v3_to_B73v5.tsv
wget -c -O 00_input/reference/gene_id_map/B73v4_to_B73v5.tsv \
  https://download.maizegdb.org/Pan-genes/B73_gene_xref/B73v4_to_B73v5.tsv
wc -l 00_input/reference/gene_id_map/B73v{3,4}_to_B73v5.tsv
grep -F 'GRMZM2G459166' 00_input/reference/gene_id_map/B73v3_to_B73v5.tsv
```

例如官方 v3→v5 文件中，`GRMZM2G459166` 对应两个 v5 ID；这类一对多记录保留并标注为歧义，不能未经核查选其中一个。ID 对应表不能把 v3 SNP 坐标自动变成 v5 坐标，也不能把 v3 富集结果直接称为 v5 富集结果。**v1.6.12 可以登记 B73 v3/v4/v5 批次；训练与预测必须声明相同参考版本，运行时使用该版本自己的 FASTA、GFF3 和基因级 GO/KEGG 表。** 上传者须确认 VCF 确实来自所选版本，平台不执行全基因组坐标 liftover。

| 使用场景 | MaizeGDB 官方文件 | 用途 |
| --- | --- | --- |
| 保持当前 v3 流程 | 已有 `B73_RefGen_v3.fa`、`geno_annotation_v3.gff3`、`GENE2GO_RefGen_v3.tsv`、`GENE2KEGG_RefGen_v3.tsv` | VCF 质控、SNP→基因、GO/KEGG，均与 v3 坐标一致 |
| 处理 v4 坐标 VCF | [v4 FASTA](https://download.maizegdb.org/Zm-B73-REFERENCE-GRAMENE-4.0/Zm-B73-REFERENCE-GRAMENE-4.0.fa.gz)、[v4 Zm00001d.2 GFF3](https://download.maizegdb.org/Zm-B73-REFERENCE-GRAMENE-4.0/Zm-B73-REFERENCE-GRAMENE-4.0_Zm00001d.2.gff3.gz) | 需与 v4 VCF 配套；不能仅靠 ID 表转换 SNP 坐标 |
| 处理 v5 坐标 VCF | [NAM 5.0 FASTA](https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0.fa.gz)、[Zm00001eb.1 GFF3](https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0_Zm00001eb.1.gff3.gz) | 需与 v5 VCF 配套；GFF3 提供 v5 基因位置 |
| v5 功能描述的补充来源 | [Zm00001eb.1 InterProScan](https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0_Zm00001eb.1.interproscan.tsv.gz)、[v5 GO 术语](https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0-GMs-GOTerms.csv.gz) | 原始格式不能直接替代当前 `GENE2GO/GENE2KEGG` TSV，需另行整理与核验 |

v4/v5 文件存放于以下目录；不要覆盖现有 v3 文件：

```bash
cd /hdd3/wrz/maize_gs_decision
mkdir -p 00_input/reference/B73v4 00_input/reference/B73v5
wget -c -O 00_input/reference/B73v4/B73v4.fa.gz \
  https://download.maizegdb.org/Zm-B73-REFERENCE-GRAMENE-4.0/Zm-B73-REFERENCE-GRAMENE-4.0.fa.gz
wget -c -O 00_input/reference/B73v4/B73v4_Zm00001d.2.gff3.gz \
  https://download.maizegdb.org/Zm-B73-REFERENCE-GRAMENE-4.0/Zm-B73-REFERENCE-GRAMENE-4.0_Zm00001d.2.gff3.gz
wget -c -O 00_input/reference/B73v4/B73v4_Zm00001d.2.protein.fa.gz \
  https://download.maizegdb.org/Zm-B73-REFERENCE-GRAMENE-4.0/Zm-B73-REFERENCE-GRAMENE-4.0_Zm00001d.2.protein.fa.gz
wget -c -O 00_input/reference/B73v5/B73v5.fa.gz \
  https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0.fa.gz
wget -c -O 00_input/reference/B73v5/B73v5_Zm00001eb.1.gff3.gz \
  https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0_Zm00001eb.1.gff3.gz
wget -c -O 00_input/reference/B73v5/B73v5_Zm00001eb.1.protein.fa.gz \
  https://download.maizegdb.org/Zm-B73-REFERENCE-NAM-5.0/Zm-B73-REFERENCE-NAM-5.0_Zm00001eb.1.protein.fa.gz
gzip -t 00_input/reference/B73v{4,5}/*.gz
```

#### 使用 eggNOG-mapper 生成 v4/v5 原始 GO/KEGG 注释

先确认服务器已有 `emapper.py` 和与其版本配套的数据库；[官方使用说明](https://github.com/eggnogdb/eggnog-mapper/blob/main/USAGE.md)给出了安装、数据库下载与参数。`eggnog.db`、`eggnog_proteins.dmnd`、`eggnog.taxa.db` 通常是一套 eggNOG DB v5 数据；如已下载完整且可读，可安装 [eggNOG-mapper v2.1.15](https://github.com/eggnogdb/eggnog-mapper/tree/v2.1.15) 并用 `--data_dir` 直接指向旧数据目录，无须复制。建议将其装在独立 conda 环境，不改动本项目运行环境。eggNOG-mapper v3 需要 eggNOG DB v7，不能沿用旧版数据库；官方核心数据库约需 45 GB 存储。下面的数据库路径应改成服务器实际位置。建议将每一版的蛋白 FASTA 单独解压并注释；**不要用基因组 DNA FASTA 作为蛋白输入**。

```bash
cd /hdd3/wrz/maize_gs_decision
command -v emapper.py
emapper.py --version
export EGGNOG_DATA_DIR=/hdd3/wrz/eggnog_data  # 换成实际 eggNOG 数据库目录
gzip -dc 00_input/reference/B73v4/B73v4_Zm00001d.2.protein.fa.gz \
  > 00_input/reference/B73v4/B73v4_Zm00001d.2.protein.fa
gzip -dc 00_input/reference/B73v5/B73v5_Zm00001eb.1.protein.fa.gz \
  > 00_input/reference/B73v5/B73v5_Zm00001eb.1.protein.fa
mkdir -p 00_input/reference/functional_annotation/eggnog_v4 \
  00_input/reference/functional_annotation/eggnog_v5
emapper.py -i 00_input/reference/B73v4/B73v4_Zm00001d.2.protein.fa \
  --itype proteins --data_dir "$EGGNOG_DATA_DIR" --cpu 8 \
  -o B73v4 --output_dir 00_input/reference/functional_annotation/eggnog_v4
emapper.py -i 00_input/reference/B73v5/B73v5_Zm00001eb.1.protein.fa \
  --itype proteins --data_dir "$EGGNOG_DATA_DIR" --cpu 8 \
  -o B73v5 --output_dir 00_input/reference/functional_annotation/eggnog_v5
```

产物分别为 `eggnog_v4/B73v4.emapper.annotations` 和 `eggnog_v5/B73v5.emapper.annotations`。其中 `query` 是输入**蛋白** ID，`GOs`、`KEGG_ko`、`KEGG_Pathway` 是所需原始字段。检查列名与前几行：

```bash
for file in 00_input/reference/functional_annotation/eggnog_v{4,5}/*.emapper.annotations; do
  echo "$file"
  grep -m 1 '^#query' "$file"
  grep -m 2 -v '^#' "$file"
done
```

将 eggNOG **蛋白级**结果与同版本 GFF3 核对，合并同一基因的 GO/KEGG 术语。脚本要求蛋白 ID 中可识别 `Zm00001d…` 或 `Zm00001eb…` 基因前缀，映射率至少 80%，并生成审计 JSON。未匹配蛋白示例会写入审计文件；如果蛋白 ID 采用别的规则，先核对 FASTA/GFF3，不能直接改名为基因级表。此转换保留 GO/KEGG 标识，但 eggNOG 原始文件没有完整术语名称，生成表中的名称列暂为空；后续可结合官方词典补全显示名称。

```bash
cd /hdd3/wrz/maize_gs_decision
gzip -dc 00_input/reference/B73v4/B73v4.fa.gz > 00_input/reference/B73v4/B73v4.fa
gzip -dc 00_input/reference/B73v5/B73v5.fa.gz > 00_input/reference/B73v5/B73v5.fa
python scripts/build_reference_functional_tables.py --reference-version v4 \
  --annotations 00_input/reference/functional_annotation/eggnog_v4/B73v4.emapper.annotations \
  --gff 00_input/reference/B73v4/B73v4_Zm00001d.2.gff3.gz \
  --output-dir 00_input/reference/functional_annotation
python scripts/build_reference_functional_tables.py --reference-version v5 \
  --annotations 00_input/reference/functional_annotation/eggnog_v5/B73v5.emapper.annotations \
  --gff 00_input/reference/B73v5/B73v5_Zm00001eb.1.gff3.gz \
  --output-dir 00_input/reference/functional_annotation
cat 00_input/reference/functional_annotation/GENE2FUNCTION_RefGen_v{4,5}.audit.json
```

原始 eggNOG 输出和蛋白 FASTA 供管理员留存；源码 ZIP 不包含它们，也不包含大基因组文件。上传训练批次时选择该 VCF 的 B73 版本；预测批次自动继承训练版本。运行前点击“检查输入与环境”，缺少文件会列出路径。Linux 账号服务启动个人工作区时会链接公共参考目录；已有账号会在缺失时链接 v4/v5 目录和基因级功能表。管理员须保证这些公共文件对账号可读、不可写，完成参考文件准备后重启个人服务。Docker 本地镜像须在这些产物就绪后重新构建，并确保构建输入目录包含对应参考文件。

只有预测数据时，从已有 2023、2024_v1、2024_v2 中选择**一批**作为训练集。登记预测批次时系统按该训练批次 VCF 的 SNP 顺序对齐、转换反向 REF/ALT，并记录覆盖率；不足 50% 会拒绝登记。已登记预测批次须使用登记时绑定的训练批次。预测批次没有实测性状时仍可预测和排序，但不产生外部准确率；该批次 GWAS 显示无可分析的实测值。模型解释反映关联和模型响应，不是因果结论。

**示例：用 2023 年训练数据预测新 VCF 在四个 2023 地点的 `YD_6500`。** 在独立账号入口登录后，运行设置选择“预测批次”，新批次名填 `2023_my_candidates`，训练批次选 `2023`，目标性状填 `YD_6500`，上传候选材料 VCF，样本表和天气留空，点击“验证并登记批次”。校验结果会显示四个训练地点及 SNP 覆盖率。随后选择训练批次 `2023`、预测批次 `2023_my_candidates` 和 `YD_6500` 启动分析。候选 VCF 与训练集有重复样本 ID、SNP 覆盖率低于 50% 或参考基因组版本不匹配时会拒绝登记。仅 VCF 无法可靠还原亲本谱系，Top 20 为**已测候选样本**；如需 Top 20 雌雄亲本组合，应另提供准确的样本—亲本对应表。没有实测目标表型时不报告外部预测准确率；缺少低密度辅助表型的 GD/FULL 策略也可能不能用于该预测批次。

## 校园网网页账号入口

当前 `http://10.129.19.254:8501` 显示保护提示，因为这是未登录的 Streamlit 直连服务。**不使用 Docker** 时，先停止占用 8501 的旧服务，再按 [无 Docker 服务器部署](docs/LOCAL_SERVER_DEPLOYMENT.md) 在 Linux 上启动 HTTPS JupyterHub。登录地址为 **`https://10.129.19.254:8501`**，演示账号 `test / malab2026`；正式用户注册 `gs_...` 用户名，通过邮箱验证后登录。每个正式账号有独立 Linux 用户和私有工作目录。163 SMTP 的客户端授权码仅保存在服务器 `.env`。管理员通过 `systemctl stop/start maizegs-localhub` 控制开放和关闭。

原有直连服务中的共享运行与数据不会自动迁入新账号目录，请管理员单独处理。不要把 `GS_WEB_AUTH_MODE=jupyterhub` 手工加在直连 Streamlit 服务上，它只标识受 JupyterHub 代理保护的个人进程。若以后需要容器部署，见 [Docker 方案](docs/DOCKER_DEPLOYMENT.md)。

## 发布与检查

```bash
python scripts/verify_frozen.py
python -m unittest discover -s tests -v
Rscript tests/test_gwas_circular.R
python tests/check_streamlit.py
python scripts/package_source.py
```

输出 release/maize_gs_decision_source_v1.6.18.zip，含所有分析源码、部署脚本、知识说明和 SHA256 清单。源码 ZIP 不包含示例数据、文献、模型权重和已有运行结果；完整镜像需另在服务器构建。哈希校验覆盖本版分析源码。本地合成检查不替代服务器真实数据运行。
