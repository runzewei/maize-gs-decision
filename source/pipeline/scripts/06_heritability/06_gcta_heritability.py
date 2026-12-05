#!/usr/bin/env python3
"""Estimate within-site SNP heritability with GCTA from observed phenotypes."""
from __future__ import annotations

import argparse
import json
import csv
import gzip
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

BATCHES = {"2023": ("PuC", "XuY", "YaL", "YuL"),
           "2024_v1": ("AnY", "XiX", "YaL"),
           "2024_v2": ("XuY", "YaL", "YuL")}
if os.getenv("GS_SITES_JSON"):
    BATCHES = {batch: tuple(sites) for batch, sites in json.loads(os.environ["GS_SITES_JSON"]).items()}
KEY_COLUMNS = {"year", "batch", "site", "offspring_id", "female_id", "male_id",
               "source_file", "source_row"}
LABELS = {"2023": "2023", "2024_v1": "2024 v1", "2024_v2": "2024 v2"}


def require(path: Path) -> Path:
    if not path.is_file() or path.stat().st_size == 0:
        raise FileNotFoundError(f"Input is missing or empty: {path}")
    return path


def find_genotype(root: Path, batch: str) -> Path:
    prefixes = (root / "results" / "01_genotype_qc" / "common_filtered",
                root / "01_qc" / "genotype" / "common_filtered")
    names = (f"{batch}.filtered.vcf.gz",) + (("2023_train_plink_filter.vcf.gz",) if batch == "2023" else ())
    candidates = [directory / name for directory in prefixes for name in names]
    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size:
            return candidate
    raise FileNotFoundError(f"Filtered common VCF absent for {batch}; checked: {candidates}")


def read_phenotype(path: Path, batch: str) -> tuple[pd.DataFrame, list[str]]:
    df = pd.read_csv(require(path), sep="\t", dtype=str, keep_default_na=False)
    needed = {"batch", "site", "offspring_id"}
    if not needed.issubset(df.columns):
        raise ValueError(f"Missing columns {sorted(needed - set(df))} in {path}")
    if df.empty or (df.batch != batch).any():
        raise ValueError(f"Empty file or mismatched batch in {path}")
    if (df.offspring_id.str.strip() == "").any():
        raise ValueError(f"Blank offspring ID in {path}")
    if df.duplicated(["site", "offspring_id"]).any():
        raise ValueError(f"Duplicate site/offspring_id in {path}")
    unexpected = sorted(set(df.site) - set(BATCHES[batch]))
    if unexpected:
        raise ValueError(f"Unexpected sites in {path}: {unexpected}")
    traits = [c for c in df.columns if c not in KEY_COLUMNS and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", c) and c not in {"source_file", "row_in_input"}]
    if not traits:
        raise ValueError(f"No registered numeric trait columns in {path}")
    for c in traits:
        values = df[c].str.strip().replace({"": np.nan, "NA": np.nan, "NaN": np.nan})
        converted = pd.to_numeric(values, errors="coerce")
        if (values.notna() & converted.isna()).any():
            raise ValueError(f"Nonnumeric value in {path}, column {c}; rerun step 04")
        if np.isinf(converted).any():
            raise ValueError(f"Infinite phenotype value in {path}, column {c}")
        df[c] = converted
    return df, traits


def open_vcf(path: Path):
    with path.open("rb") as f:
        compressed = f.read(2) == b"\x1f\x8b"
    return gzip.open(path, "rt") if compressed else path.open("rt")


def normalized_vcf(source: Path, target: Path) -> tuple[set[str], int]:
    """Convert B73 Chr1..Chr10 to numeric GCTA autosomes, preserving all genotypes."""
    samples: list[str] = []
    count = 0
    with open_vcf(source) as original, target.open("w") as output:
        for line in original:
            if line.startswith("##"):
                if line.startswith("##contig=<ID="):
                    line = re.sub(r"(##contig=<ID=)(?:chr)(0?[1-9]|10)(?=[,>])",
                                  lambda m: m.group(1) + str(int(m.group(2))), line, flags=re.I)
                output.write(line)
            elif line.startswith("#CHROM\t"):
                fields = line.rstrip("\n").split("\t")
                samples = fields[9:]
                if not samples or len(samples) != len(set(samples)):
                    raise ValueError(f"Missing or duplicated VCF sample IDs in {source}")
                output.write(line)
            elif line.startswith("#"):
                output.write(line)
            else:
                if not samples:
                    raise ValueError(f"Missing #CHROM header in {source}")
                fields = line.rstrip("\n").split("\t", 5)
                if len(fields) < 5:
                    raise ValueError(f"Malformed VCF record in {source}")
                chrom = re.sub(r"^chr", "", fields[0], flags=re.I)
                if not chrom.isdigit() or not 1 <= int(chrom) <= 10:
                    raise ValueError(f"Unexpected chromosome {fields[0]!r} in {source}; require Chr1..Chr10")
                fields[0] = str(int(chrom))
                output.write("\t".join(fields) + "\n")
                count += 1
    if not samples or not count:
        raise ValueError(f"Empty genotype VCF: {source}")
    return set(samples), count


def run(cmd: list[str], log: Path) -> tuple[bool, str]:
    with log.open("w") as out:
        out.write("Command: " + " ".join(cmd) + "\n\n")
        out.flush()
        result = subprocess.run(cmd, stdout=out, stderr=subprocess.STDOUT, check=False)
    if result.returncode:
        return False, f"exit={result.returncode}; log={log}"
    return True, ""


def bed_and_grm(batch: str, source: Path, out: Path, plink: str, gcta: str,
                threads: int, pheno_ids: set[str], rebuild: bool):
    work = out / "work" / batch
    logdir = out / "logs" / batch
    work.mkdir(parents=True, exist_ok=True)
    logdir.mkdir(parents=True, exist_ok=True)
    bfile = work / "genotype"
    grm = work / "grm"
    sample_file = work / "vcf_sample_ids.txt"
    need_bed = rebuild or not all(require_ready(bfile, ext) for ext in (".bed", ".bim", ".fam")) or not sample_file.exists()
    if need_bed:
        temp = work / "normalized_chromosomes.vcf"
        try:
            geno_ids, n_variants = normalized_vcf(require(source), temp)
            sample_file.write_text("\n".join(sorted(geno_ids)) + "\n")
            print(f"[INFO] {batch}: {len(geno_ids)} VCF samples, {n_variants} SNPs")
            ok, message = run([plink, "--vcf", str(temp), "--chr-set", "10",
                               "--snps-only", "just-acgt", "--make-bed", "--threads", str(threads),
                               "--out", str(bfile)], logdir / "plink2.log")
            if not ok:
                raise RuntimeError(f"PLINK2 failed for {batch}: {message}")
        finally:
            temp.unlink(missing_ok=True)
    else:
        geno_ids = set(sample_file.read_text().splitlines())
    if not geno_ids:
        raise ValueError(f"No sample IDs for {batch}")
    missing_ids = pheno_ids - geno_ids
    if missing_ids:
        raise ValueError(f"{batch}: {len(missing_ids)} phenotype IDs absent in VCF; first: {sorted(missing_ids)[:5]}")
    if not require_ready(grm, ".grm.id") or not all(require_ready(grm, x) for x in (".grm.bin", ".grm.N.bin")) or rebuild or need_bed:
        ok, message = run([gcta, "--bfile", str(bfile), "--autosome-num", "10",
                           "--autosome", "--make-grm", "--out", str(grm),
                           "--thread-num", str(threads)], logdir / "make_grm.log")
        if not ok:
            raise RuntimeError(f"GCTA GRM failed for {batch}: {message}")
    grm_ids = pd.read_csv(require(Path(str(grm) + ".grm.id")), sep=r"\s+", header=None, dtype=str)
    if grm_ids.shape[1] != 2 or grm_ids[1].duplicated().any():
        raise ValueError(f"Invalid/ambiguous GRM IDs in {grm}.grm.id")
    grm_map = dict(zip(grm_ids[1], grm_ids[0]))
    if pheno_ids - grm_map.keys():
        raise ValueError(f"{batch}: phenotype ID absent from GRM: {sorted(pheno_ids-grm_map.keys())[:5]}")
    return grm, grm_map


def require_ready(prefix: Path, suffix: str) -> bool:
    path = Path(str(prefix) + suffix)
    return path.is_file() and path.stat().st_size > 0


def parse_hsq(path: Path) -> tuple[float, float, int | None, float | None]:
    if not require_ready(path.with_suffix(""), ".hsq"):
        raise ValueError(f"Missing or empty GCTA .hsq: {path}")
    h2 = se = lrt_p = None
    n = None
    for line in path.read_text().splitlines():
        parts = line.split()
        if not parts:
            continue
        if parts[0] == "V(G)/Vp" and len(parts) >= 3:
            h2, se = float(parts[1]), float(parts[2])
        elif parts[0] == "n" and len(parts) >= 2:
            n = int(float(parts[1]))
        elif parts[0] == "Pval" and len(parts) >= 2:
            lrt_p = float(parts[1])
    if h2 is None or se is None or not math.isfinite(h2) or not math.isfinite(se) or se < 0:
        raise ValueError(f"No valid V(G)/Vp estimate in {path}")
    return h2, se, n, lrt_p


def plot_heatmap(data: pd.DataFrame, traits: list[str], out: Path) -> None:
    plt.rcParams.update({"font.family": "DejaVu Sans", "pdf.fonttype": 42,
                         "axes.edgecolor": "#D6E1E9", "figure.facecolor": "white"})
    widths = [max(3.2, .9 * len(sites)) for sites in BATCHES.values()]
    fig, grid = plt.subplots(1, len(BATCHES), figsize=(max(6, sum(widths)), max(5.2, 1.1 * len(traits) + 1.8)),
                             gridspec_kw={"width_ratios": widths}, sharey=True, squeeze=False)
    axes = grid[0]
    palette = plt.get_cmap("YlGnBu").copy()
    palette.set_bad("#E9EDF1")
    artist = None
    for ax, (batch, sites) in zip(axes, BATCHES.items()):
        matrix = np.full((len(traits), len(sites)), np.nan)
        rows = {}
        for i, trait in enumerate(traits):
            for j, site in enumerate(sites):
                row = data.loc[(data.batch == batch) & (data.site == site) & (data.trait == trait)]
                if row.empty:
                    continue
                rec = row.iloc[0]
                rows[(i, j)] = rec
                if rec.status == "ok" and np.isfinite(rec.h2) and 0 <= rec.h2 <= 1:
                    matrix[i, j] = rec.h2
        artist = ax.imshow(np.ma.masked_invalid(matrix), cmap=palette, vmin=0, vmax=1, aspect="auto")
        ax.set_title(LABELS.get(batch, batch), fontsize=14, weight="bold", color="#21354B", pad=17)
        ax.set_xticks(range(len(sites)), sites, fontsize=10, color="#253748")
        ax.set_yticks(range(len(traits)), traits, fontsize=10, color="#253748")
        ax.tick_params(length=0, axis="both", pad=8)
        ax.set_xticks(np.arange(-0.5, len(sites), 1), minor=True)
        ax.set_yticks(np.arange(-0.5, len(traits), 1), minor=True)
        ax.grid(which="minor", linewidth=2, color="white")
        ax.tick_params(which="minor", length=0)
        for (i, j), rec in rows.items():
            if np.isfinite(matrix[i, j]):
                ink = "white" if rec.h2 >= 0.68 else "#183145"
                ax.text(j, i-0.1, f"{rec.h2:.2f}", ha="center", va="center",
                        fontsize=11, weight="bold", color=ink)
                ax.text(j, i+0.22, f"({rec.se:.2f})", ha="center", va="center",
                        fontsize=8.5, color=ink)
            else:
                ax.text(j, i, "—", ha="center", va="center", fontsize=12, color="#82929E")
    fig.suptitle("SNP-based heritability across sites and densities", fontsize=17,
                 weight="bold", color="#21354B", y=0.975)
    fig.subplots_adjust(left=0.09, right=0.97, top=0.87, bottom=0.27, wspace=0.14)
    cax = fig.add_axes((0.31, 0.17, 0.38, 0.025))
    cb = fig.colorbar(artist, cax=cax, orientation="horizontal", ticks=[0, .25, .5, .75, 1])
    cb.set_label("SNP-based h² (0–1)", fontsize=10, color="#253748")
    fig.text(.5, .078, "Cell: h² (standard error)  ·  grey: insufficient observed data or REML did not converge",
             ha="center", color="#526579", fontsize=9)
    fig.text(.5, .045, "Batch-specific offspring GRM; observed phenotypes by site; estimates are not significance tests.",
             ha="center", color="#526579", fontsize=8.5)
    fig.savefig(out / "snp_heritability_heatmap.pdf")
    fig.savefig(out / "snp_heritability_heatmap.png", dpi=300)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--plink", default="plink2")
    parser.add_argument("--gcta", default="gcta64")
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--min-n", type=int, default=30)
    parser.add_argument("--rebuild-grm", action="store_true")
    args = parser.parse_args()
    if args.threads < 1 or args.min_n < 3:
        parser.error("--threads must be >= 1 and --min-n >= 3")
    for program in (args.plink, args.gcta):
        if not shutil.which(program):
            parser.error(f"Executable not found in PATH: {program}")
    root = args.root.resolve()
    out = root / "results" / "06_heritability"
    for part in ("work", "logs", "pheno", "reml", "tables", "figures"):
        (out / part).mkdir(parents=True, exist_ok=True)
    source_dir = root / "results" / "04_phenotype_qc" / "processed"
    cohorts = {}
    all_traits = set()
    for batch in BATCHES:
        frame, traits = read_phenotype(source_dir / f"{batch}.observed.tsv", batch)
        cohorts[batch] = frame
        all_traits.update(traits)
    order = {"YD": 0, "PH": 1, "EH": 2}
    traits = sorted(all_traits, key=lambda t: (order.get(t.rsplit("_", 1)[0], 3),
                                               t, 0))
    selected = [x for x in os.getenv("GS_TRAITS", "").split(",") if x]
    if selected:
        missing = set(selected) - set(traits)
        if missing:
            parser.error(f"Selected trait columns missing: {sorted(missing)}")
        traits = selected
    all_rows = []
    for batch, sites in BATCHES.items():
        frame = cohorts[batch]
        vcf = find_genotype(root, batch)
        grm, grm_map = bed_and_grm(batch, vcf, out, args.plink, args.gcta,
                                    args.threads, set(frame.offspring_id), args.rebuild_grm)
        for site in sites:
            location = frame[frame.site == site]
            if location.empty:
                print(f"[WARN] No phenotype rows for {batch}/{site}", file=sys.stderr)
            for trait in traits:
                record = {"batch": batch, "site": site, "trait": trait,
                          "n_observed": 0, "n_unique_values": 0, "n_gcta": np.nan,
                          "h2": np.nan, "se": np.nan, "lrt_p": np.nan,
                          "status": "", "detail": ""}
                if trait not in location.columns:
                    record["status"] = "trait_absent"
                else:
                    measured = location.loc[location[trait].notna(), ["offspring_id", trait]]
                    record["n_observed"] = len(measured)
                    record["n_unique_values"] = measured[trait].nunique()
                    if len(measured) < args.min_n:
                        record["status"] = "insufficient_n"
                    elif record["n_unique_values"] < 2:
                        record["status"] = "zero_variance"
                    else:
                        dest = out / "pheno" / batch / site
                        dest.mkdir(parents=True, exist_ok=True)
                        pheno = dest / f"{trait}.phen"
                        with pheno.open("w") as writer:
                            for iid, value in measured.itertuples(index=False, name=None):
                                writer.write(f"{grm_map[iid]}\t{iid}\t{float(value):.15g}\n")
                        prefix = out / "reml" / batch / site / trait
                        prefix.parent.mkdir(parents=True, exist_ok=True)
                        logfile = out / "logs" / batch / f"{site}_{trait}.log"
                        ok, message = run([args.gcta, "--grm", str(grm), "--pheno", str(pheno),
                                           "--reml", "--out", str(prefix),
                                           "--thread-num", str(args.threads)], logfile)
                        if not ok:
                            record.update(status="reml_failed", detail=message)
                        else:
                            try:
                                h2, se, n_gcta, lrt_p = parse_hsq(Path(str(prefix) + ".hsq"))
                                record.update(h2=h2, se=se, n_gcta=n_gcta,
                                              lrt_p=lrt_p if lrt_p is not None else np.nan,
                                              status="ok" if 0 <= h2 <= 1 else "out_of_range")
                                if n_gcta is not None and n_gcta != len(measured):
                                    record.update(status="n_mismatch", detail=f"GCTA n={n_gcta}; observed={len(measured)}")
                            except (ValueError, OSError) as exc:
                                record.update(status="parse_failed", detail=str(exc))
                all_rows.append(record)
                if record["status"] != "ok":
                    print(f"[WARN] {batch}/{site}/{trait}: {record['status']} {record['detail']}")
        print(f"[INFO] {batch}: completed {len(sites)} sites")
    result = pd.DataFrame(all_rows)
    table = out / "tables" / "snp_heritability_by_site_trait.tsv"
    result.to_csv(table, sep="\t", index=False, na_rep="NA")
    plot_heatmap(result, traits, out / "figures")
    print(f"[DONE] {table}")
    print(f"[DONE] {out/'figures'/'snp_heritability_heatmap.pdf'}")
    print(f"[DONE] {out/'figures'/'snp_heritability_heatmap.png'}")
    print(f"[INFO] Successful REML estimates: {(result.status == 'ok').sum()}/{len(result)}")


if __name__ == "__main__":
    try:
        main()
    except (FileNotFoundError, ValueError, RuntimeError) as exc:
        sys.exit(f"[ERROR] {exc}")
