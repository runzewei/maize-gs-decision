# MaizeGS 发布版候选部署

本配置保留网页填写 Base URL、Model、API Key 的行为。`.env` 只配置镜像、端口、用户编号和持久化目录。
网页 API Key 不由部署脚本写入文件；镜像不包含 API Key。当前是单人部署，不是多账号隔离服务。
此候选版尚需在 Linux 服务器验证封装后的源码、只读容器和持久化路径。

## 目录约定

| 宿主机（默认） | 容器 | 内容 |
| --- | --- | --- |
| data/00_input | /opt/app/00_input | 网页验证登记的基因型、表型和天气 |
| data/runs | /opt/app/runs | 任务配置、日志和各任务 results |
| data/results | /opt/app/results | 默认分析结果 |
| data/inbox | /workspace/data/inbox | 手动放入的大文件，尚未自动登记 |
| maizegs-home/conversations | /workspace/home/conversations | 会话和计划检查点 |
| maizegs-home/vector_db | /opt/app/knowledge/vector_db | 当前部署自己的向量索引 |
| resources/bge-m3 | /opt/app/models/bge-m3 | 只读模型 |
| resources/papers | /opt/app/knowledge/papers | 只读论文 |
| resources/reference | /opt/app/00_input/reference | 只读参考基因组与功能注释 |
| resources/prior | /opt/app/00_input/prior | 只读先验资源 |

源码封装于镜像 /opt/app，运行时不挂载源码目录。挂载仅覆盖上表的数据位置。
其他源码目录保持只读。开发时继续使用原项目及 compose.rag.yaml。

## 本机维护者：首次构建

在独立目录 /hdd3/wrz/maizegs-release 解压发布配置包，不覆盖开发项目。
首次初始化时若使用 --reuse-project，会创建指向旧资源的宿主机目录链接；Docker 以这些源路径解析并挂载实际目录。
原资源只读共用，因此该测试部署仍依赖旧资源存在；换机器时需提供实际资源，不能只复制这些链接。
复制索引前确保没有进程写入原 .docker-rag/vector_db。用户上传数据及历史结果不自动迁移。

```bash
cd /hdd3/wrz/maizegs-release
python setup_deployment.py --reuse-project /hdd3/wrz/maize_gs_decision
python prepare_build.py /hdd3/wrz/maize_gs_decision/release/baseline-20261028-165347.zip \
  --sha256 7392e5f9f6578571ad183afd537eb230ac3328fd6e60b8cd590a91fc3642f0eb
export GS_BUILD_BASE_IMAGE=maizegs-dev:baseline-20261028-165347
docker compose -f compose.yaml -f compose.build.yaml config --quiet
docker compose -f compose.yaml -f compose.build.yaml --progress plain build app
docker compose run --rm --no-deps app check-release --rag
docker compose up -d --no-build
docker compose ps
docker compose logs --tail=100 app
curl -fsS http://127.0.0.1:18503/_stcore/health
```

首次应执行 --reuse-project 再运行不带参数的初始化；若已先创建空资源目录，请核对后人工处理，脚本不会替换现有目录。
GS_BUILD_BASE_IMAGE 应采用 prepare_build.py 输出的基线镜像标签。
构建使用核验过的服务器基线 ZIP，不使用当前电脑可能不同的源码。
原服务继续使用18501；发布测试使用18503，Compose 项目名也不同。

电脑上建立另一条 SSH 转发：

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18504:127.0.0.1:18503 wangy@10.129.19.254
```

浏览器打开 http://127.0.0.1:18504 ，API 继续在侧栏填写。
发布版输入目录初始为空，需要上传小规模测试批次；旧任务不会自动出现在这里。
执行小规模分析并验证结果位于 data/runs，再停止/删除并重建容器，确认数据和会话仍保留。
不要用旧任务目录中的主机 PID 文件迁移运行中的分析。

## 用户如何提供数据

普通用户直接在“运行设置”使用已有网页上传和验证登记入口，无须理解内部路径。
登记成功的数据会保存到宿主机 data/00_input 下的标准目录，随后可选批次运行。
大文件可先放到 data/inbox，再使用：

```bash
docker compose exec app python scripts/register_batch.py --help
```

按现有命令参数指定 /workspace/data/inbox 下的文件。仅复制文件到 inbox 不会自动成为训练批次。
尚未实现的 HapMap 输入不会因封装而自动出现，当前仍使用已有 VCF 入口。

## 其他用户：镜像发布后

只需 compose.yaml、.env.example、setup_deployment.py 和相应资源。
先运行 python setup_deployment.py，编辑 .env 中 GS_IMAGE 为你的实际 Docker Hub 仓库及明确版本，再执行：

```bash
docker compose pull
docker compose up -d
```

当前尚未上传 Docker Hub，不要对默认本地 maizegs:1.0.0-beta.1 执行 pull。
启动网页可以使用空资源目录；RAG 或分析需要对应模型、索引和参考资源就绪。
模型与文献资源不包含在程序镜像中，其准备和分发应另行说明。

## API 与升级

默认只从网页填写 API；本 compose 没有传入 GS_LLM_API_KEY。
原程序读取 GS_LLM_API_* 的能力保留，如以后确实需要无人值守再增加显式部署配置。
网页会话中的密钥不作为对话历史保存。浏览器重新建立会话后可能需要重新填写。
发布版升级采用明确版本标签、拉取并重建容器。源码更新需重建发布镜像；环境变更还需更新基础环境。
未来新增文献更新功能时应设计写入入口和索引切换；当前论文资源为只读。
