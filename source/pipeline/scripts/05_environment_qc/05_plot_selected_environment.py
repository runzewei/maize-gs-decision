#!/usr/bin/env python3
"""Reference-layout environment figures for any selected batches and sites.

Daily curves and KDE use the same dates shared by all available sites in a
batch. Exploratory site tests use paired calendar-week means, Holm correction
within each batch/factor, and BH correction of global factor/batch tests.
"""
from __future__ import annotations
from pathlib import Path
from itertools import combinations
import runpy
import numpy as np
import pandas as pd
from scipy import stats
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

_reference = runpy.run_path(str(Path(__file__).with_name('05_plot_integrated_environment.py')))
FACTORS = _reference['FACTORS']
derived = _reference['derived']
COLORS = _reference['COLORS']


def correction(values, method):
    source = np.asarray(values, dtype=float)
    result = np.full(source.shape, np.nan)
    valid = np.flatnonzero(np.isfinite(source))
    if len(valid) == 0:
        return result
    order = valid[np.argsort(source[valid])]
    ranked = source[order]
    if method == 'bh':
        adjusted = np.minimum.accumulate((ranked * len(order) / np.arange(1, len(order) + 1))[::-1])[::-1]
    elif method == 'holm':
        adjusted = np.maximum.accumulate(ranked * np.arange(len(order), 0, -1))
    else:
        raise ValueError(method)
    result[order] = np.minimum(adjusted, 1)
    return result


def star(value):
    if not np.isfinite(value):
        return 'NA'
    return '***' if value < .001 else '**' if value < .01 else '*' if value < .05 else 'ns'


def weekly(series):
    """Calendar-week means preserve pairing while reducing daily dependence."""
    values = series.dropna().sort_index()
    if values.empty:
        return pd.Series(dtype=float)
    dates = values.index.to_period('W-MON').start_time
    return values.groupby(dates).mean()


def analyse(groups):
    overall = []
    pairs = []
    shared = {}
    for batch, sites in groups.items():
        for factor in FACTORS:
            available = {site: frame[factor].dropna() for site, frame in sites.items()
                         if frame[factor].notna().sum() >= 5}
            daily = pd.concat([x.rename(site) for site, x in available.items()], axis=1).dropna() if available else pd.DataFrame()
            shared[(batch, factor)] = daily
            weeks = {site: weekly(values) for site, values in available.items()}
            common = pd.concat([x.rename(site) for site, x in weeks.items()], axis=1).dropna() if weeks else pd.DataFrame()
            n, k = common.shape if not common.empty else (0, len(available))
            p, w = np.nan, np.nan
            if k >= 3 and n >= 5:
                if np.allclose(common.to_numpy(), common.iloc[:, [0]].to_numpy()):
                    p, w = 1.0, 0.0
                else:
                    try:
                        test = stats.friedmanchisquare(*(common[column].to_numpy() for column in common))
                        p = float(test.pvalue)
                        w = float(test.statistic / (n * (k - 1)))
                    except ValueError:
                        pass
            overall.append(dict(batch=batch, factor=factor, n_sites=k, n_shared_days=len(daily),
                                n_shared_weeks=n, method='Friedman paired calendar-week means (exploratory)',
                                p_friedman=p, kendalls_w=w))
            local = []
            for a, b in combinations(available, 2):
                matched = pd.concat([weeks[a].rename(a), weeks[b].rename(b)], axis=1).dropna()
                p_pair = np.nan
                if len(matched) >= 5:
                    if np.allclose(matched[a], matched[b]):
                        p_pair = 1.0
                    else:
                        try:
                            p_pair = float(stats.wilcoxon(matched[a], matched[b], zero_method='wilcox').pvalue)
                        except ValueError:
                            pass
                local.append(dict(batch=batch, factor=factor, site_a=a, site_b=b,
                                  n_matched_weeks=len(matched), p_wilcoxon=p_pair))
            q = correction([item['p_wilcoxon'] for item in local], 'holm')
            for item, value in zip(local, q):
                item['p_holm_within_factor'] = value
                pairs.append(item)
    overall = pd.DataFrame(overall)
    overall['q_fdr_all_factor_batch_tests'] = correction(overall.p_friedman, 'bh')
    paircols = ['batch', 'factor', 'site_a', 'site_b', 'n_matched_weeks', 'p_wilcoxon', 'p_holm_within_factor']
    return overall, pd.DataFrame(pairs, columns=paircols), shared


def color_for(batch, site, index):
    return COLORS.get(site, plt.get_cmap('tab20')(index % 20))


def draw_factors(groups, overall, pairs, shared, folder):
    batches = list(groups)
    rows = len(FACTORS)
    widths = [item for _ in batches for item in (3.25, 1.45)]
    plt.rcParams.update({'font.size': 8, 'axes.spines.top': False, 'axes.spines.right': False,
                         'pdf.fonttype': 42, 'savefig.facecolor': 'white'})
    fig, axes = plt.subplots(rows, len(widths), figsize=(max(12, 11.8 * len(batches)), 2.35 * rows + 2.5),
                             gridspec_kw={'width_ratios': widths, 'hspace': .65, 'wspace': .16}, squeeze=False)
    for row, factor in enumerate(FACTORS):
        for group_index, batch in enumerate(batches):
            curve, kde = axes[row, 2 * group_index:2 * group_index + 2]
            sites = groups[batch]
            daily = shared[(batch, factor)]
            info = overall[(overall.batch == batch) & (overall.factor == factor)].iloc[0]
            left, right = (daily.index.min(), daily.index.max()) if not daily.empty else (None, None)
            if left is not None:
                curve.axvspan(left.dayofyear, right.dayofyear, color='#F2DBA6', alpha=.33, zorder=0)
            plotted = []
            for index, (site, frame) in enumerate(sites.items()):
                series = frame[factor].dropna()
                if series.empty:
                    continue
                plotted.extend(series.to_numpy(float))
                color = color_for(batch, site, index)
                curve.plot(series.index.dayofyear, series.to_numpy(), color=color, alpha=.23, lw=.7, ls='--')
                if left is not None:
                    inside = series[(series.index >= left) & (series.index <= right)]
                    curve.plot(inside.index.dayofyear, inside.to_numpy(), color=color, lw=1.05, label=site)
            if plotted:
                low, high = np.nanmin(plotted), np.nanmax(plotted)
                span = max(high - low, .15)
                curve.set_ylim(low - .07 * span, high + .07 * span)
                kde.set_ylim(curve.get_ylim())
            else:
                curve.text(.5, .5, 'Required source columns unavailable', ha='center', va='center', transform=curve.transAxes)
            if len(daily) >= 5:
                grid = np.linspace(*kde.get_ylim(), 120)
                for index, site in enumerate(daily):
                    values = daily[site].to_numpy(float)
                    if np.std(values) > 1e-10:
                        try:
                            kde.plot(stats.gaussian_kde(values)(grid), grid, lw=.95,
                                     color=color_for(batch, site, index))
                        except (np.linalg.LinAlgError, ValueError):
                            pass
            else:
                kde.text(.5, .5, 'No shared\ndates', ha='center', va='center', transform=kde.transAxes)
            q_global = info.q_fdr_all_factor_batch_tests
            title = f'{batch} | shared days={int(info.n_shared_days)} | Friedman q={q_global:.2g} {star(q_global)}' if np.isfinite(q_global) else f'{batch} | shared days={int(info.n_shared_days)} | Friedman NA'
            curve.set_title(title, loc='left', fontsize=8.3, weight='semibold')
            if group_index == 0:
                curve.set_ylabel(factor.replace('_', ' '), fontsize=8.5, weight='semibold')
            else:
                curve.tick_params(labelleft=False)
            curve.grid(axis='y', alpha=.16, lw=.5)
            kde.grid(axis='y', alpha=.12, lw=.5)
            kde.tick_params(labelleft=False)
            if row < rows - 1:
                curve.tick_params(labelbottom=False)
                kde.tick_params(labelbottom=False)
            else:
                curve.set_xlabel('Day of year')
                kde.set_xlabel('Shared-date KDE')
            comparisons = pairs[(pairs.batch == batch) & (pairs.factor == factor)]
            significant = [f'{item.site_a}–{item.site_b} {star(item.p_holm_within_factor)}'
                           for item in comparisons.itertuples(index=False)
                           if np.isfinite(item.p_holm_within_factor) and item.p_holm_within_factor < .05]
            note = '\n'.join(significant) if significant else ('No pairwise test' if comparisons.empty or comparisons.p_holm_within_factor.isna().all() else 'No significant pairs')
            kde.text(.98, .98, note, ha='right', va='top', transform=kde.transAxes, fontsize=6.4,
                     color='#273843', bbox=dict(facecolor='white', alpha=.78, edgecolor='none', pad=1.5))
    handles = []
    for batch in batches:
        for index, site in enumerate(groups[batch]):
            label = f'{batch}/{site}'
            handles.append(plt.Line2D([0], [0], color=color_for(batch, site, index), lw=2, label=label))
    fig.legend(handles=handles, loc='upper center', bbox_to_anchor=(.5, .986),
               ncol=min(len(handles), 10), frameon=False)
    fig.suptitle('Environmental factors | shared-date trajectories and distributions', y=.999,
                 fontsize=16, weight='bold')
    fig.text(.5, .008, 'Shading: all-site shared dates. KDE: shared daily values. Pair labels: Holm-adjusted Wilcoxon on matched calendar-week means; '
             'global q: BH-adjusted Friedman. Exploratory tests; weeks may remain correlated.', ha='center', fontsize=7)
    fig.subplots_adjust(top=.971, bottom=.027, left=.08, right=.99)
    for ext in ('pdf', 'png'):
        fig.savefig(folder / f'derived_environment_integrated.{ext}', dpi=155 if ext == 'png' else None)
    plt.close(fig)


def draw_heatmap(groups, folder, tables):
    columns = [(batch, site) for batch, sites in groups.items() for site in sites]
    means = np.full((len(FACTORS), len(columns)), np.nan)
    counts = np.zeros_like(means, dtype=int)
    for j, (batch, site) in enumerate(columns):
        frame = groups[batch][site]
        for i, factor in enumerate(FACTORS):
            values = frame[factor].dropna()
            counts[i, j] = len(values)
            if len(values) >= 3:
                means[i, j] = float(values.mean())
    z = np.full_like(means, np.nan)
    for i in range(len(FACTORS)):
        good = np.isfinite(means[i])
        if good.any():
            sd = means[i, good].std(ddof=0)
            z[i, good] = (means[i, good] - means[i, good].mean()) / sd if sd > 0 else 0
    records = [dict(batch=batch, site=site, factor=factor, n_valid_days=int(counts[i, j]),
                    mean=means[i, j], z_score=z[i, j])
               for i, factor in enumerate(FACTORS) for j, (batch, site) in enumerate(columns)]
    pd.DataFrame(records).to_csv(tables / 'derived_factor_site_mean_zscore.tsv', sep='\t', index=False, na_rep='NA')
    fig, ax = plt.subplots(figsize=(max(10, 1.05 * len(columns) + 5), 10.8))
    cmap = plt.get_cmap('RdBu_r').copy(); cmap.set_bad('#e8edf0')
    artist = ax.imshow(np.ma.masked_invalid(z), cmap=cmap, aspect='auto', vmin=-2, vmax=2)
    labels = [f'{batch}/{site}' for batch, site in columns]
    ax.set_xticks(range(len(columns)), labels, rotation=45, ha='left', fontsize=8)
    ax.tick_params(axis='x', top=True, labeltop=True, bottom=False, labelbottom=False, length=0)
    ax.set_yticks(range(len(FACTORS)), [factor.replace('_', ' ') for factor in FACTORS], fontsize=9)
    ax.set_xticks(np.arange(-.5, len(columns), 1), minor=True)
    ax.set_yticks(np.arange(-.5, len(FACTORS), 1), minor=True)
    ax.grid(which='minor', color='white', lw=1.5)
    ax.tick_params(which='minor', bottom=False, left=False)
    for i in range(len(FACTORS)):
        for j in range(len(columns)):
            value = z[i, j]
            ax.text(j, i, f'{value:+.1f}' if np.isfinite(value) else '·', ha='center', va='center',
                    color='white' if np.isfinite(value) and abs(value) > 1.2 else '#26333d', fontsize=7.5)
    fig.suptitle('Environmental fingerprint across selected batches and sites', fontsize=16, weight='bold')
    fig.text(.5, .93, 'Sixteen derived factors | site daily means standardized within each factor', ha='center', fontsize=9)
    fig.text(.5, .07, 'Cells show z scores; grey means required source columns were unavailable. Compare colors within a row.', ha='center', fontsize=8)
    fig.subplots_adjust(left=.22, right=.92, top=.82, bottom=.18)
    bar = fig.add_axes((.38, .045, .37, .022))
    fig.colorbar(artist, cax=bar, orientation='horizontal').set_label('Relative site-batch mean (z score)', fontsize=8)
    for ext in ('pdf', 'png'):
        fig.savefig(folder / f'derived_factor_mean_heatmap.{ext}', dpi=250 if ext == 'png' else None)
    plt.close(fig)


def make_integrated(data, out):
    folder = out / 'figures'; folder.mkdir(parents=True, exist_ok=True)
    tables = out / 'tables'; tables.mkdir(parents=True, exist_ok=True)
    groups = {}
    audit = []
    for batch, sites in data.items():
        groups[batch] = {}
        for site, raw in sites.items():
            frame = derived(raw)
            groups[batch][site] = frame
            for factor in FACTORS:
                audit.append(dict(batch=batch, site=site, factor=factor, n_days=len(frame),
                                  n_valid_days=int(frame[factor].notna().sum())))
    pd.DataFrame(audit).to_csv(tables / 'derived_factor_availability.tsv', sep='\t', index=False)
    overall, pairs, shared = analyse(groups)
    overall.to_csv(tables / 'derived_factor_matched_week_friedman.tsv', sep='\t', index=False, na_rep='NA')
    pairs.to_csv(tables / 'derived_factor_matched_week_pairwise.tsv', sep='\t', index=False, na_rep='NA')
    draw_factors(groups, overall, pairs, shared, folder)
    draw_heatmap(groups, folder, tables)
    return folder
