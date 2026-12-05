# v1.5.6 界面与服务器部署

本版沿用九阶段命令入口和分析目录；分析源码以 `config/pipeline_frozen_sha256.json` 保存的 v1.5.6 基线校验。`python scripts/verify_frozen.py` 检查部署包是否被意外改动。v1.3.0 的旧结果可浏览；GD/FULL 修复须重新运行第 08–09 阶段才会体现在新图中。

从 v1.4.0 升级后，环境图须以原选择参数重跑第 05 阶段；结果页面在“九阶段证据 → 05 环境质控”中直接查看新版 PNG/PDF。第 05 阶段输出包括新建的逐因子配对周显著性表。旧运行不重跑时仍会显示旧图。

v1.5.1 起的文献问答需要额外安装 `requirements-rag.txt`，并在服务器依次运行 `scripts/import_literature.sh`、`scripts/install_bge_m3.sh` 和 `scripts/build_knowledge_base.py`；详见 [knowledge/README.md](../knowledge/README.md)。安装脚本兼容服务器 SOCKS 代理，并检查 main 版本的 `pytorch_model.bin`。文献、模型、解析结果和 Chroma 索引不会进入源码发布包。

## 升级

先备份项目中的 `00_input/`、`runs/`、`results/` 和其他自建配置；在服务器项目根目录解压 v1.5.6 源码包。发布包不含这些数据和结果。激活原 `maize_gs_decision` 环境后执行：

```bash
python -m pip install -r requirements-ui.txt
python scripts/verify_frozen.py
python run.py list-inputs
python run.py check
bash scripts/start_web.sh
```

已有 GAPIT 无需重装。v1.5.2 沿用现有 BGE-M3 模型和向量索引；先运行 `python scripts/audit_knowledge_base.py`，若发现遗漏，继续执行不带 `--limit` 的完整建库命令。新版关闭 Streamlit 文件监视，修改界面代码后需重启服务。服务器上的 `00_input/` 留在项目根目录。浏览器通过 SSH 隧道访问：

```bash
ssh -N -L 127.0.0.1:18501:127.0.0.1:8501 wangy@10.129.19.254
```

打开 `http://127.0.0.1:18501`。网页上传大小可通过 `GS_WEB_MAX_UPLOAD_MB` 调整，默认 1024 MB；更大的 VCF 建议先传到服务器，再运行 `python scripts/register_batch.py --help`。密钥只在网页当前会话中使用。

## 上传与运行

“运行设置”登记训练或预测批次：批次名为 `20YY_名称`；VCF 为二倍体双等位 GT；TSV 至少包含 `offspring_id,site,female_id,male_id`，训练批次还需目标性状实测值；天气 CSV 每地点一个且以 `_地点.csv` 结尾。天气必须含 `YYYYMMDD,T2M_MAX,T2M_MIN,T2M,PRECTOTCORR,RH2M,ALLSKY_SFC_SW_DWN,WS2M,GWETROOT`。登记预测批次时选择一批训练数据（可用 2023、2024_v1 或 2024_v2）；系统在 00_input 内写入按该批 SNP 顺序对齐的 VCF 和覆盖率审计。之后在“训练批次”中选择同一批次，预测批次可多选，性状可多选。

结果总览的“九阶段证据”可直接预览每一阶段已有的图或表；08 阶段可查看环境因子 SHAP 和 SNP 剂量效应。预测集没有实测目标性状时，外部评价表为空是预期行为；推荐组合仍可生成，GWAS 对该预测批次记为无可分析表型。图表解释仅反映模型响应和关联。

GD/FULL 修复之后，旧运行须以相同选择参数从 08 阶段重跑到 09 阶段。运行前先查看第 01–07 阶段状态，并在运行设置里选择起止阶段 `08_prediction` 到 `09_decision_report`，勾选强制重跑。若前置结果不存在，从第 01 阶段运行。

本版 GWAS 逐地点圆图补图说明见 [v1.5.5 升级说明](UPGRADE_v1.5.5.md)；富集 PNG 和 KEGG 名称说明见 [v1.5.4 升级说明](UPGRADE_v1.5.4.md)。

eggNOG GO/KEGG 英文名称与缺字方框修复见 [v1.5.6 升级说明](UPGRADE_v1.5.6.md)。
