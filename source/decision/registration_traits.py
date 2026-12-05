"""Normalize explicit trait codes at the tool boundary."""
import json
import re
from pipeline.trait_schema import valid_trait

def normalize_traits(value):
    if isinstance(value,str):
        text=value.strip()
        if text.startswith('['):
            try:value=json.loads(text)
            except ValueError:raise ValueError('性状JSON数组不完整，请使用列名或完整数组')
        else:value=re.split(r'[,，;；、\s]+',text)
    if not isinstance(value,list) or any(not isinstance(v,str) for v in value):
        raise ValueError('性状需要列名列表')
    result=list(dict.fromkeys(v.strip().strip(chr(34)+chr(39)) for v in value if v.strip()))
    invalid=[v for v in result if not valid_trait(v)]
    if invalid:raise ValueError('无法识别这些性状列名：'+repr(invalid)+'；请使用训练表型中的实际列名')
    return result
