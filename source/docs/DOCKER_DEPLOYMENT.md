# Docker 与校园网服务器部署

## 1. 在分析服务器准备完整离线材料

源码压缩包不含大数据。**镜像**在服务器上构建，镜像会包含 00_input 示例数据、所有文献、Chroma 索引、BGE-M3 权重、功能注释和 GAPIT。v1.6.12 若要使用 B73 v4/v5，先按根目录 README 将两版 FASTA 解压为 `.fa`，把 eggNOG 原始结果转成基因级 GO/KEGG 表，然后重新构建镜像。新建工作卷会将镜像内公共参考目录以只读数据来源链接到工作区，避免再复制一份大型基因组；已有工作卷不会自动替换旧参考目录。只把源码 ZIP 上传 Docker Hub 不会得到可用软件。

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
bash scripts/import_literature.sh /hdd3/wrz/runze_v6/GS_literature/papers
bash scripts/install_bge_m3.sh
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python scripts/build_knowledge_base.py \
  --model "$PWD/models/bge-m3" --offline --parser pymupdf
python scripts/audit_knowledge_base.py
python scripts/validate_docker_knowledge.py --papers knowledge/papers \
  --index knowledge/vector_db --model models/bge-m3
```

最后一条要求至少 1000 篇文献，并且每篇都出现在索引清单中。构建时还会直接打开 Chroma 库核对片段数。请抽查检索质量；“已索引”不代表 PDF 排版解析完全正确。镜像内保留 PDF，用户可以查看来源，也可以重建索引。BGE-M3 在镜像中本地加载，知识检索不依赖 Hugging Face；生成答案仍需用户自己的 DeepSeek 等 API Key 和网络访问。

## 2. 构建完整本地镜像

确保服务器存在 GAPIT 源码目录（含 `DESCRIPTION`），并为功能注释指定 eggNOG 导出目录：

```bash
export GS_GAPIT_SOURCE=/实际路径/GAPIT
export GS_ANNOTATION_DIR=/实际路径/functional_annotation
bash scripts/build_docker.sh runzewei/maize-gs-decision:1.6.6
docker run --rm -p 127.0.0.1:8501:8501 \
  -v maizegs-local:/workspace \
  runzewei/maize-gs-decision:1.6.6
```

在服务器浏览器打开 `http://127.0.0.1:8501` 检查。命名卷保存用户上传数据、索引和分析结果；首次启动会把示例输入和索引复制到卷，需有足够磁盘。镜像默认构建 `linux/amd64`；Apple Silicon 可以通过 Docker 的架构模拟运行，但大型分析会较慢。尚未在 ARM Linux 验证全部生物信息工具，不宣称原生跨架构支持。镜像构建成功后，登录 Docker Hub 才能执行 `docker push runzewei/maize-gs-decision:1.6.6`。用户电脑可 `docker pull` 后使用同一 `docker run` 命令，在浏览器打开本机页面。用户需有足够磁盘、内存和 CPU；容器不会消除分析本身的资源需求。

## 3. 校园网/VPN 服务器网页登录

服务器版由 JupyterHub 提供登录，每个注册账号运行独立 Docker 容器和 `maizegs-work-用户名` 工作卷。`test / malab2026` 是公开试用账号，所有使用 test 的人共享该账号的数据；请勿在 test 下上传私人数据。邮箱注册在 SMTP 配置完成前关闭，不能把填写邮箱当作已经验证。

### 3.1 先开放 test 试用账号（当前阶段）

以下命令在 `10.129.19.254` 的 Linux 服务器上执行。先确认上面的完整镜像已经构建；若镜像在 Docker Hub 已发布，也可以 `docker pull runzewei/maize-gs-decision:1.6.6`。现有的 tmux/Streamlit 直连服务占用 8501，先在原 tmux 窗口按 Ctrl+C；若之前按过 Ctrl+Z，先用 `jobs -l` 和 `ss -lntp | grep ':8501'` 确认进程，再结束该进程。不要一次启动两个 8501 服务。

```bash
cd /hdd3/wrz/maize_gs_decision/deployment/server
cp .env.example .env
chmod 600 .env
openssl rand -hex 32
# 把上一步的输出填入 .env 的 GS_AUTH_SECRET；不要把密钥发给其他用户。
# 若学校尚无该 IP 的可信证书，可先生成 90 天测试证书：
bash create_ip_certificate.sh 10.129.19.254
# 确认 .env 里的 GS_USER_IMAGE 与本机 docker image ls 中的镜像标签一致。
docker compose config --quiet
docker compose up -d --build
docker compose ps
```

先在服务器执行 `curl --cacert certs/fullchain.pem https://10.129.19.254:8501/hub/ -I` 检查 HTTPS，然后在校园网或 VPN 的电脑打开 **`https://10.129.19.254:8501`**，使用 `test / malab2026` 登录。自签名证书不会被浏览器自动信任；先核对 `openssl x509 -in certs/fullchain.pem -noout -fingerprint -sha256` 显示的指纹，再按学校规定安装或接受测试证书。正式共享时建议申请学校签发的域名与 HTTPS 证书。`http://` 地址仍指向旧服务协议，切换后必须使用 `https://`。

若登录成功但个人页面无法启动，查看 `docker compose logs --tail=100 hub gateway`、`docker ps -a`，并确认 Docker 镜像存在、`/var/run/docker.sock` 可用、磁盘容量足够。首次进入账号会把示例数据、文献索引复制到专属卷，可能需要等待。关闭入口：`docker compose down`；再次开放：`docker compose up -d`。`down` 不删除账号数据库与工作卷；不要执行 `down -v`。服务器防火墙只开放校内网或 VPN 所需的 8501/TCP。

### 3.2 有 SMTP 后启用邮箱注册

向学校邮件管理员申请 SMTP 主机、端口、SSL/STARTTLS 模式、登录账号、发件地址及应用密码。只在服务器的 `deployment/server/.env` 填写 `GS_SMTP_*`，把 `GS_EMAIL_SIGNUP_ENABLED` 改为 `1`，然后执行 `docker compose up -d --force-recreate hub`。先用自己的邮箱完整测试一次注册、收信、验证、登录和独立工作卷，再让其他同学注册。注册验证链接由 NativeAuthenticator 签名，验证链接依赖 `GS_PUBLIC_URL` 的实际 HTTPS 地址；改动域名、端口或证书时一并检查该值。不要把 SMTP 密码、`.env` 或证书私钥放进源码 ZIP。

若以后取得校内域名和可信证书，可将 `GS_PUBLIC_HOST` 改为域名，`GS_HTTPS_PORT` 改为 `443`，`GS_PUBLIC_URL` 改为对应的 `https://域名`，并替换 `certs/fullchain.pem`、`certs/privkey.pem`。重新执行 `docker compose up -d --force-recreate gateway hub`。10.129.19.254 是内网地址，校外用户仍需 VPN。

JupyterHub 容器为启动每用户容器需要访问 Docker socket，应仅由管理员维护。建议定期备份 `hub_data` 和各用户工作卷，并为并发运行设置内存、CPU 和磁盘配额。源码包不能代替在 Linux 服务器上的镜像构建与实测。
