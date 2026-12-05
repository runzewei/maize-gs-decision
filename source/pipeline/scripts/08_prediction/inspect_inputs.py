#!/usr/bin/env python3
"""Inventory actual v8 inputs without choosing ambiguous sources."""
import gzip,json
from pathlib import Path
import pandas as pd
from core import args,load,out,log
a=args();c=load(a);base=Path(c['root'])/'00_input';records=[]
if not base.is_dir():raise SystemExit(f'目录不存在: {base}')
for p in sorted(base.rglob('*')):
    if not (p.is_file() or p.is_symlink()):continue
    rec={'path':str(p),'physical_target':str(p.resolve()),'is_symlink':p.is_symlink(),'kind':'other','columns':[]}
    if not p.exists():rec['error']='broken symlink';records.append(rec);continue
    try:
        if p.name.endswith(('.vcf','.vcf.gz')):
            rec['kind']='vcf';rec['common_name_hint']=any(s in p.name.lower() for s in ['common','shared','aligned'])
            op=gzip.open if p.name.endswith('.gz') else open
            with op(p,'rt') as f:
                for line in f:
                    if line.startswith('#CHROM'):
                        ids=line.rstrip().split('\t')[9:];rec['sample_count']=len(ids);rec['first_sample_ids']=ids[:5];break
        elif p.suffix.lower() in ['.tsv','.csv','.txt']:
            t=pd.read_csv(p,sep=None,engine='python',dtype=str,nrows=3,keep_default_na=False)
            rec['columns']=list(t.columns)
            if any(s.endswith(('_5000','_6500')) for s in t.columns):rec['kind']='phenotype_candidate'
            elif any(s.lower() in ['date','datetime','time','tmax','tmin','temperature_2m_max','temperature_2m_min'] for s in t.columns):rec['kind']='weather_candidate'
            else:rec['kind']='table'
    except Exception as e:rec['error']=str(e)
    records.append(rec)
    print(f'[{rec["kind"]}] {p}',flush=True)
    if rec['columns']:print('  columns: '+', '.join(rec['columns']),flush=True)
    if rec['kind']=='vcf':print(f'  samples={rec.get("sample_count")} common_name_hint={rec.get("common_name_hint")}',flush=True)
    if rec['is_symlink']:print('  symlink target: '+rec['physical_target'],flush=True)
report=out(c,'audit/v8_input_inventory.json');report.write_text(json.dumps(records,ensure_ascii=False,indent=2))
log(f'清单已保存 {report}')
log('不自动选择raw/QC/共同SNP文件。请根据上游流程指定每批共同VCF、表型与weather_pattern。')
