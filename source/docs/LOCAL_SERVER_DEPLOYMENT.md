# 无 Docker 的校园网账号入口（v1.6.16 开发包）

此方案运行在 `10.129.19.254` Linux 服务器，不在 Mac 上运行分析。JupyterHub 提供登录与邮箱验证，`jupyter-standaloneproxy` 转发至各账号自己的 Streamlit 进程。每个网页账号对应一个受限 Linux 用户，私有工作目录位于 `GS_USERS_ROOT/用户名/app`。`test / malab2026` 是共享演示账号，后台使用专属的 `maizegs_demo` 系统用户，不占用服务器可能已有的 `test` 系统账号；正式用户用邮箱注册，注册用户名需写成 `gs_` 加小写英文字母、数字或下划线，例如 `gs_zhangsan`。不同正式用户不能通过网页查看彼此运行和上传文件。系统首次登录会为每个账号复制一份批准分发的示例输入和向量索引；公共 `00_input/reference` 则链接到管理员提供的共享目录，避免每人复制大型基因组。须保证账号对该目录只有读取权限。已有账号原先复制的 v3 参考文件保留，新版在缺失时为 v4/v5 目录和基因级功能表建立共享链接。

## v1.6.16 使用注意

预测第 08 阶段现在读取第 01 阶段过滤 VCF 与第 04 阶段观测表型，并用训练折内随机森林填补缺失辅助性状。完整输入流和边界见 [v1.6.16 升级说明](UPGRADE_v1.6.16.md)。

本版还统一美化了知识问答、运行计划和证据智能体：左侧新会话/历史会话、欢迎提问卡片、舒适的消息气泡与固定输入框。会话保存在当前账号 `app/.maizegs_conversations`，不会写入 API Key；Docker 使用 `/workspace/.maizegs_conversations` 持久化。

本版在运行设置新增已上传批次管理：只删除当前账号未被引用的用户上传批次，预置示例和旧版未标记批次不会从网页删除。若要删掉 2023_my，先删除引用它的运行，再展开“管理已上传批次”选择并确认。

延续 v1.6.14 的 BioMart NAM 5.0 基因表，接受 CSV/TSV/TXT 自备文件，并修复坐标显示与富集气泡图。新源码不会重算旧运行的富集结果；应按 v3 功能注释重建指南更新每个独立账号的 GO/KEGG 参考表，目标分析需要重新运行 09_annotate_genes.py 才会得到新图。


### 删除旧运行与 30 天清理

当前账号在左侧“当前运行”选择目标，然后展开“管理当前运行”，勾选确认并点击“删除当前运行”。默认示例分析不能删除；运行中的任务由运行锁保护。删除后页面刷新，下拉列表不再显示该任务；只删除该账号 `app/runs/任务名` 下的结果，不会删除其他账号的数据或原始上传批次。在旧 v1.6.12 中，列表直接扫描该目录；管理员从服务器移走某个**已结束**的运行目录后，刷新页面也会从列表消失。不要删除整个 `runs`、`00_input` 或账号主目录。

定时清理需要管理员额外安装 timer。先预览候选，再启用每天 03:30 的任务：

```bash
cd /hdd3/wrz/maize_gs_decision
sudo /home/wangy/miniforge3/envs/maize_gs_decision/bin/python \
  deployment/local_server/cleanup_workspaces.py \
  --users-root /hdd3/wrz/maizegs_users --days 30 --dry-run
sudo cp deployment/local_server/maizegs-cleanup.service.example /etc/systemd/system/maizegs-cleanup.service
sudo cp deployment/local_server/maizegs-cleanup.timer.example /etc/systemd/system/maizegs-cleanup.timer
sudo systemctl daemon-reload
sudo systemctl enable --now maizegs-cleanup.timer
systemctl list-timers maizegs-cleanup.timer
```

默认保留 30 天，从运行的**最后一次写入**起计算；正在运行的任务不删除。运行结果删除后，平台新上传且同样超过 30 天的批次只有在没有保留运行或预测批次引用时才会删除。公共示例、参考基因组、文献、模型、账号、密码和邮件配置不清理。旧版上传审计没有 `source=user_upload` 标记，为避免把管理员分发的示例误当用户上传，定时任务不会删除这些旧批次，管理员可单独核对。`GS_RUN_RETENTION_DAYS=30` 可写入现有 `.env` 调整天数。查看清理日志：`sudo journalctl -u maizegs-cleanup.service -n 50 --no-pager`；暂停清理：`sudo systemctl disable --now maizegs-cleanup.timer`。启用前请确认备份策略，并先运行 `--dry-run` 查看将删除的目录。

本版可登记 B73 v3/v4/v5 批次。部署前按根目录 README 生成 v4/v5 基因级 GO/KEGG 表，并将两个版本的 FASTA 解压为 `.fa`；参考文件和 VCF 必须是同一版本。

本版增加自然语言运行计划草案、BioMart 基因参考信息导入、预测最差 20% 的验证指标，以及表型、亲本表、逐日天气的 CSV/TSV 双格式上传。自然语言草案在用户审核并点击启动后才会运行。新评价指标和候选基因参考表只会在新分析或相应阶段重新运行后出现；旧运行结果不会自动修改。已有用户在 JupyterHub Home 停止个人服务并重新启动，才能加载新源码。

预测批次上传时，可以只传 VCF，也可以另传一个亲本对应 TSV。亲本对应 TSV 必须有 `offspring_id`、`female_id`、`male_id` 三列，每个 VCF 样本恰好出现一次；有表型 / 样本信息 TSV 时不要同时上传亲本对应 TSV。只传 VCF 的结果是按预测值排列的已测子代样本，不是推断出的亲本组合。

新建分析时，“预测批次”默认留空。若只要 `2023_my_candidates`，请只勾选该批次，并在提交前检查命令预览。旧运行名称中含 `2024_v1-2024_v2` 表示提交时确实选择了这两批次；升级不会修改旧运行，需新建分析才能得到仅含目标批次的结果。

浏览器下载提示“检查互联网连接”时，先确认同一页的表格和图片是否也出现 `Unable to preload CSS` 或加载失败。新版消除了结果表格对 DataFrame CSS 的依赖，并修正了 ZIP 按钮准备后随页面重绘消失的问题。若下载仍失败，管理员在 Linux 上检查 `systemctl is-active maizegs-localhub`、`sudo journalctl -u maizegs-localhub -n 100 --no-pager`，在浏览器开发者工具 Network 中查看失败的 `/user/用户名/media/...` 请求的 HTTP 状态、返回内容和 TLS 错误。若状态为 302/403，优先检查 JupyterHub 会话与代理；若为连接中断或证书错误，检查 HTTPS 证书、反向代理和防火墙。该现象不能仅凭 Chrome 的提示判断为校园网故障。

## 1. 服务器准备

先把 v1.6.16 源码 ZIP 上传到 `/hdd3/wrz/maize_gs_decision/release/` 并在项目根目录解压：

```bash
# 在 Mac 终端执行，文件名中的本机路径请以下载位置为准：
scp maize_gs_decision_source_v1.6.16.zip wangy@10.129.19.254:/hdd3/wrz/maize_gs_decision/release/
# SSH 进入 Linux 后执行：
cd /hdd3/wrz/maize_gs_decision
unzip -o release/maize_gs_decision_source_v1.6.16.zip -d .
```

从旧开发包升级时，保留现有 `.env` 中的密钥和 SMTP 配置，只把 `GS_SOURCE_ARCHIVE` 改为实际存在的 v1.6.16 ZIP 路径，再重启服务。不要覆盖 `.env`。演示账号采用 `maizegs_demo` 后台用户；如果该名字已被其他服务占用，启动前应先核对该系统用户的用途和家目录，不要删除或改造已有账号。已登录的用户还需在 JupyterHub Home 停止自己的旧服务，再重新启动；首次重启会从新 ZIP 更新各自工作区中的源码，保留已有输入和运行结果。

解压不会覆盖各账号工作目录；原有 `00_input`、`runs`、`results` 不包含在源码 ZIP 中。**请先审核 `GS_SEED_INPUT_DIR`，只把允许全部注册用户查看的示例与训练数据放入其中**；原共享目录里若混有同学上传的私人数据，应另建干净的示例目录。文献和模型权重为共享只读文件，索引会复制到个人工作目录。

确认当前 Conda 环境、证书、Node.js 与 JupyterHub 代理：

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python -m pip install -r deployment/local_server/requirements.txt
command -v node
command -v configurable-http-proxy
# 如果 node/npm 未安装，Arch Linux 管理员先执行：sudo pacman -S --needed nodejs npm
# 如果代理未安装，再执行：
sudo npm install -g configurable-http-proxy
ls -l deployment/server/certs/fullchain.pem deployment/server/certs/privkey.pem
```

`create_ip_certificate.sh` 已生成的测试证书可以继续使用。建议确认私钥仅管理员可读；正式对外试用最好换用学校签发的可信证书。当前端口仍是 `8501`，启动前先停止之前的 tmux/Streamlit 服务，执行 `ss -lntp | grep ':8501'` 确认端口空闲。

## 2. 配置 163 邮箱验证

```bash
cd /hdd3/wrz/maize_gs_decision
cp deployment/local_server/.env.example deployment/local_server/.env
chmod 600 deployment/local_server/.env
openssl rand -hex 32
```

编辑 `.env`：把随机值填入 `GS_AUTH_SECRET`，把 `GS_SMTP_USER` 和 `GS_SMTP_FROM` 都填成完整的个人 `@163.com` 邮箱地址，把网易生成的**客户端授权码**填入 `GS_SMTP_PASSWORD`。个人 163 邮箱示例为 `smtp.163.com`、`465`、`ssl`；如用的是网易企业邮箱，请采用企业邮箱后台显示的服务器参数。保持 `GS_EMAIL_SIGNUP_ENABLED=1`。核对 `GS_CONDA_PYTHON`、源码 ZIP、示例目录、文献目录和模型目录的实际路径。密码和授权码只保存在服务器 `.env`，不要发到聊天里或放进 ZIP。

先向自己的发件地址发送一封测试邮件：

```bash
(set -a; source deployment/local_server/.env; set +a; python deployment/local_server/test_smtp.py)
```

收到测试邮件后再开放注册。若 SMTP 登录失败，请先检查网易邮箱网页端的 SMTP 服务是否开启、授权码是否准确，以及服务器能否连接邮件服务器的 465 端口。不要改用网易网页邮箱登录密码。

## 3. 启动 HTTPS 登录页

本机进程模式需要 JupyterHub 以 root 身份运行，才能创建受限 Linux 用户并切换身份；网页用户没有 SSH 权限。先确认 `deployment/local_server/maizegs-localhub.service.example` 内的路径与服务器一致，再安装服务：

```bash
sudo cp deployment/local_server/maizegs-localhub.service.example /etc/systemd/system/maizegs-localhub.service
sudo systemctl daemon-reload
sudo systemctl enable --now maizegs-localhub
sudo systemctl status maizegs-localhub --no-pager -l
sudo journalctl -u maizegs-localhub -n 100 --no-pager
```

在校园网或 VPN 电脑打开 **`https://10.129.19.254:8501`**。先用 `test / malab2026` 检查示例，再用另一个邮箱注册 `gs_...` 账号，打开收到的验证链接并登录。自签名证书会产生浏览器信任提示；请核对 `openssl x509 -in deployment/server/certs/fullchain.pem -noout -fingerprint -sha256` 指纹。验证邮件中的链接使用 `.env` 的 `GS_PUBLIC_URL`，更改 IP、域名或端口时需同步修改。

查看服务：`sudo journalctl -u maizegs-localhub -f`。关闭入口：`sudo systemctl stop maizegs-localhub`；重新开放：`sudo systemctl start maizegs-localhub`。关闭服务不会删除账号数据库、密码记录或个人数据。不要删除 `GS_USERS_ROOT/hub-data` 或个人目录。服务器防火墙只应允许所需校园网/VPN 地址访问 8501/TCP。

## 4. 运行边界

本机进程方式使用 Linux 用户和 `0700` 私有目录隔离新账号的数据；JupyterHub 官方说明 LocalProcessSpawner 需要与网页账号对应的系统用户，并且本身不强制 CPU/内存限额。它适合受信任的实验室用户试用。用户自己的输入、运行和结果保存在私有目录，更新源码 ZIP 不会覆盖它们。若将来面向不受信任用户开放，需增加进程资源限制与更强的运行隔离。
