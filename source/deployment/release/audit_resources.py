"""Read-only inventory of resources needed by a fresh MaizeGS deployment.

Does not import ML packages, open Chroma, modify files or call external APIs.
File presence is reported as presence, never as a scientific validation result.
"""
import argparse
import ast
import csv
import json
from pathlib import Path

DEFAULT_REFERENCES = {
    "v3": ("B73_RefGen_v3.fa", "geno_annotation_v3.gff3", "GENE2GO_RefGen_v3.tsv", "GENE2KEGG_RefGen_v3.tsv"),
    "v4": ("B73v4/B73v4.fa", "B73v4/B73v4_Zm00001d.2.gff3.gz", "GENE2GO_RefGen_v4.tsv", "GENE2KEGG_RefGen_v4.tsv"),
    "v5": ("B73v5/B73v5.fa", "B73v5/B73v5_Zm00001eb.1.gff3.gz", "GENE2GO_RefGen_v5.tsv", "GENE2KEGG_RefGen_v5.tsv"),
}


def nonempty(path):
    return path.is_file() and path.stat().st_size > 0


def references(root):
    source = root / "pipeline/reference.py"
    if source.is_file():
        for node in ast.parse(source.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FILES" for t in node.targets):
                return ast.literal_eval(node.value)
    return DEFAULT_REFERENCES


def audit(root):
    model, index, papers = (root / name for name in ("models/bge-m3", "knowledge/vector_db", "knowledge/papers"))
    result = {"root": str(root), "scope": "Read-only file inventory; not a retrieval, model-quality, license or scientific validation."}
    required_model = ["modules.json", "config.json", "tokenizer.json"]
    model_missing = [name for name in required_model if not nonempty(model / name)]
    modules_path = model / "modules.json"
    if nonempty(modules_path):
        try:
            for module in json.loads(modules_path.read_text(encoding="utf-8")):
                if str(module.get("type", "")).endswith("Pooling"):
                    relative = str(Path(module.get("path", "")) / "config.json")
                    if not nonempty(model / relative):
                        model_missing.append(relative)
        except (ValueError, TypeError, AttributeError):
            model_missing.append("modules.json: invalid")
    weights = {name: (model / name).stat().st_size for name in ("pytorch_model.bin", "model.safetensors") if nonempty(model / name)}
    if not weights or max(weights.values()) < 1_000_000_000:
        model_missing.append("complete BGE-M3 weight file")
    manifest_path = index / "build_manifest.json"
    manifest = {}
    manifest_error = None
    if nonempty(manifest_path):
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            if not isinstance(manifest, dict):
                manifest = {}
                manifest_error = "build_manifest.json must be an object"
        except ValueError as exc:
            manifest_error = str(exc)
    else:
        manifest_error = "build_manifest.json missing or empty"
    sources = {path.relative_to(papers).as_posix() for path in papers.rglob("*")
               if path.is_file() and path.suffix.lower() in {".pdf", ".md", ".txt"}} if papers.is_dir() else set()
    documents = manifest.get("documents", {})
    indexed = set(documents) if isinstance(documents, (dict, list)) else set()
    try:
        chunks = int(manifest.get("indexed_chunks", 0) or 0)
    except (TypeError, ValueError):
        chunks = 0
        manifest_error = "indexed_chunks is not a valid integer"
    index_files_present = nonempty(index / "chroma.sqlite3") and manifest_error is None
    result["rag"] = {
        "model_missing": model_missing, "weight_bytes": weights,
        "index_files_present": index_files_present, "manifest_error": manifest_error,
        "manifest_documents": manifest.get("indexed_documents"), "manifest_chunks": manifest.get("indexed_chunks"),
        "paper_files": len(sources), "indexed_sources_missing_from_papers": len(indexed - sources),
        "paper_files_not_in_manifest": len(sources - indexed),
        "original_model_path": manifest.get("embedding_model"),
        "resource_files_present": not model_missing and index_files_present and chunks > 0,
        "note": "Chroma count, vector dimension, source licensing, and retrieval relevance not checked.",
    }
    ref = root / "00_input/reference"
    result["reference_versions"] = {}
    for version, (fasta, gff, go, kegg) in references(root).items():
        items = {"fasta": ref / fasta, "gff3": ref / gff,
                 "gene2go": ref / "functional_annotation" / go,
                 "gene2kegg": ref / "functional_annotation" / kegg}
        result["reference_versions"][version] = {
            "missing": [str(path.relative_to(root)) for path in items.values() if not nonempty(path)],
            "files_present": all(nonempty(path) for path in items.values()),
            "note": "Assembly identity, annotation coverage and coordinate conversion not verified.",
        }
    prior = root / "00_input/prior/mapping/prior_snps_window_10000.tsv"
    header = []
    if nonempty(prior):
        with prior.open(encoding="utf-8-sig") as handle:
            header = next(csv.reader(handle, delimiter="\t"), [])
    result["prediction_prior"] = {
        "file_present": nonempty(prior), "required_columns_present": {"CHROM", "POS", "REF", "ALT"}.issubset(header),
        "note": "Current stage-08 preflight requires this file. Prior provenance and independence remain to be checked.",
    }
    cohorts = []
    base = root / "00_input"
    for vcf in (base / "genotype/offspring_common").glob("*/genotype.vcf.gz"):
        batch = vcf.parent.name
        phenotype = base / "phenotype" / batch / "phenotype_raw.tsv"
        cohorts.append({"batch": batch, "vcf_present": nonempty(vcf), "phenotype_present": nonempty(phenotype),
                        "weather_file_count": len(list((base / "environment/daily" / batch).glob("weather*_*.csv")))})
    result["input_batch_file_summary"] = cohorts
    result["fresh_prediction_requirement"] = "Register a training batch before a prediction batch; this release does not ship a verified pre-trained inference package."
    result["not_checked"] = ["External LLM credentials or connectivity", "Analysis execution", "Multi-user isolation", "Resource redistribution permissions"]
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("/opt/app"))
    arguments = parser.parse_args()
    print(json.dumps(audit(arguments.root), ensure_ascii=False, indent=2))
