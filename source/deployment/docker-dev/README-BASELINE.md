# 冻结已验证的服务器基线

本脚本只在真实验证成功的 Linux 服务器项目中运行，不使用本地电脑源码替代服务器源码。
保持 compose.rag.yaml 的网页服务运行，打包期间暂停修改源码；不需要重建或停止容器。

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python deployment/docker-dev/freeze_baseline.py
```

脚本执行以下操作：

- 验证现有分析源码哈希，不修改版本清单。
- 确认运行镜像为 maizegs-dev:0.3-rag，记录其实际 image ID。
- 给实际运行镜像增加唯一的 maizegs-dev:baseline-时间戳 标签，保留当前环境。
- 按白名单打包源码、资源表、文档、部署配置，以及 Python/R 版本记录。
- 排除数据、结果、模型、论文、索引、vendor 安装包、.env、证书、常见凭据文件及会话。
- 输出 release/baseline-时间戳.zip；不覆盖已有基线或镜像标签。

metadata 不读取容器环境变量，因此不会收集环境变量中的 API Key。
白名单不是任意源码内硬编码密钥的检测器；如曾将密钥直接写进业务源码，须先移除。
本次只保存内部基线，不直接上传或发布。

镜像标签是本地保留标记，仍指向同一镜像，不会额外复制完整镜像。
基线 ZIP 不包含镜像层，也不包含完整数据备份；不要删除基线镜像或执行清理全部镜像的命令。
该包供后续制作发布镜像和核对代码使用，单独解压不能恢复全部数据或容器环境。

正常输出包括 PASS、基线镜像标签、源码包路径和包 SHA256。
基线完成后再实施：发布镜像封装源码、统一 compose.yaml/.env.example、持久化目录初始化、空目录部署验证。
