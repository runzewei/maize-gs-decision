#!/usr/bin/env python3
"""Strictly align already-filtered VCF rows; merge samples for exploratory PCA."""
import argparse
import csv
import gzip
import json
from contextlib import ExitStack
from itertools import zip_longest
from pathlib import Path


def records(stream, batch):
    samples = None
    for line in stream:
        if line.startswith("#CHROM"):
            samples = line.rstrip("\n").split("\t")[9:]
            if not samples or len(samples) != len(set(samples)):
                raise ValueError(f"Invalid sample IDs in {batch}")
            break
    if samples is None:
        raise ValueError(f"Missing VCF header: {batch}")
    def variants():
        for line in stream:
            if line.startswith("#"):
                continue
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 9 + len(samples):
                raise ValueError(f"Malformed VCF row in {batch}: {fields[:2]}")
            yield fields
    return samples, variants()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--input-dir", required=True, type=Path)
    p.add_argument("--batches", nargs="+", required=True)
    p.add_argument("--vcf", required=True, type=Path)
    p.add_argument("--metadata", required=True, type=Path)
    p.add_argument("--summary", required=True, type=Path)
    args = p.parse_args()
    if len(args.batches) < 2 or len(set(args.batches)) != len(args.batches):
        p.error("Provide one training batch followed by distinct prediction batches")
    args.vcf.parent.mkdir(parents=True, exist_ok=True)
    args.metadata.parent.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        streams = [stack.enter_context(gzip.open(args.input_dir / f"{b}.filtered.vcf.gz", "rt"))
                   for b in args.batches]
        parsed = [records(s, b) for s, b in zip(streams, args.batches)]
        sample_lists = [item[0] for item in parsed]
        iterators = [item[1] for item in parsed]
        total_samples = sum(map(len, sample_lists))
        with args.metadata.open("w", newline="") as fh:
            writer = csv.writer(fh, delimiter="\t")
            writer.writerow(["sample_id", "original_id", "batch", "role"])
            for b, samples in zip(args.batches, sample_lists):
                for orig in samples:
                    writer.writerow([f"{orig}__{b}", orig, b,
                                     "training" if b == args.batches[0] else "validation"])
        kept = skipped = total = 0
        seen = set()
        with gzip.open(args.vcf, "wt", compresslevel=4) as out:
            out.write("##fileformat=VCFv4.2\n")
            for c in range(1, 11):
                out.write(f"##contig=<ID={c}>\n")
            out.write('##FORMAT=<ID=GT,Number=1,Type=String,Description="Genotype">\n')
            samples = [f"{sample}__{b}" for b, xs in zip(args.batches, sample_lists) for sample in xs]
            out.write("\t".join(["#CHROM", "POS", "ID", "REF", "ALT", "QUAL", "FILTER", "INFO", "FORMAT", *samples]) + "\n")
            for rows in zip_longest(*iterators):
                if any(row is None for row in rows):
                    raise ValueError("VCFs contain different numbers of markers")
                keys = [(r[0], r[1], r[3], r[4]) for r in rows]
                if any(k != keys[0] for k in keys[1:]):
                    raise ValueError(f"Marker mismatch or order difference near {keys[0]}: {keys}")
                total += 1
                chrom, pos, ref, alt = keys[0]
                norm = chrom.removeprefix("Chr").removeprefix("chr")
                if norm not in {str(i) for i in range(1, 11)}:
                    skipped += 1
                    continue
                key = (norm, pos, ref, alt)
                if key in seen:
                    raise ValueError(f"Duplicate variant: {key}")
                seen.add(key)
                geno = []
                for row, cohort in zip(rows, sample_lists):
                    fmt = row[8].split(":")
                    if "GT" not in fmt:
                        raise ValueError(f"Missing GT in {keys[0]}")
                    index = fmt.index("GT")
                    for sample in row[9:]:
                        parts = sample.split(":")
                        gt = parts[index] if len(parts) > index else "."
                        if gt not in ("0/0", "0/1", "1/0", "1/1", "0|0", "0|1", "1|0", "1|1", "./.", ".|."):
                            raise ValueError(f"Unexpected GT {gt} at {keys[0]}")
                        geno.append(gt)
                assert len(geno) == total_samples
                marker_id = f"{norm}:{pos}:{ref}:{alt}"
                out.write("\t".join([norm, pos, marker_id, ref, alt, ".", "PASS", ".", "GT", *geno]) + "\n")
                kept += 1
        if kept < 2:
            raise ValueError("Not enough main-chromosome SNPs for PCA")
    report = {"batches": dict(zip(args.batches, map(len, sample_lists))),
              "samples": total_samples, "input_variants": total,
              "main_chromosome_variants": kept, "non_main_chromosome_variants": skipped}
    args.summary.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report))


if __name__ == "__main__":
    main()
