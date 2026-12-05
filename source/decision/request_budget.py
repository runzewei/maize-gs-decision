"""Cooperative request deadline shared with all model transport calls."""
import contextvars
import os
import json
from pathlib import Path
import time

_CURRENT=contextvars.ContextVar('maizegs_budget',default=None)

class BudgetExhausted(TimeoutError):pass


def settings_path():
    return Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations')).parent/'agent_settings.json'

def seconds():
    path=settings_path()
    if path.is_symlink():raise ValueError('请求设置文件不能是软链接')
    settings=json.loads(path.read_text()) if path.is_file() else {}
    if not isinstance(settings,dict):raise ValueError('请求设置须为JSON对象')
    try:value=int(settings.get('time_budget_seconds',os.getenv('GS_AGENT_TIME_BUDGET_SECONDS','600')))
    except ValueError:raise ValueError('GS_AGENT_TIME_BUDGET_SECONDS须为整数秒')
    if not 30<=value<=3600:raise ValueError('聊天时间预算须在30至3600秒之间')
    return value


def install(deadline,clock=time.monotonic):return _CURRENT.set((deadline,clock))
def reset(token):_CURRENT.reset(token)


def remaining():
    current=_CURRENT.get()
    return max(0.,current[0]-current[1]()) if current else None


def timeout(requested):
    left=remaining()
    if left is not None and left<=.1:raise BudgetExhausted('本轮剩余时间不足，尚未发起下一次接口请求')
    return min(float(requested),left) if left is not None else requested
