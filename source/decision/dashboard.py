"""Read-only dashboard adapters and launcher for the Linux pipeline."""
from __future__ import annotations
import json
import os
import subprocess
import sys
from pathlib import Path

STAGES = {
    '01_genotype_qc': '基因型质控', '02_genotype_statistics': '基因型统计',
    '03_population_pca': '群体结构', '04_phenotype_qc': '表型质控',
    '05_environment_qc': '环境质控', '06_heritability': '遗传力',
    '07_gwas': 'GWAS', '08_prediction': '基因组预测', '09_decision_report': '决策报告',
}
TABLES = {
    '外部评价': 'results/08_prediction/evaluation/external_prediction_metrics.tsv',
    '训练验证': 'results/08_prediction/evaluation/train_cv_metrics.tsv',
    '策略选择': 'results/08_prediction/selection/cv_selected_strategy.tsv',
    '推荐组合': 'results/08_prediction/selection/best_crosses.tsv',
    '遗传力': 'results/06_heritability/tables/snp_heritability_by_site_trait.tsv',
}
STAGE_TABLES = {
    '01_genotype_qc': ['common_filtered/filter_summary.json', 'common_filtered/plot_status.json'],
    '02_genotype_statistics': ['tables/batch_metric_summary.tsv', 'ld/ld_decay_10kb.tsv'],
    '03_population_pca': ['tables/PCA_group_summary.tsv', 'tables/PCA_PC_batch_effect.tsv', 'tables/PCA_KNN_mixing_by_batch.tsv'],
    '04_phenotype_qc': ['tables/missingness_by_site_trait.tsv', 'tables/imputation_summary.tsv', 'tables/density_paired_wilcoxon_observed.tsv'],
    '05_environment_qc': ['tables/environment_file_audit.tsv', 'tables/factor_descriptive_statistics.tsv', 'tables/derived_factor_site_mean_zscore.tsv'],
    '06_heritability': ['tables/snp_heritability_by_site_trait.tsv'],
    '07_gwas': ['tables/gwas_summary_by_site_trait_model.tsv', 'tables/location_supported_hits.tsv', 'tables/run_manifest_all.tsv', 'tables/circular_plot_index.tsv'],
    '08_prediction': ['evaluation/train_cv_metrics.tsv', 'evaluation/external_prediction_metrics.tsv', 'models/training_status.tsv', 'predictions/auxiliary_coverage.tsv', 'selection/cv_selected_strategy.tsv', 'selection/trait_result_status.tsv', 'explanation/top_additive_snp_effects.tsv', 'explanation/gene_annotation/top_snp_gene_annotation.tsv', 'explanation/gene_annotation/candidate_gene_summary.tsv', 'explanation/gene_annotation/go_enrichment.tsv', 'explanation/gene_annotation/kegg_enrichment.tsv', 'explanation/gene_annotation/annotation_status.json'],
    '09_decision_report': ['decision_report.md', 'source_manifest.json', 'field_control_summary.tsv', 'field_control_report.md'],
}

def read_json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}

def stage_states(root: Path) -> list[dict]:
    return [dict(stage=k, label=v, **read_json(root / 'results/.state' / (k+'.json')))
            for k, v in STAGES.items()]

def tail(path: Path, size: int = 24000) -> str:
    try:
        with path.open('rb') as handle:
            handle.seek(max(0, path.stat().st_size-size))
            return handle.read(size).decode('utf-8', errors='replace')
    except OSError:
        return ''

def command(root: Path, selection: dict, start: str | None = None, end: str | None = None,
            force: bool = False, stages: list[str] | None = None, run_instance: str | None = None) -> list[str]:
    names = list(STAGES)
    if stages is None and (start not in names or end not in names or names.index(start) > names.index(end)):
        raise ValueError('起始阶段不能晚于结束阶段')
    if stages is not None:
        from pipeline.workflow import resolve_stages
        stages = resolve_stages(stages)
    args = [sys.executable, str(root/'run.py'), 'run', '--train', selection['train_batch'],
            '--predict', ','.join(selection['prediction_batches']), '--traits', ','.join(selection['traits']),
            '--selection-trait', selection['selection_trait'], '--reference-version', selection.get('reference_version', 'v3')]
    if selection.get('model_variants'):
        args += ['--models', ','.join(selection['model_variants'])]
    if selection.get('no_weather'):
        args += ['--no-weather']
    if 'models_by_trait' in selection:
        args += ['--models-by-trait', json.dumps(selection['models_by_trait'], ensure_ascii=False)]
    args += ['--auxiliary-traits', json.dumps(selection.get('auxiliary_traits',{})),
             '--auxiliary-policy', selection.get('auxiliary_policy','observed_or_imputed')]
    args += ['--stages', ','.join(stages)] if stages is not None else ['--from-stage', start, '--to-stage', end]
    return args + (['--force'] if force else []) + (['--run-instance', run_instance] if run_instance else [])

def launch(root: Path, target: Path, args: list[str], threads: int, title: str = '', top_n: int = 20, recompute_reason: str = '', controls: dict | None = None) -> int:
    from pipeline.selection import inventory, validate, run_id
    from pipeline.workflow import STAGE_ORDER
    from decision.task_identity import fingerprint, matches, DuplicateTask
    from decision.traits import save_for_run
    if sys.platform == 'win32':
        raise RuntimeError('正式分析需要 Linux 服务器；Windows 可浏览界面和已有结果。')
    if target.parent.resolve() != (root/'runs').resolve() or target.is_symlink():
        raise ValueError('运行目录必须位于当前工作区 runs 下')
    stages = args[args.index('--stages')+1].split(',') if '--stages' in args else list(STAGE_ORDER)[list(STAGE_ORDER).index(args[args.index('--from-stage')+1]):list(STAGE_ORDER).index(args[args.index('--to-stage')+1])+1]
    selection = validate(inventory(root), args[args.index('--train')+1],
                         [x for x in args[args.index('--predict')+1].split(',') if x],
                         [x for x in args[args.index('--traits')+1].split(',') if x],
                         require_prediction='08_prediction' in stages,
                         require_traits=any(stage.startswith(('06','07','08')) for stage in stages))
    selection['selection_trait'] = args[args.index('--selection-trait')+1]
    selection['auxiliary_traits'] = json.loads(args[args.index('--auxiliary-traits')+1]) if '--auxiliary-traits' in args else {}
    selection['auxiliary_policy'] = args[args.index('--auxiliary-policy')+1] if '--auxiliary-policy' in args else 'observed_or_imputed'
    if '--models' in args:
        selection['model_variants'] = args[args.index('--models')+1].split(',')
    if '--no-weather' in args:
        selection.update(weather_mode='genotype_only', no_weather=True)
    if '--models-by-trait' in args:
        from pipeline.selection import validate_model_matrix
        selection['models_by_trait'] = validate_model_matrix(
            selection, json.loads(args[args.index('--models-by-trait')+1]))
    if '--controls-id' in args:
        from decision.field_controls import load_record
        registered=load_record(root,args[args.index('--controls-id')+1])
        if controls and controls!=registered:raise ValueError('启动命令与界面对照不一致，请重新生成计划')
        controls=registered
    elif controls:
        raise ValueError('启动命令缺少对照标识，请重新生成计划')
    if controls:
        if set(controls['targets'])!=set(selection['prediction_batches']):raise ValueError('预测批次已改变，请重新附加对照')
        if '09_decision_report' not in stages:raise ValueError('对照比较须包含决策报告阶段')
        instance=args[args.index('--run-instance')+1] if '--run-instance' in args else 'controls_'+controls['id'][:12]
        if '--run-dir' not in args or Path(args[args.index('--run-dir')+1]).resolve()!=target.resolve():
            raise ValueError('对照运行目录与启动配置不一致')
    if controls:selection['field_controls']=controls
    identity, payload = fingerprint(root, selection, stages, threads)
    force = '--force' in args
    if force and ('--run-instance' not in args or not recompute_reason.strip()):
        raise ValueError('网页重算须创建新运行并填写原因，以保留旧结果')
    (root/'runs').mkdir(parents=True, exist_ok=True)
    submission = (root/'runs/.submission.lock').open('a')
    import fcntl
    fcntl.flock(submission, fcntl.LOCK_EX)
    try:
        for folder, state in matches(root, identity, stages):
            if state == 'running' or (state == 'completed' and not force) or (state == 'interrupted' and folder != target and not force):
                raise DuplicateTask(folder, state)
        previous = read_json(target/'task_fingerprint.json')
        if previous and previous.get('fingerprint') != identity and not force:
            raise RuntimeError('当前输入、资源或计算设置与旧运行不同；请选择新建重算，避免覆盖旧结果：'+target.name)
        return _launch_registered(root, target, args, threads, title, top_n, selection, identity, payload, recompute_reason)
    finally:
        submission.close()


def _launch_registered(root, target, args, threads, title, top_n, selection, identity, payload, recompute_reason, preserve_identity=False):
    from pipeline.selection import run_id
    from decision.traits import save_for_run
    target.mkdir(parents=True, exist_ok=True)
    # Separate UI lock also covers the preflight interval before run.py obtains its lock.
    import fcntl
    guard = (target/'.ui_launch.lock').open('a')
    try:
        fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        env = os.environ.copy()
        env.update(THREADS=str(threads), PYTHONUNBUFFERED='1')
        save_for_run(root, target, selection['traits'])
        if selection.get('field_controls'):
            from decision.field_controls import snapshot
            snapshot(root,target,selection['field_controls'])
        if not preserve_identity:
            (target/'task_fingerprint.json').write_text(json.dumps({
                'fingerprint':identity, 'payload':payload, 'stages':payload['stages'],
                'recompute_reason':recompute_reason.strip(),
                'source_run':run_id({k:v for k,v in selection.items() if k!='field_controls'}) if recompute_reason else None,
            }, ensure_ascii=False, indent=2), encoding='utf-8')
        supervised = [sys.executable, str(root/'decision/job_runner.py'), '--run-dir', str(target), '--', *args]
        with (target/'launcher.log').open('ab') as log:
            process = subprocess.Popen(supervised, cwd=root, env=env, stdin=subprocess.DEVNULL,
                stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                pass_fds=(guard.fileno(),))
        import threading
        threading.Thread(target=process.wait,daemon=True).start()
        from decision.job_control import process_start_ticks
        (target/'ui_job.json').write_text(json.dumps({'pid': process.pid, 'process_start_ticks': process_start_ticks(process.pid), 'command': supervised, 'pipeline_command': args,
            'title': title.strip()[:80],
            'threads': threads, 'top_n': max(1, min(100, int(top_n))),
            'stages': args[args.index('--stages')+1].split(',') if '--stages' in args else None,
            'from_stage': args[args.index('--from-stage')+1] if '--from-stage' in args else None,
            'to_stage': args[args.index('--to-stage')+1] if '--to-stage' in args else None}, ensure_ascii=False, indent=2), encoding='utf-8')
        return process.pid
    except BlockingIOError:
        raise RuntimeError('同一配置已有界面启动任务，请等待该任务结束。')
    finally:
        guard.close()

def key_files(root: Path) -> list[Path]:
    paths = [root/p for p in TABLES.values()]
    paths += [root/'results/02_genotype_statistics/tables/batch_metric_summary.tsv',
              root/'results/05_environment_qc/tables/environment_file_audit.tsv']
    paths += [root/'results/09_decision_report/decision_report.md',
              root/'results/08_prediction/explanation/gene_annotation/candidate_gene_summary.tsv',
              root/'results/08_prediction/explanation/gene_annotation/go_enrichment.tsv',
              root/'results/08_prediction/explanation/gene_annotation/kegg_enrichment.tsv']
    paths += sorted((root/'results/08_prediction/figures').glob('*.png'))
    paths += sorted((root/'results/09_decision_report/figures/field_controls').glob('*'))
    paths += [root/'results/09_decision_report/field_control_summary.tsv']
    return [p for p in paths if p.is_file() and p.resolve().is_relative_to(root.resolve())]

def stage_assets(root: Path, stage: str) -> dict[str, list[Path]]:
    """Find existing evidence for one stage without reading raw genotypes or model files."""
    if stage not in STAGES:
        raise ValueError(f'Unknown stage: {stage}')
    base = root/'results'/stage
    tables = [base/name for name in STAGE_TABLES[stage] if (base/name).is_file()]
    folders = [base/'figures']
    if stage == '01_genotype_qc': folders.append(base/'common_filtered/cmplot_snp_density')
    if stage == '08_prediction': folders.append(base/'explanation')
    figures = []
    for folder in folders:
        if folder.is_dir():
            figures.extend(p for p in folder.rglob('*') if p.is_file() and p.suffix.lower() in {'.png','.jpg','.jpeg','.webp','.svg','.pdf'})
    if stage == '07_gwas':
        figures = [p for p in figures if 'circular' in p.parts or 'gapit_native' in p.parts]
    # Prefer web-native previews for a matching PDF; retain PDF-only legacy figures for download.
    choices = {}
    for path in sorted(figures):
        key = path.with_suffix('')
        rank = {'.png': 5, '.jpg': 4, '.jpeg': 4, '.webp': 4, '.svg': 3, '.pdf': 1}.get(path.suffix.lower(), 0)
        previous = choices.get(key)
        previous_rank = {'.png': 5, '.jpg': 4, '.jpeg': 4, '.webp': 4, '.svg': 3, '.pdf': 1}.get(previous.suffix.lower(), 0) if previous else -1
        if previous is None or rank > previous_rank: choices[key] = path
    safe = lambda paths: [p for p in paths if p.resolve().is_relative_to(base.resolve())]
    return {'tables': safe(tables), 'figures': safe(sorted(choices.values()))}
