#!/usr/bin/env python3
"""Audit daily site weather and compare factors across sites and batches."""
from __future__ import annotations
import argparse
import json
import os
import re
import sys
from itertools import combinations
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

BATCHES = {"2023": ("PuC", "XuY", "YaL", "YuL"),
           "2024_v1": ("AnY", "XiX", "YaL"),
           "2024_v2": ("XuY", "YaL", "YuL")}
if os.getenv("GS_SITES_JSON"):
    BATCHES = {batch: tuple(sites) for batch, sites in json.loads(os.environ["GS_SITES_JSON"]).items()}
BAD_VALUES = [-999, -9999, -99, "-999", "-9999", "NA", "NaN", "nan", "", "--"]
DATE_ALIASES = ("DATE", "DATETIME", "TIME", "YYYYMMDD")
META = {"YEAR", "MO", "MM", "MONTH", "DAY", "DY", "DD", "DOY", "JULIANDAY",
        "DATE", "DATETIME", "TIME", "YYYYMMDD", "LAT", "LON", "LATITUDE", "LONGITUDE",
        "SITE", "ENVIRONMENT", "LOCATION", "ID", "INDEX"}
COLORS = {"PuC":"#BD594D", "XuY":"#258473", "YaL":"#356B9C", "YuL":"#775894",
          "AnY":"#D48D3D", "XiX":"#4E9A87"}


def norm(x):
    return re.sub(r"[^A-Z0-9]+", "", str(x).upper())


def parse_date(raw: pd.DataFrame, path: Path) -> pd.Series:
    lookup = {norm(c): c for c in raw.columns}
    name = next((lookup[k] for k in DATE_ALIASES if k in lookup), None)
    if name:
        value = raw[name].astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
        compact = value.str.fullmatch(r"\d{8}").fillna(False)
        result = pd.to_datetime(value, format="%Y%m%d", errors="coerce") if compact.all() else pd.to_datetime(value, errors="coerce")
    elif "YEAR" in lookup and any(k in lookup for k in ("MO", "MM", "MONTH")) and any(k in lookup for k in ("DY", "DD", "DAY")):
        result = pd.to_datetime(dict(year=raw[lookup["YEAR"]],
            month=raw[lookup[next(k for k in ("MO", "MM", "MONTH") if k in lookup)]],
            day=raw[lookup[next(k for k in ("DY", "DD", "DAY") if k in lookup)]]), errors="coerce")
    elif "YEAR" in lookup and "DOY" in lookup:
        year = pd.to_numeric(raw[lookup["YEAR"]], errors="coerce")
        day = pd.to_numeric(raw[lookup["DOY"]], errors="coerce")
        result = pd.to_datetime(year.astype("Int64").astype("string") +
                                day.astype("Int64").astype("string").str.zfill(3),
                                format="%Y%j", errors="coerce")
    else:
        raise ValueError(f"Date columns not recognized in {path}; supported DATE, YEAR/MO/DY, YEAR/DOY")
    if result.isna().any():
        raise ValueError(f"Unparseable dates in {path}: {int(result.isna().sum())} rows")
    return result.dt.normalize()


def resolve_folder(root: Path, batch: str, explicit: Path | None, base: Path | None) -> Path:
    if explicit is not None:
        if not explicit.is_dir():
            raise FileNotFoundError(f"Missing --env-{batch.replace('_','-')} directory: {explicit}")
        return explicit
    sources = ([base] if base else [root/"00_input"/"environment", root/"00_input"/"env"])
    candidates = []
    for src in sources:
        if src is None: continue
        candidates.extend([src/"daily"/batch, src/"daily"/batch/f"env_data_{batch}",
                           src/batch/f"env_data_{batch}", src/batch,
                           src/f"env_data_{batch}", src/batch/"weather"])
    # Batch-specific names are mandatory: never silently mix 2024_v1 and 2024_v2.
    for candidate in candidates:
        if candidate.is_dir() and any(p.is_file() and p.name.lower().startswith("weather") and p.suffix.lower()==".csv" for p in candidate.iterdir()):
            return candidate
    raise FileNotFoundError(f"No weather CSVs for {batch}. Searched: {', '.join(map(str,candidates))}. Set ENV_{batch.upper()}_DIR.")


def read_weather(path: Path, batch: str, site: str):
    raw = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            raw = pd.read_csv(path, encoding=encoding, na_values=BAD_VALUES,
                              keep_default_na=True, low_memory=False)
            break
        except UnicodeDecodeError:
            continue
    if raw is None or raw.empty: raise ValueError(f"Empty/unreadable weather file: {path}")
    dates = parse_date(raw, path)
    if dates.duplicated().any():
        raise ValueError(f"Duplicate daily dates in {path}: {dates[dates.duplicated()].head(3).tolist()}")
    lookup = {}
    ignored = []
    for col in raw.columns:
        name = norm(col)
        if name in META: continue
        values = pd.to_numeric(raw[col], errors="coerce")
        if values.notna().sum() == 0:
            ignored.append(str(col)); continue
        if name in lookup:
            raise ValueError(f"Ambiguous factor names after normalization in {path}: {lookup[name][0]} and {col}")
        lookup[name] = (str(col), values)
    if not lookup: raise ValueError(f"No numeric environment factors in {path}")
    df = pd.DataFrame({"date": dates, "batch": batch, "site": site,
                       **{name: values.astype(float) for name, (_, values) in lookup.items()}})
    df = df.sort_values("date").reset_index(drop=True)
    metadata=json.loads(os.getenv('GS_WEATHER_META_JSON','{}')).get(batch,{})
    expected_year=metadata.get('weather_year')
    if expected_year is None and re.match(r'^20[0-9]{2}(?:_|$)',batch):expected_year=int(batch[:4])
    if expected_year is not None and (df.date.dt.year != int(expected_year)).any():
        raise ValueError(f"Unexpected year in {path}, expected {expected_year}")
    gaps = df.date.diff().dt.days.dropna()
    audit = dict(batch=batch, site=site, file=str(path), n_days=len(df),
                 start_date=df.date.min().date().isoformat(), end_date=df.date.max().date().isoformat(),
                 missing_calendar_days=int((gaps-1).clip(lower=0).sum()),
                 n_factors=len(lookup), ignored_non_numeric=";".join(ignored))
    audit.update(sample_year=metadata.get('sample_year'),weather_year=expected_year,
                 weather_mode=metadata.get('weather_mode','observed'),weather_reused_from=metadata.get('weather_reused_from'))
    schema = [dict(batch=batch, site=site, factor=name, source_column=source_col,
                   file=str(path)) for name, (source_col, _) in lookup.items()]
    return df, audit, schema


def save_tsv(rows, path, columns):
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=columns).to_csv(path, sep="\t", index=False, na_rep="NA")


def holm(df, p_col, group_cols, output):
    df[output] = np.nan
    grouping = group_cols[0] if len(group_cols) == 1 else group_cols
    for _, idx in df.groupby(grouping, dropna=False, sort=False).groups.items():
        indices = list(idx)
        vals = df.loc[indices, p_col].to_numpy(dtype=float)
        valid = np.flatnonzero(np.isfinite(vals))
        if not len(valid):continue
        order = valid[np.argsort(vals[valid])]
        adjusted = np.maximum.accumulate(np.minimum(1.0, vals[order] * np.arange(len(order), 0, -1)))
        df.loc[np.array(indices)[order], output] = adjusted
    return df


def weekly_mean(df, factor):
    # Calendar weeks reduce daily serial dependence; first/last partial weeks remain exploratory.
    z = df[["date", factor]].dropna().copy()
    if z.empty:return pd.Series(dtype=float)
    week = z.date.dt.to_period("W-MON").astype(str)
    return z.groupby(week)[factor].mean()


def compare(factor, batch, site_frames):
    candidates = [(site, frame) for site, frame in site_frames.items() if factor in frame and frame[factor].notna().sum() >= 3]
    if len(candidates) < 2:return None, []
    sites = [x[0] for x in candidates]
    date_wide = pd.concat([df.set_index("date")[factor].rename(site) for site, df in candidates], axis=1, sort=True)
    complete = date_wide.dropna()
    weeks = {site: weekly_mean(df, factor) for site, df in candidates}
    weekly_wide = pd.concat([w.rename(site) for site,w in weeks.items()],axis=1,sort=True)
    common_week = weekly_wide.dropna()
    global_method, p_global, n_complete = "not_tested", np.nan, 0
    if len(sites) >= 3 and len(common_week) >= 5:
        global_method = "friedman_matched_calendar_weeks_exploratory"
        n_complete = len(common_week)
        if np.allclose(common_week.to_numpy(), common_week.iloc[:,[0]].to_numpy()):
            p_global = 1.0
        else:
            try:
                p_global = float(stats.friedmanchisquare(*(common_week[s].to_numpy() for s in sites)).pvalue)
            except ValueError: pass
    elif len(sites) >= 3 and len(complete) >= 5:
        global_method = "friedman_matched_calendar_dates_exploratory"
        n_complete = len(complete)
        if np.allclose(complete.to_numpy(), complete.iloc[:,[0]].to_numpy()):
            p_global = 1.0
        else:
            try:
                p_global = float(stats.friedmanchisquare(*(complete[s].to_numpy() for s in sites)).pvalue)
            except ValueError: pass
    elif all(len(w) >= 4 for w in weeks.values()) and len(sites) >= 3:
        global_method = "kruskal_unpaired_weekly_means_exploratory"
        n_complete = min(len(w) for w in weeks.values())
        try:
            p_global = float(stats.kruskal(*(w.to_numpy() for w in weeks.values())).pvalue)
        except ValueError: pass
    overall = dict(batch=batch, factor=factor, sites=";".join(sites), n_sites=len(sites),
                   n_common_calendar_dates=len(complete), n_common_calendar_weeks=len(common_week),
                   n_test_units=n_complete, method=global_method, p_value=p_global)
    pairs = []
    for a,b in combinations(sites,2):
        pair = date_wide[[a,b]].dropna()
        weeks_a, weeks_b = weeks[a].dropna(), weeks[b].dropna()
        matched_weeks = pd.concat([weeks_a.rename(a), weeks_b.rename(b)],axis=1,sort=True).dropna()
        if len(matched_weeks) >= 5:
            xa,xb = matched_weeks[a].to_numpy(), matched_weeks[b].to_numpy()
            method = "wilcoxon_matched_calendar_weeks_exploratory"
        elif len(pair) >= 5:
            xa,xb = pair[a].to_numpy(),pair[b].to_numpy()
            method = "wilcoxon_matched_calendar_dates_exploratory"
        elif len(weeks_a) >= 4 and len(weeks_b) >= 4:
            xa,xb = weeks_a.to_numpy(),weeks_b.to_numpy()
            method = "mannwhitney_unpaired_weekly_means_exploratory"
        else:
            xa,xb = np.array([]),np.array([])
            method = "not_tested"
        p = np.nan
        if len(xa):
            if method.startswith("mannwhitney"):
                p = stats.mannwhitneyu(xa, xb, alternative="two-sided").pvalue
            elif np.allclose(xa,xb):p = 1.0
            else:p = stats.wilcoxon(xa,xb,zero_method="wilcox",alternative="two-sided").pvalue
        pairs.append(dict(batch=batch, factor=factor, site_a=a,site_b=b,
                          n_common_calendar_dates=len(pair),n_common_calendar_weeks=len(matched_weeks),
                          n_test_a=len(xa),n_test_b=len(xb),method=method,p_value=p,
                          mean_b_minus_a=float(np.mean(xb)-np.mean(xa)) if len(xa) else np.nan))
    return overall,pairs


def figures(data, summary, overall, out):
    """Use the same reference layout and significance annotations for every run."""
    import runpy
    plotter = runpy.run_path(str(Path(__file__).with_name("05_plot_selected_environment.py")))
    return plotter["make_integrated"](data, out)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root",type=Path,required=True)
    parser.add_argument("--input-root",type=Path)
    for batch in ('2023','2024_v1','2024_v2'):parser.add_argument("--env-"+batch.replace("_","-"),type=Path)
    args=parser.parse_args();root=args.root.resolve()
    out=root/"results"/"05_environment_qc";tables=out/"tables";tables.mkdir(parents=True,exist_ok=True)
    data={}; audits=[];schemas=[];summaries=[]
    for batch, sites in BATCHES.items():
        folder=resolve_folder(root,batch,getattr(args,"env_"+batch,None),args.input_root)
        files=[p for p in folder.iterdir() if p.is_file() and p.name.lower().startswith("weather") and p.suffix.lower()==".csv"]
        data[batch]={}
        for site in sites:
            matching=[p for p in files if re.search(r"(?:^|[_-])"+re.escape(site)+r"(?:[_-]|$)",p.stem,re.I)]
            if len(matching)!=1:
                raise ValueError(f"Expected exactly one weather CSV for {batch}/{site} in {folder}; found {[p.name for p in matching]}")
            df,audit,schema=read_weather(matching[0],batch,site)
            data[batch][site]=df;audits.append(audit);schemas.extend(schema)
            for name in [c for c in df if c not in ("date","batch","site")]:
                x=df[name].dropna()
                summaries.append(dict(batch=batch,site=site,factor=name,n_days=len(df),
                    n_observed=len(x),n_missing=len(df)-len(x),missing_rate=(len(df)-len(x))/len(df),
                    mean=x.mean(),median=x.median(),sd=x.std(),minimum=x.min(),maximum=x.max()))
            print(f"[INFO] {batch}/{site}: {len(df)} dates, {len(schema)} numeric factors, {matching[0]}")
    save_tsv(audits,tables/"environment_file_audit.tsv",list(audits[0]))
    save_tsv(schemas,tables/"environment_column_mapping.tsv",list(schemas[0]))
    summary=pd.DataFrame(summaries)
    summary.to_csv(tables/"factor_descriptive_statistics.tsv",sep="\t",index=False,na_rep="NA")
    globals_,pairs=[],[]
    for batch,site_frames in data.items():
        factors=sorted(set().union(*(set(df.columns)-{"date","batch","site"} for df in site_frames.values())))
        for name in factors:
            g,p=compare(name,batch,site_frames)
            if g is not None:globals_.append(g);pairs.extend(p)
    global_df=pd.DataFrame(globals_,columns=["batch","factor","n_sites","method","p_value"] if not globals_ else None)
    pair_df=pd.DataFrame(pairs,columns=["batch","factor","site_a","site_b","p_value"] if not pairs else None)
    if not global_df.empty:holm(global_df,"p_value",["batch"],"p_holm_within_batch")
    else:global_df["p_holm_within_batch"]=pd.Series(dtype=float)
    if not pair_df.empty:holm(pair_df,"p_value",["batch","factor"],"p_holm_within_factor")
    else:pair_df["p_holm_within_factor"]=pd.Series(dtype=float)
    global_df.to_csv(tables/"factor_site_overall_tests.tsv",sep="\t",index=False,na_rep="NA")
    pair_df.to_csv(tables/"factor_site_pairwise_tests.tsv",sep="\t",index=False,na_rep="NA")
    figdir=figures(data,summary,global_df,out)
    print(f"[DONE] Audit, descriptive statistics, site tests: {tables}")
    print(f"[DONE] Time-course/KDE: {figdir/'derived_environment_integrated.pdf'}")
    print(f"[DONE] Separate site-year heatmap: {figdir/'derived_factor_mean_heatmap.pdf'}")
    print(f"[INFO] {len(global_df)} factor × batch comparisons; "
          f"{int(global_df.p_value.notna().sum())} valid global tests; "
          "weekly fallback p-values are exploratory because adjacent weeks may be correlated")

if __name__=="__main__":
    try: main()
    except (OSError,ValueError,KeyError) as exc:sys.exit(f"[ERROR] {exc}")
