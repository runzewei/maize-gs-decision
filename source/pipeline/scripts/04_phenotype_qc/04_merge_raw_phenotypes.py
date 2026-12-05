#!/usr/bin/env python3
"""Merge original per-site phenotype CSVs into three batch-wide raw TSVs."""
import csv
import os
import sys
import tempfile
from collections import Counter
from pathlib import Path

SITES = {
    "2023": ("PuC", "XuY", "YaL", "YuL"),
    "2024_v1": ("AnY", "XiX", "YaL"),
    "2024_v2": ("XuY", "YaL", "YuL"),
}
KEYS = ("year", "batch", "site", "offspring_id", "female_id", "male_id")
ALIASES = {
    "offspring_id": "offspring_id", "子代": "offspring_id", "子代编号": "offspring_id",
    "female_id": "female_id", "母本": "female_id", "母本编号": "female_id",
    "male_id": "male_id", "父本": "male_id", "父本编号": "male_id",
    "year": "year", "batch": "batch", "site": "site",
}


def header_name(value):
    name = value.strip().lstrip("\ufeff")
    return ALIASES.get(name, name)


def read_site(path, batch, site):
    last_error = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames:
                    raise ValueError(f"Empty CSV: {path}")
                names = [header_name(x) for x in reader.fieldnames]
                if len(set(names)) != len(names) or any(not x for x in names):
                    raise ValueError(f"Empty or conflicting normalized header in {path}: {names}")
                if "offspring_id" not in names:
                    raise ValueError(f"offspring_id column missing in {path}: {names}")
                if not any(x not in KEYS for x in names):
                    raise ValueError(f"Phenotype columns missing in {path}")
                rows = []
                for line_no, original in enumerate(reader, start=2):
                    if None in original or any(value is None for value in original.values()):
                        raise ValueError(f"Malformed CSV row in {path}, line {line_no}")
                    row = dict(zip(names, original.values()))
                    offspring = row["offspring_id"].strip()
                    if not offspring:
                        raise ValueError(f"Blank offspring_id in {path}, line {line_no}")
                    for field, expected in (("year", batch[:4]), ("batch", batch), ("site", site)):
                        if field in row and row[field].strip() and row[field].strip() != expected:
                            raise ValueError(f"{field} differs from path in {path}, line {line_no}: {row[field]!r}")
                    row.update(year=batch[:4], batch=batch, site=site, offspring_id=offspring)
                    row.setdefault("female_id", "")
                    row.setdefault("male_id", "")
                    row["source_file"] = path.name
                    rows.append(row)
                if not rows:
                    raise ValueError(f"No data rows in {path}")
                return rows, [x for x in names if x not in KEYS]
        except UnicodeDecodeError as error:
            last_error = error
    raise ValueError(f"Cannot decode {path} as UTF-8 or GB18030: {last_error}")


def write_tsv(path, columns, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent, text=True)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=columns, delimiter="\t", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(root):
    input_root = root / "00_input" / "phenotype"
    compiled = {}
    summary = []
    # Preflight every file before changing any batch-wide output.
    for batch, sites in SITES.items():
        rows = []
        traits = []
        for site in sites:
            path = input_root / batch / "raw_sites" / f"{site}_phenotype.csv"
            if not path.is_file():
                raise FileNotFoundError(path)
            site_rows, site_traits = read_site(path, batch, site)
            rows.extend(site_rows)
            for trait in site_traits:
                if trait == "source_file":
                    raise ValueError(f"Reserved column source_file in {path}")
                if trait not in traits:
                    traits.append(trait)
            counts = Counter(row["offspring_id"] for row in site_rows)
            summary.append({"batch": batch, "site": site, "source_file": str(path),
                            "rows": len(site_rows), "unique_offspring": len(counts),
                            "duplicate_site_offspring": sum(n - 1 for n in counts.values()),
                            "blank_female_id": sum(not row["female_id"].strip() for row in site_rows),
                            "blank_male_id": sum(not row["male_id"].strip() for row in site_rows)})
        compiled[batch] = (rows, list(KEYS) + traits + ["source_file"])
    for batch, (rows, columns) in compiled.items():
        path = input_root / batch / "phenotype_raw.tsv"
        write_tsv(path, columns, rows)
        print(f"[INFO] {batch}: {len(rows)} rows, {len(columns) - len(KEYS) - 1} phenotype/other columns -> {path}")
    audit = root / "results" / "04_phenotype_qc" / "tables" / "phenotype_raw_import_summary.tsv"
    write_tsv(audit, list(summary[0]), summary)
    print(f"[DONE] Import summary: {audit}")
    print("[INFO] Existing phenotype.tsv inputs were not modified.")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 04_merge_raw_phenotypes.py /hdd3/wrz/runze_v8")
    try:
        main(Path(sys.argv[1]).resolve())
    except (OSError, ValueError, csv.Error) as error:
        sys.exit(f"[ERROR] {error}")
