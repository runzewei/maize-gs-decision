# 第二阶段：GAPIT 4.1.0

依赖服务器本地已构建并验证的 maizegs-dev:0.1，不需上传或拉取 Docker Hub。
新增独立的 compose.gapit.yaml，构建镜像 maizegs-dev:0.2-gapit。
该文件是完整配置，不需要同时传入 compose.local.yaml。
两个配置使用同一 Compose 项目名和服务名；切换后管理同一开发服务，不另开一套共享数据的服务。

## 准备源码安装包

将本阶段配置包解压到 /hdd3/wrz/maize_gs_decision，之后执行：

```bash
cd /hdd3/wrz/maize_gs_decision
mkdir -p deployment/docker-dev/vendor
cp -n /hdd3/wrz/runze_v6/07.GWAS_analysis/2023/GAPIT_4.1.0.tar.gz deployment/docker-dev/vendor/
tar -tzf deployment/docker-dev/vendor/GAPIT_4.1.0.tar.gz | head -20
tar -xOf deployment/docker-dev/vendor/GAPIT_4.1.0.tar.gz GAPIT/DESCRIPTION
sha256sum deployment/docker-dev/vendor/GAPIT_4.1.0.tar.gz
```

源码包应有 GAPIT/DESCRIPTION，其中 Package: GAPIT、Version: 4.1.0。
如果 tar 找不到文件或版本不符，停止并核对原安装包，不要通过改文件名绕过检查。
这里只复制已有源码安装包，不修改原文件或宿主机的 R 包。
vendor 中的安装包只在服务器准备，不随本配置包分发。

## 构建与检查

```bash
export GS_UID=$(id -u)
export GS_GID=$(id -g)
export GS_CONDA_CHANNEL_ALIAS=https://mirrors.tuna.tsinghua.edu.cn/anaconda/cloud
docker image inspect maizegs-dev:0.1 --format '{{.Id}}'
docker compose -f compose.gapit.yaml config --quiet
docker compose -f compose.gapit.yaml --progress plain build app
docker compose -f compose.gapit.yaml run --rm --no-deps app Rscript /opt/setup/check_gapit.R
docker compose -f compose.gapit.yaml run --rm --no-deps app check-env
```

多数依赖采用 Conda 安装，沿用已验证可访问的镜像地址。
EMMREML 在本次配置的 Conda 频道不可用，改为在构建时下载并安装 CRAN 的 EMMREML 3.1 源码包（无编译需求）。
下载地址默认 https://mirrors.tuna.tsinghua.edu.cn/CRAN ，可通过 GS_CRAN_MIRROR 修改；下载失败可用 export GS_CRAN_MIRROR=https://cloud.r-project.org 后重试构建。
容器运行时不联网安装依赖。EMMREML 下载校验和也记录到 /opt/environment-records。
已根据服务器提供的 GAPIT DESCRIPTION 显式加入 Matrix、MASS 和 magrittr 依赖。
--freeze-installed 尽量保留已有环境，若依赖求解失败或包缺失，保留完整报错再处理，不移除检查或降级 R。
构建会验证安装包内部版本、GAPIT 导出函数、项目列出的依赖、基础环境和 pip 依赖。
源码包 SHA256 和新增环境清单保存在镜像 /opt/environment-records。
check-env 是继承的第一阶段脚本，其末尾“GAPIT 尚未验证”为通用阶段提示；GAPIT 是否通过以 check_gapit.R 的结果为准。
这仍不能替代真实小样本 GWAS 验证。

## 切换网页镜像

没有运行中的开发分析任务时执行：

```bash
docker compose -f compose.gapit.yaml up -d --no-build app
docker compose -f compose.gapit.yaml ps
docker compose -f compose.gapit.yaml logs --tail=100 app
curl -fsS http://127.0.0.1:18501/_stcore/health
```

如果设置过 GS_DEV_PORT，curl 端口相应调整。SSH 转发规则不变。
此后本阶段启停、日志等操作均使用 -f compose.gapit.yaml。
运行目录仍来自同一个服务器项目挂载，切换不会复制或迁移数据。
原有启动源码校验仍生效；不要跳过 FROZEN SOURCE MISMATCH。

## 回退到基础镜像

确认没有分析运行后执行：

```bash
docker compose -f compose.local.yaml up -d --no-build app
```

旧镜像不会因新镜像构建而被覆盖。回退镜像不会撤销应用曾写入的数据。
下一阶段再接入文献 RAG，现阶段先不运行完整九阶段分析。
