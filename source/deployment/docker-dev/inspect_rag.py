"""Read-only RAG inventory; never open a Chroma client or load model weights."""
import importlib.metadata
import json
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
print("Python:", sys.executable)
print("Project:", root)
print("\n[Installed versions; no packages imported]")
for package in ("chromadb", "sentence-transformers", "torch", "transformers",
                "huggingface-hub", "PyMuPDF", "numpy", "pandas", "onnxruntime",
                "tokenizers", "protobuf", "socksio"):
    try:
        print(f"{package}=={importlib.metadata.version(package)}")
    except importlib.metadata.PackageNotFoundError:
        print(f"{package}: NOT INSTALLED")

print("\n[Paths]")
for name in ("knowledge/papers", "knowledge/vector_db", "models/bge-m3"):
    path = root / name
    print(f"{name}: exists={path.exists()}, symlink={path.is_symlink()}, target={path.resolve()}")

print("\n[Index manifest; database NOT opened]")
index = root / "knowledge/vector_db"
manifest = index / "build_manifest.json"
if manifest.is_file():
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for name in ("embedding_model", "indexed_documents", "indexed_chunks", "reranker_model"):
            print(f"{name}: {data.get(name)}")
    except (ValueError, OSError) as exc:
        print("Manifest read failed:", type(exc).__name__, str(exc))
else:
    print("build_manifest.json: MISSING")
database = index / "chroma.sqlite3"
print("chroma.sqlite3 bytes:", database.stat().st_size if database.is_file() else "MISSING")

print("\n[Local model files; weights NOT loaded]")
model = root / "models/bge-m3"
for name in ("modules.json", "config.json", "tokenizer.json", "pytorch_model.bin", "model.safetensors"):
    path = model / name
    print(f"{name}: {path.stat().st_size if path.is_file() else 'MISSING'}")
print("\nDONE: inventory only; no downloads, database writes or index rebuild.")
