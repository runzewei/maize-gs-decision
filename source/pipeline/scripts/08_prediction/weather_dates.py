"""Step-05-compatible date parsing plus explicit failure diagnostics."""
import re
import pandas as pd

def norm(v):
    return re.sub(r'[^A-Z0-9]+','',str(v).upper())

def parse_weather_dates(raw,preferred=None):
    lookup={norm(c):c for c in raw.columns}
    names=[]
    if preferred and preferred in raw:names.append(preferred)
    names += [lookup[k] for k in ['DATE','DATETIME','TIME','YYYYMMDD'] if k in lookup and lookup[k] not in names]
    attempted=[]
    for name in names:
        value=raw[name].astype('string').str.strip().str.replace(r'\.0$','',regex=True)
        compact=value.str.fullmatch(r'\d{8}').fillna(False)
        if compact.all():result=pd.to_datetime(value,format='%Y%m%d',errors='coerce')
        else:
            # Per-row compact/ISO parsing handles mixed formatting without
            # interpreting a numeric YYYYMMDD as nanoseconds from 1970.
            result=pd.Series(pd.NaT,index=raw.index,dtype='datetime64[ns]')
            if compact.any():result.loc[compact]=pd.to_datetime(value[compact],format='%Y%m%d',errors='coerce')
            if (~compact).any():result.loc[~compact]=pd.to_datetime(value[~compact],format='mixed',errors='coerce')
        attempted.append((result,name))
        if result.notna().all():return result.dt.normalize(),name
    if 'YEAR' in lookup and any(k in lookup for k in ['MO','MM','MONTH']) and any(k in lookup for k in ['DY','DD','DAY']):
        cols=[lookup['YEAR'],lookup[next(k for k in ['MO','MM','MONTH'] if k in lookup)],lookup[next(k for k in ['DY','DD','DAY'] if k in lookup)]]
        result=pd.to_datetime({k:pd.to_numeric(raw[v],errors='coerce') for k,v in zip(['year','month','day'],cols)},errors='coerce')
        attempted.append((result,'+'.join(cols)))
        if result.notna().all():return result.dt.normalize(),'+'.join(cols)
    if 'YEAR' in lookup and 'DOY' in lookup:
        year=pd.to_numeric(raw[lookup['YEAR']],errors='coerce')
        doy=pd.to_numeric(raw[lookup['DOY']],errors='coerce')
        valid=year.notna()&doy.notna()&(year%1==0)&(doy%1==0)&doy.between(1,366)
        result=pd.Series(pd.NaT,index=raw.index,dtype='datetime64[ns]')
        compact=year[valid].astype(int).astype(str)+doy[valid].astype(int).astype(str).str.zfill(3)
        result.loc[valid]=pd.to_datetime(compact,format='%Y%j',errors='coerce')
        # Day 366 in a non-leap year may roll into the next year; reject it.
        wrong=result.notna()&(result.dt.year!=year)
        result.loc[wrong]=pd.NaT
        attempted.append((result,'YEAR+DOY'))
        if result.notna().all():return result.dt.normalize(),'YEAR+DOY'
    if attempted:
        result,name=max(attempted,key=lambda t:t[0].notna().sum())
        return result.dt.normalize(),name
    raise ValueError('没有可识别日期列；支持DATE/DATETIME/TIME/ YYYYMMDD、YEAR+MM+DD、YEAR+DOY')
