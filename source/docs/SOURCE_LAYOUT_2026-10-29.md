# 当前源码目录与容器的对应关系

## 服务器

| 位置 | 用途 | 后续是否修改 |
| --- | --- | --- |
| /hdd3/wrz/maize_gs_decision | 原开发项目及原有数据/结果，是已验证旧基线的参考 | 本阶段不回写，保留作对照 |
| /hdd3/wrz/maizegs-development/source | 从已发布镜像导出、再应用P0增量的源码 | 当前唯一活跃开发源码，建议纳入Git |
| /hdd3/wrz/maizegs-development/dev-data | 独立开发输入和结果 | 由开发容器读写，不与旧项目自动同步 |
| /hdd3/wrz/maizegs-development/dev-home | 独立开发会话和知识库 | 不作为单元测试临时目录 |
| /hdd3/wrz/maizegs-full-release | beta.2完整镜像的发布部署配置与持久化数据 | 业务源码来自镜像，不是当前P0开发源码 |

开发容器将source挂载到/opt/app。因此改source/decision/app.py后，开发容器看到的是同一文件。按需要重启开发服务加载，分析运行期间先结束或停止任务。

本机Codex工作区中的源码已经实施P0修改；它与服务器目录不会自动同步。服务器由开发包以哈希核对方式应用这些增量。

## 维护约定

后续只在maizegs-development/source开发和保存Git版本，测试通过后据此冻结新基线、构建新发布镜像。Docker Hub上的旧镜像保持对应历史版本。
不同时手动维护两个服务器源码副本。若以后希望主源码目录仍叫maize_gs_decision，可在完成当前验收和备份后统一迁移命名与Compose挂载；本阶段不移动旧数据或替换旧目录。
