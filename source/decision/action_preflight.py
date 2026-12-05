"""Read-only operation contract/policy inspection using the execution gateway."""
from decision.action_registry import REGISTRY


def check(base,state,args):
    name=args['operation']; values=args.get('arguments') or {}
    if name not in REGISTRY:
        return {'operation':name,'decision':'unsupported','executed':False,'reason':'当前版本未接入此操作，不能靠重复授权增加服务能力'}
    from decision.agent_tools import normalize,validate,SPECS,ToolArgumentsError
    values=normalize(name,values)
    missing=sorted(set(SPECS[name]['required'])-set(values))
    try:validate(name,values)
    except ToolArgumentsError as error:
        return {'operation':name,'decision':'needs_parameters','executed':False,
                'missing_fields':missing,'reason':str(error),'schema':SPECS[name]}
    question=state.get('_active_user_request')
    if not isinstance(question,str) or not question.strip():
        return {'operation':name,'decision':'needs_goal','executed':False,'reason':'没有当前用户目标，请说明要完成的任务'}
    from decision.action_permissions import decision
    from decision.execution_intent import policy
    intent=policy(question)
    result=decision(base,state,question,name,values,read_only=intent['read_only'],denied=intent['denied_tools'])
    return {'operation':name,'title':REGISTRY[name]['title'],'scope':REGISTRY[name]['scope'],
            **result,'executed':False,
            'note':'只检查参数与对话授权，尚未读取输入或验证数据/执行器是否就绪；allow不表示执行成功'}
