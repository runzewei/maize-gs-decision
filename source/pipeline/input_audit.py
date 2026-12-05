"""Explicit type contracts for registration receipts; no guessed repairs."""
import json
from pathlib import Path


def read(path):
    path = Path(path)
    value = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(value, dict):
        raise ValueError(f'登记回执 {path} 顶层应为对象，实际为 {type(value).__name__}；'
                         '原文件保留，不能将列表猜成一个批次登记。请根据备份核对回执')
    for field in ('weather_source_names', 'weather_windows', 'weather_receipts'):
        if field in value and not isinstance(value[field], dict):
            raise ValueError(f'登记回执 {path} 的 {field} 应为对象，实际为 {type(value[field]).__name__}；原文件保留')
    for field in ('auxiliary_inputs', 'input_supplements', 'supplement_signatures'):
        if field in value and not isinstance(value[field], list):
            raise ValueError(f'登记回执 {path} 的 {field} 应为列表；原文件保留')
    return value
