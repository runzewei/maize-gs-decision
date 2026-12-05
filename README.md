# MaizeGS

玉米耐密育种基因组预测与智能决策科研工作台。

MaizeGS 通过对话连接文献知识库、数据核对与登记、科学计算、结果解读和育种推荐。用户可以逐步提问，也可以在明确数据、目标性状和执行范围后提交分析，并查看真实执行日志、结果表、图和报告。

当前源码版本为 **v38.22**。运行平台为 Linux x86_64/amd64，网页通过 SSH 本地端口转发访问。首次使用需要配置大模型 API，调用额度由使用者的服务商账户提供。

## 主要功能

| 功能 | 当前实现 |
|---|---|
| 文献知识问答 | 本地多库检索，支持 GS 基础库、玉米耐密专题库及工作区文献；回答附来源与 PDF 定位 |
| 数据核对与登记 | VCF、压缩 VCF、HapMap、表型与天气文件；核对样本、地点、性状、批次用途及坐标声明 |
| 基因型分析 | PLINK2 质控、缺失率/MAF/PIC/多样性统计、SNP 密度、LD 衰减和 PCA |
| 表型与环境 | 表型缺失和分布检查、填补、天气质控、环境特征及环境核 |
| 遗传力与 GWAS | GCTA REML；GAPIT MLM、FarmCPU、Blink |
| 基因组预测 | G、GE、GXE、RKHS、GD、GP、DOM、FULL，按输入条件核查可运行组合 |
| 模型解释与基因通路 | SNP 效应、环境解释、SNP 到基因映射、候选基因及 GO/KEGG 富集表和图 |
| 育种决策 | 目标性状方向与区间、候选排序、亲缘关系汇总、田间对照比较、同规则真实值验证 |
| 自定义统计绘图 | 独立 Python/R 容器执行，保留脚本、输入快照、日志和产物，支持依赖恢复 |
| 结果管理 | 会话、历史运行选择、结果预览下载、报告修订及回收站 |

具体软件、输入条件和入口见 source/decision/chat_capabilities.py。模型后端以运行配置及日志为准。无天气、先验版本未核实或辅助表型不足时，可运行模型集合会相应变化。

## 程序、镜像和知识库

- 本仓库发布源码、部署工具、文档、代码测试及软件所需的离线 Excel 模块。
- 配套镜像提供 Python/R、生物信息学软件及内置资源。
- 知识库内容取决于镜像资源和工作区已发布的库版本。一次新部署自检报告基础文献 1,148 篇；具体数量以当前应用查询结果为准。
- 自建耐密专题库在工作区中保存，拉取运行镜像后需要自行导入相应文献。示范工作区已导入的文献数量不能作为每次新安装的固定数量。
- 实验数据由使用者上传，当前仓库不发布训练集、测试集、田间对照、私人会话或实验结果。

## 安装

主机安装 Docker Engine、Docker Compose 插件和 Python 3.9 或更新版本。当前镜像面向 linux/amd64。

下载本仓库 v38.22 Release 提供的软件包，在空目录解压后进入包含 manage.py 的目录。

```bash
docker pull runzewei/maizegs-runtime:1.0.0-beta.2-full-v3

python3 manage.py init   --image runzewei/maizegs-runtime:1.0.0-beta.2-full-v3   --port 18508

python3 manage.py start
docker compose ps
```

在自己电脑执行下面的命令，替换 SSH 用户名和地址，随后打开 http://127.0.0.1:18508 。

```bash
ssh -N -L 18508:127.0.0.1:18508 用户名@服务器地址
```

页面配置并测试大模型 API。分别授权所需的分析、脚本执行及依赖准备操作，再按实际文件核对、登记和运行。

完整说明见 [使用流程](docs/USAGE.md)。已有工作区升级使用 [发布说明](docs/RELEASE_v38.22.md) 中的命令。

## 安装验证

```bash
docker compose exec -T code-runner   /opt/conda/envs/maize_gs_decision/bin/python   /runner/decision/python_plot_runner.py --excel-self-test
```

应输出 Excel 读写通过。科学分析是否完成应查看对应运行的状态、日志和产物。当前版本的验证范围见 VALIDATION.json，历史记录见 VALIDATION_V38_*.json。

## 运行环境与版本复现

配套镜像标签

```text
runzewei/maizegs-runtime:1.0.0-beta.2-full-v3
```

发布者上传日志记录的 digest

```text
sha256:ea0d2fd5e5a981f6a740ce83970e77d65999ddd8e659e83ff2fc42d9c9e5158e
```

源码 v38.22 与该环境组合部署。镜像包含的旧应用副本与本仓库挂载的源码可能具有不同版本，实际网页版本由 source/ 决定。完整镜像的重建依赖基础镜像与资源包，构建入口见 source/deployment/full-release/Dockerfile，独立重建所需资源尚须发布者补齐。

## 方法解释

高效应模型 SNP、显著 GWAS SNP、邻近候选基因和富集通路有各自的证据范围。地点特异结论需要地点分层的结果。预测值与田间对照的比较用于候选评估，真实值验证应另行标明输入来源。性状方向、PH/EH 合理区间及单位通过用户确认后用于筛选。

## 项目地址与引用

- 源码与问题反馈 https://github.com/runzewei/maize-gs-decision
- 环境镜像 https://hub.docker.com/r/runzewei/maizegs-runtime

论文信息、软件 DOI、作者引用信息和项目许可将在发布者确认后补充。第三方依赖沿用其各自许可，离线 Excel 模块的许可文件包含在 source/decision/excel_runtime.zip 内。
