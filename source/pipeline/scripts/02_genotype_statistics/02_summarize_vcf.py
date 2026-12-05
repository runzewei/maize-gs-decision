#!/usr/bin/env python3
"""Stream a filtered VCF; report biallelic diploid SNP diversity by batch."""
import csv
import gzip
import json
import sys
from pathlib import Path


def open_text(path):
    return gzip.open(path, "rt") if str(path).endswith(".gz") else open(path, "rt")


def main(vcf_path, batch, out_path):
    out = Path(out_path)
    out.mkdir(parents=True, exist_ok=True)
    n_total = n_used = n_non_biallelic = n_all_missing = n_no_gt = 0
    sample_ids = None
    sample_miss = []
    with open_text(vcf_path) as source, (out / f"{batch}.markers.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["batch", "chrom", "pos", "ref", "alt", "MR", "MAF", "PIC", "Div", "called_samples", "n_samples"])
        for line in source:
            if line.startswith("##"):
                continue
            if line.startswith("#CHROM"):
                sample_ids = line.rstrip("\n").split("\t")[9:]
                if not sample_ids or len(sample_ids) != len(set(sample_ids)):
                    raise ValueError("VCF sample IDs missing or duplicated")
                sample_miss = [0] * len(sample_ids)
                continue
            if not line.strip():
                continue
            if sample_ids is None:
                raise ValueError("VCF header missing")
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 9 + len(sample_ids):
                raise ValueError(f"Malformed variant row at {fields[:2]}")
            n_total += 1
            chrom, pos, _, ref, alt = fields[:5]
            if len(ref) != 1 or len(alt) != 1 or ref not in "ACGT" or alt not in "ACGT":
                n_non_biallelic += 1
                continue
            fmt = fields[8].split(":")
            if "GT" not in fmt:
                n_no_gt += 1
                continue
            gt_index = fmt.index("GT")
            alt_alleles = missing = called = 0
            for idx, value in enumerate(fields[9:]):
                parts = value.split(":")
                gt = parts[gt_index] if len(parts) > gt_index else "."
                alleles = gt.replace("|", "/").split("/")
                if len(alleles) != 2 or any(a == "." for a in alleles):
                    sample_miss[idx] += 1
                    missing += 1
                    continue
                if any(a not in ("0", "1") for a in alleles):
                    raise ValueError(f"Unexpected genotype {gt} at {chrom}:{pos}")
                called += 1
                alt_alleles += (alleles[0] == "1") + (alleles[1] == "1")
            if called == 0:
                n_all_missing += 1
                continue
            p = alt_alleles / (2 * called)
            q = 1 - p
            maf = min(p, q)
            div = 2 * p * q  # Nei's expected heterozygosity, without sample-size correction.
            pic = div - 2 * p * p * q * q
            writer.writerow([batch, chrom, pos, ref, alt, missing / len(sample_ids), maf, pic, div, called, len(sample_ids)])
            n_used += 1
    if sample_ids is None or n_total == 0 or n_used == 0:
        raise ValueError(f"No usable variants in {vcf_path}")
    with (out / f"{batch}.samples.tsv").open("w", newline="") as handle:
        writer = csv.writer(handle, delimiter="\t")
        writer.writerow(["batch", "sample_id", "MR", "n_markers"])
        # Per-sample MR has the same denominator as the marker statistics.
        for sample_id, missed in zip(sample_ids, sample_miss):
            writer.writerow([batch, sample_id, missed / (n_used + n_all_missing), n_used + n_all_missing])
    summary = {"batch": batch, "samples": len(sample_ids), "variants_in_vcf": n_total,
               "biallelic_sites_with_calls": n_used, "non_biallelic_or_non_acgt": n_non_biallelic,
               "missing_GT_field": n_no_gt, "biallelic_sites_all_missing": n_all_missing}
    (out / f"{batch}.summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        raise SystemExit("Usage: 02_summarize_vcf.py VCF BATCH OUTPUT_DIRECTORY")
    main(*sys.argv[1:])
