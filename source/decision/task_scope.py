"""One stage contract shared by intent, planning, preflight and receipts."""
import re
from pipeline.workflow import STAGE_ORDER, resolve_stages

PATTERNS=(r'基因型质控|基因型质量控制|genotype\s+qc',r'基因型统计|genotype\s+statistics',
          r'群体结构|群体分析|(?<![A-Za-z0-9_])PCA(?![A-Za-z0-9_])|population\s+(?:structure|pca)',
          r'表型质控|表型质量控制|phenotype\s+qc',r'环境质控|天气质控|环境分析|environment\s+qc',
          r'遗传力|heritability',r'(?<![A-Za-z0-9_])GWAS(?![A-Za-z0-9_])|全基因组关联|关联分析',
          r'基因组预测|模型预测|基因组选择|genomic\s+prediction|\bpredict(?:ion)?\b|(?<!不)预测',
          r'决策报告|智能决策|decision\s+report')
NINE_STAGES = r'(?:九|9)\s*(?:个)?阶段'
COMPLETE = rf'完整(?:的)?\s*(?:{NINE_STAGES}\s*(?:的)?\s*)?(?:分析|流程)|全流程|complete\s+(?:analysis|pipeline)'

def complete_requested(text):
    return bool(re.search(COMPLETE, text, re.I))

NEG=r'(?:不要|不做|不需要|无需|跳过|不运行|不执行|不进行|不训练|without|skip|exclude|do\s+not)'

def stages(value):
    if not isinstance(value,list) or any(s not in STAGE_ORDER for s in value) or len(set(value))!=len(value):
        raise ValueError('阶段必须为不重复的九阶段名称列表')
    return list(value)

def infer(text):
    text=str(text);requested=[];excluded=[]
    for clause in re.split(r'[，,。；;\n]+|(?=但|然后|接着)',text):
        negative=bool(re.search(NEG,clause,re.I))
        for stage,pattern in zip(STAGE_ORDER,PATTERNS):
            if re.search(pattern,clause,re.I):
                (excluded if negative else requested).append(stage)
    match=re.search(r'(?:从|from\s+)\s*(0?[1-9])(?:[._、\s][^\n]{0,24}?)?(?:到|至|to\s+)\s*(0?[1-9])',text,re.I)
    if match:
        a,b=map(int,match.groups())
        if a>b:raise ValueError('起始阶段不能晚于结束阶段')
        requested=list(STAGE_ORDER[a-1:b])
    # Explicit stages narrow a task only for an action/range, not a mention in QA.
    narrow=bool(match or re.search(r'只|仅|单独|only|仅需|阶段',text,re.I) or re.search(r'运行|执行|开始|先做|run|execute',text,re.I)) and not complete_requested(text)
    result={}
    if match:
        result['requested_stages'] = requested
    elif re.search(rf'完整(?:的)?\s*{NINE_STAGES}', text) and complete_requested(text):
        result['requested_stages'] = [stage for stage in STAGE_ORDER if stage not in excluded]
    elif requested and narrow:result['requested_stages']=list(dict.fromkeys(requested))
    if excluded:result['excluded_stages']=list(dict.fromkeys(excluded))
    return result

def resolve(requested,excluded=()):
    requested=stages(requested);excluded=stages(list(excluded))
    resolved=resolve_stages(requested)
    conflict=set(resolved)&set(excluded)
    if conflict:raise ValueError('目标依赖用户明确排除的阶段：'+', '.join(sorted(conflict))+'；未扩大执行范围')
    return resolved

def prediction_needed(args):
    selected=args.get('requested_stages')
    return not selected or any(s in selected for s in ('08_prediction','09_decision_report'))

def trait_needed(args):
    selected=args.get('requested_stages')
    return not selected or bool(set(selected)&{'06_heritability','07_gwas','08_prediction','09_decision_report'})

def weather_needed(args):
    selected=args.get('requested_stages')
    if selected and not set(selected)&{'05_environment_qc','08_prediction','09_decision_report'}:return False
    models=args.get('models')
    return not models or bool(set(models)&{'GE','GXE','FULL'})

def input_requirements(selected):
    selected=set(selected)
    return {'genotype':bool(selected&set(STAGE_ORDER)-{'04_phenotype_qc','05_environment_qc','09_decision_report'}),
            'phenotype':bool(selected&{'04_phenotype_qc','06_heritability','07_gwas','08_prediction'}),
            'weather':bool(selected&{'05_environment_qc','08_prediction'})}
