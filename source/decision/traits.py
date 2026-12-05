"""Shared display metadata. Units and target intervals must be registered."""
import json
import math
import os
import re
from pathlib import Path
from pipeline.trait_schema import valid_trait, split_trait


def dictionary_paths(root):
    root = Path(root)
    base = root/'config/traits.json'
    # Explicit fixture roots must not read a real user's persisted metadata.
    if root.resolve() != Path(__file__).resolve().parents[1]:
        return base, base
    custom = os.getenv('GS_TRAIT_DICTIONARY')
    conversations = os.getenv('GS_CONVERSATION_DIR')
    overlay = Path(custom) if custom else Path(conversations).parent/'trait_dictionary.json' if conversations else base
    return base, overlay


def load_dictionary(root):
    base, overlay = dictionary_paths(root)
    data = json.loads(base.read_text(encoding='utf-8')) if base.is_file() else {'traits': {}}
    if overlay != base and overlay.is_file():
        extra = json.loads(overlay.read_text(encoding='utf-8'))
        data['traits'] = {**data.get('traits', {}), **extra.get('traits', {})}
        data.update({key:value for key,value in extra.items() if key != 'traits'})
    return data


def register_definition(root, code, *, unit, method, direction, target_range=None, name_zh=None, name_en=None):
    if not valid_trait(code) or not unit.strip():
        raise ValueError('请选择实际性状字段并填写测量单位')
    if direction not in ('higher','lower','target_range','unspecified'):
        raise ValueError('优化方向无效')
    if target_range is not None and (len(target_range) != 2 or not all(math.isfinite(float(x)) for x in target_range) or target_range[0] >= target_range[1]):
        raise ValueError('目标区间必须是有限且递增的两个数值')
    if target_range is not None and direction != 'target_range':
        raise ValueError('填写目标区间时，期望方向应选择 target_range')
    data = load_dictionary(root)
    previous = describe(code, root)
    data.setdefault('traits', {})[code] = {'name_zh':(name_zh or '').strip() or previous['name_zh'], 'name_en':(name_en or '').strip() or previous['name_en'],
        'unit':unit.strip(), 'method':method.strip() or None, 'direction':direction, 'target_range':target_range}
    _, output = dictionary_paths(root)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_name(output.name+'.tmp')
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(output)
    return output


def describe(code, root=None):
    root = Path(root) if root else Path(__file__).resolve().parents[1]
    data = load_dictionary(root)
    base, density = split_trait(code)
    entry = {**data.get('traits', {}).get(base, {}), **data.get('traits', {}).get(code, {})}
    direction = entry.get('direction', 'unspecified')
    if direction not in ('higher', 'lower', 'target_range', 'unspecified'):
        raise ValueError(f'{code} 的优化方向无效')
    interval = entry.get('target_range')
    if interval is not None and (not isinstance(interval, list) or len(interval) != 2 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in interval) or interval[0] >= interval[1]):
        raise ValueError(f'{code} 的目标区间须为递增的两个数值')
    return {'trait': code, 'name_zh': entry.get('name_zh', base), 'name_en': entry.get('name_en', base),
            'density': density, 'density_unit': data.get('density_unit', '未登记'),
            'unit': entry.get('unit') or '未登记', 'method': entry.get('method') or '未登记',
            'direction': direction, 'target_range': interval}


def label(code, language='zh', root=None):
    row = describe(code, root)
    name = row['name_en'] if language == 'en' else row['name_zh']
    unit = 'unit unregistered' if language == 'en' and row['unit'] == '未登记' else row['unit']
    density = f"{row['density']}{row['density_unit']}" if row['density'] else ''
    return f'{code} · {name} · {density} · {unit}'


def save_for_run(root, target, traits):
    rows = [describe(code, root) for code in traits]
    destination = Path(target) / 'trait_dictionary.json'
    destination.write_text(json.dumps({'schema_version':1, 'traits':rows}, ensure_ascii=False, indent=2), encoding='utf-8')
    return rows
