"""Conservative execution expectations, never a canned-answer router.

The model still selects tools and interprets arbitrary language. These checks
only prevent an explicit run request from being reported complete after audit.
"""
import re

def permission_text(text):
    """Resolve answered procedural questions without dropping explicit restrictions.

    Only an actual follow-up answer with concrete task details advances the
    method question. Hypotheticals, new questions and prohibitions stay intact.
    The complete conversation remains stored as the task's original request.
    """
    text = str(text)
    marker = '\n\n用户补充信息：'
    if marker not in text:
        return text
    original, reply = text.rsplit(marker, 1)
    if (re.search(r'假设|假如|如果(?:我|用户)|只(?:问|想知道|了解)|仅(?:问|了解)', original)
            or re.search(r'如何|怎么|怎样|是否|能否|[？?]', reply)
            or not re.search(r'批次|性状|材料类型|基因型|年份|地点|辅助|并入|确认|执行|开始|继续|train|test|pred', reply, re.I)):
        return text
    parts = re.split(r'([，,。；;\n？！?!])', original)
    for n in range(0, len(parts), 2):
        clause = parts[n]
        if re.search(r'不要|先不|暂不|不许|禁止|只读|仅|不允许|未经|确认后|先确认', clause):
            continue
        parts[n] = re.sub(r'(?:应该|需要|请问)?(?:如何|怎么|怎样).{0,18}(?:操作|配置|运行|安装|登记|做|办)', '', clause)
    resolved = ''.join(parts)
    if resolved == original or not re.search(r'上传|登记|注册|追加|补充|绑定|分析|预测|训练|运行|执行', original):
        return text
    return '请继续原任务。' + resolved + marker + reply


def without_negated_actions(text):
    """Remove negative action clauses, including coordinated verb lists."""
    pieces=re.split(r'([，,。；;\n？！?!]|(?:但是|但|然后)(?:请)?)',str(text))
    for i,p in enumerate(pieces):
        match=re.search(r'(?:不要|暂不|先不|不必|不用|无需|不需要|不允许|禁止|不)(?:再|重新|重复)?(?:启动|运行|执行|提交|训练|预测|分析|登记|注册|标注|追加|绑定|重训)',p)
        if match:pieces[i]=p[:match.start()]
    return ''.join(pieces)


def inspection_only(text):
    active=without_negated_actions(text)
    return bool(re.search(r'(?:只|仅)(?:做)?(?:检查|核对|查看|读取|检索)',active) and not re.search(r'(?:登记|注册|追加|绑定|保存|修改|生成|绘制|运行|执行|提交|训练|预测)(?!集|批次|材料|数据|值|文件|结果)',active.replace('训练数据','材料').replace('预测数据','材料')))


def _analysis_denied(text):
    for clause in re.split(r'[，,。；;\n]+',str(text)):
        if re.search(r'(?:不要|暂不|先不|不必|不用|无需|不需要|禁止|不允许|不)(?:再|重新)?(?:启动|运行|执行|提交)(?:模型)?(?:训练|预测|分析|计算)',clause):return True
        if re.search(r'(?:不要|暂不|先不|不必|不用|无需|不需要|禁止|不允许|不)(?:登记|注册|标注)(?:或|和|及|与|、|以及)(?:运行|执行|提交|启动)?(?:分析|计算|训练|预测)',clause):return True
    return bool(re.search(r'(?:不要|暂不|先不|不必|不用|不需要)(?:再)?(?:启动|运行|执行|提交|训练|预测)(?:任何|后台|完整)?(?:的)?(?:分析|预测|训练|计算|任务|流程|模型)?(?:了|吧|哦|哈|啊)?(?=[，,。；;\n？！?!]|$)',text))

def allows_replace(text,batch=None,catalog=(),kind=None):
    from decision.agent_contract import aliases
    names=aliases(catalog)
    clauses=re.split(r'[，,。；;\n]',str(text))
    for p in clauses:
        if not re.search(r'替换|覆盖|更正|改用|切换.*情景|replace',p,re.I):continue
        if re.search(r'不要|不许|禁止|先不|暂不|不能|不(?:需要|必|用|应|允许)?(?:替换|覆盖|更正|改用)|是否|如何|怎么|吗[？?]?$|[？?]',p):continue
        mentioned={ident for name,ident in names.items() if re.search(r'(?<![A-Za-z0-9_])'+re.escape(name)+r'(?![A-Za-z0-9_])',p)}
        if mentioned and names.get(batch,batch) not in mentioned:continue
        if kind in ('weather','historical_scenario') and re.search(r'表型|辅助',p) and not re.search(r'天气|环境|情景',p):continue
        if kind=='auxiliary' and re.search(r'天气|环境',p) and not re.search(r'表型|辅助',p):continue
        return True
    return False

def resumes_analysis(text):
    return bool(re.fullmatch(
        r'(?:好的?[，,]?|请)?(?:根据已有数据|按(?:照)?(?:刚才|上次|之前)的?(?:分析)?方案)?'
        r'(?:继续(?:执行|分析|运行)?|开始吧|进行完整分析|运行完整分析|执行完整分析)[。！!]*',
        str(text).strip()))


def recompute_requested(text):
    """A new computation is distinct from retrying the same request."""
    clauses = re.split(r'[，,。；;\n]+', str(text))
    for clause in clauses:
        if re.search(r'不要|先不|暂不|不用|无需|不必|如何|怎么|是否|能否|假设|假如|[？?]', clause):
            continue
        if re.search(r'(?:重新运行|重新计算|重跑|新建(?:一次|一个)?(?:分析|运行|计算)|再次运行|再跑一次|独立重算)', clause):
            return True
    return False


def analysis_work_requested(text):
    """An active/conditional workflow is not a request for an old source file."""
    text=str(text)
    if _analysis_denied(text) or re.search(r'假设|假如|如果(?:我|用户)|只(?:问|解释|说明)|仅(?:问|解释|说明)',text):
        return False
    text=without_negated_actions(text)
    clauses=re.split(r'[，,。；;\n]+|(?=并(?:请|把|将|重新|再次|继续|开始|执行|运行|训练|预测|提供|交付|返回|给|导出)|然后|接着)',text)
    for clause in clauses:
        clause=re.split(r'(?:并(?:且)?|然后|同时|后)(?:请)?(?:提供|返回|交付|给我|发给|下载|导出)',clause)[0]
        if re.search(r'如何|怎么|怎样|能否|是否|会怎样|[？?]',clause):
            continue
        if re.search(r'(?:不要|先不|暂不|不用|无需|不必|不再).{0,4}(?:运行|执行|训练|预测|分析)',clause):
            continue
        # A historical source-download clause may mention training many times.
        if re.search(r'脚本|源代码|代码文件',clause) and re.search(r'提供|给我|发我|下载|导出|查看|读取|展示|解释',clause):
            continue
        if re.search(r'(?:启动|执行|运行|提交|开展|完成|继续|进行)(?:一下|一遍|一次|本次|完整|整个|原来|之前|的|\s)*分析',clause):
            return True
        if re.search(r'(?:启动|执行|运行|提交|开展|完成|继续|重跑|重新|进行).{0,40}(?:预测|训练|基因组|完整分析|九阶段|GWAS|PCA)',clause,re.I):
            return True
        if re.search(r'(?:请|帮我|直接|现在|然后|接着|则|再)\s*(?:先|继续)?\s*(?:预测|训练)',clause):
            return True
    return False


def derived_report_requested(text):
    """An explicit report from existing outputs is a bounded new code artifact."""
    for clause in re.split(r'[，,。；;\n]+',str(text)):
        if re.search(r'如何|怎么|怎样|假设|假如|如果|不要|禁止|暂不|先不|只问|[？?]',clause):continue
        if (re.search(r'已有|现有|完成的|当前.*结果',clause) and re.search(r'基因|通路|富集|模型解释',clause)
            and re.search(r'(?:请|帮我|直接|现在|并).{0,60}(?:生成|导出|另存|保存).{0,35}(?:报告|摘要|文件)',clause)):
            return True
    return False


def active_output_requested(text):
    text=str(text)
    for clause in re.split(r'[，,。；;\n]+|(?=并(?:提供|交付|返回))',text):
        if re.search(r'如何|怎么|怎样|假设|假如|[？?]',clause):continue
        if re.search(r'(?:不要|先不|暂不|不用|不必|无需).{0,4}(?:运行|执行|生成|绘制|评价|评估)',clause):continue
        if re.search(r'脚本|源代码|代码文件',clause) and re.search(r'提供|给我|发我|下载|查看|展示|解释',clause):continue
        if re.search(r'(?:请|帮我|直接|实际|再|先|则|继续|完成|进行|开始).{0,22}(?:评价|评估|绘图|画图|绘制|生成图|统计检验|计算相关|运行.{0,8}脚本|执行.{0,8}脚本)',clause):return True
    return False


def requested(text):
    text=str(text)
    if _analysis_denied(text):return False
    text=without_negated_actions(text)
    if analysis_work_requested(text):return True
    if resumes_analysis(text) and ("分析" in text or "方案" in text):return True
    from decision.task_scope import PATTERNS, NINE_STAGES
    if re.search(r'(?:只|仅|单独)?(?:运行|执行|开始|run|execute)\s*.{0,12}(?:基因型|表型|环境|天气|GWAS|PCA|遗传力|预测|genotype|phenotype|heritability)',text,re.I) and any(re.search(p,text,re.I) for p in PATTERNS):
        if not re.search(r'只(?:解释|说明)|仅(?:解释|说明)|如何|怎么|怎样|假设|假如|如果|原理|方法是什么',text) and not _analysis_denied(text):return True
    if re.search(r'假设|假如|如果(?:我|用户).{0,10}(?:让|想|要)|会怎样|会发生什么',text):return False
    clauses=re.split(r'[，,。；;\n]+|(?=然后|接着|再(?:运行|提交|预测|执行|开始))',text)
    for clause in clauses:
        clause=re.sub(r'(?:训练|预测|测试|验证)(?:集|批次|数据|样本|材料|标签)','材料集',clause)
        if re.search(r'(?:不要|暂不|先不|不必|不用|不再|不需要|不)(?:启动|运行|执行|提交|训练|预测)|只(?:解释|说明|核对)|仅(?:解释|说明|核对)',clause):continue
        interrogative=bool(re.search(r'如何|怎么|怎样|能否|是否|能不能|可不可以|吗[？?]?$|[？?]$',clause))
        conditional=bool(re.search(r'(?:没问题|通过|具备|可以|可用|就绪).{0,8}(?:就|直接|再).{0,6}(?:运行|执行|提交|开始|预测)',clause))
        action=bool(re.search(rf'(?:运行|执行|启动|提交|开始|进行)\s*完整(?:的)?\s*{NINE_STAGES}\s*(?:的)?\s*(?:分析|流程)',clause)
                    or re.search(r'(?:运行|执行|启动|提交|开始|进行|跑)(?:一下|一遍|一次|后台|完整|整个|全部|这些|本次|的|\s)*(?:计算|分析|基因组预测|预测|训练|任务|流程)',clause)
                    or re.search(r'(?:运行|执行|跑).{0,8}(?:全部模型|所有模型|GXE|RKHS|FULL|DOM|GP|GD|GE|G)(?:模型|策略|\b)',clause,re.I)
                    or re.search(r'(?:帮我|请|直接|现在).{0,30}(?:预测|训练)',clause)
                    or re.search(r'(?:使用|利用|用).{0,150}(?:训练|预测).{0,150}(?:生成|输出|给出).{0,15}(?:报告|结果|推荐)',clause)
                    or re.search(r'\b(?:run|execute|launch|submit)\b.{0,35}\b(?:analysis|prediction|training|pipeline|job)\b',clause,re.I))
        if re.search(r"(?:不要|暂不|先不|不必|不用|不需要)进行",clause):continue
        if action and (not interrogative or conditional):return True
    return False

REGISTRATION_TOOLS = {'register', 'label_dataset', 'apply_dataset_manifest', 'supplement_batch'}


def reuses_registration(text):
    return bool(re.search(r'(?:复用|沿用|重用).{0,10}登记|(?:使用|用|基于).{0,8}(?:已登记|已注册)|(?:已登记|已注册)的?(?:训练|批次|数据)|reuse.{0,20}register', text, re.I))


def denied_tools(text):
    """Enforce explicit negative instructions independently of model planning."""
    denied=set();text=str(text)
    if _code_denied(text):denied.update(('run_code','fetch_data','prepare_environment'))
    if (_analysis_denied(text)
        or re.search(r'(?:不|不要|不用|无需|不必|不需要)(?:再|重新|重复)?(?:训练|重训)(?:模型)?|(?:不|不要|不用|无需)(?:再|重新)?(?:运行|执行)(?:模型|流水线)',text)
        or re.search(r'\b(?:do not|don\x27t|never)\s+(?:retrain|train|rerun\s+(?:the\s+)?(?:model|pipeline))\b',text,re.I)):
        denied.update(('analyze','resume_analysis'))
    if (re.search(r'(?:不要|暂不|先不|不必|不用|不)(?:再)?(?:登记|修改|追加|绑定)(?:数据|批次|文件|附件)?(?=[，,。；;\n/]|$)',text)
        or re.search(r'(?:不|不要|不用|无需)(?:再|重新)?(?:修改|改动|改)(?:登记|批次|原始数据)',text)):
        denied.update(('register','label_dataset','apply_dataset_manifest','supplement_batch'))
    if not requested(text) and re.search(r'只(?:核对|检查|查看|解释|说明)|仅(?:核对|检查|查看|解释|说明)',text):
        denied.update(('analyze','register','label_dataset','apply_dataset_manifest','supplement_batch','revise_decision_report'))
        if not code_requested(text):denied.update(('run_code','fetch_data','cancel_code'))
    return denied

def arguments(text,tags):
    from decision.task_scope import complete_requested
    result={'request':text,'workflow_scope':'complete' if complete_requested(text) else 'fast'}
    mentioned=[r for r in tags if r.get('display_batch',r['batch']) in text or r['batch'] in text]
    trains=[r['batch'] for r in mentioned if r['dataset_role']=='train']
    predictions=[r['batch'] for r in mentioned if r['dataset_role']!='train']
    if len(trains)==1:result['train']=trains[0]
    if predictions:result['predictions']=predictions
    traits=list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*_[0-9]+(?![A-Za-z0-9_])',text)))
    if traits:result['traits']=traits
    from decision.task_scope import infer
    result.update(infer(text))
    return result


def _code_denied(text):
    """A ban on training is not a ban on making derived figures/tables."""
    if re.search(r'\b(?:do not|don\x27t|never)\s+(?:actually\s+)?(?:run|execute)\s+(?:(?:any|the|this)\s+)?(?:code|script)|\bonly\s+(?:provide|write|show)\s+(?:the\s+)?(?:code|script)',text,re.I):return True
    if re.search(r'只(?:给|写|提供|展示).{0,8}(?:代码|脚本)(?!运行|执行)',text):return True
    return bool(re.search(
        r'(?:不要|暂不|先不|不用|不必|无需|不需要|禁止|不允许|不)(?:再|实际|真正)?(?:运行|执行)'
        r'(?:(?:任何|这些|这个|该|编写的|生成的)?(?:R|Python)?(?:代码|脚本)|(?=[，,。；;\n？！?!]|$))',text,re.I))


def script_repair_requested(text):
    text = str(text)
    if _code_denied(text) or re.search(r'如何|怎么|为什么|是否|只解释|仅解释|不要修复|暂不修复', text):
        return False
    return bool(re.search(r'(?:修复|修正|修好|修一下|修正后重跑)[^，。；\n]{0,18}(?:失败|报错|错误)[^，。；\n]{0,12}(?:脚本|代码)|(?:修复|修正)[^，。；\n]{0,12}(?:脚本|代码)[^，。；\n]{0,8}(?:错误|报错)', text))


def code_requested(text):
    """Recognize requested artifacts/actions, not the presence of '解释'.

    The LLM still chooses code and tools. This guard scopes explicit user
    restrictions independently so 'do not retrain; plot and explain' works.
    """
    text=str(text)
    if source_requested(text):return False
    if _code_denied(text):return False
    if script_repair_requested(text) or derived_report_requested(text):return True
    if active_output_requested(text):return True
    if re.search(r'假设|假如|如果(?:我|用户).{0,12}(?:让|想|要)',text):return False
    clauses=re.split(r'[，,。；;\n？！?!]+',text)
    for clause in clauses:
        if re.search(r'(?:不要|先不|暂不|不用|无需|不必|不需要|禁止|不).{0,4}(?:画|绘图|制图|绘制|生成|输出|运行|执行)',clause):continue
        direct=bool(re.search(r'(?:请|帮我|替我|麻烦|直接|实际|现在|开始).{0,32}(?:绘图|制图|作图|画|绘制|生成|输出|运行|执行|计算|统计|整理)',clause))
        if re.search(r'如何|怎么|怎样|原理|方法|是否可行|有什么用|需要哪些',clause) and not direct:continue
        artifact=bool(re.search(r'绘图|制图|作图|画图|(?:画|绘制|生成|重绘|输出|导出).{0,20}(?:图|柱形|柱状|热图|散点|表格|数据表|统计表|差异表)|(?:生成|输出|导出).{0,12}\b(?:PNG|PDF|SVG|CSV|TSV|XLSX)\b',clause,re.I))
        script=bool(re.search(r'(?:运行|执行).{0,12}(?:(?:R|Python|自定义|绘图|统计)\s*)?(?:脚本|代码)',clause,re.I))
        statistics=bool(re.search(r'(?:帮我|请|直接|实际).{0,24}(?:统计检验|计算相关|整理表格|核对.*(?:生成|输出))',clause))
        english=bool(re.search(r'\b(?:please\s+)?(?:plot|draw|render|replot)\b|\b(?:run|execute)\b.{0,15}\b(?:script|code)\b',clause,re.I))
        if re.search(r'\b(?:how|why)\b',clause,re.I) and not re.search(r'\b(?:please|actually)\b',clause,re.I):english=False
        if artifact or script or statistics or english:return True
    return False


def environment_requested(text):
    text=str(text)
    if re.search(r'如何|怎么|怎样|原理|不要安装|不安装|只解释|仅解释',text):return False
    if re.search(r'(?:编写|生成|绘制|执行|运行).{0,16}(?:脚本|图表|柱状图|图片)|(?:然后|同时).{0,15}(?:绘图|画图|分析)',text):return False
    return bool(re.search(r'(?:请|帮我|直接|需要|开始|可以|能否|麻烦|please)?.{0,12}(?:安装|准备|创建|构建).{0,20}(?:环境|依赖|软件包|包|conda|pip)|(?:安装|install)\s+[A-Za-z][A-Za-z0-9_.-]*',text,re.I))


def policy(text):
    """One auditable permission decision shared by conversation and resume."""
    from decision.chat_turn_intent import is_question,supplement_request
    from decision.dialogue_context import operation_text
    text=operation_text(permission_text(text));source=source_requested(text);analysis=False if source else requested(text);code=code_requested(text);env=environment_requested(text)
    if script_repair_requested(text) and not analysis_work_requested(text):analysis=False
    if env:code=False
    if code and not analysis_work_requested(text) and re.search(r'已有|已经|刚才|上次|完成的|现有',text) and not re.search(r'(?:重新|启动|运行|执行|训练).{0,8}(?:模型|基因组预测|流水线|完整分析)',text):analysis=False
    from decision.parent_validation_intent import goal as parent_goal
    parent_validation=parent_goal(text) and not is_question(text) and not source
    if parent_validation:
        analysis=False;code=False
    discussion=is_question(text) or bool(re.search(r'了解|讨论|聊聊|介绍|解释|建议',text))
    from decision.coordinate_declarations import parse as coordinate_statement
    explicit=coordinate_statement(text) is not None or env or analysis or bool(re.search(r'^(?:请|帮我|麻烦|现在就|直接|开始|重新|我想).{0,24}(?:运行|执行|提交|登记|训练)',text)) and not re.search(r'如何|怎么|哪些|是否|能否',text)
    readonly=bool(source or inspection_only(text) or discussion and not explicit and not supplement_request(text) and not code)
    forbidden=denied_tools(text)
    if analysis:
        # Data registration remains a separate, explicitly named action.
        if not re.search(r'(?:^|[，,。；;\n])\s*(?:请|先|并|然后)?(?:重新|补)?(?:登记|注册|标注|追加|补充|绑定)\s*', text):
            forbidden.update(REGISTRATION_TOOLS)
        if reuses_registration(text):
            forbidden.update(REGISTRATION_TOOLS)
    if re.search(r'不要安装|不安装|禁止安装|do not install',text,re.I):forbidden.add('prepare_environment')
    if readonly and not env:forbidden.update(('prepare_environment','cancel_environment'))
    if code and not analysis:forbidden.update(('analyze','resume_analysis'))
    result={'analysis_requested':analysis,'code_requested':code,'source_requested':source,'environment_requested':env,'read_only':readonly,
            'denied_tools':sorted(forbidden),
            'reason':'索要已保存的原脚本，只读交付文件，无需重新执行' if source else '明确要求生成图表/统计产物并执行，解释结果不改变执行授权' if code else '本轮询问方法/条件，仅允许读取' if readonly else '按本轮明确目标选择工具；显式禁止项单独约束'}
    if readonly and re.search(r'基因|SNP|富集|通路|模型解释',text,re.I):
        result['reason']='本轮解读已有结果；可以读取运行文件和已配置参考资源，不代表服务器文件权限不足。未请求重训或修改原始输入。'
    return result



def source_requested(text):
    """An existing source-file request is retrieval, not execution consent."""
    text=str(text)
    if script_repair_requested(text) or analysis_work_requested(text) or active_output_requested(text) or derived_report_requested(text):return False
    if re.search(r'(?:重新|再次|再一次|再|修改后|改完后)(?:运行|执行|绘图)|(?:同时|并且|然后|并)(?:请)?(?:运行|执行|绘图)',text):return False
    chinese=(re.search(r'脚本|源代码|代码文件',text)
             and re.search(r'提供|给我|发我|发给|下载|导出|获取|分享|展示|查看',text)
             and re.search(r'你生成的|生成的|刚才|刚刚|之前|上次|本次|本轮|现有|原始|原脚本|源代码|已保存|已经|运行过|运行时|运行的|执行过|执行的',text))
    english=(re.search(r'\b(?:script|source code|code file)\b',text,re.I)
             and re.search(r'\b(?:provide|download|export|show|give|send|get)\b',text,re.I)
             and re.search(r'\b(?:used|ran|executed|generated|previous|last|original|source)\b',text,re.I))
    return bool(chinese or english)
