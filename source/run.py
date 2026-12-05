#!/usr/bin/env python3
"""Unified, resumable entry point for the maize GS decision pipeline."""
from __future__ import annotations

import argparse
import datetime as dt
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from pipeline.selection import inventory, validate, run_id
from pipeline.reference import VERSIONS, paths as reference_paths
from pipeline.workflow import resolve_stages, REQUIRES
from pipeline.chip_policy import is_chip, guard_stages, configure_prediction, coordinate_reference
from decision.pedigree import require_consistent_parents

ROOT = Path(__file__).resolve().parent
STAGES = {
    "01_genotype_qc": ["bash", "pipeline/scripts/01_genotype_qc/01_filter_genotypes.sh"],
    "02_genotype_statistics": ["bash", "pipeline/scripts/02_genotype_statistics/02_run_genotype_statistics.sh"],
    "03_population_pca": ["bash", "pipeline/scripts/03_population_pca/03_run_population_pca.sh"],
    "04_phenotype_qc": ["bash", "pipeline/scripts/04_phenotype_qc/04_run_phenotype_qc.sh"],
    "05_environment_qc": ["bash", "pipeline/scripts/05_environment_qc/05_run_environment_qc.sh"],
    "06_heritability": ["bash", "pipeline/scripts/06_heritability/06_run_gcta_heritability.sh"],
    "07_gwas": ["bash", "pipeline/scripts/07_gwas/07_run_gwas.sh"],
    "08_prediction": ["bash", "pipeline/scripts/08_prediction/run_all.sh"],
    "09_decision_report": [sys.executable, "decision/report.py"],
}
EXPECTED_SITES = {"2023": ("PuC", "XuY", "YaL", "YuL"), "2024_v1": ("AnY", "XiX", "YaL"), "2024_v2": ("XuY", "YaL", "YuL")}
SENTINELS = {
    "01_genotype_qc": "results/01_genotype_qc/common_filtered/filter_summary.json",
    "02_genotype_statistics": "results/02_genotype_statistics/tables/batch_metric_summary.tsv",
    "03_population_pca": "results/03_population_pca/pca/population.eigenvec",
    "04_phenotype_qc": "results/04_phenotype_qc/processed/2023.observed.tsv",
    "05_environment_qc": "results/05_environment_qc/tables/environment_file_audit.tsv",
    "06_heritability": "results/06_heritability/tables/snp_heritability_by_site_trait.tsv",
    "07_gwas": "results/07_gwas/tables/run_manifest_all.tsv",
    "08_prediction": "results/08_prediction/evaluation/metrics.tsv",
    "09_decision_report": "results/09_decision_report/decision_report.md",
}


def outputs_ready(stage: str, run_root: Path, selection: dict | None) -> bool:
    required = [] if selection and stage == '04_phenotype_qc' else [run_root / SENTINELS[stage]]
    if selection and stage == '01_genotype_qc':
        required.extend(run_root / 'results/01_genotype_qc/common_filtered' / f'{batch}.filtered.vcf.gz'
                        for batch in selection['batches'])
    if selection and stage == '04_phenotype_qc':
        required.extend(run_root / 'results/04_phenotype_qc/processed' / f'{batch}.observed.tsv'
                        for batch in selection['batches'])
        required.append(run_root / 'results/04_phenotype_qc/tables/imputation_summary.tsv')
    return all(path.is_file() and path.stat().st_size > 0 for path in required)

def gapit_info() -> dict:
    source = os.getenv("GAPIT_SOURCE")
    if source:
        return {"mode": "function_source", "source_file": source}
    if not shutil.which("Rscript"):
        return {"mode": "missing_rscript"}
    expression = 'if(!requireNamespace("GAPIT",quietly=TRUE)) quit(status=1); cat(as.character(packageVersion("GAPIT")), "\\t", find.package("GAPIT"), "\\t", R.home(), sep="")'
    result = subprocess.run(["Rscript", "-e", expression], capture_output=True, text=True)
    if result.returncode:
        return {"mode": "missing_package"}
    parts = result.stdout.strip().split("\t")
    return {"mode": "installed_package", "version": parts[0], "package_path": parts[1], "r_home": parts[2]} if len(parts) == 3 else {"mode": "unknown", "raw": result.stdout.strip()}

def snapshot(run_root: Path = ROOT) -> dict:
    files = []
    base = run_root / "00_input"
    inventory = list(base.rglob("*")) if base.exists() else []
    for p in sorted(x for x in inventory if x.is_file()):
        relative = str(p.relative_to(run_root))
        rec = {"path": relative, "exists": p.is_file(), "physical_target": str(p.resolve())}
        if p.is_file():
            s = p.stat()
            rec.update(size=s.st_size, mtime_ns=s.st_mtime_ns)
        files.append(rec)
    return {"root": str(run_root), "input_is_symlink": base.is_symlink(), "input_target": str(base.resolve()) if base.exists() else None, "inputs": files}

def signature(stage: str, inputs: dict, config_path: Path) -> str:
    stage_dir = ROOT / "pipeline/scripts" / stage
    paths = sorted(p for p in stage_dir.rglob("*") if p.is_file() and p.suffix in {".py", ".R", ".sh", ".json"}) if stage_dir.exists() else [ROOT / STAGES[stage][1]]
    if stage in {"08_prediction", "09_decision_report"}:
        paths.append(config_path)
    # A link-to-local copy of unchanged inputs must not trigger expensive reruns.
    logical_inputs = [{key: item.get(key) for key in ("path", "size", "mtime_ns")}
                      for item in inputs["inputs"]]
    digest = hashlib.sha256(json.dumps(logical_inputs, sort_keys=True).encode())
    # Content-addressed UI submissions also invalidate old stage caches when
    # reference contents or computational settings changed in place.
    active_root = config_path.parent if config_path.name == 'config.json' and config_path.parent.name != 'config' else ROOT
    identity_file = active_root / 'task_fingerprint.json'
    if identity_file.is_file():
        digest.update(json.loads(identity_file.read_text()).get('fingerprint', '').encode())
    if stage in {"08_prediction", "09_decision_report"}:
        run_root = config_path.parent if config_path.name == "config.json" and config_path.parent.name != "config" else ROOT
        for relative in ("results/01_genotype_qc/common_filtered/filter_summary.json",
                         "results/04_phenotype_qc/tables/imputation_summary.tsv",
                         "results/05_environment_qc/tables/environment_file_audit.tsv"):
            source = run_root / relative
            if source.is_file():
                stamp = source.stat()
                digest.update(f"{relative}:{stamp.st_size}:{stamp.st_mtime_ns}".encode())
    run_root = config_path.parent if config_path.name == 'config.json' and config_path.parent.name != 'config' else ROOT
    for dependency in REQUIRES.get(stage, ()):
        state_file = run_root / 'results/.state' / f'{dependency}.json'
        if state_file.is_file():
            upstream = json.loads(state_file.read_text(encoding='utf-8'))
            digest.update(f"{dependency}:{upstream.get('signature')}:{upstream.get('ended_at')}".encode())
    digest.update(json.dumps({k: v for k, v in os.environ.items() if k in {"THREADS", "MIN_N", "MODELS", "GAPIT_SOURCE", "SKIP_LD", "PLOT_ONLY", "INPUT_FILE", "NTREE", "MAXITER", "VALIDATION_BATCHES", "FASTA", "FAI", "GCTA", "PLINK2"}}, sort_keys=True).encode())
    for path in paths:
        digest.update(path.read_bytes())
    return digest.hexdigest()

def preflight(stages: list[str], selection: dict | None = None, input_root: Path | None = None) -> list[str]:
    errors = []
    input_root = input_root or ROOT
    try:
        guard_stages(selection, stages)
    except ValueError as error:
        return [str(error)]
    from decision.task_scope import input_requirements
    needs=input_requirements(stages)
    batches = selection["batches"] if selection else list(EXPECTED_SITES)
    if stages and stages[0] != "09_decision_report":
        version = coordinate_reference(selection)
        required = []
        if '08_prediction' in stages:
            configured=json.loads((ROOT/'pipeline/scripts/08_prediction/config/config.json').read_text())
            configure_prediction(configured,selection,root=ROOT)
            if any(m in configured['models'] for m in ('GP','FULL')):
                for key in ('prior_weights','prior_variants'):
                    if configured.get(key):required.append(configured[key].replace('{root}/',''))
        resources = reference_paths(ROOT, version) if version else {}
        needed = resources.values() if '08_prediction' in stages else (resources['fasta'],) if resources and needs['genotype'] else ()
        absent = [path for path in needed if not path.is_file() or path.stat().st_size == 0]
        errors.extend(f"{version} 缺少参考文件: {p}" for p in absent)
        if version in {'v4', 'v5'} and absent:
            errors.append('v4/v5 的 FASTA 需解压为 .fa；eggNOG 原始结果需运行 scripts/build_reference_functional_tables.py 转为同版本基因级 GO/KEGG 表，命令见 README。')
        for batch in batches:
            if needs["genotype"]:required.append(f"00_input/genotype/offspring_common/{batch}/genotype.vcf.gz")
            if needs["phenotype"]:required.append(f"00_input/phenotype/{batch}/phenotype_raw.tsv")
            phenotype = input_root/f'00_input/phenotype/{batch}/phenotype_raw.tsv'
            if needs["phenotype"] and phenotype.is_file():
                try:
                    require_consistent_parents(phenotype)
                except (ValueError, OSError, UnicodeError) as error:
                    errors.append(f'{batch} 运行前亲本检查失败：{error}')
        errors.extend(f"缺少输入: {p}" for p in required if not (input_root / p).is_file())
        cfg = json.loads((ROOT / "pipeline/scripts/08_prediction/config/config.json").read_text())
        for batch in batches:
            if not needs["weather"]:continue
            sites = selection["sites"][batch] if selection else EXPECTED_SITES[batch]
            pattern = selection["weather_patterns"][batch] if selection else cfg["batches"][batch]["weather_pattern"]
            for site in sites:
                if selection and selection.get('weather_mode')=='genotype_only':continue
                path = Path(pattern.replace("{root}", str(input_root)).replace("{site}", site))
                if not path.is_file():
                    errors.append(f"缺少天气输入: {path}")
    required_exe = {"bash", sys.executable}
    if any(s in stages for s in STAGES if s.startswith(("01", "02", "03", "06", "07"))):
        required_exe.add("plink2")
    if "01_genotype_qc" in stages:
        required_exe.add("samtools")
    if "02_genotype_statistics" in stages and os.getenv("SKIP_LD") != "1" and coordinate_reference(selection):
        required_exe.add("PopLDdecay")
    if "06_heritability" in stages:
        required_exe.add(os.getenv("GCTA", "gcta64"))
    if any(s in stages for s in STAGES if s.startswith(("01", "02", "03", "04", "07", "08"))):
        required_exe.add("Rscript")
    for name in sorted(required_exe):
        if not shutil.which(name):
            errors.append(f"缺少命令: {name}")
    if "07_gwas" in stages and os.getenv("GAPIT_SOURCE") and not Path(os.environ["GAPIT_SOURCE"]).is_file():
        errors.append("GAPIT_SOURCE 指向的文件不存在")
    if "07_gwas" in stages and not os.getenv("GAPIT_SOURCE"):
        if gapit_info().get("mode") != "installed_package":
            errors.append("缺少 GAPIT：在当前环境执行 bash scripts/install_gapit.sh /path/to/GAPIT；或设置 GAPIT_SOURCE 为本地 gapit_functions.txt")
    if "08_prediction" in stages:
        cfg = json.loads((ROOT / "pipeline/scripts/08_prediction/config/config.json").read_text())
        if cfg.get("backend") == "bglr" and shutil.which("Rscript"):
            p = subprocess.run(["Rscript", "-e", "quit(status=ifelse(requireNamespace('BGLR',quietly=TRUE),0,1))"], capture_output=True)
            if p.returncode:
                errors.append("当前 R 环境缺少 BGLR")
    return errors

def main() -> int:
    parser = argparse.ArgumentParser(description="玉米耐密基因组选择智能决策系统")
    parser.add_argument("command", choices=("check", "run", "status", "list-inputs"))
    parser.add_argument("--train", help="单个训练批次，如 2023")
    parser.add_argument("--predict", help="预测批次，以逗号分隔，如 2024_v1,2024_v2")
    parser.add_argument("--traits", help="目标性状，以逗号分隔，如 YD_6500,PH_6500")
    parser.add_argument("--selection-trait", help="用于推荐组合的目标性状；默认选择第一个所选性状")
    parser.add_argument("--reference-version", choices=(*VERSIONS,'unverified'), help="参考版本或芯片模式的unverified；须与登记一致")
    parser.add_argument("--from-stage", choices=STAGES, default=next(iter(STAGES)))
    parser.add_argument("--to-stage", choices=STAGES, default=list(STAGES)[-1])
    parser.add_argument("--stages", help="逗号分隔的目标阶段；自动包含必要质控，例如 07_gwas 或 08_prediction")
    parser.add_argument("--force", action="store_true", help="重新运行所选阶段")
    parser.add_argument('--run-dir', type=Path, help='经启动器核对的任务目录')
    parser.add_argument('--models', help='逗号分隔模型策略')
    parser.add_argument('--no-weather', action='store_true', help='本次排除天气特征')
    parser.add_argument('--models-by-trait', help='用户已核对的逐性状模型JSON')
    parser.add_argument('--auxiliary-traits', default='{}', help='辅助性状映射JSON')
    parser.add_argument('--auxiliary-policy', default='observed_or_imputed', choices=('observed_or_imputed','observed_only','estimated'))
    parser.add_argument('--resume-config', action='store_true', help='使用该任务保存的输入与计算配置续跑')
    parser.add_argument('--run-instance', help='显式新运行标识；保留旧结果，不覆盖原运行')
    parser.add_argument('--controls-id', help='启动前已登记的实测对照记录标识；自动保存到运行并写入报告')
    args = parser.parse_args()
    if args.run_instance and not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', args.run_instance):
        parser.error('--run-instance 只能包含字母、数字、下划线和连字符，最长64位')
    if args.command == "list-inputs":
        print(json.dumps(inventory(ROOT), ensure_ascii=False, indent=2))
        return 0
    custom = any((args.train, args.predict, args.traits, args.selection_trait))
    controls = None
    if args.controls_id:
        if not custom:parser.error('--controls-id 须与 --train、--predict、--traits 一起使用')
        from decision.field_controls import load_record
        try:controls=load_record(ROOT,args.controls_id)
        except (ValueError,OSError,KeyError) as error:parser.error(str(error))
        if not args.run_instance:args.run_instance='controls_'+args.controls_id[:12]
    selection = None
    run_root = ROOT
    config_path = ROOT / "pipeline/scripts/08_prediction/config/config.json"
    names = list(STAGES)
    if args.stages:
        try:
            selected = resolve_stages([part.strip() for part in args.stages.split(',')])
        except ValueError as error:
            parser.error(str(error))
    else:
        if names.index(args.from_stage) > names.index(args.to_stage):
            parser.error("起始阶段不能晚于结束阶段")
        selected = resolve_stages(names[names.index(args.from_stage):names.index(args.to_stage)+1])
    if not selected:
        parser.error("起始阶段不能晚于结束阶段")
    if custom:
        needs_prediction = '08_prediction' in selected or '09_decision_report' in selected
        needs_traits = any(stage in selected for stage in ('06_heritability', '07_gwas', '08_prediction'))
        if not args.train or (needs_traits and not args.traits) or (needs_prediction and not args.predict):
            parser.error("自定义运行须提供 --train；表型分析还须提供 --traits，基因组预测还须提供 --predict")
        cohorts = inventory(ROOT)
        try:
            selection = validate(cohorts, args.train, [part.strip() for part in (args.predict or '').split(',') if part.strip()],
                                 [part.strip() for part in (args.traits or '').split(",") if part.strip()],
                                 require_prediction=needs_prediction, require_traits=needs_traits)
        except ValueError as error:
            parser.error(str(error))
        choice = args.selection_trait or (selection["traits"][0] if selection["traits"] else '')
        if choice and choice not in selection["traits"]:
            parser.error("--selection-trait 必须在 --traits 中")
        selection["selection_trait"] = choice
        from pipeline.density import validate_mapping
        selection['auxiliary_traits'] = validate_mapping(json.loads(args.auxiliary_traits))
        selection['auxiliary_policy'] = args.auxiliary_policy
        if args.models:
            from decision.model_availability import models
            selection['model_variants'] = models(args.models.split(','))
        if args.no_weather:
            selection.update(weather_mode='genotype_only', no_weather=True)
        if args.models_by_trait is not None:
            from pipeline.selection import validate_model_matrix
            try:
                selection['models_by_trait'] = validate_model_matrix(selection, json.loads(args.models_by_trait))
            except ValueError as error:
                parser.error(str(error))
        if args.reference_version and args.reference_version != selection['reference_version']:
            parser.error(f"训练批次登记的参考版本是 {selection['reference_version']}，不能改用 {args.reference_version} 的坐标与注释")
        run_root = ROOT / "runs" / (run_id(selection) + ('__'+args.run_instance if args.run_instance else ''))
        config_path = run_root / "config.json"
    if args.run_dir:
        destination=args.run_dir.resolve()
        if args.run_dir.is_symlink() or destination.parent != (ROOT/'runs').resolve():
            parser.error('任务目录须在当前工程 runs 内')
        run_root=destination
        config_path=run_root/'config.json'
    if args.resume_config:
        if not args.run_dir or not (run_root/'selection.json').is_file() or not config_path.is_file():
            parser.error('续跑需要已保存的任务配置和输入')
        selection=json.loads((run_root/'selection.json').read_text())
    if controls:
        if '09_decision_report' not in selected:parser.error('对照比较需要包含预测和决策报告阶段')
        if set(controls['targets'])!=set(selection['prediction_batches']):parser.error('对照登记的预测批次已改变，请重新上传或生成计划')
        selection['field_controls']=controls
    if args.command == "status":
        for stage in names:
            p = run_root / "results" / ".state" / f"{stage}.json"
            state = json.loads(p.read_text()) if p.exists() else {"status": "not_run"}
            print(f"{stage}\t{state['status']}\t{state.get('ended_at', '')}")
        return 0
    errors = preflight(selected, selection, input_root=run_root if args.resume_config else ROOT)
    dependencies = {"python": sys.executable, "rscript": shutil.which("Rscript"), "gapit": gapit_info() if "07_gwas" in selected else None}
    warnings = []
    if (ROOT / "00_input").is_symlink():
        warnings.append("00_input 当前是外部目录链接；如需项目完全独立，运行 python scripts/materialize_inputs.py")
    print(json.dumps({"root": str(run_root), "selection": selection, "stages": selected, "dependencies": dependencies, "warnings": warnings, "errors": errors}, ensure_ascii=False, indent=2))
    if args.command == "check" or errors:
        return int(bool(errors))
    run_root.mkdir(parents=True, exist_ok=True)
    lock_handle = (run_root / ".run.lock").open("w")
    try:
        fcntl.flock(lock_handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock_handle.close()
        print(f"[ERROR] 同一配置已有运行任务: {run_root}", file=sys.stderr)
        return 3
    try:
        if selection and not args.resume_config:
            if controls:
                from decision.field_controls import snapshot as snapshot_controls
                try:snapshot_controls(ROOT,run_root,controls)
                except (ValueError,OSError) as error:
                    print(f'[ERROR] {error}',file=sys.stderr)
                    return 2
            input_link = run_root / "00_input"
            from pipeline.input_versions import freeze
            freeze(ROOT,run_root)
            configured = json.loads((ROOT / "pipeline/scripts/08_prediction/config/config.json").read_text())
            configured.update(train_batch=selection["train_batch"], prediction_batches=selection["prediction_batches"], selection_trait=selection["selection_trait"], traits=selection["traits"], reference_version=selection['reference_version'])
            configure_prediction(configured, selection,root=ROOT)
            configured["batches"] = {batch: {"vcf": f"{{root}}/results/01_genotype_qc/common_filtered/{batch}.filtered.vcf.gz", "phenotype": f"{{root}}/results/04_phenotype_qc/processed/{batch}.observed.tsv", "weather_pattern": selection["weather_patterns"][batch], "windows": selection.get("weather_metadata",{}).get(batch,{}).get("weather_windows") or configured["batches"].get(selection.get("weather_metadata",{}).get(batch,{}).get("weather_reused_from") or batch, {}).get("windows", {}), **selection.get('weather_metadata',{}).get(batch,{})} for batch in selection["batches"]}
            config_path.write_text(json.dumps(configured, ensure_ascii=False, indent=2))
            (run_root / "selection.json").write_text(json.dumps(selection, ensure_ascii=False, indent=2))
        state_dir = run_root / "results" / ".state"
        log_dir = run_root / "results" / "logs"
        state_dir.mkdir(parents=True, exist_ok=True)
        log_dir.mkdir(parents=True, exist_ok=True)
        inputs = snapshot(run_root)
        (state_dir / "input_manifest.json").write_text(json.dumps(inputs, ensure_ascii=False, indent=2))
        (state_dir / "dependency_manifest.json").write_text(json.dumps(dependencies, ensure_ascii=False, indent=2))
        for stage in selected:
            sig = signature(stage, inputs, config_path)
            state_path = state_dir / f"{stage}.json"
            old = json.loads(state_path.read_text()) if state_path.exists() else {}
            if not args.force and old.get("status") == "completed" and old.get("signature") == sig and outputs_ready(stage, run_root, selection):
                print(f"[SKIP] {stage}: 已完成，输入与入口脚本未变化", flush=True)
                continue
            stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
            log_path = log_dir / f"{stage}_{stamp}.log"
            command = [STAGES[stage][0], str(ROOT / STAGES[stage][1]), str(run_root)]
            if stage == "08_prediction":
                command.append(str(config_path))
            env = os.environ.copy()
            version = coordinate_reference(selection) or 'unverified'
            reference = (reference_paths(ROOT,version) if coordinate_reference(selection) else
                         {key:Path('/nonexistent-chip-reference') for key in ('fasta','gff3','gene2go','gene2kegg')})
            selected_fai = run_root / 'results/01_genotype_qc/reference' / f'B73_{version}.fa.fai'
            env.update(FASTA=str(reference['fasta']), FAI=str(selected_fai),
                       GS_REFERENCE_FAI=str(selected_fai), GS_GFF3=str(reference['gff3']),
                       GS_GENE2GO=str(reference['gene2go']), GS_GENE2KEGG=str(reference['gene2kegg']),
                       GS_REFERENCE_VERSION=version)
            env['GS_ANALYSIS_MODE'] = 'chip' if is_chip(selection) else 'reference'
            env['GS_COORDINATE_VERSION']=coordinate_reference(selection) or 'unknown'
            if selection:
                env.update(GS_BATCHES=",".join(selection["batches"]), GS_TRAIN_BATCH=selection["train_batch"], GS_PREDICT_BATCHES=",".join(selection["prediction_batches"]), GS_TRAITS=",".join(selection["traits"]), GS_SELECTION_TRAIT=selection["selection_trait"], GS_SITES_JSON=json.dumps(selection["sites"]))
                env.update(GS_WEATHER_MODE=selection.get('weather_mode','environmental'),GS_WEATHER_META_JSON=json.dumps(selection.get('weather_metadata',{})))
            if is_chip(selection) and not coordinate_reference(selection):
                env['SKIP_LD'] = '1'
            if selection and stage == '07_gwas':
                train = selection['train_batch']
                env.update(GS_BATCHES=train, GS_SITES_JSON=json.dumps({train: selection['sites'][train]}))
            state = {"status": "running", "signature": sig, "started_at": dt.datetime.now().isoformat(), "command": command, "log": str(log_path)}
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2))
            print(f"[RUN] {stage}: {' '.join(command)}", flush=True)
            with log_path.open("w") as log:
                process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                with process.stdout:
                    for line in process.stdout:
                        print(line, end="", flush=True)
                        log.write(line)
                        log.flush()
                code = process.wait()
            if code == 0 and not outputs_ready(stage, run_root, selection):
                code = 2
                print(f"[ERROR] 阶段未生成全部预期结果: {stage}", file=sys.stderr)
            state.update(status="completed" if code == 0 else "failed", exit_code=code, ended_at=dt.datetime.now().isoformat())
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2))
            if code:
                print(f"[ERROR] {stage} 失败，日志: {log_path}", file=sys.stderr)
                return code
        return 0
    finally:
        lock_handle.close()

if __name__ == "__main__":
    raise SystemExit(main())
