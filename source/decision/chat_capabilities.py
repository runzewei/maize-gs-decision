"""Source-backed capability registry. No installed-tool or result claims."""
import re
from pathlib import Path

# Paths relative to source. Keep this registry in step with implementation.
ROWS = [
 ('自定义编程与图表生成','R / Python 独立执行容器','由大模型编写并执行脚本，输出图表、统计表和解释，保留脚本、输入哈希及日志','decision/code_jobs.py','执行器在线与实际依赖以code_environment和执行回执为准；原始输入只读，不修改冻结pipeline'),
 ('样本核对与多批次管理','Python / csv、gzip、集合精确匹配','读取VCF/HapMap样本和表型行，统计交集与差集；清单区分train/validation/test/predict','decision/data_preflight.py','不按文件名猜用途、不自动合并；验证/测试标签隔离，当前单次仍选一个训练批次'),
 ('格式转换与数据登记','Python 内置转换器；参考序列模式用 samtools faidx','VCF / VCF.GZ / HapMap（HMP）、表型和天气文件登记；保留样本与位点映射','pipeline/hapmap.py','坐标与参考版本要有依据；不是任意格式自动互转'),
 ('基因型质控','PLINK2；Python；SNP 密度绘图用 R / CMplot','训练批次 SNP / MAF / 缺失率筛选，同一标记掩码应用到预测批次；参考索引用 samtools','pipeline/scripts/01_genotype_qc/01_filter_genotypes.sh','现有脚本默认 MAF≥0.05、位点缺失率≤0.20；本流程不调用 VCFtools'),
 ('基因型统计与 LD 衰减','Python；PopLDdecay；R / ggplot2','位点与样本缺失率、MAF、PIC、Nei 多样性及 LD 衰减图','pipeline/scripts/02_genotype_statistics/02_run_genotype_statistics.sh','LD 需要 PopLDdecay；不是把所有统计都归于 PLINK'),
 ('群体结构探索','PLINK2；R / ggplot2','合并对齐的训练/预测基因型、LD pruning、PCA、解释方差和批次混合统计','pipeline/scripts/03_population_pca/03_run_population_pca.sh','当前为 PCA；没有接入 ADMIXTURE / STRUCTURE 祖源比例推断，当前脚本需要训练和预测输入'),
 ('表型质控与统计','R / missForest、ggplot2；R 统计函数','缺失情况、随机森林填补、分布及差异统计，保留实测表型','pipeline/scripts/04_phenotype_qc/04_run_phenotype_qc.sh','遗传力与 GWAS 使用实测值；填补值不能冒充实测'),
 ('环境信息分析','Python / NumPy、pandas、SciPy、Matplotlib','天气质控、环境特征与相关性/可视化，预测流程中构建环境核与 G×E 核','pipeline/scripts/05_environment_qc/05_run_environment_qc.sh','需可用天气与时间信息；纯基因型模式跳过天气，环境关联不等于因果'),
 ('SNP 遗传力','PLINK2 + GCTA（gcta64 / REML）；Python / pandas、NumPy、Matplotlib','构建 GRM，按地点、性状、密度估计 SNP 遗传力及标准误','pipeline/scripts/06_heritability/06_gcta_heritability.py','不是直接宣称广义遗传力；必须核对有效样本数与收敛'),
 ('GWAS 关联分析','R / GAPIT：MLM、FarmCPU、Blink；data.table、circlize','严格对齐基因型与实测表型，关联结果、Manhattan / QQ 及环形视图','pipeline/scripts/07_gwas/07_run_gapit.R','不是 GEMMA 或 TASSEL；以实际运行清单与成功状态为准'),
 ('基因组预测 / GS','R / BGLR 核随机效应；或 Python / NumPy、pandas 自实现 kernel_ridge','G、GE、GXE、RKHS、GD、GP、DOM、FULL 核组合，训练验证、外部预测与比较','pipeline/scripts/08_prediction/core.py','不是直接调用 rrBLUP；kernel_ridge 不能标作 BGLR / REML-GBLUP。无天气可用G/RKHS/DOM，并按已有先验和辅助表型条件启用GP/GD；环境模型需相应天气。实时条件由analysis_readiness检查'),
 ('模型解释、SNP→基因注释与GO/KEGG富集','Python；模型效应/环境SHAP；GFF3邻近映射与GO/KEGG过度代表分析','08_explain.py后由09_annotate_genes.py输出候选基因、地点分层GWAS基因、GO/KEGG表及图、annotation_status.json','pipeline/scripts/08_prediction/09_annotate_genes.py','实际使用版本、窗口、背景与FDR以该运行表和状态文件为准；全局模型结果不能当作YaL特异GWAS，P分量受先验影响；已生成结果可只读解读，无需重训或重新下载参考'),
 ('育种推荐与结果报告','Python / decision.ranking、decision.report','根据真实预测、目标性状和配置生成候选排序、推荐表及报告','decision/report.py','推荐依据取决于实际模型与数据；不保证田间增产'),
 ('文献知识库与证据问答','本地多库检索 + 已配置大模型 API；PDF 引用与定位','GS 基础库、玉米耐密专题库、工作区库；已入库文献检索、来源链接与 PDF 高亮','decision/chat_libraries.py','文献数实时查询；联网检索受接口覆盖和检索式影响'),
 ('任务与结果管理','已有任务调度、日志、文件浏览与下载','查询阶段状态、关联历史运行、解释真实结果、选择文件下载','decision/chat_files.py','是否完成看阶段状态与日志；删除聊天不会终止任务或删除分析结果'),
]

def capability_question(question):
    q=str(question).lower().strip()
    if re.search(r'帮我|请运行|开始运行|执行分析|进行分析|帮忙|run\s+(?:a|the)',q):return False
    general=re.search(r'(?:你|智能体|系统).{0,12}(?:有哪些|有什么|会什么|能做什么|可以做|能做哪些|支持哪些).{0,12}(?:功能|工具|分析|什么)|有哪些功能|有哪些工具|功能清单|工具清单|能力清单|what can you do|list.{0,8}capabilit',q)
    software=re.search(r'(?:用的|用什么|用哪些|用了什么|使用什么|使用哪些|采用什么).{0,18}(?:包|软件|工具|模型|方法)|(?:包|软件|工具).{0,8}(?:是什么|有哪些)',q)
    subject=re.search(r'gwas|gs\b|基因组|基因预测|基因型|遗传力|群体结构|表型|环境|质控|plink|vcftools|r语言|r包|分析',q)
    return bool(general or (software and subject))

def snapshot(root):
    root=Path(root)
    return {'capabilities':[dict(name=n,software=s,outputs=o,script=p,limits=l,source_present=(root/p).is_file()) for n,s,o,p,l in ROWS],
            'note':'清单对应已接入源码；不代表所有依赖已安装或所有数据均满足条件。实际版本、后端与成功状态以本次运行配置及日志为准。'}

def answer(result):
    lines=['我可以调用以下已接入的科研分析流程。下面列出实际工具、软件包和适用条件：','',
           '| 分析 / 功能 | 使用的工具与软件包 | 可以完成什么 |','|---|---|---|']
    for row in result['capabilities']:
        if row['source_present']:lines.append('| '+row['name']+' | '+row['software']+' | '+row['outputs']+' |')
    lines+=['','**运行条件与方法边界**','']
    lines+=['- **'+row['name']+'**：'+row['limits']+'。' for row in result['capabilities'] if row['source_present']]
    missing=[r['name'] for r in result['capabilities'] if not r['source_present']]
    if missing:lines+=['','当前源码缺少对应入口，暂不列为可用：'+ '、'.join(missing)+'。']
    lines+=['',result['note'],'','目标明确、数据满足条件时可通过对话提交；缺少关键输入时我会追问。仅询问功能或软件包不会启动计算。']
    return '\n'.join(lines)
