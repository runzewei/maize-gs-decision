"""Content-addressed submission checks, scoped to the current workspace."""
from __future__ import annotations
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path


class DuplicateTask(RuntimeError):
    def __init__(self, folder, status):
        self.folder, self.status = Path(folder), status
        messages = {'running':'相同计算已经运行，请查看已有任务，不重复启动',
                    'completed':'相同计算已有完整结果，可复用；如需重算，请选择新运行并填写原因',
                    'interrupted':'相同计算曾中断，可对同一配置断点续跑'}
        super().__init__(messages.get(status, status) + '：' + self.folder.name)


def digest_file(path, cache_root, *, decompress=False):
    path, cache_root = Path(path), Path(cache_root)
    cache_root.mkdir(parents=True, exist_ok=True)
    key = str(path.resolve()) + ('#text' if decompress else '#bytes')
    with (cache_root/'.hash-cache.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        cache_path = cache_root/'.hash-cache.json'
        try:
            cache = json.loads(cache_path.read_text())
        except (ValueError, OSError):
            cache = {}
        stat = path.stat()
        stamp = [stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns]
        if cache.get(key, {}).get('stamp') == stamp:
            return cache[key]['sha256']
        digest = hashlib.sha256()
        opener = path.open
        if decompress:
            with path.open('rb') as probe:
                compressed = probe.read(2) == b'\x1f\x8b'
            if compressed:
                opener = lambda mode: gzip.open(path, mode)
        with opener('rb') as stream:
            for block in iter(lambda: stream.read(1024*1024), b''):
                digest.update(block)
        after = path.stat()
        if stamp != [after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns]:
            raise ValueError(f'计算指纹期间文件发生变化，请重试：{path.name}')
        value = digest.hexdigest()
        cache[key] = {'stamp':stamp, 'sha256':value}
        temporary = cache_path.with_suffix(f'.{os.getpid()}.tmp')
        temporary.write_text(json.dumps(cache))
        temporary.replace(cache_path)
        return value


def fingerprint(root, selection, stages, threads):
    from pipeline.reference import paths as reference_paths
    from pipeline.chip_policy import is_chip, guard_stages, configure_prediction, coordinate_reference
    guard_stages(selection, stages)
    root = Path(root)
    cache = root/'runs'
    config_path = root/'pipeline/scripts/08_prediction/config/config.json'
    config = json.loads(config_path.read_text())
    configure_prediction(config, selection, root=root)
    def hashed(path, *, decompress=False):
        return digest_file(path, cache, decompress=decompress)
    from decision.task_scope import input_requirements
    needs=input_requirements(stages)
    inputs = []
    for index, batch in enumerate(selection['batches']):
        pattern = selection['weather_patterns'][batch]
        record = {'role':'train' if index == 0 else 'predict',
                  'genotype':hashed(root/f'00_input/genotype/offspring_common/{batch}/genotype.vcf.gz', decompress=True),
                  'phenotype':hashed(root/f'00_input/phenotype/{batch}/phenotype_raw.tsv') if needs['phenotype'] else '',
                  'weather':[] if not needs['weather'] or selection.get('weather_mode')=='genotype_only' else sorted(hashed(Path(pattern.replace('{root}', str(root)).replace('{site}', site))) for site in selection['sites'][batch]),
                  'windows':selection.get('weather_metadata',{}).get(batch,{}).get('weather_windows') or config.get('batches', {}).get(selection.get('weather_metadata',{}).get(batch,{}).get('weather_reused_from') or batch, {}).get('windows', {})}
        if is_chip(selection):
            registration = json.loads((root/f'00_input/phenotype/{batch}/upload_audit.json').read_text())
            record['registration'] = {key:registration.get(key) for key in ('analysis_mode','marker_namespace','reference_status','genotype_origin','coordinate_version','coordinate_status','coordinate_evidence')}
            record['marker_dictionary'] = hashed(root/f'00_input/genotype/offspring_common/{batch}/source_marker_dictionary.tsv')
        record['weather_metadata']={key:value for key,value in selection.get('weather_metadata',{}).get(batch,{}).items() if key!='weather_reused_from'}
        inputs.append(record)
    references = reference_paths(root,coordinate_reference(selection)) if coordinate_reference(selection) else {}
    needed = references if '08_prediction' in stages else {'fasta':references['fasta']} if references and needs['genotype'] else {}
    source_paths = [root/'run.py', root/'pipeline/workflow.py', root/'pipeline/reference.py', root/'pipeline/selection.py',
                    root/'pipeline/density.py', root/'pipeline/input_versions.py',
                    root/'pipeline/hapmap.py', root/'pipeline/chip_policy.py',root/'pipeline/prior_policy.py', root/'pipeline/batch_metadata.py', root/'decision/task_identity.py', root/'config/pipeline_frozen_sha256.json']
    for stage in stages:
        directory = root/'pipeline/scripts'/stage
        source_paths.extend(p for p in directory.rglob('*') if p.is_file() and p.suffix.lower() in {'.py','.r','.sh','.json'})
    if '08_prediction' in stages or '09_decision_report' in stages:
        source_paths += [root/'decision/ranking.py',root/'decision/breeding_objectives.py',root/'config/traits.json']
        from decision.traits import load_dictionary
        config['breeding_dictionary_snapshot']=load_dictionary(root)
    if '09_decision_report' in stages:
        source_paths.extend([root/'decision/report.py', root/'decision/parent_evidence.py', root/'decision/traits.py',root/'decision/field_controls.py',root/'decision/ranking.py'])
        if (root/'field_checks.tsv').is_file():
            source_paths.append(root/'field_checks.tsv')
    payload = {
        'field_controls':selection.get('field_controls'),
        'schema':1, 'inputs':sorted(inputs, key=lambda row: (row['role'], row['genotype'], row['phenotype'])),
        'traits':sorted(selection['traits']), 'selection_trait':selection.get('selection_trait', ''),
        'reference_version':selection.get('reference_version', 'v3'), 'stages':stages, 'threads':threads,
        'parameters':{key:value for key,value in config.items() if key not in {'batches','train_batch','prediction_batches','traits','selection_trait','weather_metadata'}},
        'references':{key:hashed(path) for key,path in needed.items()},
        'source':{p.relative_to(root).as_posix():hashed(p) for p in sorted(set(source_paths)) if p.is_file()},
        'compute_environment':{name:os.environ[name] for name in ('MIN_N','MODELS','SKIP_LD','PLOT_ONLY','NTREE','MAXITER','VALIDATION_BATCHES') if name in os.environ},
        'image_environment_records':{p.name:hashed(p) for p in sorted(Path('/opt/environment-records').glob('*.txt')) if p.is_file()},
    }
    if os.environ.get('GAPIT_SOURCE'):
        payload['gapit_source'] = hashed(Path(os.environ['GAPIT_SOURCE']))
    if '08_prediction' in stages and any(m in config['models'] for m in ('GP','FULL')):
        payload['configured_prior_inputs'] = {}
        for key in ('prior_weights','prior_variants'):
            if config.get(key):
                value = Path(config[key].replace('{root}',str(root)))
                if not value.is_absolute(): value = root/value
                payload['configured_prior_inputs'][key] = hashed(value)
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',',':')).encode()
    return hashlib.sha256(encoded).hexdigest(), payload


def status(folder, stages):
    from decision.job_control import inspect_job
    from run import outputs_ready
    if inspect_job(folder)['active']:
        return 'running'
    try:
        selection = json.loads((folder/'selection.json').read_text())
    except (ValueError, OSError):
        selection = None
    complete = True
    for stage in stages:
        try:
            record = json.loads((folder/f'results/.state/{stage}.json').read_text())
            complete = complete and record.get('status') == 'completed' and outputs_ready(stage, folder, selection)
        except (ValueError, OSError):
            complete = False
    return 'completed' if complete and stages else 'interrupted'


def matches(root, identity, stages):
    result = []
    for record in sorted((Path(root)/'runs').glob('*/task_fingerprint.json')):
        if record.parent.is_symlink():
            continue
        try:
            metadata = json.loads(record.read_text())
        except (ValueError, OSError):
            continue
        if metadata.get('fingerprint') == identity:
            result.append((record.parent, status(record.parent, stages)))
    return result
