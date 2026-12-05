# 文献 RAG 接入前检查

GAPIT 检查通过后，先收集原 Conda 环境的库版本、索引清单和模型路径，不打开数据库。
不要直接用不同版本的 Chroma 对现有唯一索引执行 PersistentClient，因为可能涉及数据库格式迁移。
接入阶段应先准备独立索引副本，再验证容器检索；此检查脚本不复制、不迁移索引。

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python deployment/docker-dev/inspect_rag.py
```

然后从容器视角检查挂载路径。宿主机上的绝对软链接目标若没有挂载到容器，会显示为不存在。

```bash
export GS_UID=$(id -u)
export GS_GID=$(id -g)
docker compose -f compose.gapit.yaml run --rm --no-deps app python deployment/docker-dev/inspect_rag.py
```

尚未安装 RAG 的容器显示相关包 NOT INSTALLED 属于预期。
请保留两次输出，后续据此制定兼容依赖和目录挂载配置。
路径是否存在、索引清单片段数不等于检索已验证，本阶段不作此结论。

## Matplotlib 缓存警告

GAPIT 构建时以 root 运行环境检查，可能将 /tmp/maizegs-matplotlib 缓存目录带进镜像。
运行容器使用服务器用户编号，因而无法写入这个 root 所有的目录。
Compose 已将 MPLCONFIGDIR 改为 /tmp/maizegs-home/matplotlib，不需要重新构建镜像。
临时检查容器会自动使用新配置；已有网页服务需要 up -d 才应用环境变量变更。

```bash
docker compose -f compose.gapit.yaml run --rm --no-deps app check-env
```

确认没有分析运行后才切换已有网页服务：

```bash
docker compose -f compose.gapit.yaml up -d --no-build app
```

gplots 覆盖 reorder.factor S3 方法的消息不是本次安装失败，GAPIT 检查已输出 PASS。
