"""One operation-level permission decision for tools, consent and session scopes."""
import re
from decision.execution_intent import permission_text, denied_tools, source_requested


def within_constraints(question, name, args):
    from decision.dialogue_context import operation_text
    text = operation_text(permission_text(question))
    if name in ('trash_run','restore_run','rename_run','unlink_run','relink_run'):
        from decision.chat_turn_intent import is_question
        if is_question(text) or re.search(r'功能|入口|实现|修复|假设|假如',text):return False
        pattern={'trash_run':r'删除|移入.{0,12}回收站','restore_run':r'恢复|还原','rename_run':r'命名|起名|改名|重命名',
                 'unlink_run':r'移除.{0,12}关联|取消.{0,12}关联','relink_run':r'恢复.{0,12}关联'}[name]
        if not re.search(pattern,text):return False
        if re.search(r'(?:不要|暂不|先不|禁止)[^，,。；;\n]{0,4}(?:'+pattern+')',text):return False
    if name=='compare_parent_recommendations':
        from decision.parent_validation_intent import truth_only
        if truth_only(text) and args.get('mode','compare')!='truth_only':return False
    if name=='declare_coordinates':
        from decision.coordinate_declarations import validate_request, claimed_version
        if not (validate_request(text,args) or claimed_version(text,args)):return False
    if name in ('analyze','resume_analysis','evaluate_predictions') and re.search(r'只保存|仅保存|暂不分析|先不分析|不要分析|不进行分析',text):
        return False
    if re.search(r'假设|假如|如果(?:我|用户)|(?:如何|怎么|怎样).{0,16}(?:操作|配置|运行|安装|登记)',text):
        return False
    if name in denied_tools(text) or source_requested(text):
        return False
    if re.search(r'只读|(?:只|仅)(?:问|想知道|介绍|解释|看)|禁止执行|不许|先不要执行|先别执行|不(?:改|修改)任何|不要写入|禁止写入', text):
        return False
    if '\n\n用户补充信息：' in text and re.search(r'如何|怎么|怎样|是否|能否|[？?]', text.rsplit('\n\n用户补充信息：',1)[1]):
        return False
    if name in ('attach_data','merge_data') and re.search(r'(?:不要|禁止|不许|先不|暂不).{0,6}(?:保存|追加|绑定|标注|合并|增加)', text):
        return False
    if name in ('register','label_dataset','supplement_batch') and re.search(r'(?:不要|禁止|不许|不允许|无需|不必|先不|暂不|不想).{0,8}(?:登记|标注|补充|修改|追加|绑定)',text):
        return False
    if name == 'supplement_batch' and args.get('replace'):
        return False
    return True


def can_propose(question, name, args):
    if name=='select_run':return True
    from decision.chat_followup import ACTIONS
    return name in ACTIONS and within_constraints(question,name,args)


def decision(base, state, question, name, args, *, read_only=False, denied=()):
    from decision.agent_tools import WRITES
    if name not in WRITES or name == 'supplement_batch' and args.get('preview'):
        return {'decision':'allow','reason':'只读查询或预览'}
    # Restrictions are independent of the model's plan and session toggles.
    if not within_constraints(question,name,args) or name in denied and name not in ('prepare_environment','cancel_environment'):
        from decision.action_registry import REGISTRY
        return {'decision':'deny','reason':'当前目标或明确限制未允许这项操作；这不是服务器账户权限错误',
                'capability_available':name in REGISTRY,'policy_code':'TURN_SCOPE_RESTRICTION',
                'next_step':'保留已完成步骤，说明冲突的目标或参数；不要反复要求用户开放服务器权限'}
    if name == 'declare_coordinates':
        from decision.coordinate_declarations import validate_request
        if not validate_request(question,args):
            return {'decision':'confirm','policy_code':'REVIEW_CONCRETE_ACTION','reason':'已收到坐标版本信息，请确认将该版本写入列出的批次；不会转换坐标或启动分析'}
    if name=='generate_breeding_report' and args.get('control_policy',{}).get('bounds'):
        return {'decision':'confirm','policy_code':'REVIEW_CONCRETE_ACTION','reason':'请审阅这组CK、单位和PH/EH上下限，确认后使用固定规则生成联合报告'}
    if not read_only and name not in denied:
        return {'decision':'allow','reason':'当前用户任务已明确要求该操作'}
    from decision.chat_authorization import covers
    if covers(base,state,question,name,args,answered='\n\n用户补充信息：' in question):
        return {'decision':'allow','reason':'已核对当前操作与本会话授权范围'}
    return {'decision':'confirm','reason':'需要确认这个具体操作；可以在对话中允许一次或启用对应会话授权'}
