"""Verify the current versioned analysis-source baseline."""
import hashlib
import json
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
manifest = json.loads((ROOT/'config/pipeline_frozen_sha256.json').read_text(encoding='utf-8'))
errors = [name for name, expected in manifest.items()
          if not (ROOT/name).is_file() or hashlib.sha256((ROOT/name).read_bytes()).hexdigest() != expected]
if errors:
    raise SystemExit('FROZEN SOURCE MISMATCH: '+', '.join(errors))
print(f'PASS: {len(manifest)} versioned analysis files match the current source baseline.')
