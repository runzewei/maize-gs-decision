"""Content-based weather identification for intake and read-only inspection.

Weather records are date-by-site observations, not sample phenotypes. No
sample identifier is fabricated, and inspection never binds a batch.
"""
import importlib.util,math,re
from functools import lru_cache
from pathlib import Path

DATE_META={'YEAR','MO','MM','MONTH','DY','DD','DAY','DOY','DATE','DATETIME','TIME','YYYYMMDD'}
WEATHER_FACTORS={'T2M','T2M_MAX','T2M_MIN','TMAX','TMIN','TMEAN','TEMPERATURE','TEMP',
                 'PRECTOTCORR','PRECIP','PRECIPITATION','RAIN','RH2M','HUMIDITY',
                 'ALLSKY_SFC_SW_DWN','SOLAR','WS2M','GWETROOT'}
REQUIRED={'YYYYMMDD','T2M_MAX','T2M_MIN','T2M','PRECTOTCORR','RH2M','ALLSKY_SFC_SW_DWN','WS2M','GWETROOT'}
SAMPLE_IDS={'OFFSPRING_ID','SAMPLE_ID','SAMPLE','IID','TAXA','ID','样本ID','材料编号','样本编号','材料ID'}

def normalized(value):return str(value).strip().lstrip('\ufeff').upper()

def looks_like_weather(headers,id_column=None):
    names={normalized(c) for c in headers}
    if names&SAMPLE_IDS:return False
    if id_column and normalized(id_column) not in DATE_META:return False
    date=bool(names&{'DATE','DATETIME','TIME','YYYYMMDD'}) or ('YEAR' in names and ('DOY' in names or bool(names&{'MM','MO','MONTH'}) and bool(names&{'DD','DY','DAY'})))
    return date and len(names&WEATHER_FACTORS)>=2

@lru_cache(maxsize=1)
def _date_parser():
    path=Path(__file__).resolve().parent/'scripts/08_prediction/weather_dates.py'
    spec=importlib.util.spec_from_file_location('_maizegs_intake_weather_dates',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.parse_weather_dates

def describe_weather(path,headers,records,reader_info=None):
    import pandas as pd
    values=[]
    for n,row in enumerate(records,2):
        if n>100002:raise ValueError('单个天气文件超过10万行，请按地点与生育期分开')
        if None in row or any(v is None for v in row.values()):raise ValueError('天气文件第'+str(n)+'行列数与表头不同')
        values.append(row)
    frame=pd.DataFrame(values,columns=headers)
    if frame.empty:raise ValueError('天气文件没有记录')
    clean=[str(c).strip().lstrip('\ufeff') for c in headers]
    if len(clean)!=len(set(normalized(c) for c in clean)):raise ValueError('天气表头有重复列')
    frame.columns=clean;lookup={normalized(c):c for c in clean}
    dates,source=_date_parser()(frame,lookup.get('YYYYMMDD'))
    invalid=int(dates.isna().sum());valid=dates.dropna().sort_values();unique=valid.drop_duplicates()
    duplicates=int(valid.duplicated().sum());gap=int((unique.diff().dt.days.dropna()-1).clip(lower=0).sum())
    start=unique.min().date().isoformat() if len(unique) else None
    end=unique.max().date().isoformat() if len(unique) else None
    years=sorted(set(int(v) for v in unique.dt.year))
    factors={};metadata=DATE_META|{'LON','LAT','LONGITUDE','LATITUDE','SITE','LOCATION','BATCH','INDEX'}
    for col in clean:
        if normalized(col) in metadata:continue
        numeric=pd.to_numeric(frame[col],errors='coerce');literal=frame[col].astype(str).str.strip()
        missing=literal.str.lower().isin({'','na','nan','n/a','null','none','--','.'})|numeric.isin([-999,-9999])
        finite=numeric.map(lambda x:bool(pd.notna(x) and math.isfinite(float(x))))
        factors[col]={'numeric':int((finite&~missing).sum()),'missing':int(missing.sum()),'invalid':int((~finite&~missing).sum())}
    required_missing=sorted(REQUIRED-set(clean))
    required_bad={c:v for c,v in factors.items() if c in REQUIRED and (v['missing'] or v['invalid'])}
    errors=[]
    if invalid:errors.append('无法解析'+str(invalid)+'条日期')
    if duplicates:errors.append('重复日期'+str(duplicates)+'条，请核对是否混入多个地点')
    if gap:errors.append('生育期窗口内部缺少'+str(gap)+'个日历日；无需补全年365天')
    if required_missing:errors.append('默认模型缺少气象列：'+str(required_missing))
    if required_bad:errors.append('默认模型所需气象列含缺失或异常：'+str(required_bad))
    if len(years)>1:errors.append('含多个来源年份，请明确生育期情景并按现有模型支持范围拆分')
    if len(unique)<5:errors.append('生育期不足5天，不能完成现有积温分段')
    numeric_columns=[c for c,v in factors.items() if v['numeric']]
    hint=re.search(r'(?:weather|天气|气象)[_-](\d{4})[_-]([A-Za-z0-9_-]+)(?:\.(?:csv|tsv|txt|xlsx))?(?:\.gz)?$',Path(path).name,re.I)
    result={'kind':'weather','columns':clean,'row_count':len(frame),'date_column':source,'date_start':start,'date_end':end,
            'unique_days':len(unique),'invalid_dates':invalid,'duplicate_dates':duplicates,'missing_calendar_days':gap,
            'years':years,'factor_count':len(numeric_columns),'weather_columns':factors,'missing_model_columns':required_missing,
            'registration_ready':not errors,'requires_sample_id':False,
            'association':'天气按日期、地点和批次关联；不参与基因型—表型样本ID配对。各地点使用自己的完整生育期，不要求365天。',
            'note':'内容已识别为天气；文件名仅作地点提示，上传/核对不等于已绑定或登记到批次。',**(reader_info or {})}
    if hint:result['filename_hint']={'year':int(hint[1]),'site':hint[2].split('.')[0],'requires_explicit_batch_binding':True}
    if errors:result['error']='；'.join(errors)
    return result
