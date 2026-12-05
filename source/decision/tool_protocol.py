"""Strict recovery of complete provider DSML calls; never parse user data.

Only the current assistant response is accepted. The caller routes recovered
calls through the same schema and permission checks as native tool calls.
Malformed, quoted, mixed or truncated blocks execute nothing.
"""
import json,re,uuid

class ProtocolError(ValueError):pass

MARK=r'(?:｜DSML｜|\|DSML\|)\s*'
TAG=re.compile(r'<\s*/?\s*'+MARK)
ROOT=re.compile(r'<\s*'+MARK+r'(tool_calls|function_calls)\s*>')
INVOKE=re.compile(r'<\s*'+MARK+r'invoke\s+name="([A-Za-z_][A-Za-z0-9_]*)"\s*>')
PARAMETER=re.compile(r'<\s*'+MARK+r'parameter\s+([^>]+)>')
ATTR=re.compile(r'([A-Za-z_]+)="([^"]*)"')

def looks_like_call(text):return isinstance(text,str) and bool(TAG.search(text))

def _json(text):
    def invalid(value):raise ProtocolError('工具参数不能包含非有限JSON数值：'+value)
    def pairs(values):
        result={}
        for key,value in values:
            if key in result:raise ProtocolError('JSON工具参数名重复：'+key)
            result[key]=value
        return result
    try:return json.loads(text,parse_constant=invalid,object_pairs_hook=pairs)
    except (ValueError,TypeError) as error:raise ProtocolError('工具参数不是完整JSON') from error

def parse_dsml(text):
    if not looks_like_call(text):return None
    if len(text)>512*1024:raise ProtocolError('DSML响应超过读取上限')
    body=text.strip();opening=ROOT.match(body)
    if not opening:raise ProtocolError('工具标记前有额外内容或缺少完整根节点')
    root_close=re.compile(r'</\s*'+MARK+opening.group(1)+r'\s*>')
    close=root_close.search(body,opening.end())
    if not close or body[close.end():].strip():raise ProtocolError('DSML根节点未闭合或含额外内容')
    data=body[opening.end():close.start()];position=0;calls=[]
    invoke_close=re.compile(r'</\s*'+MARK+r'invoke\s*>')
    parameter_close=re.compile(r'</\s*'+MARK+r'parameter\s*>')
    while position<len(data):
        if not data[position:].strip():break
        position+=len(data[position:])-len(data[position:].lstrip())
        invocation=INVOKE.match(data,position)
        if not invocation:raise ProtocolError('DSML包含无效调用节点；整批未执行')
        ending=invoke_close.search(data,invocation.end())
        if not ending:raise ProtocolError('DSML调用未闭合；整批未执行')
        value=data[invocation.end():ending.start()];name=invocation.group(1);args={}
        if value.lstrip().startswith('{'):
            args=_json(value)
            if not isinstance(args,dict):raise ProtocolError('工具参数必须是对象')
        else:
            index=0
            while index<len(value):
                if not value[index:].strip():break
                index+=len(value[index:])-len(value[index:].lstrip())
                parameter=PARAMETER.match(value,index)
                if not parameter:raise ProtocolError('DSML参数节点无效；整批未执行')
                attributes={};tail=parameter.group(1);cursor=0
                for attribute in ATTR.finditer(tail):
                    if tail[cursor:attribute.start()].strip() or attribute.group(1) in attributes:raise ProtocolError('DSML参数属性重复或无效')
                    attributes[attribute.group(1)]=attribute.group(2);cursor=attribute.end()
                if tail[cursor:].strip() or set(attributes)!={'name','string'} or attributes['string'] not in ('true','false'):raise ProtocolError('DSML参数属性不完整')
                finish=parameter_close.search(value,parameter.end())
                if not finish:raise ProtocolError('DSML参数未闭合')
                raw=value[parameter.end():finish.start()]
                if TAG.search(raw):raise ProtocolError('DSML字符串内含嵌套工具标记，请改用JSON调用；整批未执行')
                key=attributes['name']
                if not key or key in args:raise ProtocolError('DSML参数名为空或重复')
                args[key]=raw if attributes['string']=='true' else _json(raw)
                index=finish.end()
        from decision.agent_tools import SPECS,normalize,validate
        if name not in SPECS:raise ProtocolError('未知工具：'+name+'；整批未执行')
        if len(calls)>=20:raise ProtocolError('DSML单批超过20个调用；整批未执行')
        try:args=normalize(name,args);validate(name,args)
        except (ValueError,TypeError,KeyError) as error:raise ProtocolError('工具 '+name+' 参数校验失败：'+str(error)) from error
        calls.append({'id':'dsml_'+uuid.uuid4().hex,'type':'function','function':{'name':name,'arguments':json.dumps(args,ensure_ascii=False)}})
        position=ending.end()
    if not calls:raise ProtocolError('DSML没有完整调用')
    return calls
