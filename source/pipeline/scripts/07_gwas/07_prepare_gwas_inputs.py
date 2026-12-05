#!/usr/bin/env python3
"""Convert aligned VCFs + observed site phenotypes to strict GAPIT GD/GM/Y."""
from __future__ import annotations

import csv
import json
import gzip
import math
import os
import re
import sys
from pathlib import Path

BATCHES = {"2023": ("PuC", "XuY", "YaL", "YuL"),
           "2024_v1": ("AnY", "XiX", "YaL"),
           "2024_v2": ("XuY", "YaL", "YuL")}
TRAITS = ("YD_5000", "YD_6500", "PH_5000", "PH_6500", "EH_5000", "EH_6500")
if os.getenv("GS_SITES_JSON"):
    BATCHES = {batch: tuple(sites) for batch, sites in json.loads(os.environ["GS_SITES_JSON"]).items()}
if os.getenv("GS_TRAITS"):
    TRAITS = tuple(os.environ["GS_TRAITS"].split(","))


def input_vcf(root: Path, batch: str) -> Path:
    dirs = (root / "results/01_genotype_qc/common_filtered",
            root / "01_qc/genotype/common_filtered")
    names = (f"{batch}.filtered.vcf.gz",) + (("2023_train_plink_filter.vcf.gz",) if batch == "2023" else ())
    candidates = [d / n for d in dirs for n in names]
    for path in candidates:
        if path.is_file() and path.stat().st_size:
            return path
    raise FileNotFoundError(f"No filtered VCF for {batch}; searched {candidates}")


def open_vcf(path: Path):
    with path.open("rb") as handle:
        compressed = handle.read(2) == b"\x1f\x8b"
    return gzip.open(path, "rt") if compressed else path.open("r")


def normalize_chr(chrom: str) -> int:
    value = re.sub(r"^chr", "", chrom, flags=re.I)
    if not value.isdigit() or not 1 <= int(value) <= 10:
        raise ValueError(f"Unexpected chromosome {chrom!r}; expected Chr1–Chr10")
    return int(value)


def gt_code(sample: str, gt_index: int) -> str:
    fields = sample.split(":")
    if gt_index >= len(fields):
        return "NA"
    alleles = re.split(r"[|/]", fields[gt_index])
    return str(sum(map(int, alleles))) if len(alleles) == 2 and all(a in ("0", "1") for a in alleles) else "NA"


def convert_vcf(path: Path, folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    sample_ids = []
    genotype = []
    seen = set()
    markers = []
    missing_calls = 0
    with open_vcf(path) as stream, (folder / "GM.tsv").open("w", newline="") as map_file:
        gm = csv.writer(map_file, delimiter="\t")
        gm.writerow(("SNP", "Chromosome", "Position"))
        for line in stream:
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM\t"):
                sample_ids = line.rstrip("\n").split("\t")[9:]
                if not sample_ids or any(not s.strip() for s in sample_ids) or len(sample_ids) != len(set(sample_ids)):
                    raise ValueError(f"Missing or duplicate sample IDs in {path}")
                genotype = [[] for _ in sample_ids]
                continue
            if line.startswith("#"):
                continue
            if not genotype:
                raise ValueError(f"Missing #CHROM header in {path}")
            fields = line.rstrip("\n").split("\t")
            if len(fields) != len(sample_ids) + 9:
                raise ValueError(f"VCF column count mismatch in {path}")
            chrom, pos, _, ref, alt = fields[:5]
            chrom = normalize_chr(chrom)
            if len(ref) != 1 or len(alt) != 1 or ref.upper() not in "ACGT" or alt.upper() not in "ACGT":
                raise ValueError(f"Non-biallelic A/C/G/T SNP in filtered VCF at {chrom}:{pos}")
            if not pos.isdigit() or int(pos) < 1:
                raise ValueError(f"Invalid position {pos!r} in {path}")
            marker = f"{chrom}:{pos}:{ref.upper()}:{alt.upper()}"
            if marker in seen:
                raise ValueError(f"Duplicate marker {marker} in {path}")
            seen.add(marker)
            markers.append(marker)
            gt = fields[8].split(":")
            if "GT" not in gt:
                raise ValueError(f"Missing GT in FORMAT at {marker}")
            gt_index = gt.index("GT")
            for i, call in enumerate(fields[9:]):
                value = gt_code(call, gt_index)
                genotype[i].append(value)
                missing_calls += value == "NA"
            gm.writerow((marker, chrom, int(pos)))
    if not markers:
        raise ValueError(f"No SNPs in {path}")
    taxa = [f"T{i:04d}" for i in range(1, len(sample_ids) + 1)]
    with (folder / "GD.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("Taxa", *markers))
        for taxon, calls in zip(taxa, genotype):
            writer.writerow((taxon, *calls))
    with (folder / "sample_id_map.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(("offspring_id", "Taxa"))
        writer.writerows(zip(sample_ids, taxa))
    print(f"[INFO] {path.name}: {len(sample_ids)} samples × {len(markers)} SNPs; {missing_calls} missing GT")
    return dict(zip(sample_ids, taxa)), markers


def prepare_phenotypes(path: Path, batch: str, mapping: dict[str, str], folder: Path):
    if not path.is_file():
        raise FileNotFoundError(path)
    by_site = {site: [] for site in BATCHES[batch]}
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        required = {"batch", "site", "offspring_id"}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f"Missing required phenotype columns in {path}: {required-set(reader.fieldnames or [])}")
        if not (set(TRAITS) & set(reader.fieldnames)):
            raise ValueError(f"No selected phenotype columns in {path}")
        seen = set()
        for row in reader:
            site, offspring = row["site"].strip(), row["offspring_id"].strip()
            if row["batch"].strip() != batch or site not in by_site:
                raise ValueError(f"Unexpected batch/site in {path}: {row['batch']}/{site}")
            if offspring not in mapping:
                raise ValueError(f"Phenotype ID {offspring!r} absent from VCF: {batch}/{site}")
            key = site, offspring
            if key in seen:
                raise ValueError(f"Duplicate site/offspring in {path}: {key}")
            seen.add(key)
            cleaned = {"Taxa": mapping[offspring]}
            for trait in TRAITS:
                value = (row.get(trait) or "").strip()
                if value.lower() in ("", "na", "nan"):
                    cleaned[trait] = "NA"
                else:
                    try:
                        numeric = float(value)
                    except ValueError:
                        raise ValueError(f"Nonnumeric observed phenotype: {batch}/{site}/{offspring}/{trait}: {value!r}")
                    if not math.isfinite(numeric):
                        raise ValueError(f"Nonfinite phenotype: {batch}/{site}/{offspring}/{trait}")
                    cleaned[trait] = value
            by_site[site].append(cleaned)
    for site, rows in by_site.items():
        if not rows:
            raise ValueError(f"No observed phenotype rows in {path} for site {site}")
        with (folder / f"Y_{site}.tsv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=["Taxa", *TRAITS], delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)
        counts = ", ".join(f"{t}={sum(r[t] != 'NA' for r in rows)}" for t in TRAITS)
        print(f"[INFO] {batch}/{site}: {len(rows)} offspring; {counts}")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 07_prepare_gwas_inputs.py /hdd3/wrz/runze_v8")
    root = Path(sys.argv[1]).resolve()
    previous = None
    for batch in BATCHES:
        dest = root / "results/07_gwas/input" / batch
        mapping, markers = convert_vcf(input_vcf(root, batch), dest)
        if previous is not None and markers != previous:
            raise ValueError(f"Filtered SNP IDs / alleles / order differ for {batch}; rerun stage 01 alignment")
        previous = markers
        prepare_phenotypes(root / f"results/04_phenotype_qc/processed/{batch}.observed.tsv", batch, mapping, dest)


if __name__ == "__main__":
    main()
