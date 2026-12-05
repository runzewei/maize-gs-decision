"""Batch roles and years are metadata, not naming conventions."""
import csv
import io
import re
from pathlib import Path

BATCH_NAME = re.compile(r'^[A-Za-z0-9_\u4e00-\u9fff][A-Za-z0-9_\u4e00-\u9fff-]{0,79}$')


def legacy_year(name):
    match=re.match(r'^(20[0-9]{2})(?:_|$)',str(name))
    return int(match[1]) if match else None


def year_value(value):
    if value in (None,'','NA'):return None
    text=str(value).strip()
    if not re.fullmatch(r'[12][0-9]{3}',text):raise ValueError('年份须单独填写为四位整数，如2023')
    return int(text)


def sample_year_for(batch, phenotype=None, explicit=None):
    year=year_value(explicit)
    observed=set()
    if phenotype is not None:
        if isinstance(phenotype,(str,Path)):content=Path(phenotype).read_text(encoding='utf-8-sig')
        else:
            phenotype.seek(0)
            try:content=phenotype.read().decode('utf-8-sig')
            finally:phenotype.seek(0)
        header=content.splitlines()[0] if content.splitlines() else ''
        for row in csv.DictReader(io.StringIO(content),delimiter='\t' if '\t' in header else ','):
            found=year_value((row.get('year') or '').strip())
            if found is not None:observed.add(found)
        if len(observed)>1:raise ValueError('本批次表型包含多个年份，请分批登记')
    if year is not None and observed and observed!={year}:raise ValueError('表型year列与单独填写的年份不一致')
    return year if year is not None else next(iter(observed)) if observed else legacy_year(batch)


def configure_weather(config, selection):
    mode=selection.get('weather_mode','environmental')
    config['weather_mode']=mode
    config['weather_metadata']=selection.get('weather_metadata',{})
    if mode=='genotype_only':
        config['models']=[name for name in config['models'] if name in ('G','RKHS','DOM','GD','GP')]
        if not config['models']:raise ValueError('无天气时可使用G、RKHS、DOM、GD或GP；GP需要可用先验，GD需要辅助表型条件')
    return config
