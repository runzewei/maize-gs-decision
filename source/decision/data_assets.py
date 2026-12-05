"""Open, versioned conversation data independent of scientific input schemas."""
import copy
import csv
import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import uuid

from decision.code_common import digest, write
from decision.chat_requests import session_folder


def _folder(state, base):
    folder = session_folder(Path(base).resolve(), state.get('_session_id')) / 'datasets'
    if folder.is_symlink():
        raise ValueError('数据版本目录不能是软链接')
    folder.mkdir(exist_ok=True)
    if (folder/'index.json').is_symlink():
        raise ValueError('数据目录索引不能是软链接')
    return folder


def catalog(state, base, batch=None):
    if not state.get('_session_id'):
        return {'assets': []}
    path = _folder(state, base)/'index.json'
    if not path.exists():
        return {'assets': []}
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or not isinstance(data.get('assets'), list):
        raise ValueError('通用数据索引损坏，已有原始文件保留')
    return {'assets': [copy.deepcopy(row) for row in data['assets'] if batch is None or row.get('batch') == batch]}


def batch_name(root, state, batch):
    if not batch:
        return None  # Session/project data need not have any genotype.
    from decision.dataset_dialogue import resolve_alias
    from decision.dataset_manifest import rows
    name = resolve_alias(root, state, batch)
    if name not in {row['batch'] for row in rows(root, state.get('_session_id'))}:
        raise ValueError('所选批次不属于当前会话；也可不指定批次，仅保存为会话数据')
    return name


def attachment(state, base, reference):
    from decision.dataset_manifest import registration_attachments
    # The shared resolver handles unique names, exact IDs and identical reuploads.
    ident = registration_attachments(state, base, {'genotype': reference})['genotype']
    row = state['files'][ident]
    path = (Path(base)/row['relative']).resolve()
    if row.get('sha256') != digest(path):
        raise ValueError('附件内容已变化，原始文件校验不一致')
    return ident, row, path


def owned(state, base, ident):
    if not isinstance(ident, str) or not re.fullmatch('[0-9a-f]{32}', ident):
        raise ValueError('数据版本编号无效')
    row = next((row for row in catalog(state, base)['assets'] if row['data_id'] == ident), None)
    if row is None:
        raise ValueError('数据版本不属于当前会话')
    path = None
    if row.get('relative'):
        path = Path(base)/row['relative']
        scope = _folder(state, base).resolve()
        if path.is_symlink() or not path.resolve().is_relative_to(scope) or not path.is_file() or digest(path) != row['sha256']:
            raise ValueError('数据版本文件缺失、越界或校验失败')
    return row, path


def _valid(args):
    name = str(args.get('name') or '').strip()
    if not name or len(name) > 160:
        raise ValueError('请为数据或标签指定1至160字符的名称')
    if args.get('usage', 'store_only') not in ('store_only', 'analysis_input', 'evaluation', 'metadata'):
        raise ValueError('数据用途须明确为仅保存、分析输入、评估或元数据')
    encoded = json.dumps(args.get('metadata', {}), ensure_ascii=False, allow_nan=False)
    if len(encoded.encode()) > 256*1024:
        raise ValueError('标签元数据超过256KB，请作为附件保存')
    if not all(isinstance(tag, str) and len(tag) <= 1000 for tag in args.get('tags', [])):
        raise ValueError('标签须为文本，每个标签最多1000字符')
    return name


def save(root, state, base, args, *, prepared=None, provenance=None):
    """Publish immutable bytes and a receipt; never edit pipeline inputs."""
    name = _valid(args)
    batch = batch_name(root, state, args.get('batch'))
    source_id = None
    source = prepared
    original_name = None
    if args.get('file') and args.get('source'):
        raise ValueError('请选择附件file或已验证source中的一种数据来源')
    if args.get('source'):
        from decision.code_jobs import source as code_source
        source,origin=code_source(root,state,base,args['source'])
        original_name=source.name
        provenance={**(provenance or {}),'source':origin}
    elif args.get('file'):
        source_id, item, source = attachment(state, base, args['file'])
        original_name = item['name']
    elif source is not None:
        source = Path(source)
        original_name = source.name
    elif not args.get('metadata') and not args.get('tags'):
        raise ValueError('请提供附件或要保存的自定义字段、标签')
    sha = digest(source) if source else None
    fields = dict(batch=batch, name=name, role=args.get('role', '自定义数据'),
                  usage=args.get('usage', 'store_only'), metadata=args.get('metadata', {}),
                  tags=args.get('tags', []), keys=args.get('keys', []), sha256=sha,
                  provenance=provenance or {})
    fingerprint = hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    folder = _folder(state, base)
    with (folder/'registry.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        entries = catalog(state, base)['assets']
        same = next((row for row in entries if row.get('fingerprint') == fingerprint), None)
        if same:
            owned(state, base, same['data_id'])
            return {'data_asset': same, 'data_saved': True, 'reused': True,
                    'message': '已核实相同数据版本，保留现有绑定；没有启动分析。'}
        previous = next((row for row in reversed(entries) if row['name'] == name and row.get('batch') == batch), None)
        ident = uuid.uuid4().hex
        version = folder/ident
        version.mkdir()
        try:
            relative = None
            if source:
                filename = Path(original_name).name
                target = version/filename
                shutil.copyfile(source, target)
                if digest(target) != sha or digest(source) != sha:
                    raise ValueError('保存期间附件发生变化，未发布该版本')
                relative = str(target.relative_to(Path(base).resolve()))
            row = {**fields, 'data_id': ident, 'version': (previous.get('version', 0)+1) if previous else 1,
                   'parent_version': previous['data_id'] if previous else None,
                   'created_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   'relative': relative, 'original_name': original_name, 'source_attachment': source_id,
                   'fingerprint': fingerprint, 'analysis_started': False}
            write(version/'receipt.json', row)
            write(folder/'index.json', {'schema': 1, 'assets': [*entries, row]})
        except Exception:
            shutil.rmtree(version)
            raise
    return {'data_asset': row, 'data_saved': True,
            'message': '数据和自定义标签已保存并绑定，原始文件保留；本次没有启动分析。'}


def table(path):
    if Path(path).stat().st_size > 64*1024**2:
        raise ValueError('主界面表格追加最多64MB；大矩阵可先保存，再用隔离脚本分块处理')
    from decision.phenotype_io import table_reader
    with table_reader(path) as (headers, records, _):
        if not headers or any(not isinstance(key, str) or not key.strip() for key in headers) or len(headers) != len(set(headers)):
            raise ValueError('表格需要非空、唯一列名；二进制或特殊格式可先保存，再用自定义代码读取')
        result = []
        for row in records:
            if None in row or any(value is None for value in row.values()):
                raise ValueError('表格记录列数与表头不同')
            result.append({key: str(value) for key, value in row.items()})
    return headers, result


def merge(root, state, base, args):
    """Add arbitrary columns by explicit keys into a separate data-view version."""
    batch = batch_name(root, state, args.get('batch'))
    if args.get('base_data_id'):
        parent, path = owned(state, base, args['base_data_id'])
        if not path:
            raise ValueError('所选数据版本没有表格文件')
        if batch and parent.get('batch') != batch:
            raise ValueError('基础数据版本与指定批次不同')
        batch = parent.get('batch')
    else:
        from pipeline.selection import inventory
        cohort = inventory(root).get(batch)
        if not cohort:
            raise ValueError('请选择基础数据版本，或指定已有登记的批次')
        path = Path(root)/cohort['phenotype']
        parent = {'batch': batch, 'usage': 'store_only', 'sha256': digest(path)}
    source_id, item, incoming_path = attachment(state, base, args['file'])
    headers, records = table(path)
    incoming_headers, incoming = table(incoming_path)
    keys = args.get('keys') or {}
    columns = args.get('columns') or []
    if len(set(columns))!=len(columns) or len(set(keys.values()))!=len(keys):
        raise ValueError('追加列或关联键映射重复')
    if not keys or not columns:
        raise ValueError('请明确关联键及要追加的列；不按行号拼接，也不猜测字段含义')
    if not set(keys) <= set(headers) or not set(keys.values()) <= set(incoming_headers) or not set(columns) <= set(incoming_headers):
        raise ValueError('关联键或追加列不在实际表头中')
    if set(columns) & set(keys):
        raise ValueError('追加列不能同时作为关联键')
    def index(rows, fields):
        found = {}
        for row in rows:
            key = tuple(row[field].strip() for field in fields)
            if any(not value for value in key) or key in found:
                raise ValueError('关联键有空值或重复；请补充地点、年份等区分字段，或将一对多数据独立保存')
            found[key] = row
        return found
    left = index(records, list(keys));right = index(incoming, list(keys.values()))
    extra = set(right)-set(left)
    if extra and not args.get('allow_unmatched', False):
        return {'needs_information': [f'新表有{len(extra)}个关联键未匹配。可修正键，单独保存该表，或明确允许只合并匹配行。'],
                'matched': len(set(left)&set(right)), 'unmatched': len(extra)}
    conflicts = []
    for key, dest in left.items():
        src = right.get(key)
        if not src:
            continue
        for column in columns:
            value = src[column]
            if column in dest and dest[column].strip() not in ('', 'NA', 'NaN', 'nan', '.') and value.strip() not in ('', 'NA', 'NaN', 'nan', '.') and dest[column] != value:
                conflicts.append({'key': key, 'column': column, 'existing': dest[column], 'incoming': value})
    if conflicts:
        return {'needs_information': [f'发现{len(conflicts)}处已有字段值冲突。请将新列改名或单独保存为新数据，不自动覆盖。'],
                'conflicts': conflicts[:20]}
    for key, dest in left.items():
        src = right.get(key)
        for column in columns:
            if column not in dest or dest[column].strip() in ('', 'NA', 'NaN', 'nan', '.'):
                dest[column] = src[column] if src else ''
    fields = [*headers, *[column for column in columns if column not in headers]]
    # Evaluation-only data cannot be silently reclassified by a merge.
    usage = 'evaluation' if parent.get('usage') == 'evaluation' else args.get('usage', 'store_only')
    with tempfile.TemporaryDirectory(prefix='data-view-', dir=_folder(state, base)) as temporary:
        output = Path(temporary)/'data_view.tsv'
        with output.open('w', encoding='utf-8', newline='') as stream:
            writer = csv.DictWriter(stream, fieldnames=fields, delimiter='\t')
            writer.writeheader();writer.writerows(records)
        result = save(root, state, base, {**args, 'file': None, 'batch': batch, 'usage': usage, 'keys': list(keys)},
                      prepared=output, provenance={'base_data_id': args.get('base_data_id'),
                          'base_sha256': parent['sha256'], 'incoming_sha256': digest(incoming_path),
                          'incoming_attachment': source_id, 'join_keys': keys, 'columns': columns,
                          'matched_rows': len(set(left)&set(right)), 'unmatched_incoming': len(extra)})
    result.update(matched_rows=len(set(left)&set(right)), unmatched_incoming=len(extra),
                  message='新增列已保存为独立表格版本，原始文件和科学输入保持原样；可选择新版本供自定义脚本分析。')
    return result
