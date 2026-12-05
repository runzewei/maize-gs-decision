"""Stream OpenAI-compatible chat completions without logging credentials."""
from __future__ import annotations
import json
import urllib.request
from urllib.parse import urlparse


def stream_chat(messages: list[dict], config: dict, timeout: int = 90):
    base = str(config.get('base_url','')).strip()
    key = str(config.get('api_key','')).strip()
    model = str(config.get('model','')).strip()
    if not all((base,key,model)):
        raise ValueError('请填写 Base URL、Model 和 API Key')
    parsed = urlparse(base)
    if parsed.scheme not in ('http','https') or not parsed.netloc:
        raise ValueError('Base URL 必须是完整的 http(s) 地址')
    endpoint = base.rstrip('/')
    if not endpoint.endswith('/chat/completions'):
        endpoint += '/chat/completions'
    payload = {'model':model,'temperature':float(config.get('temperature',0)),
               'messages':messages,'stream':True}
    request = urllib.request.Request(endpoint, data=json.dumps(payload,ensure_ascii=False).encode('utf-8'),
                                     headers={'Authorization':f'Bearer {key}','Content-Type':'application/json',
                                              'Accept':'text/event-stream'}, method='POST')
    with urllib.request.urlopen(request, timeout=timeout) as response:
        received = False
        for line in response:
            if not line.startswith(b'data:'):
                continue
            content = line[5:].strip()
            if content == b'[DONE]':
                break
            if not content:
                continue
            event = json.loads(content)
            delta = event.get('choices',[{}])[0].get('delta') or {}
            token = delta.get('content')
            if token:
                received = True
                yield token
        if not received:
            raise RuntimeError('模型未返回可显示的流式内容；请检查模型 ID 与服务接口')
