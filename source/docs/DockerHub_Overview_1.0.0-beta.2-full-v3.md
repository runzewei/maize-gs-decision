# MaizeGS 玉米耐密基因组选择智能决策系统

通过网页开展文献知识问答、数据登记、GWAS、基因组预测、候选基因与GO/KEGG富集，以及运行结果浏览。

## 当前镜像

```text
runzewei/maize-gs-decision:1.0.0-beta.2-full-v3
```

- 平台：Linux x86_64 / amd64。
- 包含程序、Python/R、生信工具、GAPIT、CPU版RAG依赖和BGE-M3模型。
- 配套初始知识库：1,148篇文献、33,127个片段，以镜像资源清单为准。
- 包含B73 v3参考、基因级GO/KEGG注释及当前预测流程使用的先验。
- 不包含用户自己的实验输入、分析结果或API Key。

## 快速开始

从发布者取得用户部署包，解压后应有`compose.yaml`、`.env.example`、`setup.py`和`README.md`。进入这个目录执行：

```bash
python3 setup.py
docker compose config --quiet
docker compose pull
docker compose up -d
docker compose ps
docker compose logs --tail=100 app
```

用户无需自行构建镜像或安装Conda、R及分析依赖。首次启动会将镜像中的初始索引复制到持久化目录，后续启动保留已有知识库。

同机浏览器打开`http://127.0.0.1:18505`。远程服务器用户在自己的电脑建立转发：

```bash
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:18506:127.0.0.1:18505 \
  你的服务器用户名@服务器地址
```

再访问`http://127.0.0.1:18506`。

## API与数据

在网页侧栏填写自己的Base URL、实际可用的模型ID和API Key，然后测试连接。API不要求写入`.env`。无API时可检索本地文献片段；生成综合回答需要外部模型服务。

进入“运行设置”先登记训练批次，再登记待预测批次。支持现有VCF与表型/天气CSV、TSV入口，不要求用户复制作者的数据。

默认持久化目录：

| 目录 | 用途 |
| --- | --- |
| data/00_input | 已登记输入 |
| data/inbox | 大文件导入暂存，需另行登记 |
| data/runs | 任务配置、日志和分析结果 |
| maizegs-home/conversations | 对话与计划检查点 |
| maizegs-home/vector_db | 持久化文献索引 |

路径和端口可在`.env`修改。模型、论文、v3参考来自镜像，不要求新用户另找文献并重新建库。

## 日常管理

```bash
docker compose stop app
docker compose start app
docker compose logs --tail=100 app
```

停止前先结束或停止分析任务。数据保存到宿主机目录；容器恢复不等于中断分析自动恢复。

## 当前边界

- 本版为单人部署测试版，默认通过回环地址/SSH访问，不提供多账号数据隔离。
- 完整分析资源以B73 v3为准；界面中出现v4/v5不代表其资源已经配齐，也不表示支持跨版本坐标转换。
- 新用户需要自己的训练数据；只上传候选VCF不能替代训练集。
- HapMap、Beagle、全基因组坐标转换及新的多性状联合模型尚不属于本版已完成范围。
- 预测与富集用于科研辅助，不代表已验证的因果关系或田间效果。

完整安装、数据格式、大文件登记、备份和故障处理见部署包内`README.md`。发布者应同时提供部署包下载入口和资源来源/许可记录。
