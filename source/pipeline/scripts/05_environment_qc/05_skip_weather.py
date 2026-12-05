"""Record an explicit no-weather stage outcome; do not invent climate values."""
import csv
import json
import os
import sys
from pathlib import Path

root=Path(sys.argv[1]);folder=root/'results/05_environment_qc/tables';folder.mkdir(parents=True,exist_ok=True)
sites=json.loads(os.environ.get('GS_SITES_JSON','{}'))
with (folder/'environment_file_audit.tsv').open('w',newline='') as stream:
    writer=csv.DictWriter(stream,fieldnames=['batch','site','status','reason'],delimiter='\t');writer.writeheader()
    for batch,names in sites.items():
        for site in names:writer.writerow(dict(batch=batch,site=site,status='not_used',reason='genotype_only: no climate features or environment SHAP'))
(folder/'weather_usage.json').write_text(json.dumps({'status':'not_used','weather_mode':'genotype_only',
    'reason':'No weather required or used. Climate/environment interpretation is unavailable.'},indent=2))
print('[SKIP] Genotype-only prediction: no weather was read, imputed or fabricated.')
