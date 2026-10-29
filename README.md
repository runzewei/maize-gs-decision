# MaizeGS 玉米耐密基因组选择智能决策系统

## Docker 部署与操作手册

适用镜像：`runzewei/maize-gs-decision:1.0.0-beta.2-full-v3`  
适用平台：Linux x86_64 / amd64  
文档日期：2026年10月29日  
镜像仓库：[Docker Hub](https://hub.docker.com/r/runzewei/maize-gs-decision)

本手册面向首次安装和使用本系统的用户。普通用户只需下载已构建镜像，无须自己安装 Conda、R、GAPIT、PyTorch 或重新构建文献库。当前版本为单人部署测试版，主要分析参考版本为 B73 v3。

## 1. 本版本包含什么

镜像包含程序源码、Python/R运行环境、生信工具、GAPIT 4.1.0、文献检索依赖、BGE-M3模型、论文文件、初始Chroma索引、B73 v3参考与基因级GO/KEGG注释表，以及当前预测流程使用的先验资源。

本次发布所用知识库清单包含1,148篇文献、33,127个片段；具体内容以镜像资源清单为准。模型和初始索引已经准备好，首次启动不需要下载Hugging Face模型或重新解析全部论文。

镜像不包含研究者的私人训练数据、候选材料、历史分析结果或API Key。新用户必须先登记自己的训练数据，才能预测新候选材料；本版没有独立交付可直接适用于任意材料的预训练预测模型。

当前完整资源支持B73 v3。界面若列出v4/v5，不代表本镜像已提供其完整资源；请不要将v4/v5坐标声明成v3。HapMap、Beagle定相/填补、全基因组跨版本坐标转换及新的多性状联合模型不属于本版已完成的功能。

## 2. 安装前检查

在准备运行系统的Linux机器执行：

```bash
cat /etc/os-release
uname -m
python3 --version
docker version
docker compose version
docker info
df -h .
```

`uname -m`应为`x86_64`，Docker应能同时显示Client和Server信息，当前用户应能访问Docker。宿主机只需Python 3用于运行初始化脚本，脚本不依赖第三方Python包。

尚未安装Docker时，按[Docker官方安装说明](https://docs.docker.com/engine/install/)处理。不要为解决权限问题直接给所有项目文件设置`777`。

本版本仅在对应Linux架构上验证，不承诺ARM、macOS或Windows上的正式分析支持。CPU、内存和磁盘需求随样本数、SNP数、模型及并发任务变化；先用小规模真实数据验收。发布截图所示约6.4 GB为压缩镜像大小，实际需另预留镜像解压、持久化索引、输入和结果空间，不能只按6.4 GB准备磁盘。

## 3. 准备部署目录

取得与本版配套的用户部署包，其中包含：

```text
compose.yaml
.env.example
setup.py
README.md
```

将其解压到独立目录，例如：

```bash
mkdir -p "$HOME/maizegs"
unzip maizegs-user-deploy-1.0.0-beta.2-full-v3.zip -d "$HOME/maizegs"
cd "$HOME/maizegs"
python3 setup.py
```

上例ZIP文件应位于执行`unzip`时的当前目录，也可以指定ZIP的绝对路径。已使用其他解压工具解压成功的用户，直接进入解压目录运行`python3 setup.py`，无须重复解压。

初始化会创建`.env`，自动填写当前用户的UID/GID，并建立数据和状态目录。已有`.env`不会被覆盖。不要使用`sudo python3 setup.py`来为普通账号初始化目录。

默认配置如下：

```dotenv
GS_IMAGE=runzewei/maize-gs-decision:1.0.0-beta.2-full-v3
GS_PORT=18505
GS_HOME_DIR=./maizegs-home
GS_DATA_DIR=./data
GS_UID=10001
GS_GID=10001
```

UID/GID的10001是模板值，初始化脚本会替换为当前用户的实际数字；不要用模板覆盖脚本已生成的数字。需要自定义时编辑实际`.env`：

```bash
nano .env
```

`GS_DATA_DIR`和`GS_HOME_DIR`可以设为自己的绝对路径，例如`/data/maizegs/data`和`/data/maizegs/home`，也可保留相对路径。两者不能相同，不使用`~`或其他环境变量表达式；路径含空格时加引号。修改目录后再次运行`python3 setup.py`。脚本只准备新路径，不会自动搬迁旧数据。

API在网页配置，不要求写入`.env`。改变镜像、端口或目录后使用`docker compose up -d`应用配置，单纯`restart`不会应用新的容器配置。

## 4. 拉取镜像并启动

在部署目录执行：

```bash
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
docker compose logs --tail=100 app
```

公开仓库通常可直接拉取；若Docker Hub要求认证，执行`docker login -u 你的Docker用户名`，不要使用作者账号。

首次启动会自动把镜像内的初始向量索引复制到`maizegs-home/vector_db`，需要等待。后续启动保留这个索引，不覆盖已有知识库。模型、论文和v3分析参考资源从镜像只读读取。

健康接口检查：

```bash
curl -fsS http://127.0.0.1:18505/_stcore/health
```

预期为`ok`。若修改`GS_PORT`，同步修改命令端口。健康接口仅说明网页服务能响应，不代表所有科研分析已经验证。

## 5. 打开网页

### 5.1 浏览器和Docker位于同一台机器

打开[http://127.0.0.1:18505](http://127.0.0.1:18505)。

### 5.2 Docker位于远程Linux服务器

在自己的电脑终端执行，将用户名和服务器地址替换成实际信息：

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:18506:127.0.0.1:18505 \
  你的服务器用户名@服务器地址
```

保持该终端打开，电脑浏览器访问[http://127.0.0.1:18506](http://127.0.0.1:18506)。左侧18506为电脑本地端口，右侧18505为服务器发布端口。电脑浏览器中的127.0.0.1指电脑自身，不能省略转发步骤。

如果提示`Address already in use`，换左侧本地端口即可，例如18507，并访问相应地址；右侧服务器端口保持与`.env`一致。默认Compose只监听服务器回环地址，本版没有提供公开多账号登录隔离。

## 6. 配置API并测试文献问答

在网页侧栏展开“大模型连接设置”，填写：

| 字段 | 填写方式 |
| --- | --- |
| Base URL | 服务商提供的OpenAI兼容接口地址；使用DeepSeek时可填写`https://api.deepseek.com` |
| Model | 自己账号实际支持的模型ID，不照搬其他账号的名称 |
| API Key | 自己的服务密钥 |
| Temperature | 回答随机性；可先使用界面默认值0.2 |

点击“测试连接”，成功后启用大模型回答。密钥不打入镜像，不写入运行配置或对话历史；新浏览器会话可能需要重新填写。调用外部大模型会发送问题和检索证据，服务费用由用户自己的账号承担。

在“知识问答”可先输入：

```text
玉米基因组选择与GWAS有什么区别？
如何避免基因组预测中的验证泄漏？
```

检查回答是否给出论文来源，并核对证据是否支持对应表述。没有API时仍可进行本地文献片段检索，但不会由外部模型综合生成答案。如果只显示项目说明文件检索，应查看知识库和启动日志，不能把它当成文献RAG已通过。

维护者或排查时可执行完整源码、GAPIT与RAG检查：

```bash
docker compose run --rm --no-deps app check-release --rag
```

这会在CPU加载本地BGE-M3并查询文献，首轮可能较慢，不调用外部大模型。无需在每次启动后重复运行。

## 7. 登记训练和预测数据

### 7.1 首次使用先登记训练批次

进入“运行设置”，展开“登记自己的训练或预测批次”，选择“训练批次”。新安装没有批次属于正常状态，不需要复制作者的实验数据。

1. 新批次名使用`20YY_名称`，例如`2026_train`；名称使用英文字母、数字和下划线。
2. 参考版本选择与VCF实际坐标一致的B73 v3。
3. 目标性状填写实际列名，例如`YD_6500`或`YD_6500,PH_6500`。
4. 上传子代VCF、实测表型CSV/TSV和逐地点天气文件。
5. 点击“验证并登记批次”，核对样本、地点与校验提示。

VCF支持`.vcf`或`.vcf.gz`，应有有效样本ID和GT字段。当前流程以二倍体双等位SNP为基础；预测对齐不接受任意多等位或非二倍体编码。不要仅改扩展名把HapMap当作VCF。

表型表至少包含：

```csv
offspring_id,site,female_id,male_id,YD_6500
```

每行对应一个地点的一份材料；同一地点和样本不能重复，样本ID须在VCF中，亲本标识须可靠且前后一致。可增加`YD_5000`、`PH_6500`、`EH_6500`等实际测定性状。缺失值可用`NA`，未知目标值不能填写为0。

性状列当前要求类似`YD_6500`的命名，5000/6500为项目约定的密度标签。实际物理单位由数据提供者确认，系统不会自动把不同单位转换为可比值；分析前统一单位和含义。若表中包含`batch`或`year`，其值需与本次批次名称及年份一致。

天气文件每地点一个，名称以`_地点.csv`或`_地点.tsv`结尾，如`weather_2026_S1.csv`，地点须与表型`site`一致。必需列为：

```csv
YYYYMMDD,T2M_MAX,T2M_MIN,T2M,PRECTOTCORR,RH2M,ALLSKY_SFC_SW_DWN,WS2M,GWETROOT
```

日期使用项目要求的`YYYYMMDD`格式，提供与试验地点和年份相符的天气。CSV与TSV须使用真正的逗号或制表符分隔，Excel建议保存为CSV UTF-8。

界面旧提示若仍显示作者的`/hdd3/wrz/maize_gs_decision`路径，不要照搬。用户数据以自己`.env`的`GS_DATA_DIR`为准，推荐先走网页登记入口。

### 7.2 再登记预测批次

选择“预测批次”，新名称例如`2026_candidates`，绑定刚登记的`2026_train`，上传候选VCF。

- 候选与训练使用相同参考版本，候选样本ID不能与训练样本ID重复。
- 系统按绑定训练批次对齐标记与等位基因方向，并显示覆盖情况。低覆盖会被拒绝登记。
- 预测批次可以不提供未知目标性状，系统以NA记录；无实测值时不计算外部预测准确率。
- 只上传VCF且不提供地点天气时，候选批次必须与训练批次同年份，沿用训练地点和天气。不同年份或地点应提供样本信息及对应天气。
- 如需显示具体亲本组合，可另上传`offspring_id,female_id,male_id`三列对应表，每个VCF样本一行；不能与已提供的样本信息表重复作为另一套身份来源。
- 没有可信亲本信息时，结果是已测基因型样本排序，不能解释成推算从未测序的新杂交组合。

### 7.3 大文件在服务器导入

把文件放入宿主机`data/inbox`，容器内对应`/workspace/data/inbox`。仅复制文件不会自动登记。

```bash
docker compose exec app python scripts/register_batch.py --help
```

训练批次命令示例，文件名需替换为自己的实际文件：

```bash
docker compose exec app python scripts/register_batch.py \
  --batch 2026_train --role train --reference-version v3 \
  --vcf /workspace/data/inbox/train.vcf.gz \
  --phenotype /workspace/data/inbox/phenotype.csv \
  --weather /workspace/data/inbox/weather_2026_S1.csv \
  --traits YD_6500
```

多个地点时在`--weather`后逐个列出对应文件。文件登记逻辑与网页入口一致。不要将裸VCF、CSV随意放进`00_input`后假定其已成为合格批次。

## 8. 启动分析和查看结果

在“运行设置”选择训练批次、需要的预测批次、目标性状、分析目标和合理线程数。首次先使用规模可控的数据，避免默认运行所有模型和性状造成长时间等待。

可用自然语言提出计划，再检查系统生成的批次、性状和阶段。计划生成不会自动执行；审核后点击启动入口，才提交分析任务。

点击“检查输入与环境”，处理缺文件、批次不匹配等问题，再启动分析。GWAS、群体结构、遗传力等单独目标可不填写预测批次；基因组预测需要明确选择候选批次。

在“任务监控”查看阶段状态与日志，在“结果总览”查看图表、模型训练状态和下载结果。出现跳过模型时读取原因，不把“某模型未训练”解释为其预测精度为0。任务名称用于显示，实际目录使用配置ID；相同配置可能复用对应目录和已完成阶段。

预测结果只排序已测基因型；模型解释与环境SHAP不是田间因果结论。GO/KEGG富集使用内置预生成的基因级注释表，不是每次重新执行eggNOG-mapper。本版未包含从头生成新参考注释所需的完整eggNOG数据库。候选基因和富集结果需结合试验验证。

## 9. 数据保存位置

默认部署目录如下：

```text
maizegs/
├── compose.yaml
├── .env
├── setup.py
├── maizegs-home/
│   ├── conversations/         # 对话与计划检查点
│   └── vector_db/             # 持久化文献索引
└── data/
    ├── inbox/                 # 尚待登记的大文件
    ├── 00_input/              # 已登记的标准化输入
    ├── runs/
    │   └── <配置ID>/
    │       ├── selection.json
    │       ├── ui_job.json
    │       ├── launcher.log
    │       └── results/
    └── results/               # 默认分析输出
```

| 宿主机默认位置 | 容器位置 |
| --- | --- |
| data/00_input | /opt/app/00_input |
| data/runs | /opt/app/runs |
| data/results | /opt/app/results |
| data/inbox | /workspace/data/inbox |
| maizegs-home/conversations | /workspace/home/conversations |
| maizegs-home/vector_db | /opt/app/knowledge/vector_db |

模型和论文位于镜像资源目录，用户无需单独准备宿主机`resources`。首次生成的`data/00_input/reference`和`prior`链接指向容器内资源，在宿主机上可能显示为悬空链接；容器内应能正常读取，不要因此删除或替换它们。

重建容器保留挂载目录，但网页主动删除批次或任务会删除相应宿主机文件。换一个新的空数据目录也不会自动显示旧任务。不要把作者服务器上运行中的任务PID文件复制过来继续管理进程。

## 10. 日常启停、备份和升级

以下命令均在部署目录运行：

```bash
# 查看状态和最近日志
docker compose ps
docker compose logs --tail=100 app

# 关闭：先结束或通过网页停止正在执行的分析
docker compose stop app

# 开启已有容器，不需要重新拉取镜像
docker compose start app

# 移除并重新创建容器，保留外部持久化目录
docker compose down
docker compose up -d --no-build --pull never
```

容器恢复网页不等于中断计算自动恢复；应核对最后成功阶段，再按流程断点续跑。重启整台机器的Docker服务会影响其他容器，日常管理本系统不需要这么做。

备份前结束分析、停止服务，确保数据库没有写入。默认目录可以这样备份：

```bash
docker compose stop app
backup_stamp=$(date +%Y%m%d-%H%M%S)
tar -czf "maizegs-backup-${backup_stamp}.tar.gz" .env data maizegs-home
docker compose start app
```

自定义目录时替换实际路径。不要给tar增加`-h`来追随容器资源链接。备份包含用户数据和对话，请按自己的数据管理要求保存；资源模型本身依赖相应版本镜像。

升级时先备份，记录旧镜像标签及完整digest，再把`.env`的`GS_IMAGE`改为发布者提供的新版本，然后：

```bash
docker compose pull
docker compose up -d
```

不要在分析执行中升级。持久化索引不会因升级自动被覆盖；新资源版本和用户已有索引的迁移按对应升级说明执行，不直接删除`vector_db`。当前界面显示的软件版本可能与Docker打包标签不同，报告运行环境时同时记录镜像完整标签。

## 11. 常见问题

| 现象 | 处理 |
| --- | --- |
| 初始没有训练数据 | 正常；先在网页登记自己的训练批次。 |
| SSH本地端口被占用 | 更换`-L`左侧端口，使用对应浏览器地址。 |
| 拉取超时、connection refused | 检查服务器到Docker Hub的网络及Docker服务代理。终端curl代理不等于Docker服务已配置代理。 |
| push或pull出现EOF | 连接提前断开，保持网络稳定后重试；不需要重建镜像。已完成层通常可复用。 |
| 目录不可写 | 检查`.env`的UID/GID、路径与目录所有者；用实际运行用户重新核对初始化，不使用全目录777。 |
| 索引目录非空但没有初始化标记 | 不会自动覆盖。先备份核对；新用户使用新的空HOME目录初始化，不盲目删除已有索引。 |
| 知识问答只有项目说明 | 文献RAG没有正常加载，查看日志并执行`check-release --rag`。 |
| API模型不存在或401 | 使用自己账号实际支持的模型与有效Key，核对Base URL。不要把Key发到公开日志。 |
| 缺少v4/v5参考 | 本版资源范围为v3；不能通过改版本名称替代坐标转换。 |
| 模型跳过或训练失败 | 查看本次任务的训练状态和阶段日志，核对样本量、实测性状、环境及先验适用性。 |
| 旧路径提示与实际部署不一致 | 以本手册及`.env`的DATA目录为准，不进入作者旧目录操作。 |

排查时可提供以下输出，附镜像标签和所选批次/阶段，不包含密钥或私人原始数据：

```bash
docker compose ps -a
docker compose logs --tail=100 app
docker image inspect runzewei/maize-gs-decision:1.0.0-beta.2-full-v3 \
  --format '{{json .RepoDigests}}'
```

## 12. 使用范围与来源记录

本版默认回环地址加SSH访问，适合个人或隔离部署。不要把同一共享工作目录当作每个账号独立空间；多人服务需另配账号隔离方案。

公开知识库的论文来源和许可、模型及参考文件来源应由发布者随资源维护。使用者在科研报告中记录软件镜像版本、知识库版本、参考版本、输入与运行设置，并按实际使用的方法和文献引用；系统回答不能替代原始论文核查。

相关官方资料：[Docker安装](https://docs.docker.com/engine/install/)、[Compose启动与重建](https://docs.docker.com/reference/cli/docker/compose/up/)、[BGE-M3模型](https://huggingface.co/BAAI/bge-m3)。
