# 完整资源候选镜像：beta.2-full-v3

用途：基于已验证的 beta.1 程序镜像，补入现有模型、论文、索引、B73v3参考及GO/KEGG表、先验。
不包含研究者的训练/候选实验数据和历史结果。API继续网页填写。
这是本地构建与独立目录验收工具；不会自动向Docker Hub上传任何论文或索引。
公开分发前应核对论文全文及索引中正文片段的分发条件；脚本不会判定其许可。BGE-M3和参考来源的许可/出处也应随资源保留。

## 维护者准备与构建

将配置包解压到新目录 /hdd3/wrz/maizegs-full-release，不覆盖旧发布目录。
在复制索引和构建期间暂停文献入库、索引更新，且不要修改用于构建的模型/论文/参考文件。
prepare_resources优先用硬链接暂存同盘不可变文件以减少磁盘占用；不要修改 .resource-context 中任何文件，否则可能影响原文件。
索引始终物理复制，不与原索引硬链接。构建时再核对全部SHA256。
镜像存储和最终推送仍会需要实际的完整资源空间与流量。

```bash
cd /hdd3/wrz/maizegs-full-release
python setup.py
python prepare_resources.py --from-release /hdd3/wrz/maizegs-release
docker image inspect maizegs:1.0.0-beta.1 --format '{{.Id}}'
docker compose -f compose.yaml -f compose.build.yaml config --quiet
docker compose -f compose.yaml -f compose.build.yaml --progress plain build app
docker compose run --rm --no-deps app check-release --rag
docker compose up -d --no-build
docker compose logs --tail=100 app
```

构建标签为 runzewei/maize-gs-decision:1.0.0-beta.2-full-v3 ，不会改写 beta.1。
模型、论文和参考直接从镜像只读读取；首次运行自动把初始索引复制到 maizegs-home/vector_db。
不会运行Hugging Face下载或重新解析千篇论文。首次初始化有磁盘空间检查，索引已存在则保留，不静默覆盖。
默认服务器端口18505，可在电脑执行：

```bash
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:18506:127.0.0.1:18505 wangy@10.129.19.254
```

浏览 http://127.0.0.1:18506 。索引检索应覆盖原清单1148篇、33127片段；具体值以 resource_manifest.json为准。
上传的小数据保存在data/00_input，结果在data/runs。数据目录初始没有训练批次，需先登记训练数据再预测。

## 支持范围与仍需验收

此版本只打包已确认齐全的v3参考资源，不补造缺失的v4/v5。继承的业务界面仍可能列出v4/v5；选择它们会因资源缺失被预检查阻止，不能据此宣称支持。
尚未修改冻结的分析源码或新增HapMap、Beagle、多性状等功能；旧空数据页中的服务器路径提示仍待后续源码版本修正。
新部署只挂载两个空的持久化目录，不需要旧resources软链接。应测试离线RAG、网页API、真实小数据v3分析，以及删除/重建容器后的数据保留。
不配置API时可检索文献片段；生成回答仍需用户自己的外部大模型服务。
初始化的 reference/prior 是指向容器内部资源的链接，宿主机上看可能显示为悬空；容器内应正常读取。
模型和参考是镜像内只读资源；未来更换资源要提供新镜像或专门更新流程。索引持久化后升级不自动覆盖，避免丢失用户更新。

## 其他用户（版本真正公开后）

只需 compose.yaml、.env.example、setup.py，运行 python setup.py 后 docker compose pull、docker compose up -d。
目前在服务器本地构建测试完成，并核对公开资源范围之前，不执行公共推送。
这是完整候选方案，不代表当前beta.1已包含这些资源。
