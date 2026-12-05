"""Auditable inference limits; independent of the entire agent deadline."""
import json
import os
from decision.request_budget import settings_path


def settings(config=None):
    path=settings_path()
    if path.is_symlink():raise ValueError('请求设置文件不能是软链接')
    stored=json.loads(path.read_text()) if path.is_file() else {}
    if not isinstance(stored,dict):raise ValueError('请求设置须为JSON对象')
    config=config or {}
    def number(key,default,lo,hi,env):
        value=config.get(key,stored.get(key,os.getenv(env,default)))
        if isinstance(value,bool):raise ValueError(key+'须为整数')
        try:n=int(value)
        except (TypeError,ValueError):raise ValueError(key+'须为整数')
        if str(value).strip()!=str(n):raise ValueError(key+'须为整数')
        if not lo<=n<=hi:raise ValueError(key+'超出允许范围')
        return n
    return {'model_timeout_seconds':number('model_timeout_seconds',120,10,600,'GS_LLM_TIMEOUT_SECONDS'),
            'model_max_output_tokens':number('model_max_output_tokens',0,0,65536,'GS_LLM_MAX_OUTPUT_TOKENS')}


def is_timeout(error):
    from urllib.error import URLError
    return isinstance(error,TimeoutError) or isinstance(error,URLError) and isinstance(error.reason,TimeoutError)
