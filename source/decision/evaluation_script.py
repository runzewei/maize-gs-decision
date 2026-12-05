"""Post-prediction evaluation. Truth never enters fitting or feature generation."""
from pathlib import Path
import json


def evaluate(config, inputs, output):
    import numpy as np
    import pandas as pd
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    inputs, output = Path(inputs), Path(output)
    output.mkdir(parents=True, exist_ok=True)
    def read(name):
        path = inputs/name
        if path.suffix.lower() == '.xlsx':
            return pd.read_excel(path, dtype=str).fillna('')
        with path.open(encoding='utf-8-sig') as stream:
            delimiter = '\t' if '\t' in stream.readline() else ','
        return pd.read_csv(path, sep=delimiter,
                           dtype=str, keep_default_na=False)
    prediction, truth = read(config['prediction_file']), read(config['truth_file'])
    original_prediction_rows=len(prediction)
    expected_batch=config.get('batch')
    if 'batch' in prediction and expected_batch:
        allowed={str(expected_batch),str(config.get('display_batch',expected_batch))}
        prediction=prediction[prediction.batch.astype(str).isin(allowed)].copy()
        if prediction.empty:raise ValueError('所选运行没有所需预测批次；请核对实际运行和真值绑定，不读取其他批次')
    ignored_other_batches=original_prediction_rows-len(prediction)
    keys = dict(config.get('keys') or {'offspring_id': 'offspring_id', 'site': 'site'})
    if len(set(keys.values())) != len(keys) or set(keys)&{'__truth', '__prediction', '__model', '__trait'}:
        raise ValueError('Evaluation keys must be distinct and not reserved')
    if not set(keys) <= set(prediction) or not set(keys.values()) <= set(truth):
        raise ValueError('Join keys are missing; inspect both actual headers')
    if 'year' in prediction and 'year' in truth and 'year' not in keys:
        keys['year'] = 'year'
    expected_year = config.get('sample_year')
    for frame, column in ((truth, keys.get('year', 'year')), (prediction, 'year')):
        if column in frame and expected_year:
            years = set(frame[column].astype(str).str.strip()) - {'', 'NA', 'nan', 'None'}
            if any(year not in (str(expected_year), str(expected_year)+'.0') for year in years):
                raise ValueError('Evaluation years differ from the registered prediction batch')
    trait_col = config.get('trait_column', 'trait')
    pred_col = config.get('prediction_column', 'prediction')
    model_col = config.get('model_column', 'model')
    columns = config['truth_columns']
    if trait_col not in prediction or pred_col not in prediction or not set(columns.values()) <= set(truth):
        raise ValueError('Prediction or truth columns not found in the actual files')
    if not len(truth) or not len(prediction):
        raise ValueError('Prediction and evaluation data must be nonempty')
    for frame, fields in ((prediction, list(keys)), (truth, list(keys.values()))):
        for column in fields:
            frame[column] = frame[column].astype(str).str.strip()
            if frame[column].isin(['', 'NA', 'nan', 'None']).any():
                raise ValueError('Empty evaluation keys; do not join missing identities')
    if truth.duplicated(list(keys.values())).any():
        raise ValueError('Duplicate truth keys; add site/year or resolve repeated observations')
    prediction = prediction[prediction[trait_col].isin(columns)].copy()
    if prediction.empty:
        raise ValueError('No requested traits in this prediction file')
    prediction['__model'] = prediction[model_col] if model_col in prediction else 'unspecified'
    if prediction.duplicated([*keys, trait_col, '__model']).any():
        raise ValueError('Duplicate predictions per model and key; select a repeat or aggregate explicitly first')
    groups, pairs, audit = [], [], []
    for trait, truth_column in columns.items():
        part = prediction[prediction[trait_col] == trait].copy()
        if part.empty:
            raise ValueError('Requested trait absent from prediction file: '+trait)
        observed = truth[[*keys.values(), truth_column]].copy()
        observed = observed.rename(columns={**{v: k for k, v in keys.items()}, truth_column: '__truth'})
        part['__prediction'] = pd.to_numeric(part[pred_col], errors='coerce')
        joined = part.merge(observed, on=list(keys), how='left', validate='many_to_one', indicator=True)
        joined['__truth'] = pd.to_numeric(joined['__truth'], errors='coerce')
        joined['__trait'] = trait
        valid = np.isfinite(joined['__truth']) & np.isfinite(joined['__prediction'])
        matched = joined.loc[valid].copy()
        pairs.append(matched[[*keys, '__trait', '__model', '__prediction', '__truth']])
        groupby = ['__model', *(['site'] if 'site' in joined else [])]
        for group, full in joined.groupby(groupby, sort=True, dropna=False):
            group = group if isinstance(group, tuple) else (group,)
            usable = full[np.isfinite(full['__truth']) & np.isfinite(full['__prediction'])]
            y = usable['__truth'].to_numpy(dtype=float)
            p = usable['__prediction'].to_numpy(dtype=float)
            n = len(y);variance = float(np.sum((y-y.mean())**2)) if n else 0
            r = float(np.corrcoef(y,p)[0,1]) if n >= 2 and np.std(y) > 0 and np.std(p) > 0 else None
            rho = float(pd.Series(y).rank().corr(pd.Series(p).rank())) if n >= 2 and np.std(y) > 0 and np.std(p) > 0 else None
            row = {'trait': trait, 'model': group[0], 'site': group[1] if len(group)>1 else 'all',
                   'n': n, 'n_prediction': len(full), 'pearson_r': r, 'spearman_rho': rho,
                   'rmse': float(np.sqrt(np.mean((p-y)**2))) if n else None,
                   'mae': float(np.mean(np.abs(p-y))) if n else None,
                   'r2': float(1-np.sum((p-y)**2)/variance) if n >= 2 and variance > 0 else None}
            groups.append(row)
        audit.append({'trait': trait, 'prediction_rows':len(part),'paired_finite_rows':len(matched),
                      'unmatched_prediction_keys':int((joined['_merge']=='left_only').sum()),
                      'truth_nonmissing':int(pd.to_numeric(truth[truth_column],errors='coerce').notna().sum())})
    metrics = pd.DataFrame(groups)
    paired = pd.concat(pairs, ignore_index=True)
    if paired.empty:
        raise ValueError('No finite matched truth/prediction pairs; no evaluation claimed')
    paired = paired.rename(columns={'__trait':'trait','__model':'model','__prediction':'prediction','__truth':'observed'})
    metrics.to_csv(output/'evaluation_metrics.tsv', sep='\t', index=False, na_rep='NA')
    paired.to_csv(output/'evaluation_pairs.tsv', sep='\t', index=False)
    panels = list(paired.groupby(['trait', *(['site'] if 'site' in paired else [])], sort=True))
    cols = min(3, len(panels));rows = (len(panels)+cols-1)//cols
    fig, axes = plt.subplots(rows, cols, figsize=(5*cols, 4*rows), squeeze=False)
    for ax, (panel, frame) in zip(axes.flat, panels):
        for model, data in frame.groupby('model'):
            ax.scatter(data['observed'], data['prediction'], s=14, alpha=.55, label=str(model))
        lo = min(frame['observed'].min(),frame['prediction'].min())
        hi = max(frame['observed'].max(),frame['prediction'].max())
        ax.plot([lo,hi],[lo,hi], '--', color='#666666', lw=1)
        ax.set(title=' / '.join(map(str, panel if isinstance(panel,tuple) else (panel,))), xlabel='Observed', ylabel='Predicted')
        ax.legend(fontsize=8);ax.spines[['top','right']].set_visible(False)
    for ax in list(axes.flat)[len(panels):]:
        ax.set_visible(False)
    fig.tight_layout();fig.savefig(output/'evaluation_scatter.png', dpi=300)
    fig.savefig(output/'evaluation_scatter.pdf');plt.close(fig)
    result = {'batch':config.get('batch'),'evaluation_only':True,'training_performed':False,
              'keys':keys,'truth_columns':columns,'coverage':audit,'ignored_prediction_rows_other_batches':ignored_other_batches,
              'provenance':config.get('provenance',{}),
              'metric_definition':{'r2':'1 - SSE/SST; not squared Pearson correlation',
                                   'missing':'Finite matched pairs only; undefined metrics are NA'}}
    (output/'evaluation_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps({'evaluation_complete':True,'paired_rows':len(paired),'metric_groups':len(metrics)}))
    return result


if __name__ == '__main__':
    evaluate(CONFIG, '/inputs/', '/output/')
