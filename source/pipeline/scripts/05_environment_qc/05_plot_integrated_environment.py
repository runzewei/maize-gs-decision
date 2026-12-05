#!/usr/bin/env python3
"""Reference-style integrated 16-factor weather time courses with overlap-date KDE."""
from __future__ import annotations
from pathlib import Path
import math
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

FACTORS = (
    "GDD_base0", "GDD_base5", "GDD_base10", "GDD_base18_3",
    "DTR_T2M", "VPD_kPa", "Net_shortwave", "Net_longwave",
    "Net_radiation", "Clear_sky_ratio", "Diffuse_fraction",
    "PAR_diffuse_fraction", "Soil_temp_mean_1_6", "Wind2M_from_uv",
    "Wind10M_from_uv", "Wind50M_from_uv",
)
COLORS = {"PuC":"#245A83", "XuY":"#C45046", "YaL":"#238860", "YuL":"#77469A",
          "AnY":"#286490", "XiX":"#BB493D", "YaL_v1":"#7755A2", "YaL_v2":"#559198",
          "XuY_v2":"#238660", "YuL_v2":"#CA8A14"}


def derived(df):
    """Compute per-day fields; unmatched source columns yield NA, never fabricated values."""
    ix = pd.DatetimeIndex(df.date)
    result = pd.DataFrame(index=ix)
    def col(name):
        if name in df:
            return pd.Series(pd.to_numeric(df[name], errors="coerce").to_numpy(dtype=float), index=ix)
        return pd.Series(np.nan, index=ix, dtype=float)
    tmean = col("T2M")
    tmax = col("T2MMAX")
    tmin = col("T2MMIN")
    if tmean.isna().all() and tmax.notna().any() and tmin.notna().any():
        tmean = (tmax+tmin)/2
    for base, name in ((0,"GDD_base0"),(5,"GDD_base5"),(10,"GDD_base10"),(18.3,"GDD_base18_3")):
        result[name] = (tmean-base).clip(lower=0)
    result["DTR_T2M"] = tmax-tmin
    rh = col("RH2M")
    dew = col("T2MDEW")
    es = 0.6108*np.exp(17.27*tmean/(tmean+237.3))
    ea = 0.6108*np.exp(17.27*dew/(dew+237.3))
    result["VPD_kPa"] = (es - (es*rh/100).where(rh.notna(),ea)).clip(lower=0)
    down_sw,up_sw = col("ALLSKYSFCSWDWN"),col("ALLSKYSFCSWUP")
    result["Net_shortwave"] = down_sw-up_sw
    result["Net_longwave"] = col("ALLSKYSFCLWDWN")-col("ALLSKYSFCLWUP")
    result["Net_radiation"] = result["Net_shortwave"]+result["Net_longwave"]
    def ratio(numer,denom):
        return (numer/denom.where(denom>0)).replace([np.inf,-np.inf],np.nan)
    result["Clear_sky_ratio"] = ratio(down_sw,col("CLRSKYSFCSWDWN"))
    result["Diffuse_fraction"] = ratio(col("ALLSKYSFCSWDIFF"), down_sw)
    result["PAR_diffuse_fraction"] = ratio(col("ALLSKYSFCPARDIFF"),col("ALLSKYSFCPARTOT"))
    soil = [col(f"TSOIL{i}") for i in range(1,7)]
    result["Soil_temp_mean_1_6"] = pd.concat(soil,axis=1,sort=True).mean(axis=1,skipna=False)
    for h in (2,10,50):
        u,v = col(f"U{h}M"),col(f"V{h}M")
        result[f"Wind{h}M_from_uv"] = np.sqrt(u*u+v*v)
    return result[list(FACTORS)]


def same_weather(a,b):
    if set(a.index)!=set(b.index):return False
    left,right=a.sort_index(),b.sort_index()
    for factor in FACTORS:
        x,y=left[factor].to_numpy(),right[factor].to_numpy()
        if not np.array_equal(np.isnan(x),np.isnan(y)):return False
        if not np.allclose(x,y,equal_nan=True,atol=1e-6,rtol=1e-6):return False
    return True


def collect(data):
    by_year={"2023":{},"2024":{}}
    audit=[]
    for batch,site_data in data.items():
        for site,raw in site_data.items():
            value=derived(raw)
            for factor in FACTORS:
                audit.append(dict(batch=batch,site=site,factor=factor,n_days=len(value),
                                  n_valid_days=int(value[factor].notna().sum()),
                                  available=bool(value[factor].notna().sum()>=3)))
            if batch=="2023":by_year["2023"][site]=value
            elif site not in by_year["2024"]:by_year["2024"][site]=value
            elif same_weather(by_year["2024"][site],value):
                print(f"[INFO] 2024 {site}: v1/v2 daily derived data are identical; one curve retained")
            else:
                old=by_year["2024"].pop(site)
                by_year["2024"][f"{site}_v1"]=old
                by_year["2024"][f"{site}_v2"]=value
                print(f"[INFO] 2024 {site}: v1/v2 differ; both curves retained")
    return by_year,pd.DataFrame(audit)


def adjusted(pvals,method):
    arr=np.asarray(pvals,dtype=float)
    out=np.full(arr.shape,np.nan)
    valid=np.flatnonzero(np.isfinite(arr))
    if not len(valid):return out
    order=valid[np.argsort(arr[valid])]
    if method=="bh":
        vals=np.minimum.accumulate((arr[order]*len(order)/np.arange(1,len(order)+1))[::-1])[::-1]
    else:
        vals=np.maximum.accumulate(arr[order]*np.arange(len(order),0,-1))
    out[order]=np.minimum(vals,1)
    return out


def tests(by_year):
    overall=[];pairs=[];overlap={}
    for year,sites in by_year.items():
        for factor in FACTORS:
            available={site:df[factor].dropna() for site,df in sites.items() if df[factor].notna().sum()>=5}
            common=pd.concat([x.rename(site) for site,x in available.items()],axis=1,join="inner",sort=True).dropna() if available else pd.DataFrame()
            overlap[(year,factor)]=common
            n,k=common.shape if not common.empty else (0,len(available))
            p=np.nan;w=np.nan
            if k>=3 and n>=5:
                if np.allclose(common.to_numpy(),common.iloc[:,[0]].to_numpy()):p=1.0;w=0.0
                else:
                    try:
                        outcome=stats.friedmanchisquare(*(common[c].to_numpy() for c in common))
                        p=float(outcome.pvalue)
                        w=float(outcome.statistic)/(n*(k-1))
                    except ValueError:pass
            overall.append(dict(year=year,factor=factor,n_sites=k,n_all_site_overlap=n,
                                overlap_start=str(common.index.min().date()) if n else "",
                                overlap_end=str(common.index.max().date()) if n else "",
                                method="Friedman matched daily dates (exploratory)",
                                p_friedman=p,kendalls_w=w))
            these=[]
            for a in available:
                for b in available:
                    if a>=b:continue
                    joined=pd.concat([available[a].rename(a),available[b].rename(b)],axis=1,join="inner",sort=True).dropna()
                    p_pair=np.nan
                    if len(joined)>=5:
                        if np.allclose(joined[a],joined[b]):p_pair=1.0
                        else:
                            try:p_pair=float(stats.wilcoxon(joined[a],joined[b],zero_method="wilcox").pvalue)
                            except ValueError:pass
                    these.append(dict(year=year,factor=factor,site_a=a,site_b=b,n_matched_dates=len(joined),p_wilcoxon=p_pair))
            if these:
                q=adjusted([x["p_wilcoxon"] for x in these],"holm")
                for item,v in zip(these,q):item["p_holm_within_factor"]=v
                pairs.extend(these)
    overall=pd.DataFrame(overall)
    overall["q_fdr_all_factor_year_tests"]=adjusted(overall.p_friedman,"bh")
    paircols=["year","factor","site_a","site_b","n_matched_dates","p_wilcoxon","p_holm_within_factor"]
    return overall,pd.DataFrame(pairs,columns=paircols),overlap


def sig(p):
    if not np.isfinite(p):return "NA"
    return "***" if p<.001 else "**" if p<.01 else "*" if p<.05 else "ns"


def draw(by_year, overall, overlap, figdir):
    n=len(FACTORS)
    plt.rcParams.update({"font.size":9,"axes.spines.top":False,"axes.spines.right":False,
                         "pdf.fonttype":42,"savefig.facecolor":"white"})
    fig,ax=plt.subplots(n,4,figsize=(25,2.1*n+2.4),
        gridspec_kw={"width_ratios":[3.35,1.05,3.35,1.05],"wspace":0.13,"hspace":0.60})
    for row,factor in enumerate(FACTORS):
        for col,year in ((0,"2023"),(2,"2024")):
            curve,kde=ax[row,col],ax[row,col+1]
            sites=by_year[year]
            complete=overlap[(year,factor)]
            info=overall[(overall.year==year)&(overall.factor==factor)].iloc[0]
            if not complete.empty:
                left,right=complete.index.min(),complete.index.max()
                curve.axvspan(left.dayofyear,right.dayofyear,color="#F2DBA6",alpha=0.33,zorder=0)
            else:left=right=None
            vals=[]
            for site,frame in sites.items():
                series=frame[factor].dropna()
                if series.empty:continue
                vals.extend(series.to_numpy(dtype=float))
                days=series.index.dayofyear.to_numpy()
                color=COLORS.get(site,"#555555")
                curve.plot(days,series.values,color=color,alpha=0.24,linewidth=0.70,linestyle="--")
                if left is not None:
                    inside=series[(series.index>=left)&(series.index<=right)]
                    if not inside.empty:
                        curve.plot(inside.index.dayofyear,inside.to_numpy(),color=color,linewidth=0.95,alpha=0.94)
            if vals:
                low,high=np.nanmin(vals),np.nanmax(vals)
                span=max(high-low,0.15)
                curve.set_ylim(low-0.05*span,high+0.05*span)
                kde.set_ylim(curve.get_ylim())
            if len(complete)>=5:
                grid=np.linspace(*kde.get_ylim(),130)
                for site in complete:
                    x=complete[site].to_numpy(dtype=float)
                    if np.std(x)>1e-10:
                        try:kde.plot(stats.gaussian_kde(x)(grid),grid,color=COLORS.get(site,"#555555"),linewidth=0.96)
                        except (np.linalg.LinAlgError,ValueError):pass
            else:
                kde.text(0.5,0.48,"No shared\ndates",transform=kde.transAxes,ha="center",fontsize=8)
            q=info.q_fdr_all_factor_year_tests
            q_text=f"q={q:.2g} {sig(q)}" if np.isfinite(q) else "q=NA"
            w_text=f"W={info.kendalls_w:.2f}" if np.isfinite(info.kendalls_w) else "W=NA"
            curve.set_title(f"{year} | shared n={int(info.n_all_site_overlap)} | {q_text} | {w_text}",loc="left",fontsize=9,fontweight="semibold",pad=2)
            curve.set_ylabel(factor.replace("_"," "),fontsize=9,fontweight="semibold")
            curve.grid(axis="y",alpha=0.16,linewidth=0.5)
            kde.grid(axis="y",alpha=0.12,linewidth=0.5)
            kde.tick_params(labelleft=False)
            if row<n-1:
                curve.tick_params(labelbottom=False);kde.tick_params(labelbottom=False)
            else:
                curve.set_xlabel("Day of year");kde.set_xlabel("KDE")
            if col==2:curve.tick_params(labelleft=False);curve.set_ylabel("")
            if not vals:
                curve.text(0.5,0.5,"Source columns unavailable",ha="center",va="center",transform=curve.transAxes)
    present={site for year in by_year.values() for site in year}
    handles=[plt.Line2D([0],[0],color=COLORS.get(site,"#555555"),label=site,lw=2) for site in COLORS if site in present]
    fig.legend(handles=handles,loc="upper center",bbox_to_anchor=(0.5,0.986),ncol=min(len(handles),9),frameon=False)
    fig.suptitle("Environmental factors | daily trajectories and shared-date distributions",
                 y=0.999,fontsize=17,fontweight="bold")
    fig.text(0.5,0.007,"Shading: all-site overlap window. Solid: inside overlap; dashed: outside. KDE uses exact all-site shared dates. "
             "Friedman q: BH adjusted across factor-year tests; daily autocorrelation makes p values exploratory.",
             ha="center",fontsize=8)
    fig.subplots_adjust(top=0.971,bottom=0.027,left=0.085,right=0.985)
    pdf=figdir/"derived_environment_integrated.pdf"
    png=figdir/"derived_environment_integrated.png"
    fig.savefig(pdf)
    fig.savefig(png,dpi=155)
    plt.close(fig)
    return pdf,png


def draw_mean_heatmap(by_year, figdir, tables):
    """One compact map of all 16 factor means across both years and sites."""
    columns = [(year, site) for year in ("2023", "2024") for site in by_year[year]]
    values = np.full((len(FACTORS), len(columns)), np.nan)
    counts = np.zeros_like(values, dtype=int)
    for j, (year, site) in enumerate(columns):
        frame = by_year[year][site]
        for i, factor in enumerate(FACTORS):
            clean = frame[factor].dropna()
            counts[i, j] = len(clean)
            if len(clean) >= 3:
                values[i, j] = float(clean.mean())
    z = np.full_like(values, np.nan)
    for i in range(len(FACTORS)):
        finite = np.isfinite(values[i])
        if not finite.any():
            continue
        center = values[i, finite].mean()
        sd = values[i, finite].std(ddof=0)
        z[i, finite] = (values[i, finite] - center) / sd if sd > 0 else 0.0
    table = [dict(year=year, site=site, factor=factor,
                  n_valid_days=int(counts[i, j]), mean=values[i, j], z_score=z[i, j])
             for i, factor in enumerate(FACTORS) for j, (year, site) in enumerate(columns)]
    pd.DataFrame(table).to_csv(tables/"derived_factor_site_mean_zscore.tsv", sep="\t", index=False, na_rep="NA")

    fig, ax = plt.subplots(figsize=(13.2, 10.8))
    cmap = plt.get_cmap("RdBu_r").copy()
    cmap.set_bad("#e8edf0")
    heat = ax.imshow(np.ma.masked_invalid(z), cmap=cmap, aspect="auto", vmin=-2, vmax=2)
    ax.set_xticks(range(len(columns)), [site for _, site in columns], fontsize=10)
    ax.tick_params(axis="x", top=True, labeltop=True, bottom=False, labelbottom=False, length=0, pad=9)
    ax.set_yticks(range(len(FACTORS)), [f.replace("_", " ") for f in FACTORS], fontsize=10)
    ax.tick_params(axis="y", length=0, pad=9)
    ax.set_xticks(np.arange(-0.5, len(columns), 1), minor=True)
    ax.set_yticks(np.arange(-0.5, len(FACTORS), 1), minor=True)
    ax.grid(which="minor", color="white", linewidth=1.5)
    ax.tick_params(which="minor", bottom=False, left=False)
    n23 = len(by_year["2023"])
    ax.axvline(n23-0.5, color="#4f5e69", linewidth=2)
    ax.text((n23-1)/2, -1.24, "2023  |  four sites", ha="center", va="center",
            fontsize=12, weight="bold", color="#304856", clip_on=False)
    ax.text((n23+len(columns)-1)/2, -1.24, "2024  |  combined cohorts", ha="center", va="center",
            fontsize=12, weight="bold", color="#304856", clip_on=False)
    for i in range(len(FACTORS)):
        for j in range(len(columns)):
            val = z[i,j]
            if np.isfinite(val):
                color = "white" if abs(val)>1.2 else "#23323d"
                ax.text(j,i,f"{val:+.1f}",ha="center",va="center",color=color,fontsize=8.5,
                        fontweight="semibold" if abs(val)>1.2 else "normal")
            else:
                ax.text(j,i,"·",ha="center",va="center",color="#798b94",fontsize=12)
    fig.suptitle("Environmental fingerprint across sites and years",x=0.51,y=0.985,
                 fontsize=17,fontweight="bold",color="#23323d")
    fig.text(0.51,0.949,"Sixteen derived factors  |  daily means standardized within each factor across all site-years",
             ha="center",fontsize=10,color="#536775")
    fig.text(0.51,0.082,"Cells show z scores; grey means the required source columns were unavailable. "
             "Compare colors within a row; factor units differ.",ha="center",fontsize=9,color="#536775")
    fig.subplots_adjust(left=0.22,right=0.91,top=0.84,bottom=0.12)
    bar_ax = fig.add_axes((0.37,0.043,0.39,0.024))
    bar=fig.colorbar(heat,cax=bar_ax,orientation="horizontal",ticks=[-2,-1,0,1,2])
    bar.set_label("Relative site-year mean (z score)",fontsize=9)
    pdf=figdir/"derived_factor_mean_heatmap.pdf"
    png=figdir/"derived_factor_mean_heatmap.png"
    fig.savefig(pdf)
    fig.savefig(png,dpi=300)
    plt.close(fig)
    print(f"[INFO] Heatmap: {pdf} and {png}")
    return pdf,png


def make_integrated(data, out):
    figdir=out/"figures";figdir.mkdir(parents=True,exist_ok=True)
    tables=out/"tables";tables.mkdir(parents=True,exist_ok=True)
    by_year,audit=collect(data)
    audit.to_csv(tables/"derived_factor_availability.tsv",sep="\t",index=False)
    overall,pairs,overlap=tests(by_year)
    overall.to_csv(tables/"derived_factor_matched_date_friedman.tsv",sep="\t",index=False,na_rep="NA")
    pairs.to_csv(tables/"derived_factor_matched_date_pairwise.tsv",sep="\t",index=False,na_rep="NA")
    pdf,png=draw(by_year,overall,overlap,figdir)
    draw_mean_heatmap(by_year,figdir,tables)
    # Previous version created hundreds of individual images: retain them in an archive folder.
    old=list(figdir.glob("factor_distribution_*.pdf"))+list(figdir.glob("factor_distribution_*.png"))
    old+=list(figdir.glob("factor_mean_heatmap_*.pdf"))+list(figdir.glob("factor_mean_heatmap_*.png"))
    if old:
        archive=figdir/"previous_individual";archive.mkdir(exist_ok=True)
        for item in old:
            target=archive/item.name
            if not target.exists():item.rename(target)
        print(f"[INFO] Earlier individual plots moved to {archive}")
    print(f"[INFO] Derived figure: {pdf} and {png}")
    return figdir
