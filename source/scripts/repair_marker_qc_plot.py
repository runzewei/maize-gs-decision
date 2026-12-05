#!/usr/bin/env python3
"""Add a coordinate-free QC plot to an old completed stage 01 without refitting."""
import argparse
import importlib.util
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from pipeline.chip_policy import coordinate_reference
import json

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);args=p.parse_args()
    script=Path(__file__).resolve().parents[1]/'pipeline/scripts/01_genotype_qc/01_plot_marker_qc.py'
    spec=importlib.util.spec_from_file_location('marker_plot',script);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    selection=json.loads((args.run/'selection.json').read_text())
    module.draw(args.run, bool(coordinate_reference(selection)))
    print(args.run/'results/01_genotype_qc/figures/marker_qc_overview.svg')
