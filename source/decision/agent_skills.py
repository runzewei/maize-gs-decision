"""Versioned application workflow skills, loaded through an allowlisted tool.

These are MaizeGS runtime instructions, not personal ChatGPT/Codex skills.
They grant no permissions and execute no arbitrary script or shell command.
"""
SKILLS={
 'prepare-environment':{'description':'自动准备任务所需Python/R/Conda包环境并返回安装证据。','instructions':'仅用户安装环境用plan_task mode=environment；绘图或统计任务保持mode=code。先用code_environment检查执行器。prepare_environment传包名、明确版本和安装器（pip/conda/r），不传shell、URL或Dockerfile。queued/building时environment_status，ready后读取实际版本清单并run_code传environment_id。失败依据实际日志修正，parent_environment最多三次含首次；网络/包版本无法满足时报告具体原因，不让育种家手动安装，不修改冻结科学环境。','tools':['code_environment','prepare_environment','environment_status','cancel_environment','run_code']},
 'custom-code':{'description':'根据真实数据编写并在独立容器实际执行R/Python，生成图、统计表和解释。','instructions': '用户索要已经运行的脚本文件时，仅用list_code_jobs定位、read_code_script读取并交付原文件；不run_code、不重新绘图、不要求再次确认。下面的执行流程仅用于用户要求新计算/新图表。\n先读取实际文件结构、列名、年份/地点/性状/单位，再用run_code传完整脚本和明确输入，不能只输出代码。本地参考文件先reference_catalog选择实际resource_id，inputs可用source=reference,file=resource_id；不能输入任意主机路径。inputs被复制到/inputs，产物写/output，禁用网络；公开数据先fetch_data。不要修改原始文件或冻结pipeline。\n脚本先检查数据，输出筛选计数、缺失、聚合依据及可复核表格，不能猜测列含义、单位转换或统计显著性。对照同年同地同密度比较，按品种聚合时说明entry/记录权重；无重复实测不作显著性检验。\nrun_code排队后持续code_status，failed时依据stderr修正并带parent_job，不重复失败参数。总计最多三次运行（含首次）；缺依赖时prepare_environment，再environment_status等待ready，run_code传environment_id。不要更改科学环境。completed后read_code_output读取真实表，结合图解释差异与限制。真实PNG/PDF/SVG及统计表会进入聊天下载；代码、日志、输入哈希保留审计。', 'tools':['list_code_jobs','read_code_script','code_environment','read_input','read_result','run_code','code_status','read_code_output','fetch_data']},
 'review-report':{'description': '已有结果的亲本核对与报告修订，复用原预测值并保留原报告。', 'instructions': '真实表型重新推荐亲本或验证预测推荐，用compare_parent_recommendations；它与evaluate_predictions数值误差评价不同。真实值必须只用于验证，沿用冻结规则。用户只要真实推荐用truth_only。仅按已有预测和育种目标生成报告用generate_breeding_report，无需亲本核对或run_code；缺少株高区间仅询问这项，先生成可用报告。新亲本关系才按以下审计流程。先确认本轮目标是核对或修订报告，读取已选运行status，不因上传match.tsv就重训。\n用audit_pedigree完整核对子代集合、空亲本、重复及冲突。ID按原始字符串精确匹配，不按行号拼接。\n有差异时说明实际差异并保留原结果；通过后用audit_id调用revise_decision_report。\n后者返回文件与生成回执才表示报告已生成。普通聊天或询问方法不调用写报告工具。', 'tools': ['status', 'audit_pedigree', 'revise_decision_report', 'read_result', 'query_result']},
 'register-data':{
  'description':'用户要求标注、登记、追加或更正数据时使用；支持分批上传、天气窗口和低密度辅助表型。',
  'instructions':'''先用inventory、read_input、dataset_catalog读取当前会话已有附件、批次与真实列名。
唯一原始ID配对可作为候选，但不得用样本数或相同文件名猜测身份。天气按来源年份、地点和各自完整生育期对应，不需要样本ID、不要求365天。
已登记批次用supplement_batch追加天气或辅助值，不重复导入基因型、不创建同源新批次。辅助值按ID和地点合并，保留NA；多个密度按用户意图给auxiliary_traits映射，不将KWE猜成HWG。
新数据需要label_dataset保存明确用途和训练关联，再调用register。材料类型与获得方式分开，未知可记unknown。
亲本表、田间对照与参考资源保留各自用途。修改已有观测需用户明确更正，不能为了通过校验设置replace。
如果用户还要求分析，登记只是前置步骤；刷新analysis_readiness后继续analyze，不能以登记回执或核对报告结束。
仅登记请求的终点是逐批次真实登记回执，清楚说明本轮没有启动训练。''',
  'tools':['inventory','read_input','dataset_catalog','label_dataset','register','supplement_batch']},
 'run-analysis':{
  'description':'用户要求开始、执行、预测、训练或先核对再分析时使用；终点是实际提交回执或具体阻断原因。',
  'instructions':'''用plan_task记录用户最终目标，mode=analyze；核对、补齐、选模是中间步骤。
读取当前会话真实批次；先确定requested_stages和excluded_stages，仅预测阶段需要analysis_readiness模型检查。QC不要求性状、预测批次或天气；GWAS不要求预测批次。解析训练批次、预测批次、目标性状、分析范围、模型选择、辅助映射和环境情景；只询问仍缺少的关键项，不让用户重复登记或背口令。
已有登记直接复用。用户授权补齐输入时可先supplement_batch，再重新读取模型条件。若只是查询可用模型，不得提交。
G/RKHS/DOM读取基因型；GE/GXE需要所选批次目标环境天气；GP读取原工作台实际先验及坐标匹配；GD读取同性状较低密度辅助值；FULL需对应组合条件。不能静默更换用户指定模型。
天气按各地点播种到收获完整窗口，经原天气解析和积温分段读取；历史天气保留真实来源年份，不冒充今年实测天气。
GD辅助缺失可按既有训练分区填补策略处理，但不能使用高密度目标填补辅助值；填补不保证精度和分布完全不变。测试高密度标签不得参与训练和选模。
准备好后调用analyze，把用户请求和选择完整传入。仅说可以运行、正在提交、附件通过检查都不表示启动。
必须读取analyze返回的submitted或existing_run；没有回执时不得声称已提交、已运行或已完成。有needs_information时只说明真实阻断和已完成部分。
用户要求继续已中断任务时，先用status确认当前状态，使用resume_analysis并指定原任务；该工具读取原输入快照和原配置，复用签名匹配的完成阶段。不要将关联已中断任务说成已续跑。
提交后返回任务名称、提交状态、后续查看入口；后台完成后再根据真实文件解释结果。''',
  'tools':['inventory','analysis_readiness','read_input','supplement_batch','analyze','status','resume_analysis']},
 'interpret-results':{
  'description':'用户解读已有结果、筛选候选材料、比较模型或结合知识库论证时使用。',
  'instructions':'''先从inventory或select_run确认当前运行，再查status确定阶段是否完成。普通结果解释不得重新启动分析。
基因/通路问题先inspect_results同时核对地点GWAS与全局模型注释/富集；annotation_status区分完成/跳过。模型全局表不等于YaL特异GWAS。参考先reference_catalog检查本地版本和资源，不重复下载。用list_results的query/category定位真实文件，read_result分页或query_result按实际列筛选排序。截断只表示本页未覆盖全部内容，不表示结果不存在。
请求前20个候选时，实际读取样本预测值和排序依据，明确地点、性状与单位；只看到模型策略表时，继续查样本层结果，不能编造名单。
分清全量训练的模型、实际选中用于预测的模型和候选模型。训练CV指标不等于外部预测精度；无实测高密度标签时不报告外部准确率。
需要文献支持时调用knowledge检索已发布知识库，并用真实引用定位支持与限制。文献可解释机制和可行性，不能替代本试验实证，也不构成因果证明。
田间对照只在对应性状、密度、单位及环境可比较时展示，跳过空值并说明条件。
回答用户当前问题，把主要结论和实际结果路径返回聊天，不用整个功能清单或附件报告代替解释。''',
  'tools':['inventory','select_run','status','list_results','inspect_results','reference_catalog','read_result','query_result','knowledge','evidence']},
}


# Nine explicit domain skills share the same stage/tool contract.
from pipeline.workflow import STAGE_ORDER
_STAGE_INPUTS=[
 '基因型与已标注批次；无表型可analysis_only登记；不要求天气、性状或预测批次',
 '基因型及必要质控；不要求天气或预测批次',
 '基因型及必要质控；不要求天气或预测批次',
 '已登记表型和样本身份；不要求预测批次或天气',
 '已登记批次与对应年份地点的完整天气窗口',
 '基因型、表型、目标性状；不要求预测批次',
 '基因型、表型、目标性状；不要求预测批次或天气',
 '训练/预测批次、目标性状、指定模型；按模型检查天气、辅助列与先验',
 '预测结果和排序目标；已有结果修订优先review-report，不因修订而重训',
]
_STAGE_NAMES=['基因型质控','基因型统计','群体结构','表型质控','环境质控','遗传力','GWAS','基因组预测','决策报告']
for _stage,_name,_inputs in zip(STAGE_ORDER,_STAGE_NAMES,_STAGE_INPUTS):
 SKILLS['stage-'+_stage]={'description':'分阶段执行：'+_name+'。输入：'+_inputs,
  'instructions':'读取真实数据与状态。plan_task mode=analyze，contract.requested_stages=["'+_stage+'"]；随后analyze传同一阶段、训练/分析批次及所需性状。必须满足的输入：'+_inputs+'。仅运行指定阶段及必要依赖；明确排除项传excluded_stages，依赖冲突时报告原因。提交后核对scope.resolved_stages、任务状态和真实产物；不把核对或计划视作完成，不扩大为全流程。',
  'tools':['inventory','read_input','analyze','status','list_results','read_result']}


def catalog():
    return [{'name':name,'description':value['description']} for name,value in SKILLS.items()]

def load(name):
    if name not in SKILLS:raise ValueError('未知流程技能，可选：'+', '.join(SKILLS))
    return {'skill':name,'version':1,**SKILLS[name],
            'note':'流程指导，不是已执行的操作；不能改变用户授权、数据校验或工具白名单。'}
