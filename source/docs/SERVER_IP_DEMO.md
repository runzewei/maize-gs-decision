# 校园网 IP 直连演示：Linux 服务器部署操作单

> v1.6.5 起，未登录的 `0.0.0.0:8501` 直连入口会阻止运行与上传，防止不同同学看到同一服务器上的私人数据。本页保留网络连通性检查步骤；要实际运行独立用户任务，请部署 [带账号和独立容器的服务器入口](DOCKER_DEPLOYMENT.md)。

适用项目：玉米耐密基因组选择智能决策系统。部署端是 Linux 服务器 `10.129.19.254`；Mac 只作为浏览器客户端。客户端自己的 IP 不用于访问软件。

## 一、只在部署时登录服务器一次

在 Mac 的终端登录 Linux 服务器；下面的启动命令**全部在服务器终端执行**：

```bash
ssh wangy@10.129.19.254
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
pwd
ls -l scripts/start_web.sh 00_input/phenotype/2023/phenotype_raw.tsv
python scripts/verify_frozen.py
```

若源码尚未更新到预期版本，先备份现有运行目录，再部署并核对版本。`verify_frozen.py` 如失败，应先修复版本和文件，不要跳过校验。

## 二、在服务器上启动可通过 IP 访问的网页

`scripts/start_web.sh` 默认只监听 `127.0.0.1`，仅供 SSH 转发访问。首次启动先确认 `tmux` 已安装，并检查 8501 端口没有被旧服务占用：

```bash
command -v tmux
ss -lntp | grep ':8501' || true
tmux new -s maizegs_web
```

进入新开的 `tmux` 窗口后，在**该窗口内**执行：

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
mkdir -p logs
GS_WEB_HOST=0.0.0.0 GS_WEB_PORT=8501 \
  STREAMLIT_SERVER_HEADLESS=true \
  STREAMLIT_BROWSER_GATHER_USAGE_STATS=false \
  bash scripts/start_web.sh 2>&1 | tee -a logs/web_8501.log
```

出现 `Uvicorn server started on 0.0.0.0:8501` 后，按 **Ctrl+B，再按 D**，即可离开 `tmux` 窗口而保持网页运行。随后可退出 SSH。不要按 Ctrl+C 来离开，否则网页会停止。在另一个 SSH 终端可执行以下检查：

```bash
tmux ls
ss -lntp | grep ':8501'
curl -fsS http://127.0.0.1:8501/_stcore/health
tail -30 logs/web_8501.log
```

监听地址应为 `0.0.0.0:8501` 或 `*:8501`，健康检查应成功。若端口已被占用，先用 `ss -lntp` 找出旧进程，不要重复启动。若先前按 `nohup` 方式启动过，检查 `logs/web_8501.pid` 对应的进程后再停止旧实例。

此后退出 SSH。Mac 和其他校园网/VPN 设备在浏览器输入：

**http://10.129.19.254:8501**

无需先建立 SSH 隧道，也无需使用 Mac 的 `10.129.*` 地址。端口 `8501` 不能省略；`http://10.129.19.254` 默认访问 80 端口，只有另行配置反向代理后才可省略端口。

## 三、从 Mac 和另一台同学电脑分别验证

Mac 终端执行：

```bash
curl -v --connect-timeout 5 http://10.129.19.254:8501/_stcore/health
```

然后用浏览器打开上述网址，确认显示 MaizeGS 首页、左侧工作空间、运行设置和三个示例批次。请另一位同学在其自己的设备上重复测试。只在服务器或自己的 Mac 上看到页面，不足以证明校园网同学可访问。

若服务器上 `curl 127.0.0.1:8501` 成功，但 Mac 连接超时：检查 `ss -lntp` 是否确实监听 `0.0.0.0:8501`；确认服务器主机防火墙和学校网络策略允许同学所在网段访问该 TCP 端口。Linux 是 Arch Linux，先查当前使用 `firewalld`、`nftables` 或其他规则，再按管理员要求放行；不要盲目关闭防火墙。校园网不同网段即使同为 `10.129.*` 也可能禁止互访，此时需联系网络管理员开通或让同学连接学校 VPN。

### 浏览器提示“连接被拒绝”时

先确认网址**完整包含 `:8501`**。然后保持原 `tmux` 窗口中的网页程序运行，另开一个 SSH 终端，在 Linux 服务器执行：

```bash
tmux ls
ss -lntp | grep ':8501' || echo '8501 没有进程监听'
curl --noproxy '*' -v --connect-timeout 5 http://127.0.0.1:8501/_stcore/health
curl --noproxy '*' -v --connect-timeout 5 http://10.129.19.254:8501/_stcore/health
tail -40 /hdd3/wrz/maize_gs_decision/logs/web_8501.log
```

如果 `ss` 没有 8501 监听，接回 `tmux attach -t maizegs_web` 查看程序是否已退出并重启。如果服务器上两个 `curl` 都成功，而其他电脑仍连不上，问题在服务器防火墙或校园网访问规则；请管理员仅对允许的校园网/VPN 网段开放 TCP 8501。若需要定位数据包是否到达服务器，可请管理员在客户端重试时用 `tcpdump` 或防火墙日志核查。不要直接关闭整机防火墙。

2026-10-08 的实际排查中，服务器在 `0.0.0.0:8501` 监听，服务器本机对环回和 `10.129.19.254` 的健康检查均返回 HTTP 200；Mac 的 SSH 22 端口可达，但 8501 被拒绝。因此此时不应反复重启 Streamlit，应检查入站端口规则。**抓包命令必须在 SSH 登录后的 Linux 服务器终端执行，不能在 Mac 本机执行**。先在 Mac 终端运行 `ssh wangy@10.129.19.254`，确认提示符已切换到服务器；可运行 `hostname` 和 `uname -s` 确认。再执行 `command -v tcpdump`；若已安装，运行 `sudo tcpdump -ni any 'host 10.129.133.62 and tcp port 8501'`。保持这个服务器终端运行，同时在 Mac 的另一个终端重试 `curl --noproxy '*' http://10.129.19.254:8501/_stcore/health`。若服务器抓不到 SYN，请联系校园网管理员检查网段 ACL；若抓到 SYN 后服务器返回拒绝，应检查主机防火墙规则。Mac 当前地址可能变化，抓包前用 `ifconfig en0` 更新过滤条件。

同日进一步确认 `firewalld` 在服务器 `public` 区域管理 `eno1`，其输入规则拒绝未放行流量。临时只为 Mac `10.129.133.62/32` 放行 TCP 8501 后，Mac 对健康检查和网页根路径均得到 HTTP 200。测试命令为：

```bash
sudo firewall-cmd --zone=public \
  --add-rich-rule='rule family="ipv4" source address="10.129.133.62/32" port port="8501" protocol="tcp" accept' \
  --timeout=30m
```

这条规则 30 分钟后自动失效，且不适用于其他同学的 IP。后续试用可为可信同学分别添加限时单 IP 规则；需要长期、多用户使用时，应先启用登录与隔离，再由管理员规划持久的校园网/VPN 访问规则。

### 邀请其他实验室同学限时试用

先请每位同学确认其正在使用的校园网或学校 VPN 的 IPv4 地址；不要使用互联网查询网站显示的公共出口 IP。Mac 可检查当前网络接口的 `ifconfig`，Windows 使用 `ipconfig`，Linux 使用 `ip -4 addr`。每次只为一个已知地址在服务器的 `public` 区域添加限时规则，以下以 `10.129.X.Y` 为占位符：

```bash
sudo firewall-cmd --zone=public \
  --add-rich-rule='rule family="ipv4" source address="10.129.X.Y/32" port port="8501" protocol="tcp" accept' \
  --timeout=4h
sudo firewall-cmd --zone=public --list-rich-rules
```

将 `10.129.X.Y` 换成同学的实际客户端 IP。请同学在自己的浏览器输入 `http://10.129.19.254:8501` 并亲自验证；若失败，先确认其客户端地址、校园网/VPN 状态与规则是否仍在有效期内。到期规则自动删除，地址变化后也需重新添加。测试完成前不要添加整个 `10.129.0.0/16` 网段：当前直连网页没有账号隔离，所有访问者都可看到同一服务器上的可用运行并提交计算任务，也不适合上传私人数据。正式多人使用应部署既有的账号隔离方案，再配置长期访问规则。

## 四、试用范围与安全

当前直接暴露的 Streamlit 页面没有独立登录和账户隔离。只把地址发给可信的试用同学；他们可以触发分析任务，消耗服务器算力。用户之前要求的“邮箱验证注册、登录、示例账户”属于另一套部署：`deployment/server/` 中的 JupyterHub + Caddy + Docker Compose，需要先构建完整镜像并配置 SMTP、证书和域名，不能把本节的直连页面说成已经实现了该登录系统。

这个 IP 是校园网内网地址；校外一般需要 VPN。若需要不带端口的网址、HTTPS 和正式登录，建议由学校分配域名和反向代理入口，再部署账号系统。软件本身的输入与计算都留在 Linux 服务器；Mac 浏览器只接收网页结果。

## 五、使用手册与软著截图

服务器版本可用后，再按 `docs/USER_MANUAL.md` 的九阶段流程操作并截图，建议保存到 `docs/screenshots/`。截图清单：

1. 知识问答：文献检索、模型回答与真实来源；
2. 运行设置：训练批次、预测批次、目标性状、环境检查通过；
3. 任务监控：01–09 阶段进度和日志；
4. 结果总览：基因型质控/统计、PCA、表型密度比较、环境、遗传力、GWAS、模型与解释、Top 20 推荐和决策报告。

每张截图标明版本、运行标识、批次和性状；隐藏 API Key、账号密码及个人数据。结果页必须来自实际完成的任务；若 `results/` 或 `runs/` 为空，应先完成计算，再截取结果，不能用旧版本示意图代替验证。

## 六、停止或重启网页

重新 SSH 登录服务器后，接回网页窗口：

```bash
tmux attach -t maizegs_web
```

在窗口中按 **Ctrl+C** 停止网页；随后输入 `exit` 关闭该 `tmux` 会话。重启时按第二节重新创建会话并运行命令。只想离开并保持运行时，按 **Ctrl+B，再按 D**。若只需看最近日志而不接回窗口，运行 `tail -f /hdd3/wrz/maize_gs_decision/logs/web_8501.log`。
