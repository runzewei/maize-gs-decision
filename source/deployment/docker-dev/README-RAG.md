# 第三阶段：离线文献 RAG

基于 maizegs-dev:0.2-gapit 构建 maizegs-dev:0.3-rag。固定用户已报告的 RAG 核心版本。
CPU 版 PyTorch 从官方 CPU wheel 仓库安装，其余依赖默认使用清华 PyPI 镜像。
这些精确版本是否已同步到相应仓库，仍需在服务器构建时验证；若 No matching distribution，不自动降级，保留报错。
可用 GS_TORCH_INDEX_URL、GS_PIP_INDEX_URL 配置下载地址，不用于传递密码或 token。
不会重下载 BGE-M3、论文或重建索引。CPU 嵌入可能慢于原 GPU 环境，本阶段优先验证功能。

## 准备索引副本

确认当前没有建库、增量索引或其他进程写入原知识库后执行复制。
复制期间也不要启动写入：文件复制并非针对正在写入的 Chroma 的在线一致性备份。
本脚本检查磁盘余量，目标已存在则停止，不覆盖已有副本。

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python deployment/docker-dev/prepare_rag_copy.py
```

副本位于 .docker-rag/vector_db，Compose 仅将这个副本挂载到应用的 knowledge/vector_db。
论文和模型目录只读挂载；原库仍在宿主机 knowledge/vector_db，不由测试打开。
原库后续新增文献不会自动同步到副本。

## 构建

```bash
export GS_UID=$(id -u)
export GS_GID=$(id -g)
docker compose -f compose.rag.yaml config --quiet
docker compose -f compose.rag.yaml --progress plain build app
```

构建只安装依赖、检查包导入、基础工具和 GAPIT，不加载真实模型、不打开索引。
镜像不打包论文、模型和索引。该配置是独立完整的 Compose 文件，不要叠加两个 -f。
先前 0.1 和 0.2-gapit 镜像保留。

## 离线检索验证

```bash
docker compose -f compose.rag.yaml run --rm --no-deps app python deployment/docker-dev/check_rag.py
```

测试确认索引副本标记、片段数与清单一致，离线加载本地 BGE-M3，在 CPU 编码并查询，再调用应用现有检索接口。
原清单中的 /hdd3/wrz/.../models/bge-m3 在容器中不存在时，应用已有逻辑会回退到 /opt/app/models/bge-m3，无需改写原清单。
成功应显示 chunks=33127、文献片段和最终 PASS。首轮 CPU 加载和查询可能耗时，勿同时启动多个检查进程。
本测试不访问外部大模型 API；展示片段只证明检索链路工作，需人工检查相关性和文献引用。

## 网页切换

确认没有正在运行的开发分析任务后执行：

```bash
docker compose -f compose.rag.yaml up -d --no-build app
docker compose -f compose.rag.yaml logs --tail=100 app
```

网页和 SSH 转发端口不变。知识问答里测试 GS/GWAS 问题并查看论文来源。
生成大模型回答仍需在界面配置 API；不要把 API Key 写进镜像。
日常启停改用 compose.rag.yaml。需要回退时使用 docker compose -f compose.gapit.yaml up -d --no-build app。
副本中的测试变更不会回写原索引；镜像回退不撤销其他项目数据变更。
