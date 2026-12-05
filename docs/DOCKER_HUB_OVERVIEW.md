# MaizeGS runtime

为 MaizeGS 对话式玉米耐密育种科研工作台提供 Python、R、生物信息学工具及镜像内置资源。

当前配套源码为 v38.22，涵盖文献检索与证据问答、数据核对登记、九阶段科学分析、模型解释、SNP 到基因与 GO/KEGG 富集、育种报告和隔离脚本绘图。详细功能和运行条件见项目 GitHub。

## 镜像

```bash
docker pull runzewei/maizegs-runtime:1.0.0-beta.2-full-v3
```

平台为 linux/amd64。镜像标签标识运行环境，网页与分析代码由配套软件包挂载。

## 开始使用

从 GitHub Releases 下载 v38.22 软件包，在空目录解压，进入包含 manage.py 的目录。

```bash
python3 manage.py init --image runzewei/maizegs-runtime:1.0.0-beta.2-full-v3 --port 18508
python3 manage.py start
```

通过 SSH 本地端口转发访问服务器的 127.0.0.1:18508。进入页面后配置模型 API，再上传数据。

## 知识库和资源

基础文献资源随对应镜像配置提供，文献数以应用实时清单为准。工作区的耐密专题库由使用者导入和管理。参考版本、注释资源和先验是否适用，按实际批次与运行条件核查。

## 文档与代码

https://github.com/runzewei/maize-gs-decision

完整安装与验证、知识库操作、科学流程和版本说明均在 GitHub 维护。
