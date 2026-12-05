#!/usr/bin/env python3
"""Summarize actual requested stages and failures without opening genotype data."""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.workflow import STAGE_ORDER
from pipeline.chip_policy import coordinate_reference


def load(path):
    return json.loads(path.read_text()) if path.is_file() else {}


def diagnose(root):
    selection=load(root/'selection.json');job=load(root/'ui_job.json');plan=load(root/'reviewed_plan.json')
    requested=job.get('stages') or plan.get('resolved_stages') or []
    print(json.dumps({'run':str(root),'analysis_mode':selection.get('analysis_mode','reference'),
        'coordinate_version':coordinate_reference(selection),'traits':selection.get('traits',[]),
        'requested_stages':requested},ensure_ascii=False,indent=2))
    for stage in STAGE_ORDER:
        state=load(root/'results/.state'/(stage+'.json'))
        print(stage,':',state.get('status','not_run'),'; requested=',stage in requested)
        if state.get('status') in ('failed','running'):
            logs=sorted((root/'results/logs').glob(stage+'*.log'))
            if logs:
                with logs[-1].open('rb') as handle:
                    handle.seek(max(0,logs[-1].stat().st_size-6000))
                    print(handle.read().decode('utf-8',errors='replace'))
    import csv
    from collections import Counter
    for relative in ('results/08_prediction/predictions/predictions_all.tsv',
                     'results/08_prediction/selection/best_crosses.tsv',
                     'results/08_prediction/models/training_status.tsv'):
        path=root/relative
        if path.is_file():
            with path.open() as stream:
                rows=csv.DictReader(stream,delimiter='\t')
                counts=Counter((r.get('batch',''),r.get('trait',''),r.get('status','prediction')) for r in rows)
            print(relative,json.dumps({str(k):v for k,v in counts.items()},ensure_ascii=False))
    return requested


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);a=p.parse_args();diagnose(a.run)
