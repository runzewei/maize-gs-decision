# 单人开发容器：第一阶段

目标：在 Linux x86_64 服务器构建基础分析环境，检查 Python/R/生信工具，启动已有网页。
尚未安装 GAPIT、requirements-rag.txt，也未执行真实分析。已有文献索引的路径不等于检索环境已就绪。
使用现有 environment.yml 和 requirements-ui.txt，成功构建后的实际版本保存在镜像 /opt/environment-records。
这些清单是版本记录，尚不是经过验证的完整重建锁文件。

## 文件部署

将 compose.local.yaml 放在服务器项目根目录；将本目录的全部文件放在 deployment/docker-dev/。
不要将本地电脑的整个项目覆盖到服务器：服务器原有数据、模型和配置保持原样。
Dockerfile.dockerignore 需与 Dockerfile 一起传输，避免将大型数据或密钥送入构建上下文。

## 构建和环境检查

以下命令在服务器执行，每次打开新终端后重新设置 GS_UID、GS_GID：

```bash
cd /hdd3/wrz/maize_gs_decision
export GS_UID=$(id -u)
export GS_GID=$(id -g)
docker compose -f compose.local.yaml config --quiet
docker compose -f compose.local.yaml --progress plain build app
docker compose -f compose.local.yaml run --rm --no-deps app check-env
```

首次构建会下载基础镜像和 Conda/Python 依赖，需要网络和足够磁盘空间。
pip check 或任何安装失败都会中止构建，不要跳过错误。Conda 下载超时、求解失败需分别排查。
check-env 不检查输入数据，也不启动分析，成功时最后输出 PASS。
run 创建一次性检查容器，结束后自动删除，不会发布网页端口。

### Conda 官方源连接失败

若出现 CondaHTTPError / HTTP 000 CONNECTION FAILED，且 URL 为 conda.anaconda.org，说明构建容器访问该地址失败；并不能据此判断依赖冲突或软件包缺失。
镜像已支持单独配置 Conda 下载地址，宿主机 Conda 配置不必修改。
可先在临时容器中检查清华镜像的两个频道（网络状态仍需在服务器验证）：

```bash
docker run --rm -i condaforge/miniforge3:25.3.1-0 python - <<'PY'
import urllib.request
for channel in ('conda-forge', 'bioconda'):
    url = f'https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud/{channel}/linux-64/repodata.json'
    print('Checking:', url, flush=True)
    with urllib.request.urlopen(url, timeout=20) as response:
        response.read(1)
        print('HTTP', response.status, flush=True)
PY
```

均返回 HTTP 200 后，在设置 GS_UID/GS_GID 的同一终端执行：

```bash
export GS_CONDA_CHANNEL_ALIAS=https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud
docker compose -f compose.local.yaml --progress plain build app
```

不添加 --no-cache，不清理已有镜像缓存。此前完成且未变化的构建层可复用，但失败步骤中未完成的 Conda 安装通常需要重新执行。
已给 Conda 配置连接/读取超时与重试次数；这些限制并非整个环境安装的总时限。
镜像访问也失败时先排查容器 DNS、出网或实验室代理，不要关闭 TLS 证书验证。
恢复官方源可执行 unset GS_CONDA_CHANNEL_ALIAS 后重新构建。
参考：https://mirrors.tuna.tsinghua.edu.cn/help/anaconda/ 、https://docs.conda.io/projects/conda/en/stable/configuration.html 。

## 启动网页

先在容器中核对服务器当前的源码基线：

```bash
docker compose -f compose.local.yaml run --rm --no-deps app python scripts/verify_frozen.py
```

只有输出 PASS 才继续启动。准备配置时，本地源码副本的
pipeline/scripts/01_genotype_qc/01_apply_train_marker_mask.py 与现有清单不一致；服务器副本需独立检查。
此配置没有改动分析文件或哈希清单。若服务器也失败，先核对该文件的预期修订及对应清单，再继续；基础环境 check-env 可独立完成。

```bash
docker compose -f compose.local.yaml up -d app
docker compose -f compose.local.yaml ps
docker compose -f compose.local.yaml logs --tail=100 app
curl -fsS http://127.0.0.1:18501/_stcore/health
```

健康接口应返回 ok；还须在浏览器检查页面有无异常，健康接口不等于完整业务验证。
在你自己的电脑另开终端，按现有 SSH 登录信息转发：

```bash
ssh -N -L 127.0.0.1:18501:127.0.0.1:18501 你的服务器用户名@服务器地址
```

浏览器打开 http://127.0.0.1:18501 。端口默认只监听服务器本机，本配置为个人开发模式。
若服务器 18501 已占用，可在服务器 export GS_DEV_PORT=18502 后重新 up -d，SSH 的远端端口相应改为 18502。
这套配置不启动账号系统，也不停止已有服务。端口不同仍共享项目数据，验证期间不要启动分析、删除批次或运行，避免与旧服务并发修改。

## 数据和路径

服务器项目目录原样挂载为 /opt/app，无 /opt/bundle 软链接初始化。
容器写入的 results、runs、00_input 和 .maizegs_conversations 会直接写回服务器项目。
停止或删除容器不会删除这个挂载目录；网页主动删除文件同样会删除宿主机上的文件。
如果 00_input、models、knowledge/vector_db 等是指向项目目录外的绝对软链接，先补充目标目录挂载，再验证相关功能。
挂载的文件要对 GS_UID/GS_GID 可读，运行输出目录要可写；不要用 chmod -R 777 解决问题。
本镜像故意不包含源码和数据，单独上传镜像不能交付完整项目。

## 日常命令

```bash
docker compose -f compose.local.yaml stop app
docker compose -f compose.local.yaml start app
docker compose -f compose.local.yaml logs -f app
docker compose -f compose.local.yaml exec app bash
docker compose -f compose.local.yaml restart app
```

stop 会终止容器内计算，应先在网页停止分析。重新启动不保证自动恢复未完成任务。
源文件修改后重启 app 加载：原 start_web.sh 已禁用文件监视器。
修改依赖后重新 build，再 up -d；修改 Compose 配置后也使用 up -d。
start_web.sh 会检查已有分析源码哈希；遇到 FROZEN SOURCE MISMATCH 应核对服务器代码基线，不要跳过或自动重写校验表。

## 下一阶段

环境检查、健康接口和网页均通过后，安装固定版本 GAPIT，接入 RAG、模型及索引，核对软链接和真实输入路径，最后用小样本验证阶段分析与持久化。
不要在本阶段直接启动完整九阶段流程。
