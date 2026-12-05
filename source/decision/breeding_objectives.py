"""Explicit breeding utilities. No test observations, fitted thresholds or weights."""
import json
import math
from pathlib import Path
import numpy as np
import pandas as pd

VERSION = 'breeding-objectives-v1'
KEYS = ['batch', 'site', 'trait', 'density', 'model', 'backend', 'offspring_id']
UNKNOWN_UNITS = {'', '未登记', 'unknown', 'unregistered', 'None', 'nan'}


def definitions(root):
    path = Path(root)/'trait_dictionary.json'
    rows = json.loads(path.read_text()).get('traits', []) if path.is_file() else []
    return rows if isinstance(rows, dict) else {r['trait']: r for r in rows}


def policies(root, traits, settings=None):
    from decision.traits import describe
    saved = definitions(root)
    overrides = (settings or {}).get('decision_objectives', {})
    if not isinstance(overrides, dict) or set(overrides)-set(traits):
        raise ValueError('育种目标须逐项对应本运行目标性状')
    result = {}
    for trait in traits:
        base = trait.rsplit('_', 1)[0]
        row = {**describe(trait), **saved.get(base, {}), **saved.get(trait, {})}
        # Old EH placeholder had no interval. A previously explicit range wins.
        if base == 'EH' and row.get('direction') == 'target_range' and not row.get('target_range'):
            row['direction'] = 'lower'
        rule = {k: row.get(k) for k in ('direction', 'target_range', 'unit')}
        rule['source'] = 'trait_definition'
        if trait in overrides:
            if not isinstance(overrides[trait],dict) or set(overrides[trait])-{'direction','target_range','unit'}:raise ValueError(trait+' 育种目标字段无效')
            rule.update(overrides[trait]);rule['source'] = 'explicit_report_rule'
        if rule.get('unit') is not None and not isinstance(rule['unit'],str):raise ValueError(trait+' 单位须为文字')
        direction = rule.get('direction') or 'unspecified'
        if direction not in ('higher', 'lower', 'target_range', 'unspecified'):
            raise ValueError(trait+' 优化方向无效')
        interval = rule.get('target_range')
        if interval is not None:
            if (direction != 'target_range' or not isinstance(interval, list) or len(interval) != 2
                    or any(isinstance(x, bool) or not isinstance(x, (int,float)) or not math.isfinite(x) for x in interval)
                    or interval[0] >= interval[1]):
                raise ValueError(trait+' 适宜区间须为有限递增的两个数值')
            if rule.get('unit') in UNKNOWN_UNITS or rule.get('unit') is None:
                raise ValueError(trait+' 适宜区间必须说明与预测值一致的单位')
            old_unit = row.get('unit')
            if old_unit not in UNKNOWN_UNITS and old_unit is not None and rule['unit'] != old_unit:
                raise ValueError(trait+' 区间单位与运行单位不一致，须先明确换算')
        rule.update(direction=direction, target_range=interval,
                    status='needs_target_range' if direction=='target_range' and interval is None
                    else 'display_only' if direction=='unspecified' else 'ready')
        result[trait] = rule
    return result


def utility(values, rule):
    """Larger utility is favorable; interval distance is in the original unit."""
    x = pd.to_numeric(values, errors='coerce').astype(float)
    if rule['status'] != 'ready':return pd.Series(np.nan, index=x.index)
    if rule['direction'] == 'higher':u = x.copy()
    elif rule['direction'] == 'lower':u = -x
    else:
        lo, hi = rule['target_range'];u = -np.maximum(np.maximum(lo-x, x-hi), 0.)
    return u.where(np.isfinite(x))


def order(frame, rule):
    z = frame.copy()
    z['objective_utility'] = utility(z.prediction, rule)
    z['objective_status'] = rule['status'];z['objective_direction'] = rule['direction']
    z['ranking_basis'] = rule['direction']+':'+str(rule.get('target_range'))+'; within batch/site/density/strategy'
    z = z.sort_values(['objective_utility','offspring_id'], ascending=[False,True], na_position='last', kind='stable')
    z['rank'] = pd.array(range(1,len(z)+1), dtype='Int64') if rule['status']=='ready' else pd.array([pd.NA]*len(z), dtype='Int64')
    z['objective_tie_rank'] = z.objective_utility.rank(method='min',ascending=False).astype('Int64')
    z['objective_tie_size'] = z.groupby('objective_utility',dropna=False).offspring_id.transform('size')
    z['in_target_range'] = (z.objective_utility == 0) if rule['direction']=='target_range' else pd.NA
    return z


def validate_predictions(frame):
    missing = set(KEYS+['prediction'])-set(frame)
    if missing:raise ValueError('预测表缺少身份列：'+', '.join(sorted(missing)))
    if frame[KEYS].isna().any().any() or any(frame[k].astype(str).str.strip().eq('').any() for k in KEYS):
        raise ValueError('预测表含空身份字段，不能关联或排名')
    if frame.duplicated(KEYS).any():
        raise ValueError('预测记录重复：同一材料/地点/密度/策略不能重复计入候选；请明确重复预测的聚合方式')


def architecture(frame, rules, height_units_equal=False):
    """Same-strategy PH/EH pairing, with explicit unit compatibility."""
    cols = [k for k in KEYS if k != 'trait']
    for extra in ('job','year'):
        if extra in frame:cols.append(extra)
    ph = frame[frame.trait.str.match(r'^PH_')][cols+['prediction','trait']].rename(columns={'prediction':'PH_prediction','trait':'PH_trait'})
    eh = frame[frame.trait.str.match(r'^EH_')][cols+['prediction','trait']].rename(columns={'prediction':'EH_prediction','trait':'EH_trait'})
    z = ph.merge(eh,on=cols,how='outer',validate='one_to_one')
    if z.empty:return pd.DataFrame(columns=cols+['PH_prediction','EH_prediction','EH_PH','ratio_status'])
    z['PH_prediction'] = pd.to_numeric(z.PH_prediction,errors='coerce');z['EH_prediction'] = pd.to_numeric(z.EH_prediction,errors='coerce')
    a,b = z.PH_prediction,z.EH_prediction
    valid = np.isfinite(a)&np.isfinite(b)&(a>0)&(b>0)&(b<a)
    explicit_conflict=pd.Series([rules.get(p,{}).get('unit') not in UNKNOWN_UNITS|{None} and rules.get(e,{}).get('unit') not in UNKNOWN_UNITS|{None} and rules.get(p,{}).get('unit')!=rules.get(e,{}).get('unit') for p,e in zip(z.PH_trait,z.EH_trait)],index=z.index)
    units = pd.Series([bool(height_units_equal) or
        (rules.get(p,{}).get('unit') not in UNKNOWN_UNITS and rules.get(p,{}).get('unit') is not None
         and rules.get(p,{}).get('unit') == rules.get(e,{}).get('unit')) for p,e in zip(z.PH_trait,z.EH_trait)],index=z.index)
    units &= ~explicit_conflict
    z['ratio_status'] = np.where(~valid,'missing_or_invalid_height',np.where(~units,'height_units_unverified','ready'))
    z['EH_PH'] = np.nan;mask = valid & units;z.loc[mask,'EH_PH'] = b[mask]/a[mask]
    return z
