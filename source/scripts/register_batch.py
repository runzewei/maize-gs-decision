#!/usr/bin/env python3
"""Register large user VCF/TSV/weather files already present on the server."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from decision.uploads import register_cohort

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--batch', required=True, help='例如 2025_trial')
parser.add_argument('--role', choices=['train', 'predict'], required=True)
parser.add_argument('--train-batch', help='预测批次所用的已登记训练批次')
parser.add_argument('--reference-version', choices=['v3', 'v4', 'v5'], default='v3',
                    help='VCF 实际使用的 B73 参考版本；预测批次须与训练批次相同')
parser.add_argument('--vcf', type=Path, required=True)
parser.add_argument('--genotype-format', choices=['auto', 'hapmap', 'vcf'], default='auto',
                    help='--vcf 可传入 HapMap；.hmp.txt/.hmp.txt.gz 默认自动识别')
parser.add_argument('--phenotype', type=Path, help='训练批次必填；预测批次可省略，届时生成无实测值的样本记录')
parser.add_argument('--analysis-mode', choices=['chip','reference'], default='reference')
parser.add_argument('--marker-namespace', default='', help='芯片模式必填，同来源位点定义与导出编码使用同一标识')
parser.add_argument('--genotype-origin', choices=['measured','parent_derived','unknown'], default='unknown')
parser.add_argument('--sample-year',type=int,help='材料/试验年份，与批次名称独立')
parser.add_argument('--weather-mode',choices=['auto','observed','historical_scenario','genotype_only'],default='auto')
parser.add_argument('--coordinate-version',choices=['v3','v4','v5'],help='芯片SNP坐标的来源版本声明，不执行坐标转换')
parser.add_argument('--coordinate-evidence',default='',help='坐标版本来源依据，声明版本时必填')
parser.add_argument('--parents', type=Path, help='预测批次可选：offspring_id/female_id/male_id 对应 CSV 或 TSV')
parser.add_argument('--weather', type=Path, nargs='+', default=[], help='预测批次仅 VCF 时可沿用训练批次同年份地点天气')
parser.add_argument('--traits', default='', help='可选，逗号分隔；训练默认识别数值字段，预测默认继承')
args = parser.parse_args()
try:
    audit = register_cohort(ROOT, args.batch, args.role, args.vcf, args.phenotype,
                            args.weather, [x.strip() for x in args.traits.split(',') if x.strip()], args.train_batch,
                            parent_file=args.parents, reference_version=args.reference_version,
                            genotype_format=args.genotype_format, analysis_mode=args.analysis_mode,
                            marker_namespace=args.marker_namespace, genotype_origin=args.genotype_origin,
                            sample_year=args.sample_year,weather_mode=args.weather_mode,
                            coordinate_version=args.coordinate_version,coordinate_evidence=args.coordinate_evidence)
except (OSError, ValueError) as error:
    parser.error(str(error))
print(json.dumps(audit, ensure_ascii=False, indent=2))
