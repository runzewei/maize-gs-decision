#!/usr/bin/env python3
"""Select training-QC markers from original aligned VCFs without recoding alleles."""
import argparse
import gzip
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile


def records(path):
    opener = gzip.open if str(path).endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        for row in fh:
            yield row


def key(row):
    fields = row.split("\t", 5)
    if len(fields) < 5:
        raise ValueError("Malformed VCF variant row")
    return fields[0], fields[1], fields[3], fields[4]


def selected_keys(path):
    keys = [key(row) for row in records(path) if not row.startswith("#")]
    if not keys:
        raise ValueError(f"PLINK2 retained zero markers: {path}")
    if len(set(keys)) != len(keys):
        raise ValueError("PLINK2 output contains duplicate CHROM:POS:REF:ALT markers")
    return set(keys)


def available_selected_keys(path, wanted):
    """Inspect exact allele keys without estimating QC from prediction samples."""
    found = set()
    for row in records(path):
        if row.startswith("#"):
            continue
        marker = key(row)
        if marker in wanted:
            if marker in found:
                raise ValueError(f"Duplicate retained marker in {path}: {marker}")
            found.add(marker)
    return found


def write_batch(source, destination, wanted, use_bgzip, reference_order=None):
    tmp = destination.with_name(destination.name + ".tmp")
    observed = []
    total = 0
    samples = 0
    found_header = False
    ranks = {marker: index for index, marker in enumerate(reference_order)} if reference_order is not None else None
    if ranks is not None and (len(ranks) != len(reference_order) or set(ranks) != wanted):
        raise ValueError("Reference marker order must contain each selected marker exactly once")
    # Store full original records on disk so reordering does not recode GTs,
    # change sample columns, or require an entire large VCF in memory.
    database_path = destination.with_name(destination.name + '.rows.sqlite')
    database = sqlite3.connect(database_path) if ranks is not None else None
    if database is not None:
        database.execute('CREATE TABLE rows (rank INTEGER PRIMARY KEY, record TEXT NOT NULL)')
    with tmp.open("wb") as output:
        if use_bgzip:
            process = subprocess.Popen(["bgzip", "-c"], stdin=subprocess.PIPE, stdout=output)
            writer = process.stdin
        else:
            process = None
            writer = gzip.GzipFile(fileobj=output, mode="wb")
        try:
            for row in records(source):
                if row.startswith("#CHROM\t"):
                    samples = len(row.rstrip("\r\n").split("\t")) - 9
                    found_header = True
                if row.startswith("#"):
                    writer.write(row.encode("utf-8"))
                    continue
                if not found_header:
                    raise ValueError(f"Missing #CHROM header in {source}")
                total += 1
                marker = key(row)
                if marker in wanted:
                    observed.append(marker)
                    if database is None:
                        writer.write(row.encode("utf-8"))
                    else:
                        try:
                            database.execute('INSERT INTO rows VALUES (?, ?)', (ranks[marker], row))
                        except sqlite3.IntegrityError as error:
                            raise ValueError(f"Duplicate retained marker in {source}: {marker}") from error
            if database is not None:
                for (row,) in database.execute('SELECT record FROM rows ORDER BY rank'):
                    writer.write(row.encode('utf-8'))
        finally:
            writer.close()
            code = process.wait() if process is not None else 0
            if database is not None:
                database.close()
                database_path.unlink(missing_ok=True)
    if code != 0:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"bgzip failed for {source} (exit {code})")
    if not found_header or samples <= 0 or len(observed) != len(wanted) or set(observed) != wanted:
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Filtered marker set not present exactly once in {source}; "
                         f"retained_rows={len(observed)}, expected={len(wanted)}")
    if len(set(observed)) != len(observed):
        tmp.unlink(missing_ok=True)
        raise ValueError(f"Duplicate retained marker in {source}")
    reordered = reference_order is not None and observed != reference_order
    if reference_order is not None:
        observed = list(reference_order)
    os.replace(tmp, destination)
    return observed, {"input_markers": total, "retained_markers": len(observed),
                      "samples": samples, "compression": "BGZF" if use_bgzip else "gzip",
                      "output": str(destination), "reordered_to_training": reordered}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--filtered-train", type=Path, required=True)
    parser.add_argument("--input-root", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, required=True)
    parser.add_argument("--train-batch", required=True)
    parser.add_argument("--batches", nargs="+", required=True)
    args = parser.parse_args()
    batches = args.batches
    if not batches or batches[0] != args.train_batch or len(set(batches)) != len(batches):
        parser.error("训练批次必须为批次列表的第一项，且批次不得重复")
    out = args.output_root
    out.mkdir(parents=True, exist_ok=True)
    training_qc_keys = selected_keys(args.filtered_train)
    wanted = training_qc_keys.copy()
    coverage = {}
    for batch in batches:
        source = args.input_root / batch / "genotype.vcf.gz"
        available = available_selected_keys(source, training_qc_keys)
        coverage[batch] = len(available)
        wanted.intersection_update(available)
    if not wanted:
        raise ValueError("所选批次不存在训练质控后精确共同 SNP；请核对参考版本、CHROM、POS、REF 和 ALT。")
    removed = len(training_qc_keys) - len(wanted)
    print(f"[INFO] Training QC retained {len(training_qc_keys)} SNPs; "
          f"exact common SNPs across selected batches: {len(wanted)}; "
          f"excluded non-shared training SNPs: {removed}.")
    use_bgzip = shutil.which("bgzip") is not None
    if not use_bgzip:
        print("[INFO] bgzip absent: writing standard gzip .vcf.gz files "
              "(readable sequentially by PLINK2; not tabix-indexable).")
    summary = {"filter_basis": f"{args.train_batch} training genotypes only",
               "plink2_filter": {"snps_only": True, "maf": 0.05, "geno": 0.2},
               "marker_alignment": {"policy": "exact_intersection_after_training_qc",
                                    "key": ["CHROM", "POS", "REF", "ALT"],
                                    "output_order": "training_vcf",
                                    "training_qc_markers": len(training_qc_keys),
                                    "common_markers": len(wanted),
                                    "excluded_nonshared_training_markers": removed,
                                    "available_training_qc_markers_by_batch": coverage},
               "cohorts": {}}
    reference_order = None
    with tempfile.TemporaryDirectory(prefix="stage01_", dir=out) as staging_name:
        staging = Path(staging_name)
        for batch in batches:
            source = args.input_root / batch / "genotype.vcf.gz"
            destination = staging / f"{batch}.filtered.vcf.gz"
            observed, metadata = write_batch(source, destination, wanted, use_bgzip, reference_order)
            if reference_order is None:
                reference_order = observed
            elif observed != reference_order:
                raise ValueError(f"Retained markers are not in identical order: {args.train_batch} vs {batch}")
            metadata["output"] = str(out / destination.name)
            summary["cohorts"][batch] = metadata
            print(f"{batch}: {metadata['input_markers']} -> {metadata['retained_markers']} SNPs; "
                  f"{metadata['samples']} samples; reordered_to_training={metadata['reordered_to_training']}")
        for batch in batches:
            name = f"{batch}.filtered.vcf.gz"
            os.replace(staging / name, out / name)
    with (out / "snp_positions.tsv").open("w", encoding="utf-8") as fh:
        fh.write("Chromosome\tPosition\n")
        for chrom, pos, _, _ in reference_order:
            fh.write(f"{chrom}\t{pos}\n")
    (out / "filter_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(f"{len(batches)} cohorts share {len(reference_order)} markers with identical allele orientation and order.")


if __name__ == "__main__":
    main()
