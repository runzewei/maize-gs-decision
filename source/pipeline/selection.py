"""Discover selectable cohorts and traits without reading large VCF bodies."""
from __future__ import annotations

import csv
import hashlib
import json
import re
from pathlib import Path
from pipeline.reference import VERSIONS
from pipeline.trait_schema import TRAIT_PATTERN, valid_trait
from pipeline.batch_metadata import legacy_year



def inventory(root: Path) -> dict[str, dict]:
    base = root / "00_input"
    cohorts = {}
    for path in sorted((base / "genotype/offspring_common").glob("*/genotype.vcf.gz")):
        batch = path.parent.name
        phenotype = base / "phenotype" / batch / "phenotype_raw.tsv"
        if not phenotype.is_file():
            continue
        with phenotype.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, delimiter="\t")
            if not {"batch", "site", "offspring_id"}.issubset(reader.fieldnames or []):
                raise ValueError(f"表型文件缺少 batch/site/offspring_id: {phenotype}")
            traits = sorted(column for column in reader.fieldnames or [] if valid_trait(column))
            sites = set()
            for row in reader:
                if row["batch"] != batch:
                    raise ValueError(f"表型 batch 与目录不一致: {phenotype}")
                sites.add(row["site"].strip())
        audit_path = phenotype.parent / 'upload_audit.json'
        from pipeline.input_audit import read as read_audit
        audit = read_audit(audit_path) if audit_path.is_file() else {}
        if sites and (traits or audit.get('analysis_only') is True):
            weather_mode=audit.get('weather_mode','observed')
            weather_dir = base / "environment/daily" / batch
            patterns = []
            weather_gaps = []
            for site in sorted(sites):
                if weather_mode=='genotype_only':continue
                matches = sorted(weather_dir.glob(f"weather*_{site}.csv"))
                if not matches:
                    weather_gaps.append(site)
                    continue
                if len(matches) != 1:
                    raise ValueError(f"{batch}/{site} 天气文件应恰有一个，实际: {[p.name for p in matches]}")
                patterns.append(matches[0].name.replace(site + ".csv", "{site}.csv"))
            if weather_gaps:
                weather_mode = 'genotype_only'
                patterns = []
            if weather_mode!='genotype_only' and len(set(patterns)) != 1:
                raise ValueError(f"{batch} 各地点天气文件名格式不一致: {patterns}")
            version = audit.get('reference_version', 'v3')
            mode = audit.get('analysis_mode','reference')
            if version not in VERSIONS and not (version == 'unverified' and mode == 'chip'):
                raise ValueError(f'{batch} 的参考版本无效：{version}')
            cohorts[batch] = {"traits": traits, "sites": sorted(sites), "genotype": str(path.relative_to(root)), "phenotype": str(phenotype.relative_to(root)), "weather_pattern": "{root}/00_input/environment/daily/" + batch + "/" + patterns[0] if patterns else None, "role": audit.get("role"), "aligned_train_batch": audit.get("train_batch"), "reference_version": version}
            cohorts[batch].update(analysis_mode=mode, marker_namespace=audit.get('marker_namespace',''),
                                  reference_status=audit.get('reference_status','legacy_unchecked'),
                                  genotype_origin=audit.get('genotype_origin','unknown'))
            cohorts[batch].update(sample_year=audit.get('sample_year',legacy_year(batch)),weather_mode=weather_mode,
                                  weather_year=audit.get('weather_year',legacy_year(batch)),weather_reused_from=audit.get('weather_reused_from'),
                                  weather_gaps=weather_gaps)
            cohorts[batch].update(weather_windows=audit.get('weather_windows',{}),weather_receipts=audit.get('weather_receipts',{}),auxiliary_inputs=audit.get('auxiliary_inputs',[]))
            cohorts[batch].update(coordinate_version=audit.get('coordinate_version'),coordinate_evidence=audit.get('coordinate_evidence',''),
                                  coordinate_status=audit.get('coordinate_status','unknown'))
    return cohorts


def validate(cohorts: dict[str, dict], train: str, predict: list[str], traits: list[str],
             *, require_prediction: bool = True, require_traits: bool = True) -> dict:
    if train not in cohorts:
        raise ValueError(f"训练批次不存在: {train}; 可选: {', '.join(cohorts)}")
    if cohorts[train].get("role") == "predict":
        raise ValueError(f"{train} 是仅用于预测的批次，不能作为训练集")
    if (require_prediction and not predict) or len(set(predict)) != len(predict) or train in predict:
        raise ValueError("预测批次不能重复或与训练批次相同；基因组预测至少选择一个预测批次")
    unknown = set(predict) - set(cohorts)
    if unknown:
        raise ValueError(f"预测批次不存在: {sorted(unknown)}")
    for batch in predict:
        if cohorts[batch].get('analysis_mode','reference') != cohorts[train].get('analysis_mode','reference'):
            raise ValueError('训练与预测批次分析模式不一致')
        if cohorts[train].get('analysis_mode') == 'chip' and cohorts[batch].get('marker_namespace') != cohorts[train].get('marker_namespace'):
            raise ValueError('训练与预测批次芯片来源标识不一致')
        if cohorts[train].get('analysis_mode')=='chip' and cohorts[batch].get('coordinate_version')!=cohorts[train].get('coordinate_version'):
            raise ValueError('训练与预测批次坐标版本声明不一致，不能自动跨版本混用')
        aligned = cohorts[batch].get("aligned_train_batch")
        if aligned and aligned != train:
            raise ValueError(f"{batch} 的 SNP 是按 {aligned} 对齐的；本次须选择该训练批次")
        if cohorts[batch].get('reference_version', 'v3') != cohorts[train].get('reference_version', 'v3'):
            raise ValueError(f"{batch} 与训练批次 {train} 的参考基因组版本不一致")
    if (require_traits and not traits) or len(set(traits)) != len(traits):
        raise ValueError("表型分析至少选择一个不重复的性状")
    batches = [train, *predict]
    missing = set(traits) - set(cohorts[train]["traits"])
    if missing:
        raise ValueError(f"{train} 缺少训练目标性状列: {sorted(missing)}")
    result = {"train_batch": train, "prediction_batches": predict, "batches": batches, "traits": traits,
            "reference_version": cohorts[train].get('reference_version', 'v3'),
            "sites": {batch: cohorts[batch]["sites"] for batch in batches},
            "weather_patterns": {batch: cohorts[batch]["weather_pattern"] for batch in batches}}
    result['weather_mode']='genotype_only' if any(cohorts[batch].get('weather_mode')=='genotype_only' for batch in batches) else 'environmental'
    result['weather_metadata']={batch:{key:cohorts[batch].get(key) for key in ('sample_year','weather_mode','weather_year','weather_reused_from','weather_windows')} for batch in batches}
    if cohorts[train].get('analysis_mode') == 'chip':
        result.update(analysis_mode='chip', reference_status='unverified', marker_namespace=cohorts[train]['marker_namespace'],
                      coordinate_version=cohorts[train].get('coordinate_version'),coordinate_evidence=cohorts[train].get('coordinate_evidence',''),
                      coordinate_status=cohorts[train].get('coordinate_status','unknown'),
                      genotype_origins={batch:cohorts[batch].get('genotype_origin','unknown') for batch in batches})
    return result


def validate_model_matrix(selection, matrix):
    if not isinstance(matrix, dict) or set(matrix) != set(selection['traits']):
        raise ValueError('逐性状模型必须覆盖且仅包含本次选中的性状')
    requested = selection.get('model_variants', [])
    for names in matrix.values():
        if (not isinstance(names, list) or not names
                or any(not isinstance(name, str) or name not in requested for name in names)
                or len(set(names)) != len(names)):
            raise ValueError('每个性状须选用至少一个本次许可的模型，且模型不能重复')
    if {name for names in matrix.values() for name in names} != set(requested):
        raise ValueError('逐性状模型与本次模型列表不一致')
    return {trait: matrix[trait] for trait in selection['traits']}


def run_id(selection: dict) -> str:
    raw = json.dumps(selection, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(raw.encode()).hexdigest()[:10]
    destination = '-'.join(selection['prediction_batches']) or 'analysis'
    prefix=f"{selection['train_batch']}_to_{destination}"
    if len(prefix.encode('utf-8'))>180:prefix=prefix.encode('utf-8')[:180].decode('utf-8',errors='ignore')
    return f"{prefix}_{digest}"
