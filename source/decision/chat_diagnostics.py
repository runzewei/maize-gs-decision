"""Actionable, sanitized failures for chat and API connection surfaces."""
import re

def tool_error(result):
    """Keep the useful sanitized exception and location in chat summaries."""
    info=result.get('diagnostic') or (result.get('script_failure') or {}).get('diagnostic') or {}
    parts=[str(result.get('error') or result.get('blocked') or info.get('message') or '工具未完成')]
    if info.get('technical') and info['technical'] not in parts[0]:parts.append(info['technical'])
    frames=info.get('frames') or (result.get('script_failure') or {}).get('frames') or []
    if frames:
        f=frames[-1];parts.append('位置：'+str(f.get('file'))+':'+str(f.get('line'))+' · '+str(f.get('function')))
    if info.get('next_step'):parts.append('下一步：'+info['next_step'])
    return '\n'.join(parts)

def temporary_dns(error):
    import socket
    from urllib.error import URLError
    cause = error.reason if isinstance(error, URLError) else error
    return isinstance(cause, socket.gaierror) and cause.errno == socket.EAI_AGAIN


def diagnostic(error,stage='operation'):
    raw=str(error);code=getattr(error,'code',None) or getattr(error,'status_code',None)
    if temporary_dns(error):
        return {'code':'DNS_TEMPORARY','message':'部署服务暂时无法解析目标主机名。','technical':'getaddrinfo / EAI_AGAIN',
                'next_step':'在 app 容器内核对目标域名、DNS 和代理。网络恢复后重试聊天；已提交的计算请先到任务面板查看。'}
    if stage=='api' or isinstance(error,TimeoutError) or isinstance(code,int) and code>=400:
        if code==401:why='接口拒绝了身份验证，API Key 可能无效或已失效。';action='重新填写该服务商的 API Key，检查前后空格，再测试连接。'
        elif code==403:why='接口拒绝访问。';action='检查账号是否有该模型权限，以及服务商的地区或访问限制。'
        elif code==404:why='请求地址或模型不存在。';action='核对 Base URL 与模型 ID；使用服务商实际提供的 OpenAI 兼容地址，避免重复拼接 /v1。'
        elif code==429:why='接口触发限流或额度限制。';action='在服务商控制台检查余额与调用配额；如为限流，稍后重试。'
        elif isinstance(code,int) and code>=500:why='模型服务端暂时出错。';action='稍后重试；若持续出现，检查服务商状态或切换可用模型。'
        elif 'timeout' in type(error).__name__.lower() or 'timed out' in raw.lower():why='服务器等待模型接口超时。';action='先在任务→请求设置核对单次接口等待上限与整轮预算；模型排队、生成较慢或服务器链路读取均可能导致超时，不能仅凭此错误认定网络故障。检查实际调用耗时与服务商状态；无需缩短提问或重传数据。'
        else:why='未能完成模型接口验证。';action='核对 Base URL、模型 ID 和 Key，并检查部署服务器网络；请提供异常类型与 HTTP 状态码，不要发送密钥。'
        return {'code':'API_CONNECTION','message':why,'next_step':action,'technical':type(error).__name__+((' / HTTP '+str(code)) if code else '')}
    from decision.input_clarification import InputSelectionRequired
    if isinstance(error, InputSelectionRequired):
        why=raw
        if error.kind=='ambiguous':
            action='在工作区核对同名文件，指定对应的附件 ID。'
            key='ATTACHMENT_AMBIGUOUS'
        else:
            action='核对当前会话显示的文件名或附件 ID；仅在文件确实缺失时重新上传。'
            key='BATCH_SELECTION_REQUIRED' if error.kind=='batch_missing' else 'ATTACHMENT_UNAVAILABLE' if error.kind=='unavailable' else 'ATTACHMENT_NOT_FOUND'
    elif isinstance(error, PermissionError):
        why='执行服务无法读取或写入该步骤需要的位置。'
        action='请提供本轮的诊断编号给部署维护人员核对目录权限。已有输入可以保留；在对话里确认操作无法改变服务器账户的访问权限。'
        key='SERVER_ACCESS_DENIED'
    elif isinstance(error,(AttributeError,TypeError)) or '返回结构错误' in raw:
        why='内部脚本的数据结构不匹配，本轮操作没有完整完成。'
        action='无需重传数据。请查看本轮工具名和脚本诊断；该问题需要修复类型处理，修改提问不能解决。'
        key='SCRIPT_TYPE_ERROR'
    elif '登记回执' in raw:
        why='服务器中的登记回执结构未通过校验，原文件保留。'
        action='根据诊断指出的回执路径和备份核对格式；不需要重传基因型或表型，也不能删除回执后盲目重登记。'
        key='REGISTRATION_RECEIPT_SCHEMA'
    elif '预测批次' in raw and ('列表' in raw or '单字' in raw):
        why='分析调用的预测批次参数格式未通过校验，已登记数据没有丢失。';action='直接说明预测批次名称并重新生成计划，无需重新上传或登记数据。';key='PREDICTION_ARGUMENT'
    elif 'genotype_origin' in raw or 'material_type' in raw or '分析模式或基因型来源无效' in raw:
        why='登记调用混用了材料类型与基因型获得方式，这是参数格式问题，已有文件保留。'
        action='材料类型支持hybrid/inbred/unknown，获得方式支持measured/parent_derived/unknown。不清楚获得方式可以记为unknown继续登记，无需追问单交或双交。'
        key='REGISTRATION_ENUM'
    elif '来源说明中的源坐标版本' in raw:
        why='源坐标版本与目标分析版本不同，不能直接改写版本标签。';action='保留真实源版本登记；如需v5位置注释，先完成跨版本映射及等位基因校验。当前未自动执行坐标转换。';key='ASSEMBLY_MAPPING_REQUIRED'
    elif '坐标版本' in raw or '参考基因组版本须' in raw:
        why='参考版本字段未通过校验。支持 v3、v4、v5，或明确写为 B73 RefGen v3/v4/v5。'
        action='若已确认来源，可回答“参考版本为 v3，依据：填写真实数据来源”；若不确定，可回答“版本暂未知，先不做坐标依赖分析”。'
        key='COORDINATE_VERSION'
    elif '来源依据' in raw:
        why='已声明参考版本，但没有记录版本来源。';action='提供真实的数据说明、比对参考或生成记录；若不确定版本，请回答“版本暂未知”。';key='COORDINATE_EVIDENCE'
    elif '天气' in raw or '气象' in raw:
        why='天气资料与地点、批次或字段尚未匹配。';action='补充缺失地点的天气，或回答“仅用基因型继续”。不需要天气时可以训练仅基因型模型，不能把它解释成环境模型。';key='WEATHER_MAPPING'
    elif '已存在' in raw:
        why='同名批次已经存在，系统没有覆盖原始输入。';action='先说“查看登记状态”；若是另一份数据，请使用新批次名。';key='BATCH_EXISTS'
    elif any(x in raw for x in ('样本','ID','父本','母本','亲本')):
        why='样本或身份字段核对未通过。';action='说“核对所有附件的样本ID和配对关系”，根据差异报告修正列名或身份信息；不会按行号强行拼接。';key='SAMPLE_MAPPING'
    elif isinstance(error,(KeyError,FileNotFoundError)) or '附件' in raw:
        why='当前会话缺少所引用的附件、批次或字段。';action='说“查看登记状态”并核对当前会话附件；只重新提供缺失文件，已成功登记的批次不必重做。';key='MISSING_INPUT'
    else:
        why='当前步骤未完成，已有文件与成功步骤保留。';action='查看工具执行记录；请提供失败步骤和下面的诊断，不要发送 API Key。';key='OPERATION_FAILED'
    safe=re.sub(r'(?i)(bearer\s+|api[_-]?key\s*[:=]\s*)\S+',r'\1[已隐藏]',raw)
    safe=re.sub(r'\bsk-[A-Za-z0-9_-]+','[已隐藏]',safe)[:800]
    item={'code':key,'message':why,'next_step':action,'technical':type(error).__name__+': '+safe}
    if isinstance(error,(AttributeError,TypeError)) or '返回结构错误' in raw:
        import traceback
        from pathlib import Path
        item['frames']=[{'file':Path(f.filename).name,'line':f.lineno,'function':f.name} for f in traceback.extract_tb(error.__traceback__)]
    return item

def explain(error,stage='operation'):
    item=diagnostic(error,stage)
    text=item['message']+'\n\n**你可以这样处理：** '+item['next_step']+'\n\n诊断：`'+item['code']+'` · '+item['technical']
    import traceback
    from pathlib import Path
    frames=traceback.extract_tb(error.__traceback__)
    own=[f for f in frames if '/decision/' in f.filename or Path(f.filename).name=='run.py']
    if own:
        frame=own[-1]
        text+='\n\n出错位置：`'+Path(frame.filename).name+':'+str(frame.lineno)+'` · `'+frame.name+'`'
    return text

def save_failure(base, session_id, error, *, stage='operation', request_id=None):
    """Persist sanitized stack locations, never frame locals or credentials."""
    import datetime,traceback,uuid
    from pathlib import Path
    if not isinstance(session_id,str) or not re.fullmatch(r'[0-9a-f]{32}',session_id):return None
    if not isinstance(request_id, str) or not re.fullmatch(r'[0-9a-f]{32}', request_id):
        request_id = None
    item=diagnostic(error, stage)
    frames=[{'file':Path(f.filename).name,'line':f.lineno,'function':f.name}
            for f in traceback.extract_tb(error.__traceback__)]
    record = {'time': datetime.datetime.now(datetime.timezone.utc).isoformat(),
              'diagnostic': item, 'frames': frames, 'stage': stage,
              'request_id': request_id, 'exception_chain': []}
    current=error
    visited=set()
    while current is not None and id(current) not in visited:
        visited.add(id(current))
        record['exception_chain'].append({'type':type(current).__name__, 'detail':diagnostic(current,stage)['technical'],
            'frames':[{'file':Path(f.filename).name,'line':f.lineno,'function':f.name} for f in traceback.extract_tb(current.__traceback__)]})
        current=current.__cause__ or current.__context__
    folder=Path(base)/session_id
    if folder.is_symlink():raise ValueError('诊断目录不能为软链接')
    prefix = 'script-error-' + (request_id + '-' if request_id else '')
    name = prefix + uuid.uuid4().hex + '.json'
    from decision.chat_runtime import save_state
    path=folder/name;save_state(path,record);path.chmod(0o600)
    return {'file':name,**record}


def record_current_failure(base, session_id, error, stage='operation'):
    """Save before the tool loop proceeds or the request is interrupted."""
    import logging
    from decision.chat_activity import current_request_id
    request_id = current_request_id()
    try:
        return save_failure(base, session_id, error, stage=stage, request_id=request_id)
    except (OSError, ValueError) as recording_error:
        logging.getLogger(__name__).warning(
            'Unable to save failure for request %s, stage %s (%s)',
            request_id, stage, type(recording_error).__name__)
        return None


def read_request_failure(base, session_id, request_id):
    import json
    from pathlib import Path
    if not all(isinstance(value, str) and re.fullmatch(r'[0-9a-f]{32}', value)
               for value in (session_id, request_id)):
        return None
    folder = Path(base) / session_id
    if folder.is_symlink():
        return None
    latest = None
    for path in folder.glob(f'script-error-{request_id}-*.json'):
        if path.is_symlink():
            continue
        try:
            record = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict) or record.get('request_id') != request_id:
            continue
        if not isinstance(record.get('time'), str) or not isinstance(record.get('frames'), list):
            continue
        if not all(isinstance(f, dict) and {'file', 'line', 'function'} <= f.keys() for f in record['frames']):
            continue
        if latest is None or record['time'] > latest['time']:
            latest = record
    return latest
