"""Read actual session registration files; never import or rewrite scientific inputs."""
import hashlib
from pathlib import Path


def snapshot(root, state, batches=None):
    from decision.dataset_manifest import rows
    from decision.dataset_dialogue import resolve_alias
    from decision.chat_diagnostics import diagnostic
    from pipeline.selection import inventory
    from pipeline.input_audit import read
    root = Path(root)
    tags = rows(root, state.get('_session_id'))
    wanted = {resolve_alias(root, state, n) for n in batches} if batches else {r['batch'] for r in tags}
    if wanted - {r['batch'] for r in tags}:
        from decision.input_clarification import InputSelectionRequired
        raise InputSelectionRequired('指定批次未匹配当前会话，不能读取其他会话数据。请确认当前批次名称。','batch_missing',reference=', '.join(sorted(wanted)),label='批次',candidates=[{'id':r['batch'],'name':r.get('display_batch',r['batch'])} for r in tags])
    try:
        cohorts = inventory(root)
        catalog_error = None
    except (ValueError, OSError, KeyError) as error:
        cohorts = {}
        catalog_error = diagnostic(error, 'registration_status')
    result = {'batches': [], 'registration_evidence': [], 'needs_information': [],
              'scientific_computation_submitted': False}
    for tag in tags:
        batch = tag['batch']
        if batch not in wanted:
            continue
        row = {'batch': batch, 'name': tag.get('display_batch', batch), 'role': tag['dataset_role'],
               'samples': tag.get('sample_count'), 'registered': False}
        try:
            if catalog_error:
                raise ValueError(catalog_error['technical'])
            if batch not in cohorts:
                raise ValueError('未发现通过清单校验的基因型、表型与天气计算输入')
            cohort = cohorts[batch]
            audit_path = root / Path(cohort['phenotype']).parent / 'upload_audit.json'
            audit = read(audit_path)
            role = 'train' if tag['dataset_role'] == 'train' else 'predict'
            if audit.get('batch') != batch or audit.get('role') != role:
                raise ValueError('实际登记回执的批次或用途与当前标签不一致')
            if role == 'predict' and audit.get('train_batch') not in tag.get('train_batches', []):
                raise ValueError('实际登记回执关联的训练批次与当前标签不一致')
            for field in ('genotype', 'phenotype'):
                path = (root / cohort[field]).resolve()
                if not path.is_relative_to(root.resolve()) or not path.is_file():
                    raise ValueError('计算输入缺失或越界：' + field)
            details = {key: audit.get(key) for key in
                       ('samples', 'sites', 'traits', 'weather_mode', 'sample_year', 'weather_year',
                        'pedigree_known', 'parent_map_uploaded', 'coordinate_version', 'coordinate_status',
                        'coordinate_evidence', 'reference_version')}
            details['weather_mode'] = cohort.get('weather_mode')
            if cohort.get('weather_gaps'):
                details['missing_weather_sites'] = cohort['weather_gaps']
            details['available_traits'] = cohort['traits']
            env = root / '00_input/environment/daily' / batch
            details['weather_files'] = sorted(p.name for p in env.glob('weather*.csv'))
            row.update(registered=True, registration_state='已核实登记完成', **details)
            evidence = {'kind': 'registration', 'batch': batch, 'state': 'registered',
                        'verified_from_disk': True, 'audit_file': str(audit_path.relative_to(root)),
                        'audit_sha256': hashlib.sha256(audit_path.read_bytes()).hexdigest(), **details}
            result['registration_evidence'].append(evidence)
            if not audit.get('parent_map_uploaded'):
                row['pedigree_note'] = ('亲本信息来自表型；独立 match.tsv 未导入计算输入'
                                        if audit.get('pedigree_known') else '尚无已导入的完整亲本信息')
        except (ValueError, OSError, KeyError) as error:
            row.update(registration_state='待核实', diagnostic=diagnostic(error, 'registration_status'))
            result['needs_information'].append(row['name'] + '：' + row['diagnostic']['technical'])
        result['batches'].append(row)
    if not result['batches']:
        result['message']='本会话尚无批次标签，当前尚未登记。可以先检查源附件；不从样本数量推断已登记，也不表示文件核对失败。'
    if not result['needs_information']:
        result.pop('needs_information')
    return result


def answer(result):
    lines = ['已直接读取当前会话的计算输入和登记回执；本次没有重新登记或提交分析。', '',
             '| 批次 | 用途 | 样本数 | 当前状态 |', '|---|---|---:|---|']
    for row in result['batches']:
        lines.append('| ' + ' | '.join(str(row.get(k, '')) for k in
                                     ('name', 'role', 'samples', 'registration_state')) + ' |')
    for row in result['batches']:
        if row.get('registered'):
            lines += ['', row['name'] + '：地点 ' + '、'.join(row.get('sites') or []) +
                      '；天气文件 ' + str(len(row.get('weather_files') or [])) + ' 个。']
            if row.get('coordinate_version'):
                lines.append('SNP 坐标声明为 B73 ' + row['coordinate_version'] + '。')
            if row.get('pedigree_note'):
                lines.append(row['pedigree_note'] + '。亲本表核对回执与导入记录分开确认。')
        elif row.get('diagnostic'):
            d = row['diagnostic']
            lines += ['', row['name'] + '：' + d['technical'], '下一步：' + d['next_step']]
    return '\n'.join(lines)
