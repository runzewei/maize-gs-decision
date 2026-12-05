"""Render readable GO and KEGG summaries from complete enrichment statistics."""
from __future__ import annotations

from io import BytesIO
import re
import textwrap

import numpy as np
import pandas as pd


def select_plot_terms(frame: pd.DataFrame, database: str, limit: int | None = None) -> pd.DataFrame:
    """Rank by raw P; keep FDR as an explicit annotation, including non-significant terms."""
    data = frame.copy()
    if data.empty:
        return data
    if database == 'KEGG':
        ids = data['term_id'] if 'term_id' in data else data['term']
        data = data[ids.astype(str).str.fullmatch(r'ko\d{5}', case=False, na=False)].copy()
    for column in ('p_value', 'fdr_bh', 'foreground_hits', 'foreground_annotated'):
        data[column] = pd.to_numeric(data[column], errors='coerce')
    data = data[data['p_value'].between(0, 1) & data['foreground_hits'].gt(0)
                & data['foreground_annotated'].gt(0)].copy()
    data = data.sort_values(['p_value', 'fdr_bh', 'foreground_hits'],
                            ascending=[True, True, False])
    return data.head(limit or (15 if database == 'GO' else 20))


def plot_bytes(frame: pd.DataFrame, database: str, title: str, fmt: str = 'png') -> bytes | None:
    data = select_plot_terms(frame, database)
    if data.empty:
        return None
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    def label(row):
        ident = str(row.get('term_id', row.get('term', ''))).strip()
        name = str(row.get('term_name', '')).strip()
        if name.lower() in ('nan', 'none', 'go name unavailable', 'ko name unavailable'):
            name = ''
        plain = f'{ident} {name}'.strip()
        return textwrap.fill(plain, width=39, break_long_words=False, break_on_hyphens=False)

    data = data.iloc[::-1].copy()
    names = [label(row) for _, row in data.iterrows()]
    ratio = data['foreground_hits'] / data['foreground_annotated']
    significant = data['fdr_bh'].le(.05).fillna(False)
    nominal = data['p_value'].le(.05).fillna(False)
    colors = np.where(significant, '#087f68', np.where(nominal, '#5278b8', '#9aa7bb'))
    sizes = 75 + 26 * np.sqrt(data['foreground_hits'].to_numpy())
    fig, ax = plt.subplots(figsize=(11.2, max(4.2, 0.43 * len(data) + 2.0)))
    fig.patch.set_facecolor('white')
    ax.set_facecolor('white')
    y = np.arange(len(data))
    ax.hlines(y, 0, ratio, colors='#e4ebf1', linewidth=1.8, zorder=1)
    ax.scatter(ratio, y, s=sizes, c=colors, edgecolors='white', linewidths=1.2, zorder=3)
    ax.set_yticks(y, names, fontsize=9.2)
    ax.set_xlim(0, max(.05, float(ratio.max()) * 1.12))
    ax.set_ylim(-.55, len(data) - .45)
    ax.set_xlabel('Gene ratio (foreground hits / annotated foreground)', fontsize=10)
    ax.set_title(title, fontsize=13, fontweight='semibold', loc='left', pad=12)
    ax.grid(axis='x', color='#e8edf2', linewidth=.8, zorder=0)
    ax.tick_params(axis='y', length=0)
    for spine in ('top', 'right', 'left'):
        ax.spines[spine].set_visible(False)
    ax.spines['bottom'].set_color('#cdd5df')
    legend = [Line2D([0], [0], marker='o', color='none', markerfacecolor='#087f68',
                     markeredgecolor='white', markersize=8, label='BH-FDR ≤ 0.05'),
              Line2D([0], [0], marker='o', color='none', markerfacecolor='#5278b8',
                     markeredgecolor='white', markersize=8, label='P ≤ 0.05; FDR > 0.05'),
              Line2D([0], [0], marker='o', color='none', markerfacecolor='#9aa7bb',
                     markeredgecolor='white', markersize=8, label='P > 0.05')]
    fig.legend(handles=legend, loc='lower left', ncol=3, frameon=False,
               bbox_to_anchor=(.38, .025), fontsize=8.5)
    fig.text(.38, .105, f'Top {len(data)} by nominal P · {int(significant.sum())} pass BH-FDR ≤ 0.05 · point size = foreground hits',
             fontsize=8.5, color='#526174')
    fig.subplots_adjust(left=.38, right=.96, top=.88, bottom=.20)
    output = BytesIO()
    fig.savefig(output, format=fmt, dpi=240 if fmt == 'png' else None,
                facecolor='white')
    plt.close(fig)
    return output.getvalue()
