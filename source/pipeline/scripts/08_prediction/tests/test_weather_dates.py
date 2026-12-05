#!/usr/bin/env python3
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import pandas as pd
from weather_dates import parse_weather_dates
for values in [['20230612','20230613'],['20230612.0','20230613.0'],['2023-06-12','2023-06-13'],['2023/06/12','2023/06/13'],['20230612','2023-06-13']]:
    dates,source=parse_weather_dates(pd.DataFrame({'YYYYMMDD':values}),'YYYYMMDD')
    assert dates.tolist()==list(pd.date_range('2023-06-12',periods=2)),(values,dates)
for df in [pd.DataFrame({'YEAR':[2023,2023],'MM':[6,6],'DD':[12,13]}),pd.DataFrame({'YEAR':[2023,2023],'DOY':[163,164]}),pd.DataFrame({'YYYYMMDD':['invalid','invalid'],'YEAR':[2023,2023],'MM':[6,6],'DD':[12,13]})]:
    dates,_=parse_weather_dates(df,'YYYYMMDD');assert dates.tolist()==list(pd.date_range('2023-06-12',periods=2))
dates,_=parse_weather_dates(pd.DataFrame({'YYYYMMDD':['wrong','20230613']}),'YYYYMMDD');assert dates.isna().sum()==1
dates,_=parse_weather_dates(pd.DataFrame({'YYYYMMDD':['20230612','20230612']}),'YYYYMMDD');assert dates.duplicated().sum()==1
print('PASS: compact, numeric .0, ISO, slash, mixed, YEAR+MM+DD, YEAR+DOY, invalid-primary fallback; invalid/duplicate dates remain detectable.')
