"""Typed tool contracts, kept separate from conversational answers."""
import json

S={'type':'string'}
A={'type':'array','items':S}
N={'type':['string','null']}
DENSITY={'type':'object','additionalProperties':A}
WEATHER={'type':'array','items':{'type':'object','properties':{'file':S,'site':S,'year':{'type':'integer'},'start':S,'end':S},'required':['file','site','year'],'additionalProperties':False}}
TASK_SCOPE={'type':'object','properties':{'train':S,'predictions':A,'traits':A,'models':{'type':'array','items':{'type':'string','enum':['G','GE','GXE','RKHS','GD','GP','DOM','FULL']}},'workflow_scope':{'type':'string','enum':['fast','complete']},'batches':A,'data_names':A},'additionalProperties':False}
from pipeline.workflow import STAGE_ORDER
from decision.agent_skills import SKILLS
STAGES={'type':'array','items':{'type':'string','enum':list(STAGE_ORDER)}}
TASK_SCOPE['properties'].update(requested_stages=STAGES,excluded_stages=STAGES,deliverables=A)
TASK_SCOPE['properties']['updates']={'type':'array','items':{'type':'object','properties':{'batch':S,'kind':S,'sites':A,'auxiliary_traits':A,'file':S},'required':['batch','kind'],'additionalProperties':False}}

def contract(name,description,properties=None,required=()):
    return {'type':'function','function':{'name':name,'description':description,
            'parameters':{'type':'object','properties':properties or {},'required':list(required),'additionalProperties':False}}}

CODE_INPUT={'type':'object','properties':{'name':S,'source':{'type':'string','enum':['attachment','result','registered','artifact','download','dataset','reference']},'file':S,'run':S,'path':S,'batch':S,'kind':{'type':'string','enum':['phenotype','genotype']},'job_id':S,'data_id':S},'required':['name','source'],'additionalProperties':False}

PACKAGE={'type':'object','properties':{'name':S,'version':S,'manager':{'type':'string','enum':['pip','conda','r']},'import_name':S},'required':['name'],'additionalProperties':False}
ENV_PACKAGES={'type':'array','items':PACKAGE}

from decision.chat_followup import ACTIONS

TOOLS=[
    contract('check_action','调用写操作前可只读检查完整参数和当前对话授权，返回allow/confirm/deny/needs_parameters/unsupported。与实际执行共用同一授权判断。confirm将自动提供一次确认，deny要具体解释，不反复要求开放权限。allow不表示数据或执行器已就绪。',{'operation':S,'arguments':{'type':'object'}},('operation',)),
    contract('compare_parent_recommendations','用测试集实测子代表型按同一冻结规则重新推荐母本/父本，并验证预测推荐名单。区别于Pearson/RMSE评价和描述统计；不重训、不改输入。mode=truth_only时仅输出真实值推荐。优先复用所选报告recommendation_rule.json；旧综合分用rule_source或rule_job_id读取原规则，禁止自行发明权重、用真值重估区间/尺度。rule可为per_trait或composite结构化规则。缺少明确项会具体提问。',{'data_id':S,'run':S,'path':S,'mode':{'type':'string','enum':['compare','truth_only']},'truth_columns':{'type':'object','additionalProperties':S},'keys':{'type':'object','additionalProperties':S},'rule':{'type':'object'},'rule_source':CODE_INPUT,'rule_job_id':S,'require_composite':{'type':'boolean'},'pedigree_source':CODE_INPUT,'models':A,'model_scope':{'type':'string','enum':['selected','all']},'truth_batch':S,'truth_layout':{'type':'object'},'missing_codes':A,'truth_value_column':S,'truth_trait_column':S},('data_id',)),
    contract('preview_control_strategy','只读预览田间对照联合筛选。按同年/地点/密度汇总对照，指定single或equal_mean同一组CK。先提供control_policy内reference/check_names/units/same_scale_confirmed，返回对照统计与待确认PH/EH范围。对照须实测表；Excel先run_code整理TSV再attach_data。control_data_id可指已保存对照数据，省略则使用运行绑定对照。',{'run':S,'control_data_id':S,'control_policy':{'type':'object'}}),
    contract('generate_breeding_report','复用本会话已有完整预测与训练CV，按逐性状育种目标生成独立报告版本；保留原结果，不训练。田间对照联合筛选先preview_control_strategy；生成时传control_policy，其中bounds逐条包含batch/year/site/density和PH/EH目标列名到[下限,上限]映射，其他字段reference/check_names/units/same_scale_confirmed/yield_margin_percent/top_n/ranking（默认yield_first，可选pareto_first）。完整规则须用户审阅确认，不允许自行拼极值、百分位或用测试真值调阈值。无需亲本审计ID。株高未给区间时仅展示，不阻止产量候选。objectives为性状到direction、target_range(两个有限数)、unit的映射；未知方向用unspecified。height_units_equal仅用户确认PH/EH同单位时为true。',{'run':S,'title':S,'control_data_id':S,'control_policy':{'type':'object'},'objectives':{'type':'object'},'height_units_equal':{'type':'boolean'},'top_n':{'type':'integer','minimum':1,'maximum':100}}),
    contract('unlink_run','仅移除本会话对一条历史运行的关联，保留实际结果与其他会话。用于共享运行或归属不一致时的本地清理，不冒充物理删除。',{'name':S},('name',)),
    contract('relink_run','恢复此前移除的本会话运行关联，不移动文件；名称来自本会话移除记录。',{'name':S},('name',)),
    contract('list_run_trash','列出本会话移入回收站的运行，供用户恢复；不会读取其他会话。'),
    contract('trash_run','用户明确要求删除某次运行结果时，将所选本会话运行移入可恢复回收站。先list_runs核实名称和模型范围；不能移动运行中或其他会话仍引用的结果，不删除附件和登记数据。',{'name':S},('name',)),
    contract('restore_run','用户要求恢复时，使用list_run_trash返回的trash_id恢复本会话运行，目录冲突时不覆盖。',{'trash_id':S},('trash_id',)),
    contract('rename_run','为本会话的一次分析设置易懂的显示名，便于区分旧6模型和含GP/FULL的新8模型版本。不修改结果。',{'name':S,'title':S},('name','title')),
    contract('declare_coordinates','为本会话已登记批次原地补充SNP源坐标版本，版本须由用户确认。可接受v3或B73 RefGen v3等，返回磁盘核验回执；不register、不新建批次、不转换坐标。声明完成后用analysis_readiness检查先验版本与位点匹配，不能仅凭写入成功宣称GP/FULL已可运行。',{'batches':A,'coordinate_version':S},('batches','coordinate_version')),
    contract('ask_user','当真实输入、目标或执行确认缺失时向用户提一个具体问题并暂停。'
             '补充资料只传question和reason。若需一次性操作确认，另传operation及该工具的完整arguments。'
             '用户明确禁止的操作、平台不支持的操作或已授权的常规操作不索取确认。',
             {'question':S,'reason':S,'operation':{'type':'string','enum':list(ACTIONS)},
              'arguments':{'type':'object'}},('question','reason')),
    contract('prepare_environment','为自定义分析在后台构建独立Docker环境；仅传包名和明确版本，可选pip/conda/r，不接收命令、URL或Dockerfile。科学环境不变。安装已授权的任务依赖无需再确认。queued/building后用environment_status等待，ready后run_code传environment_id。',{'title':S,'packages':ENV_PACKAGES,'parent_environment':S},('title','packages')),
    contract('environment_status','读取本会话环境构建状态、真实安装日志、错误、镜像标识和版本清单；只对已有environment_id查询，不重复安装。',{'environment_id':S,'wait_seconds':{'type':'integer','minimum':0,'maximum':20}},('environment_id',)),
    contract('cancel_environment','用户要求停止环境安装时取消指定环境构建。',{'environment_id':S},('environment_id',)),
    contract('list_code_jobs','列出当前会话实际保存的自定义脚本任务、名称、时间及状态，用于定位刚才/更早实际运行的脚本。不能列其他会话。按用户所指任务选择，不猜job_id。',{'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}}),
    contract('read_code_script','读取并直接提供某个已保存任务的原始Python/R脚本下载，校验值须与提交时一致。用户索要刚才实际运行的脚本/源代码时用此只读工具，不用read_code_output猜路径，不重新编写、不run_code，不要求再确认。code是分页预览，下载自动包含完整原脚本。',{'job_id':S,'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':32768}},('job_id',)),
    contract('code_environment','查询独立R/Python执行器是否在线及资源限制。自定义绘图/统计使用此执行器，不让育种家运行代码。'),
    contract('fetch_data','从公开HTTPS数据链接下载独立快照，返回真实来源与校验值。不能访问内网或传递API密钥；不会自动执行下载内容。',{'url':S,'name':S},('url',)),
    contract('run_code','编写并实际运行完整Python或R脚本。先读取真实表头/元数据；inputs按别名复制至/inputs，code只向/output写结果；不能覆盖原数据、修改服务或冻结pipeline。脚本无网络，联网数据先fetch_data。必须列expected_outputs。缺少openpyxl时，在已有环境准备授权下执行器自动安装固定兼容版本并重试一次；waiting_environment是正常等待，继续code_status，不另交脚本。返回queued/running后用code_status查询，失败时根据stderr更正并带parent_job重试，最多3次，不把代码块当完成。',{'title':S,'language':{'type':'string','enum':['python','r']},'code':S,'inputs':{'type':'array','items':CODE_INPUT},'expected_outputs':A,'timeout_seconds':{'type':'integer','minimum':5,'maximum':600},'parent_job':S,'environment_id':S},('title','language','code','inputs','expected_outputs')),
    contract('code_status','读取当前会话脚本任务的真实状态、退出码、stdout/stderr和校验产物。可等待至多20秒；未完成时不能重交相同任务。',{'job_id':S,'wait_seconds':{'type':'integer','minimum':0,'maximum':20}},('job_id',)),
    contract('read_code_output','分页读取脚本实际生成的统计表、说明和数据文件。根据结果解释，不从绘图代码猜数值。',{'job_id':S,'path':S,'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':65536}},('job_id','path')),
    contract('cancel_code','用户要求停止时取消指定脚本任务。',{'job_id':S},('job_id',)),
    contract('audit_pedigree','一次核对当前会话亲本表与已登记预测批次的完整VCF样本集合、空值、重复及亲本冲突，保存可复核差异报告。普通核对用inspect；核对后改报告用report。不训练模型。',{'file':S,'batch':S,'run':S},('file','batch')),
    contract('revise_decision_report','根据通过的亲本核对回执，使用原运行预测值与已选模型生成独立版本报告。保留原报告和所有预测值，不重训；返回实际文件与校验回执。',{'audit_id':S,'title':S},('audit_id',)),
    contract('diagnose_request','读取本会话近期聊天请求、真实异常位置及后台任务现状。询问中断/失败原因时先用此工具；历史提交PID不是存活证据，记录不足时不能猜原因。'),
    contract('plan_task','理解本轮语义并记录最终目标和行动步骤。先核对再分析的最终mode仍为analyze；提问方法/条件用conversation或inspect，不执行分析。仅保存计划，不表示完成。',
             {'mode':{'type':'string','enum':['conversation','inspect','register','analyze','results','report','code','environment','data']},'goal':S,'steps':A,'contract':TASK_SCOPE},('mode','goal','steps')),
    contract('load_skill','按任务读取一个MaizeGS领域流程技能；名称和用途已在上下文列出。技能提供操作规程，不授予额外权限，也不表示已经执行。',{'name':{'type':'string','enum':list(SKILLS)}},('name',)),
    contract('inventory','读取当前会话附件、批次标签、已登记数据、登记状态、历史运行和知识库概况。'),
    contract('registration_status','只读核实本会话实际登记文件、批次别名、用途、关联训练和磁盘回执。登记状态与聊天完成判定矛盾时先调用；不重导数据、不启动分析。',{'batches':A}),
    contract('analysis_readiness','按实际登记、天气、逐性状辅助表型和先验资源核查模型条件。多个较低密度请明确映射。仅查询，不运行。',{'train':S,'predictions':A,'traits':A,'auxiliary_traits':DENSITY,'auxiliary_policy':{'type':'string','enum':['observed_or_imputed','observed_only','estimated']}}),
    contract('supplement_batch','通用追加入口，kind为自由文本。weather/auxiliary/historical_scenario使用原有专用适配器；evaluation和其他任意kind保存独立数据版本，可含自由标签和元数据，不要求新建基因型批次或立即分析。先用read_input确认附件结构。天气按地点/年份对应，使用文件中完整生育期或指定start/end，不补365天。辅助值按ID+地点合并，只保留指定较低密度，屏蔽高密度目标。historical_scenario沿用指定来源批次天气。preview仅核对，replace仅用于用户明确要求更正或切换情景。',
             {'batch':S,'kind':S,'weather':WEATHER,'file':S,'auxiliary_traits':A,'targets':A,'sample_year':{'type':'integer','minimum':1900,'maximum':2200},'source_batch':S,'sites':A,'replace':{'type':'boolean'},'preview':{'type':'boolean'},'name':S,'role':S,'usage':{'type':'string','enum':['store_only','analysis_input','evaluation','metadata']},'tags':A,'metadata':{'type':'object'},'keys':A},('batch','kind')),
    contract('attach_data','保存任意附件、自定义标签和元数据，可绑定已有批次或只保存为会话数据。role为自由文本，无需新增基因型或先支持分析。usage默认store_only；真实值用evaluation，标签不能自动成为训练输入。返回独立数据版本及校验回执，不启动分析。',
             {'name':S,'batch':S,'file':S,'source':CODE_INPUT,'role':S,'usage':{'type':'string','enum':['store_only','analysis_input','evaluation','metadata']},'tags':A,'metadata':{'type':'object'},'keys':A},('name',)),
    contract('data_catalog','列出本会话任意数据和元数据版本。data_id可供read_input和run_code的source=dataset读取。没有专用分析适配器的数据仍可保存并交给代码工具处理。',{'batch':S,'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}}),
    contract('merge_data','按明确关联键向表格追加任意列，保存独立表格版本，不改原始数据或冻结流水线。无基因型也可base_data_id合并。冲突或重复键返回具体问题；不按行号拼接。',
             {'name':S,'batch':S,'base_data_id':S,'file':S,'keys':{'type':'object','additionalProperties':S},'columns':A,'allow_unmatched':{'type':'boolean'},'role':S,'tags':A,'metadata':{'type':'object'},'usage':{'type':'string','enum':['store_only','analysis_input','evaluation','metadata']}},('name','file','keys','columns')),
    contract('evaluate_predictions','仅评价已完成的预测，不重训或改模型输入。先attach_data将真实值绑定到原预测批次，usage=evaluation。按实际表头指定truth_columns（目标性状到真实列名）、keys（预测键到真实键）和预测结果路径。提交独立脚本后code_status读取实际指标、散点图和覆盖计数。多次重复预测应先选定repeat，不能假装独立观测。',
             {'data_id':S,'run':S,'path':S,'truth_columns':{'type':'object','additionalProperties':S},'keys':{'type':'object','additionalProperties':S},'prediction_column':S,'trait_column':S,'model_column':S,'display_batch':S,'title':S,'environment_id':S},('data_id','run','path','truth_columns')),
    contract('capabilities','读取源码接入的分析工具及软件。与analysis_readiness结合判断当前数据能做什么。'),
    contract('inspect_data','核对当前上传附件的结构、样本ID、表型性状与匹配关系。'),
    contract('read_input','分页读取当前会话原附件或已登记批次的表型/天气/亲本内容。不能访问任意主机路径。',
             {'file':S,'batch':S,'data_id':S,'kind':{'type':'string','enum':['phenotype','genotype','weather']},'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}},()),
    contract('dataset_catalog','读取当前会话的批次与用途标签。'),
    contract('library_catalog','读取实际知识库名称、文献数和发布状态。'),
    contract('knowledge','检索已发布知识库，返回证据和引用。用于专业问题或文献支持，不代替读取登记状态。',{'question':S,'online':{'type':'boolean'}},('question',)),
    contract('inspect_results','只读核对当前运行的模型解释、SNP基因映射、地点GWAS、GO/KEGG表及annotation_status。按地点和性状筛选，分别报告空表、无匹配、未读与图像存在，不重训。',{'question':S},('question',)),
    contract('reference_catalog','只读查询本地v3/v4/v5参考FASTA、GFF3、GO/KEGG映射和运行声明。可用resource_id分页预览；脚本用source=reference,file=resource_id取得只读输入副本，不访问主机任意路径。',{'version':{'type':'string','enum':['v3','v4','v5']},'resource_id':S,'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}}),
    contract('evidence','读取当前运行的结果证据并结合知识库解释。',{'question':S},('question',)),
    contract('list_results','按前缀、关键词或语义类别分页检索当前运行的全部结果，返回分类计数；文件存在不等于已读表。',{'prefix':S,'query':S,'category':S,'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':1000}}),
    contract('read_result','按字节偏移分页读取真实结果文本；truncated表示仍有后续内容。',{'path':S,'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':65536}},('path',)),
    contract('query_result','从真实CSV/TSV结果筛选、排序并分页，返回列名和匹配行数。先读取实际表头，不能编造列名。',
             {'path':S,'filters':{'type':'object','additionalProperties':S},'sort_by':S,'descending':{'type':'boolean'},
              'offset':{'type':'integer','minimum':0},'limit':{'type':'integer','minimum':1,'maximum':100}},('path',)),
    contract('resume_analysis','用户明确要求继续已有中断任务时，按原任务配置续跑，返回实际提交回执。先查询任务状态。',{'name':S},('name',)),
    contract('status','读取当前运行的进程与阶段状态。'),
    contract('list_runs','只读查找当前会话和所选批次的已有科学运行，返回显示名称和真实内部编号。没有运行是正常状态，用户已要求分析时继续提交；多个候选才请用户按显示名选择。',{'train':S,'predictions':A,'traits':A,'models':A}),
    contract('select_run','按list_runs列出的名称或完整显示名称关联已有运行；只读定位无需操作确认，不提交或重复计算。',{'name':S},('name',)),
    contract('script_audit','为上传文件的特殊结构生成、校验并执行只读核对脚本。优先使用标准读取工具；不可用于猜枚举或修复服务源码。',{'question':S},('question',)),
    contract('label_dataset','仅在用户要求标注时保存数据用途，已存在的同源批次会复用。',
             {'genotype':S,'phenotype':N,'dataset_role':{'type':'string','enum':['train','test','validation','predict']},'batch':S,'train_batches':A,'traits':A,'id_column':N,'phenotype_batch':N},
             ('genotype','dataset_role','batch','train_batches','traits')),
    contract('apply_dataset_manifest','仅导入用户明确指定的批次清单附件。',{'file':S},('file',)),
    contract('register','仅在用户要求登记时转换并校验输入。已有批次直接复用。材料类型与获得方式分开记录，来源不清可unknown。',
             {'batch':S,'role':{'type':'string','enum':['train','predict']},'genotype':S,'phenotype':N,'weather_files':A,'traits':A,'train_batch':N,
              'analysis_only':{'type':'boolean'},'sample_year':{'type':['integer','null']},'weather_mode':{'type':'string','enum':['genotype_only','observed','historical_scenario']},
              'coordinate_version':N,'coordinate_evidence':S,'genotype_origin':{'type':'string','enum':['measured','parent_derived','unknown']},
              'material_type':{'type':'string','enum':['hybrid','inbred','unknown']}},('batch','role','genotype','weather_mode')),
    contract('analyze','用户要求执行时生成并提交科学计算。明确重跑可设置recompute=true并说明原因，新结果另存目录。询问分析能力时查询analysis_readiness。',
             {'request':S,'train':S,'predictions':A,'traits':A,'requested_stages':STAGES,'excluded_stages':STAGES,'purpose':{'type':'string','enum':['analyze','predict']},
              'workflow_scope':{'type':'string','enum':['fast','complete']},
              'recompute':{'type':'boolean'},'recompute_reason':S,
              'auxiliary_traits':DENSITY,'auxiliary_policy':{'type':'string','enum':['observed_or_imputed','observed_only','estimated']},
              'models':{'type':'array','items':{'type':'string','enum':['G','GE','GXE','RKHS','GD','GP','DOM','FULL']}}},('request',)),
]
SPECS={t['function']['name']:t['function']['parameters'] for t in TOOLS}
from decision.action_registry import WRITES

def normalize(name,args):
    """Lossless documented aliases only; both protocols take this route."""
    if isinstance(args,dict) and name=='register':
        from decision.chat_registration import normalize_origin
        normalized=normalize_origin(args)
        args={**args,'genotype_origin':normalized['genotype_origin'],'material_type':normalized['material_type']}
    return args

class ToolArgumentsError(ValueError):
    pass

def validate(name,args):
    if name not in SPECS:raise ToolArgumentsError('未知工具：'+str(name))
    if not isinstance(args,dict):raise ToolArgumentsError('工具参数必须为对象')
    if name=='run_code' and 'code' in args and (not isinstance(args['code'],str) or not args['code'].strip()):raise ToolArgumentsError('run_code 缺少非空可执行 code；未运行任何脚本')
    schema=SPECS[name];props=schema['properties']
    if set(args)-set(props):raise ToolArgumentsError('未知参数：'+str(sorted(set(args)-set(props))))
    if set(schema['required'])-set(args):raise ToolArgumentsError('缺少参数：'+str(sorted(set(schema['required'])-set(args))))
    def check(value,spec,key):
        types=spec.get('type');types=[types] if isinstance(types,str) else types
        checks={'string':isinstance(value,str),'integer':isinstance(value,int) and not isinstance(value,bool),
                'boolean':isinstance(value,bool),'array':isinstance(value,list),'object':isinstance(value,dict),'null':value is None}
        if types and not any(checks[t] for t in types):raise ToolArgumentsError(key+'参数类型错误')
        if 'enum' in spec and value not in spec['enum']:raise ToolArgumentsError(key+'允许取值：'+str(spec['enum']))
        if isinstance(value,int) and not isinstance(value,bool) and (value<spec.get('minimum',value) or value>spec.get('maximum',value)):raise ToolArgumentsError(key+'超出允许范围')
        if isinstance(value,list):
            for entry in value:check(entry,spec['items'],key)
        if isinstance(value,dict) and isinstance(spec.get('additionalProperties'),dict):
            for entry in value.values():check(entry,spec['additionalProperties'],key)
        if isinstance(value,dict) and 'properties' in spec:
            if set(spec.get('required',[]))-set(value):raise ToolArgumentsError(key+'缺少字段')
            if spec.get('additionalProperties') is False and set(value)-set(spec['properties']):raise ToolArgumentsError(key+'有未知字段')
            for name,entry in value.items():
                if name in spec['properties']:check(entry,spec['properties'][name],key+'.'+name)
    for key,value in args.items():check(value,props[key],key)
    return args

def bounded(value,limit=50000):
    text=json.dumps(value,ensure_ascii=False,default=str)
    if len(text)<=limit:return text
    return json.dumps({'truncated':True,'preview':text[:limit],
        'note':'工具结果超过上下文预算，请用read_input/read_result/query_result按需取下一页，不能将截断当作文件不存在。'},ensure_ascii=False)
