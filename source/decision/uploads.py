"""Validate and register user cohorts under this project's 00_input directory."""
from __future__ import annotations

import csv
import gzip
import json
import math
import re
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager, closing
from pathlib import Path
from pipeline.reference import VERSIONS
from pipeline.trait_schema import TRAIT_PATTERN, METADATA, valid_trait
from pipeline.phenotype_values import parse_phenotype
from decision.pedigree import require_consistent_parents
from pipeline.batch_metadata import BATCH_NAME, sample_year_for

TRAIT_NAME = TRAIT_PATTERN
SITE_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
GT = re.compile(r"^[01.][/|][01.]$")
REQUIRED = ("offspring_id", "site", "female_id", "male_id")
WEATHER_COLUMNS = {"YYYYMMDD", "T2M_MAX", "T2M_MIN", "T2M", "PRECTOTCORR", "RH2M", "ALLSKY_SFC_SW_DWN", "WS2M", "GWETROOT"}
UNKNOWN_PARENT = {'UNRECORDED', 'UNKNOWN', 'NA', 'NAN', 'NULL', '.'}


def table_delimiter(path: Path) -> str:
    """Accept either genuine comma-separated CSV or tab-separated TSV."""
    with path.open(encoding='utf-8-sig', newline='') as handle:
        header = handle.readline().rstrip('\r\n')
    tabs, commas = header.count('\t'), header.count(',')
    if tabs and not commas:
        return '\t'
    if commas and not tabs:
        return ','
    raise ValueError(f'{path.name} 的表头无法确定 CSV/TSV 分隔符，请使用逗号或制表符')


@contextmanager
def text_vcf(path: Path):
    with path.open("rb") as probe:
        compressed = probe.read(2) == b"\x1f\x8b"
    with (gzip.open(path, "rt", encoding="utf-8") if compressed else path.open("r", encoding="utf-8")) as stream:
        yield stream


def copy_input(source, destination: Path) -> None:
    if isinstance(source, (str, Path)):
        with Path(source).open("rb") as reader, destination.open("wb") as writer:
            shutil.copyfileobj(reader, writer)
    else:
        source.seek(0)
        with destination.open("wb") as writer:
            shutil.copyfileobj(source, writer)


def phenotype_fields(source) -> list[str]:
    """List numeric phenotype candidates without importing sample metadata as traits."""
    if isinstance(source, (str, Path)):
        content = Path(source).read_text(encoding='utf-8-sig')
    else:
        source.seek(0)
        content = source.read().decode('utf-8-sig')
        source.seek(0)
    import io
    header = content.splitlines()[0] if content.splitlines() else ''
    delimiter = '\t' if '\t' in header else ','
    reader = csv.DictReader(io.StringIO(content), delimiter=delimiter)
    fields = reader.fieldnames or []
    if len(fields) != len(set(fields)):
        raise ValueError('表型表存在重复列名')
    candidates = [name for name in fields if valid_trait(name)]
    observed = {name: False for name in candidates}
    for row in reader:
        for name in candidates:
            _, classification = parse_phenotype(row.get(name))
            if classification == 'numeric':
                observed[name] = True
    # Density-suffixed phenotype fields remain visible even when entirely missing.
    # Entirely categorical free-form columns are not auto-imported as phenotypes.
    return [name for name in candidates if observed[name] or re.fullmatch(r'.+_[1-9][0-9]*', name)]


def sample_ids(vcf: Path) -> list[str]:
    with text_vcf(vcf) as stream:
        for line in stream:
            if line.startswith("#CHROM\t"):
                ids = line.rstrip("\r\n").split("\t")[9:]
                if not ids or any(not x.strip() for x in ids) or len(ids) != len(set(ids)):
                    raise ValueError("VCF 样本 ID 为空或重复")
                return ids
    raise ValueError("VCF 缺少 #CHROM 表头")


def marker_key(fields: list[str]) -> tuple[str, str, str, str]:
    chrom = re.sub(r"^chr", "", fields[0], flags=re.I)
    return chrom, fields[1], fields[3].upper(), fields[4].upper()


def extract_gt(fields: list[str], count: int) -> str:
    if len(fields) != 9 + count:
        raise ValueError("VCF 样本列数与表头不符")
    formats = fields[8].split(":")
    if "GT" not in formats:
        raise ValueError("VCF 记录缺少 GT")
    index = formats.index("GT")
    calls = []
    for sample in fields[9:]:
        parts = sample.split(":")
        call = parts[index] if index < len(parts) else "./."
        if call == ".": call = "./."
        if not GT.fullmatch(call):
            raise ValueError(f"仅支持二倍体双等位 GT，发现 {call!r}")
        calls.append(call)
    return "\t".join(calls)


def align_prediction(prediction: Path, training: Path, output: Path) -> dict:
    """Write prediction GTs in training SNP order; swap REF/ALT dosages when needed."""
    ids = sample_ids(prediction)
    with closing(sqlite3.connect(str(output.with_suffix('.sqlite')))) as db:
        db.execute("CREATE TABLE variants (chrom TEXT,pos TEXT,ref TEXT,alt TEXT,gt TEXT,PRIMARY KEY(chrom,pos,ref,alt))")
        with text_vcf(prediction) as stream:
            for line in stream:
                if line.startswith("#"): continue
                fields = line.rstrip("\r\n").split("\t")
                if len(fields) < 9: raise ValueError("上传 VCF 的位点记录不完整")
                if len(fields[3]) != 1 or len(fields[4]) != 1 or fields[4] == ".": continue
                key = marker_key(fields)
                try: db.execute("INSERT INTO variants VALUES (?,?,?,?,?)", (*key, extract_gt(fields, len(ids))))
                except sqlite3.IntegrityError as error: raise ValueError(f"上传 VCF 有重复位点 {key}") from error
        db.commit()
        total = matched = flipped = 0
        seen = set()
        with text_vcf(training) as source, gzip.open(output, "wt", encoding="utf-8") as writer:
            for line in source:
                if line.startswith("##fileformat="):
                    writer.write("##fileformat=VCFv4.2\n")
                elif line.startswith(("##contig=", "##MaizeGS_reference_status=", "##MaizeGS_reference_version=", "##INFO=<ID=PR,", "##INFO=<ID=HMS,")):
                    writer.write(line)
                elif line.startswith("#CHROM\t"):
                    writer.write("\t".join(line.rstrip("\r\n").split("\t")[:9] + ids) + "\n")
                elif line.startswith("#"):
                    continue
                else:
                    fields = line.rstrip("\r\n").split("\t")
                    key = marker_key(fields)
                    if key in seen: raise ValueError(f"训练 VCF 有重复位点 {key}")
                    seen.add(key); total += 1
                    direct = db.execute("SELECT gt FROM variants WHERE chrom=? AND pos=? AND ref=? AND alt=?", key).fetchone()
                    reverse = db.execute("SELECT gt FROM variants WHERE chrom=? AND pos=? AND ref=? AND alt=?", (key[0],key[1],key[3],key[2])).fetchone()
                    if direct and reverse: raise ValueError(f"预测 VCF 位点方向不唯一 {key}")
                    if direct: calls = direct[0]; matched += 1
                    elif reverse:
                        calls = reverse[0].translate(str.maketrans("01", "10")); matched += 1; flipped += 1
                    else: calls = "\t".join(["./."] * len(ids))
                    writer.write("\t".join(fields[:8] + ["GT", calls]) + "\n")
    output.with_suffix('.sqlite').unlink(missing_ok=True)
    if total == 0 or matched / total < .5:
        output.unlink(missing_ok=True)
        raise ValueError(f"训练 VCF 与预测 VCF 的同位点覆盖率仅 {matched}/{total}；至少需要 50%，请核对参考基因组版本和 REF/ALT")
    return {"training_markers": total, "matched_markers": matched, "flipped_alleles": flipped,
            "missing_markers": total-matched, "coverage": round(matched/total, 4), "samples": len(ids)}


def check_chip_alignment(candidate_dictionary, training_dictionary):
    """Require marker identity AND reported coordinates, literal alleles and strand agreement."""
    def records(path):
        with Path(path).open() as stream:
            result = {}
            for row in csv.DictReader(stream, delimiter='\t'):
                if row['marker_id'] in result:
                    raise ValueError('芯片标记 ID 重复：'+row['marker_id'])
                result[row['marker_id']] = row
            return result
    trained, candidates = records(training_dictionary), records(candidate_dictionary)
    train_coords = {(row['chromosome'], row['position']): name for name,row in trained.items()}
    matched = 0
    for name, row in candidates.items():
        coord = row['chromosome'], row['position']
        if coord in train_coords and train_coords[coord] != name:
            raise ValueError(f'芯片坐标相同但标记 ID 不同：{name}；不能仅凭坐标合并')
        if name not in trained:
            continue
        old = trained[name]
        if coord != (old['chromosome'], old['position']):
            raise ValueError(f'芯片标记 {name} 的声明坐标与训练批次不同')
        if set(row['source_alleles'].upper().split('/')) != set(old['source_alleles'].upper().split('/')):
            raise ValueError(f'芯片标记 {name} 的等位基因不一致；不自动互补翻链')
        strand = lambda value: 'unknown' if value in ('NA','.','?') else value
        if strand(row['source_strand']) != strand(old['source_strand']):
            raise ValueError(f'芯片标记 {name} 的链声明不同；请使用相同来源和导出编码')
        matched += 1
    if not trained or matched/len(trained) < .5:
        raise ValueError(f'同来源芯片标记覆盖率不足50%：{matched}/{len(trained)}')
    return {'chip_identity_matches':matched, 'chip_identity_rule':'namespace + ID + reported coordinate + literal allele set + strand declaration; no automatic complement'}


def normalize_phenotype(source: Path, destination: Path, batch: str, role: str, traits: list[str], ids: list[str], sample_year=None) -> list[str]:
    sample_year=sample_year_for(batch,source,sample_year)
    audit_path = destination.with_name('phenotype_missing_values.tsv')
    counts = {}
    with source.open(encoding="utf-8-sig", newline="") as reader, destination.open("w", encoding="utf-8", newline="") as writer, audit_path.open('w',encoding='utf-8',newline='') as audit_stream:
        rows = csv.DictReader(reader, delimiter=table_delimiter(source))
        if len(rows.fieldnames or []) != len(set(rows.fieldnames or [])):
            raise ValueError('表型表存在重复列名')
        if not set(REQUIRED).issubset(rows.fieldnames or []):
            raise ValueError(f"表型 CSV/TSV 必须包含 {', '.join(REQUIRED)}")
        if role == "train" and not set(traits).issubset(rows.fieldnames or []):
            raise ValueError(f"训练 TSV 缺少所选目标性状：{sorted(set(traits)-set(rows.fieldnames or []))}")
        present = [name for name in rows.fieldnames or [] if valid_trait(name) and
                   (name in traits or re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*_[1-9][0-9]*', name))]
        columns = ["year", "batch", "site", "offspring_id", "female_id", "male_id", *dict.fromkeys([*present, *traits])]
        out = csv.DictWriter(writer, fieldnames=columns, delimiter="\t"); out.writeheader()
        audit = csv.DictWriter(audit_stream,fieldnames=['batch','site','offspring_id','row_in_input','trait','raw_value','classification','normalized_value'],delimiter='\t')
        audit.writeheader()
        counts = {name:{'numeric':0,'missing_token':0,'unrecognized_text':0,'non_finite':0} for name in columns[6:]}
        sites = set(); seen = set(); measured = {name: 0 for name in traits}; valid_ids = set(ids)
        source_batches=set(); renamed_rows=0
        for row_number, record in enumerate(rows, 2):
            if None in record or any(value is None for value in record.values()):
                raise ValueError(f'表型第{row_number}条记录列数与表头不一致，请检查CSV/TSV分隔符')
            if (record.get('batch') or '').strip():
                source_batches.add(record['batch'].strip())
                if len(source_batches)>1:raise ValueError('表型包含多个来源batch，请分批登记，避免无意合并')
                renamed_rows += record['batch'].strip()!=batch
            if record.get("year") and str(record["year"]).strip() not in ('NA',str(sample_year)): raise ValueError("TSV year 与登记年份不一致")
            clean = {name: (record.get(name) or "").strip() for name in columns}
            for name in REQUIRED:
                if not clean[name]: raise ValueError(f"TSV 的 {name} 有空值")
            if not SITE_NAME.fullmatch(clean['site']): raise ValueError('地点名称只能使用英文字母、数字、下划线或连字符')
            if clean["offspring_id"] not in valid_ids: raise ValueError(f"TSV 样本 {clean['offspring_id']} 不在 VCF 中")
            if (clean["site"],clean["offspring_id"]) in seen: raise ValueError("同一地点和样本有重复表型行")
            seen.add((clean["site"],clean["offspring_id"])); sites.add(clean["site"])
            clean["year"] = str(sample_year) if sample_year is not None else 'NA'; clean["batch"] = batch
            for name in columns[6:]:
                value, classification = parse_phenotype(record.get(name))
                clean[name] = value
                counts[name][classification] += 1
                if classification != 'numeric':
                    audit.writerow(dict(batch=batch,site=clean['site'],offspring_id=clean['offspring_id'],
                                        row_in_input=row_number,trait=name,raw_value=record.get(name,''),
                                        classification=classification,normalized_value='NA'))
            for name in traits:
                if clean[name] != 'NA': measured[name] += 1
            out.writerow(clean)
    if not sites: raise ValueError("TSV 没有样本记录")
    if role == "train" and traits and not any(measured.values()):
        raise ValueError('训练批次所选性状全部缺失，没有可训练的实测值；请核对表型列和原始数据')
    require_consistent_parents(destination)
    summary = {'policy':'Unparseable or non-finite phenotype values become NA; identity and genotype fields retain strict validation.',
               'source_batches':sorted(source_batches),'registered_batch':batch,'batch_relabelled_rows':renamed_rows,
               'fields':counts, 'all_missing_traits':[name for name,stats in counts.items() if stats['numeric'] == 0],
               'coerced_values':sum(row['unrecognized_text']+row['non_finite'] for row in counts.values()),
               'missing_values':sum(sum(row.values())-row['numeric'] for row in counts.values())}
    destination.with_name('phenotype_import_summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
    return sorted(sites)


def prediction_sites(root: Path, train_batch: str) -> list[str]:
    source = root/'00_input/phenotype'/train_batch/'phenotype_raw.tsv'
    if not source.is_file():
        raise ValueError(f'训练批次 {train_batch} 缺少样本与地点表')
    with source.open(encoding='utf-8-sig', newline='') as handle:
        rows = csv.DictReader(handle, delimiter=table_delimiter(source))
        if 'site' not in (rows.fieldnames or []):
            raise ValueError(f'{source} 缺少 site 列')
        sites = sorted({(row.get('site') or '').strip() for row in rows})
    if not sites or '' in sites:
        raise ValueError(f'训练批次 {train_batch} 没有完整地点信息')
    return sites


def read_parent_map(source: Path, ids: list[str]) -> dict[str, tuple[str, str]]:
    """Require one unambiguous parent pair for every genotyped candidate."""
    with source.open(encoding='utf-8-sig', newline='') as handle:
        rows = csv.DictReader(handle, delimiter=table_delimiter(source))
        required = {'offspring_id', 'female_id', 'male_id'}
        if not required.issubset(rows.fieldnames or []):
            raise ValueError('亲本对应 CSV/TSV 必须包含 offspring_id、female_id、male_id 三列')
        mapping = {}
        for row in rows:
            child, female, male = ((row.get(key) or '').strip() for key in ('offspring_id', 'female_id', 'male_id'))
            if not child or not female or not male or female.upper() in UNKNOWN_PARENT or male.upper() in UNKNOWN_PARENT:
                raise ValueError('亲本对应 CSV/TSV 存在空 ID 或未知亲本；未知时请不上传此表')
            if child in mapping:
                raise ValueError(f'亲本对应 TSV 的子代 {child} 重复')
            mapping[child] = (female, male)
    missing, extra = set(ids)-set(mapping), set(mapping)-set(ids)
    if missing or extra:
        raise ValueError(f'亲本对应 TSV 必须与 VCF 样本一一对应；缺少 {len(missing)} 个，多出 {len(extra)} 个')
    return mapping


def pedigree_complete(path: Path, ids: list[str]) -> bool:
    pairs = {}
    with path.open(encoding='utf-8', newline='') as handle:
        for row in csv.DictReader(handle, delimiter='\t'):
            child = row['offspring_id']
            pair = (row['female_id'], row['male_id'])
            if child in pairs and pairs[child] != pair:
                raise ValueError(f'样本 {child} 在不同地点的雌雄亲本记录冲突')
            pairs[child] = pair
    return set(pairs) == set(ids) and all(
        female.upper() not in UNKNOWN_PARENT and male.upper() not in UNKNOWN_PARENT
        for female, male in pairs.values()
    )


def make_prediction_metadata(destination: Path, batch: str, ids: list[str], sites: list[str],
                             parents: dict[str, tuple[str, str]] | None = None) -> None:
    """Create unlabeled candidate rows; pedigree remains explicitly unknown."""
    with destination.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=REQUIRED, delimiter='\t')
        writer.writeheader()
        for site in sites:
            for sample in ids:
                female, male = parents[sample] if parents is not None else ('UNRECORDED', 'UNRECORDED')
                writer.writerow(dict(offspring_id=sample, site=site,
                                     female_id=female, male_id=male))


def register_cohort(root: Path, batch: str, role: str, vcf, phenotype, weather_files: list, traits: list[str],
                    train_batch: str | None = None, parent_file=None,
                    reference_version: str = 'v3', genotype_format: str = 'auto',
                    analysis_mode: str = 'reference', marker_namespace: str = '', genotype_origin: str = 'unknown',
                    sample_year=None, weather_mode='auto',coordinate_version=None,coordinate_evidence='',
                    vcf_reference_policy: str = 'compatible', hapmap_reference_policy: str = 'compatible', analysis_only: bool = False) -> dict:
    if not BATCH_NAME.fullmatch(batch) or len(batch.encode('utf-8'))>128 or role not in {"train", "predict"}:
        raise ValueError("批次名须为1–80位字母、数字、中文、下划线或连字符（UTF8最多128字节，如train/pred），角色须为train/predict")
    sample_year=sample_year_for(batch,phenotype,sample_year)
    if coordinate_version not in (None,'v3','v4','v5'):raise ValueError('坐标版本声明无效')
    if coordinate_version and not coordinate_evidence.strip():raise ValueError('声明芯片坐标版本时须记录来源依据')
    if weather_mode not in ('auto','observed','historical_scenario','genotype_only'):
        raise ValueError('天气模式无效')
    if any(not valid_trait(name) for name in traits) or len(set(traits)) != len(traits):
        raise ValueError("性状列名须以英文字母开头，仅含字母、数字、下划线，且不能与身份字段重名")
    if analysis_only and (role!='train' or phenotype is not None or traits or weather_mode!='genotype_only'):raise ValueError('仅基因型分析登记须无表型/性状并使用genotype_only')
    if not traits and not analysis_only:
        if role == 'train' and phenotype is not None:
            traits = phenotype_fields(phenotype)
        elif role == 'predict' and train_batch:
            training_table = root/'00_input/phenotype'/str(train_batch)/'phenotype_raw.tsv'
            if training_table.is_file():
                traits = phenotype_fields(training_table)
        if not traits:
            raise ValueError('没有可登记的数值性状；请检查训练表型表的列名与实测数据')
    if analysis_mode not in ('chip','reference') or genotype_origin not in ('measured','parent_derived','unknown'):
        raise ValueError('分析模式或基因型来源无效')
    if vcf_reference_policy not in ('compatible','strict'):
        raise ValueError('VCF导入校验方式无效')
    if hapmap_reference_policy not in ('compatible','strict'):
        raise ValueError('HapMap导入校验方式无效')
    if analysis_mode == 'chip':
        from pipeline.chip_policy import validate_namespace
        validate_namespace(marker_namespace)
        reference_version = 'unverified'
    elif reference_version not in VERSIONS:
        raise ValueError('参考基因组版本须为 B73 v3、v4 或 v5')
    from pipeline.hapmap import convert as convert_hapmap
    from pipeline.reference import paths as reference_paths
    source_name = str(getattr(vcf, 'name', vcf)).lower()
    if genotype_format == 'auto':
        genotype_format = 'hapmap' if source_name.endswith(('.hmp.txt', '.hmp.txt.gz')) else 'vcf'
    if genotype_format not in ('hapmap', 'vcf'):
        raise ValueError('基因型格式须为 hapmap 或 vcf')
    if parent_file is not None and (role != 'predict' or phenotype is not None):
        raise ValueError('亲本对应 TSV 仅用于不上传表型 / 样本信息 TSV 的预测批次')
    base = root/'00_input'
    genotype = base/'genotype/offspring_common'/batch
    pheno = base/'phenotype'/batch
    environment = base/'environment/daily'/batch
    if any(path.exists() for path in (genotype, pheno, environment)):
        raise ValueError(f"批次 {batch} 已存在；请使用新的批次名，避免覆盖原始输入")
    if role == 'predict':
        training = base/'genotype/offspring_common'/str(train_batch)/'genotype.vcf.gz'
        if not training.is_file(): raise ValueError("请先选择已登记的训练批次")
        training_audit_path = base/'phenotype'/str(train_batch)/'upload_audit.json'
        training_audit = json.loads(training_audit_path.read_text(encoding='utf-8')) if training_audit_path.is_file() else {}
        training_version = training_audit.get('reference_version', 'v3')
        if analysis_mode=='chip':
            if coordinate_version is not None and coordinate_version!=training_audit.get('coordinate_version'):
                raise ValueError('预测批次坐标版本声明与训练批次不同，不能自动跨版本转换')
            coordinate_version=training_audit.get('coordinate_version')
            coordinate_evidence=training_audit.get('coordinate_evidence','')
        if training_audit.get('analysis_mode','reference') != analysis_mode:
            raise ValueError('预测批次必须与训练批次采用相同分析模式')
        if analysis_mode == 'chip' and training_audit.get('marker_namespace') != marker_namespace:
            raise ValueError('预测批次的芯片来源标识必须与训练批次一致；不能跨未知来源自动合并')
        if reference_version != training_version:
            raise ValueError(f'预测批次须与训练批次使用同一参考版本：{training_version}')
    elif phenotype is None and not analysis_only:
        raise ValueError('训练批次必须上传含实测性状的 TSV')
    if weather_mode == 'auto':
        weather_mode=('observed' if weather_files else 'historical_scenario' if role=='predict' and
                      training_audit.get('weather_mode','observed')!='genotype_only' else 'genotype_only')
    if weather_mode == 'historical_scenario' and (role!='predict' or weather_files):
        raise ValueError('历史天气情景仅用于预测批次，且不同时上传目标天气')
    if weather_mode == 'genotype_only' and weather_files:
        raise ValueError('纯基因型模式不使用天气，请移除天气文件或切换模式')
    if weather_mode == 'historical_scenario' and training_audit.get('weather_mode')=='genotype_only':
        raise ValueError('训练批次没有天气，不能沿用为历史情景；可选择纯基因型预测')
    weather_year=(training_audit.get('weather_year',sample_year_for(str(train_batch))) if weather_mode=='historical_scenario' else sample_year)
    # Run this before HapMap conversion/FASTA indexing and before publishing any batch directory.
    parent_inspection = require_consistent_parents(phenotype) if phenotype is not None else None
    base.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.upload_', dir=base) as name:
        stage = Path(name)
        source_vcf = stage/'source.vcf'; source_pheno = stage/'source.tsv'
        conversion = None
        reference_audit = None
        if genotype_format == 'hapmap':
            source_hapmap = stage/('source.hmp.txt.gz' if source_name.endswith('.gz') else 'source.hmp.txt')
            copy_input(vcf, source_hapmap)
            conversion = convert_hapmap(source_hapmap, source_vcf,
                                        None if analysis_mode == 'chip' or hapmap_reference_policy=='compatible' else reference_paths(root, reference_version)['fasta'],
                                        reference_version, analysis_mode=analysis_mode,reference_policy=hapmap_reference_policy)
        elif analysis_mode=='chip':
            from pipeline.hapmap import literal_vcf_to_hapmap
            raw_vcf=stage/'original_uploaded.vcf'
            copy_input(vcf,raw_vcf)
            source_hapmap=stage/'source_from_vcf.hmp.txt'
            literal_vcf_to_hapmap(raw_vcf,source_hapmap)
            conversion=convert_hapmap(source_hapmap,source_vcf,None,'unverified',analysis_mode='chip')
            conversion['input_format']='vcf_preserved_literal_alleles'
        else:
            copy_input(vcf, source_vcf)
            reference_fasta=reference_paths(root,reference_version)['fasta']
            # Restore the original VCF upload contract: VCF REF/ALT are retained,
            # and candidates are aligned against the registered training VCF.
            # A source-declared assembly is not a claim of FASTA allele validation.
            if vcf_reference_policy=='strict':
                if not reference_fasta.is_file():raise ValueError('VCF严格参考校验需要本版本FASTA文件')
                from pipeline.genotype_audit import audit_reference
                reference_audit=audit_reference(source_vcf,reference_fasta)
                mismatches={k:v for k,v in reference_audit['counts'].items() if k not in ('ref_matches','unsupported_non_biallelic_snp') and v}
                if mismatches:
                    raise ValueError('原始VCF也与所选FASTA不符（与HapMap使用一致的参考校验）：'+
                        json.dumps({'counts':mismatches,'examples':reference_audit['examples'][:3]},ensure_ascii=False)+
                        '。当前启用了可选严格校验；如需沿用旧版VCF导入流程，请取消“额外严格校验VCF/HapMap与FASTA一致”。兼容导入按训练VCF对齐，不宣称FASTA已验证。')
        ids = sample_ids(source_vcf)
        if role == 'predict':
            overlap = set(sample_ids(training)) & set(sample_ids(source_vcf))
            if overlap:
                raise ValueError(f'预测 VCF 中有 {len(overlap)} 个样本 ID 与训练批次重复；请核对是否误把训练样本作为新候选材料')
        if phenotype is None:
            parents = None
            if parent_file is not None:
                parent_path = stage/'parents.tsv'
                copy_input(parent_file, parent_path)
                parents = read_parent_map(parent_path, ids)
            make_prediction_metadata(source_pheno, batch, ids,
                                     ['UNSPECIFIED'] if weather_mode=='genotype_only' else prediction_sites(root, str(train_batch)), parents)
        else:
            copy_input(phenotype, source_pheno)
        output_vcf = stage/'genotype.vcf.gz'
        if role == 'predict':
            chip_check = (check_chip_alignment(stage/'marker_dictionary.tsv', training.parent/'source_marker_dictionary.tsv')
                          if analysis_mode == 'chip' else {})
            audit = align_prediction(source_vcf, training, output_vcf)
            audit.update(chip_check)
        else:
            ids = sample_ids(source_vcf)
            with text_vcf(source_vcf) as reader, gzip.open(output_vcf, 'wt', encoding='utf-8') as writer:
                shutil.copyfileobj(reader, writer)
            audit = {"samples": len(ids), "alignment": "training_reference"}
        if conversion is not None:
            from pipeline.hapmap import registered_dictionary
            registered_dictionary(stage/'marker_dictionary.tsv', output_vcf, stage/'registered_marker_dictionary.tsv')
        sites = normalize_phenotype(source_pheno, stage/'phenotype_raw.tsv', batch, role, traits, sample_ids(output_vcf),sample_year)
        phenotype_summary = json.loads((stage/'phenotype_import_summary.json').read_text(encoding='utf-8'))
        pedigree_known = pedigree_complete(stage/'phenotype_raw.tsv', ids)
        found = {}
        for site in sites:
            if weather_mode=='genotype_only':continue
            matches = [file for file in weather_files if re.search(r'[_-]'+re.escape(site)+r'\.(?:csv|tsv)$', str(getattr(file, 'name', file)), re.I)]
            if weather_mode=='historical_scenario':
                matches = list((base/'environment/daily'/str(train_batch)).glob(f'weather*_{site}.csv'))
            if len(matches) != 1: raise ValueError(f"地点 {site} 需要恰好一个名称以 _{site}.csv 或 _{site}.tsv 结尾的天气文件")
            raw_weather = stage/f'raw_weather_{site}'
            target = stage/f'weather_{batch}_{site}.csv'; copy_input(matches[0], raw_weather)
            delimiter = table_delimiter(raw_weather)
            with raw_weather.open(encoding='utf-8-sig', newline='') as reader, target.open('w', encoding='utf-8', newline='') as writer:
                source_rows = csv.reader(reader, delimiter=delimiter)
                destination_rows = csv.writer(writer)
                header = next(source_rows, [])
                destination_rows.writerow(header)
                destination_rows.writerows(source_rows)
            if not WEATHER_COLUMNS.issubset(header):
                raise ValueError(f"{site} 天气 CSV 缺少列：{sorted(WEATHER_COLUMNS-set(header))}")
            found[site] = target
        created = []
        try:
            for directory in (genotype, pheno, environment):
                directory.mkdir(parents=True); created.append(directory)
            shutil.move(stage/'genotype.vcf.gz', genotype/'genotype.vcf.gz')
            if conversion is not None:
                if genotype_format=='vcf':shutil.copyfile(raw_vcf,genotype/'original_uploaded.vcf')
                shutil.copyfile(source_hapmap, genotype/source_hapmap.name)
                shutil.copyfile(stage/'marker_dictionary.tsv', genotype/'source_marker_dictionary.tsv')
                shutil.copyfile(stage/'registered_marker_dictionary.tsv', genotype/'marker_dictionary.tsv')
                shutil.copyfile(stage/'hapmap_audit.json', genotype/'hapmap_audit.json')
            shutil.move(stage/'phenotype_raw.tsv', pheno/'phenotype_raw.tsv')
            original_phenotype = 'phenotype_uploaded'+('.tsv' if table_delimiter(source_pheno) == '\t' else '.csv')
            shutil.copyfile(source_pheno, pheno/original_phenotype)
            for name in ('phenotype_missing_values.tsv','phenotype_import_summary.json'):
                shutil.copyfile(stage/name,pheno/name)
            for site, path in found.items(): shutil.move(path, environment/path.name)
            audit.update(analysis_only=analysis_only,batch=batch, role=role, train_batch=train_batch, sites=sites, traits=traits,
                         genotype_format=genotype_format, hapmap_conversion=conversion, reference_audit=reference_audit,
                         vcf_reference_policy=vcf_reference_policy if genotype_format=='vcf' and analysis_mode=='reference' else 'not_applicable',
                         hapmap_reference_policy=hapmap_reference_policy if genotype_format=='hapmap' and analysis_mode=='reference' else 'not_applicable',
                         source='user_upload',
                         reference_version=reference_version,
                         analysis_mode=analysis_mode, marker_namespace=marker_namespace if analysis_mode == 'chip' else '',
                         reference_status='unverified' if analysis_mode == 'chip' else (conversion['reference_status'] if conversion else 'alleles_checked' if reference_audit else 'declared_unchecked'),
                         genotype_origin=genotype_origin,
                         sample_year=sample_year, weather_year=None if weather_mode=='genotype_only' else weather_year,
                         weather_mode=weather_mode,
                         coordinate_version=coordinate_version,coordinate_evidence=coordinate_evidence.strip() if coordinate_version else '',
                         coordinate_status='source_declared' if coordinate_version else 'unknown',
                         phenotype_import=phenotype_summary, original_phenotype=original_phenotype,
                         parent_check={'status':'consistent','encoding_warning_rows':len(parent_inspection['encoding_warnings']) if parent_inspection else 0},
                         metadata_generated=phenotype is None,
                         pedigree_known=pedigree_known,
                         parent_map_uploaded=parent_file is not None,
                         weather_reused_from=train_batch if weather_mode=='historical_scenario' else None)
            (pheno/'upload_audit.json').write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding='utf-8')
        except Exception:
            for directory in reversed(created): shutil.rmtree(directory, ignore_errors=True)
            raise
    return audit
