# 玉米基因组选择文献知识库（v1.5.2）

`GS_METHODS.md` 是项目方法说明，不是论文库。原始论文存放在 `knowledge/papers/`，解析文本存放在 `knowledge/parsed/`，Chroma 向量索引存放在 `knowledge/vector_db/`。这些数据及 BGE-M3 模型均不包含在源码发布包中。

**Docker 镜像包含它们。** v1.6.0 的镜像构建需要把服务器上的完整 `knowledge/papers/`、`knowledge/vector_db/` 和 `models/bge-m3/` 作为构建上下文输入，并核对每篇论文均已索引。详见 [Docker 部署说明](../docs/DOCKER_DEPLOYMENT.md)。

## 在分析服务器上准备文献和 BGE-M3

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
python -m pip install -r requirements-rag.txt
bash scripts/import_literature.sh /hdd3/wrz/runze_v6/GS_literature/papers
bash scripts/install_bge_m3.sh
```

`requirements-rag.txt` 包含 `socksio`。服务器配置了 SOCKS 代理却缺少该包时，`hf download` 会在真正联网前报 `Using SOCKS proxy, but the 'socksio' package is not installed`；安装该包后可继续下载。`hf-cli skill is not installed` 只是提示，与模型下载无关。

安装脚本使用 `hf download BAAI/bge-m3 --local-dir models/bge-m3` 下载完整仓库，检查配置、分词器和权重，再用 `local_files_only=True` 验证模型可离线生成向量。官方 main 版本权重名为 `pytorch_model.bin`，约 2.27 GB；完整仓库约 4.59 GB。不要只检查或只复制 `model.safetensors`。已下载完整文件时，脚本直接跳过重复下载并验证。

若服务器不能访问 Hugging Face，可在联网电脑运行 `hf download BAAI/bge-m3 --local-dir ~/Downloads/bge-m3`，将**整个目录**传到服务器 `/hdd3/wrz/maize_gs_decision/models/bge-m3/`，再运行 `bash scripts/install_bge_m3.sh` 验证本地文件。模型只供论文和问题的向量检索使用；DeepSeek API 负责最后的答案生成。

## 离线构建索引

```bash
cd /hdd3/wrz/maize_gs_decision
conda activate maize_gs_decision
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python scripts/build_knowledge_base.py \
  --model "$PWD/models/bge-m3" --offline --parser pymupdf --limit 10
HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 python scripts/build_knowledge_base.py \
  --model "$PWD/models/bge-m3" --offline --parser pymupdf
```

第一条先处理 10 篇验证解析和索引；第二条跳过已建文献，增量处理其余论文。模型安装在默认目录时，建库脚本也会自动选用该目录；有已有索引时优先沿用索引记录的模型。建议显式保留上面的 `--model` 参数，便于复核。`--parser pymupdf` 不下载额外模型。若准备好了 MinerU 及其独立模型，可改用 `--parser mineru` 或 `--parser auto`。

每篇论文按 SHA256 增量更新。`knowledge/vector_db/build_manifest.json` 记录模型路径、索引篇数和片段数；`last_build_audit.json` 记录本次失败文件和实际解析器。PDF 解析、元数据和切块质量仍需人工抽样核查。可用 `--metadata-tsv` 提供经核实的书目信息；未能识别的作者、年份、期刊和 DOI 保持空白。

若此前已用模型名 `BAAI/bge-m3` 建立索引，直接重跑无 `--model` 的命令会沿用旧索引模型。要切换到本地路径并保留旧索引，请用 `--index` 指向新目录重新建库，不要把两种模型标识混写进同一索引。

运行 `python scripts/audit_knowledge_base.py` 可核对本地文献、已索引篇数、未索引示例和最近的失败记录。先前的 `--limit 10` 仅用于试建库；完整建库没有完成时，问答只能引用那 10 篇。若仍偏向 GWAS，先在网页查看检索原文，再检查论文是否被索引、`knowledge/parsed/` 中的 GS 正文是否完整。文件名中的 GS 术语仅用于初筛。

## 在线问答

网页左侧填写 DeepSeek 的 Base URL、Model、API Key，保持“启用大模型回答”勾选。系统对原问句、改写问句及 GS/GWAS 子主题分别检索，合并候选并限制每篇论文最多两个片段，可选重排序，然后将少量文献片段和最近三轮对话发送给 API，流式显示回答及来源。密钥不写入索引。在线检索仅从索引记录的模型目录或已有本地缓存加载模型，不发起 Hugging Face 请求。

未建好索引时，网页明确显示项目说明词项检索模式；DeepSeek 调用失败时显示错误，不把本地摘录伪装成模型回答。
