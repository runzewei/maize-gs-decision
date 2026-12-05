"""Preflight and user confirmation for model availability by target trait."""
import re
import uuid
from pathlib import Path

from decision import model_availability
from decision.request_events import input_signature


CONFIRM = '运行可用组合'
SUPPLEMENT = '补充数据后重新检查'
RECHECK = '重新检查模型条件'


def review(root, state, base, args, confirmation=None, *, confirm_all=False, readiness=None):
    root = Path(root)
    from decision.execution_scope_review import problem,offer as scope_offer
    reason=problem(args)
    if reason:return {},scope_offer(root,state,base,args,reason)
    if readiness is None:
        readiness = model_availability.snapshot(root, state, args)
    if not readiness.get('models'):
        reason = (readiness.get('configuration_error') or readiness.get('needs_selection')
                  or '未能核实模型条件')
        return {}, {'needs_information': [reason]}
    requested = model_availability.models(args.get('models'))
    config = model_availability.load_config(root) or {}
    if requested is None:
        requested = [row['model'] for row in readiness['models'] if row['configured']]
    available = {}
    missing = []
    targets = args['traits']
    for row in readiness['models']:
        if row['model'] not in requested:
            continue
        for trait in targets:
            condition = row['by_trait'][trait]
            if condition['eligible']:
                available.setdefault(trait, []).append(row['model'])
            else:
                missing.append(row['model'] + ' / ' + trait + '：' + '、'.join(condition['missing']))
    matrix = {trait: available[trait] for trait in targets if trait in available}
    selection = {
        'traits': list(matrix),
        'models': [name for name in requested if any(name in names for names in matrix.values())],
        'models_by_trait': matrix,
        'auxiliary_traits': args.get('auxiliary_traits', config.get('auxiliary_traits', {})),
        'auxiliary_policy': args.get('auxiliary_policy', config.get('auxiliary_policy', 'observed_or_imputed')),
    }
    if readiness.get('weather_excluded'):
        selection['no_weather'] = True
    ranking = re.search(r'(?:按|以)\s*([A-Za-z][A-Za-z0-9_]+)\s*(?:的预测值)?\s*(?:排序|排名)', args['request'])
    ranking_trait = ranking[1] if ranking else targets[0]
    if ranking_trait in matrix:
        selection['selection_trait'] = ranking_trait
    elif matrix:
        selection['selection_trait'] = next(iter(matrix))

    offer = {
        'execution_scope':{key:args.get(key) for key in ('train','predictions','traits','requested_stages','excluded_stages','workflow_scope','request')},
        'scope': selection,
        'missing': missing,
        'evaluation_gaps': readiness['evaluation_gaps'],
        'input_signature': input_signature(root, state, base),
        'weather_mode': readiness['weather_mode'],
    }
    prior_file = readiness.get('prior', {}).get('file')
    config_path = root / 'pipeline/scripts/08_prediction/config/config.json'
    paths = [config_path, *([Path(prior_file)] if prior_file else [])]
    offer['config_inputs'] = [(str(path), path.stat().st_mtime_ns, path.stat().st_size)
                              for path in paths if path.is_file()]
    # JSON persistence uses lists.
    offer['config_inputs'] = [list(entry) for entry in offer['config_inputs']]

    if confirmation is not None and confirmation != offer:
        missing = ['已登记输入或可用组合发生变化，请核对本次检查结果。', *missing]
    elif matrix and (confirmation == offer or (not missing and not confirm_all)):
        return selection, {
            'evaluation_gaps': readiness['evaluation_gaps'],
            'model_exclusions': offer['missing'],
            'weather_mode': readiness['weather_mode'],
        }

    summary = ['可运行组合：' + '；'.join(trait + '（' + '、'.join(names) + '）'
                                  for trait, names in matrix.items()) if matrix else '当前没有可运行组合。']
    if matrix and ranking_trait not in matrix:
        summary.append(f'原排序性状 {ranking_trait} 暂不可用。接受此方案将按 {selection["selection_trait"]} 排序。')
    state['pending_model_selection'] = {'id': uuid.uuid4().hex, 'args': args, 'offer': offer}
    return {}, {
        'needs_information': [*summary, *missing, ('请选择「运行可用组合」或「补充数据后重新检查」。' if matrix
                                                 else '请选择「补充数据后重新检查」。')],
        'analysis_offer': state['pending_model_selection']['id'],
    }


def answer(result):
    name = result.get('submitted') or result.get('existing_run')
    if not name:
        return '分析尚未提交。\n\n' + '\n'.join('- ' + reason for reason in (
            result.get('needs_information') or [result.get('error', '请查看任务记录。')]))
    receipt = '已提交后台计算' if result.get('submitted') else '已关联相同配置的任务'
    scope = result.get('scope') or {}
    lines = [receipt + ' `' + name + '`。可在右侧「任务」查看进度。']
    if scope.get('models_by_trait'):
        lines.extend(['', '**本次提交范围**', '', *[
            f'- {trait}：' + '、'.join(names) for trait, names in scope['models_by_trait'].items()
        ]])
    if scope.get('selection_trait'):
        lines.append('- 排序性状 ' + scope['selection_trait'])
    if result.get('weather_mode') == 'genotype_only':
        lines.append('- 天气特征未启用。')
    for batch, traits in result.get('evaluation_gaps', {}).items():
        omitted = [trait for trait in traits if trait in scope.get('traits', [])]
        if omitted:
            lines.append(f'- {batch} 的 {", ".join(omitted)} 缺少目标实测值，无法计算对应的独立评估精度。')
    if result.get('model_exclusions'):
        lines += ['', '**已按确认范围排除以下组合**', '', *['- ' + reason for reason in result['model_exclusions']]]
    return '\n'.join(lines)
