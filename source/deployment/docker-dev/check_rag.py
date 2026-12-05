"""Offline embedding and retrieval test against the mounted Docker index copy."""
import json
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(root))
for flag in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
    if os.environ.get(flag) != "1":
        raise SystemExit(f"Expected {flag}=1")
index = root / "knowledge/vector_db"
if not (index / ".docker-copy.json").is_file():
    raise SystemExit("未发现索引副本标记，停止检查，避免打开原库。请使用 compose.rag.yaml。")

import chromadb
import torch
from sentence_transformers import SentenceTransformer

manifest = json.loads((index / "build_manifest.json").read_text(encoding="utf-8"))
client = chromadb.PersistentClient(path=str(index))
collection = client.get_collection("maize_literature", embedding_function=None)
count = collection.count()
if count != int(manifest["indexed_chunks"]):
    raise SystemExit(f"片段数不一致：database={count}, manifest={manifest['indexed_chunks']}")
print(f"PASS: Chroma {chromadb.__version__}, chunks={count}", flush=True)
print("加载本地 BGE-M3（CPU），首次加载可能需要等待……", flush=True)
model = SentenceTransformer(str(root / "models/bge-m3"), device="cpu", local_files_only=True)
question = "What is genomic selection in maize breeding?"
vectors = model.encode([question], normalize_embeddings=True).tolist()
found = collection.query(query_embeddings=vectors, n_results=min(3, count),
                         include=["documents", "metadatas", "distances"])
if not found["ids"] or not found["ids"][0]:
    raise SystemExit("没有返回检索结果")
for number, (document, metadata) in enumerate(zip(found["documents"][0], found["metadatas"][0]), 1):
    print(f"\n[{number}] {(metadata or {}).get('source', 'unknown')}")
    print((document or "")[:220].replace("\n", " "))

# Reuse the already-loaded model to test the application's model-path fallback
# and retrieval adapter without loading a second copy of the weights.
from decision import knowledge
status = knowledge.index_status(root)
if Path(status.get("model", "")).resolve() != (root / "models/bge-m3").resolve():
    raise SystemExit(f"应用模型路径解析异常：{status.get('model')}")
knowledge._model = lambda name: model
rows = knowledge.vector_search(question, root, limit=3, fetch_k=3, queries=[question])
if not rows:
    raise SystemExit("应用检索接口没有返回结果")
print(f"\nPASS: 离线向量检索与应用检索接口，共返回 {len(rows)} 条。torch={torch.__version__}")
print("尚未验证大模型 API 回复质量；此测试不调用外部大模型。")
