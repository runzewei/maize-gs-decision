import csv
import re
from pathlib import Path
from collections import Counter
from decision.data_preflight import genotype

def records(path):
    with Path(path).open(encoding="utf-8-sig",newline="") as f:
        first=f.readline()
        f.seek(0)
        delimiter=next((c for c in ("\t",",",";") if c in first),None)
        reader=csv.reader(f,delimiter=delimiter) if delimiter else (line.split() for line in f)
        return [[x.strip() for x in row] for row in reader if any(x.strip() for x in row)]

def candidates(rows):
    if not rows or len({len(r) for r in rows})!=1:
        raise ValueError("亲本表为空或行列数不一致")
    if {"offspring_id","female_id","male_id"}<=set(rows[0]):
        i=rows[0].index("offspring_id")
        return {"offspring_id":[r[i] for r in rows[1:]]}
    cols=list(zip(*rows))
    out={f"第{i+1}列":list(col) for i,col in enumerate(cols)}
    if len(cols)==2:
        for sep in ("_","-","/","×","x",""):
            out["两列顺序拼接 "+repr(sep)]=[sep.join(r) for r in rows]
    return out

def audit(source,vcfs):
    rows=records(source)
    options=candidates(rows)
    result=[]
    for name,path in vcfs:
        ids=set(genotype(path)["samples"])
        scores={k:len(ids.intersection(v)) for k,v in options.items()}
        best=max(scores.values())
        result.append({"附件":name,"VCF唯一样本":len(ids),"最大交集":best,"VCF独有":len(ids)-best,
                       "候选规则":[{"规则":k,"表独有":len(set(options[k])-ids)} for k,v in scores.items() if v==best and best]})
    return result
