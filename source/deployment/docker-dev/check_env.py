"""Check the first development image without reading or changing project data."""
import importlib
import shutil
import subprocess
import sys

errors = []
print(f"Python: {sys.version.split()[0]} ({sys.executable})", flush=True)
for module in ("numpy", "pandas", "scipy", "matplotlib", "sklearn", "yaml",
               "streamlit", "PIL", "langgraph.graph", "langgraph.checkpoint.sqlite"):
    try:
        importlib.import_module(module)
        print(f"PASS Python: {module}", flush=True)
    except Exception as exc:
        errors.append(f"{module}: {exc}")

for command in ("bash", "Rscript", "plink2", "samtools", "PopLDdecay", "gcta64"):
    path = shutil.which(command)
    if path:
        print(f"PASS command: {command} -> {path}", flush=True)
    else:
        errors.append(f"Missing command: {command}")

if shutil.which("Rscript"):
    result = subprocess.run([
        "Rscript", "-e",
        'pkgs <- c("ggplot2", "missForest", "data.table", "circlize", "CMplot", '
        '"BGLR", "plotly", "multtest", "snpStats"); '
        'missing <- pkgs[!vapply(pkgs, requireNamespace, logical(1), quietly=TRUE)]; '
        'if(length(missing)) stop(paste("Missing R packages:", paste(missing, collapse=", "))); '
        'cat("PASS R packages\\n"); cat(R.version.string, "\\n")',
    ], text=True, capture_output=True)
    print(result.stdout, end="", flush=True)
    if result.returncode:
        errors.append(result.stderr)

if errors:
    print("\nFAILED:\n" + "\n".join(errors), file=sys.stderr)
    raise SystemExit(1)
print("\nPASS: 基础环境就绪。GAPIT、文献 RAG 和真实分析尚未验证。")
