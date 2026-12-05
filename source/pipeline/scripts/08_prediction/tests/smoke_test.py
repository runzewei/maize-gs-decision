#!/usr/bin/env python3
"""Reproducible end-to-end integration test; data are synthetic, not maize results."""
import json, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
import pandas as pd

module=Path(__file__).resolve().parents[1]
root=Path(sys.argv[1]) if len(sys.argv)>1 else Path(tempfile.mkdtemp(prefix='gs_smoke_'))
root.mkdir(parents=True,exist_ok=True)
rng=np.random.default_rng(731)
c=json.loads((module/'config/config.json').read_text())
c.update(backend='kernel_ridge',traits=['YD_6500'],ridge_alpha=2.)
c['cv']['repeats']=2
c['batches']={};n=30;p=40;effect=rng.normal(size=p)
qc_genotype=root/'results/01_genotype_qc/common_filtered'
qc_phenotype=root/'results/04_phenotype_qc/processed'
qc_genotype.mkdir(parents=True,exist_ok=True)
qc_phenotype.mkdir(parents=True,exist_ok=True)
for bi,b in enumerate(['2023','2024_v1','2024_v2']):
    d=root/'00_input'/b;d.mkdir(parents=True,exist_ok=True)
    weather_dir=root/'00_input/environment/daily'/b;weather_dir.mkdir(parents=True,exist_ok=True)
    ids=[f'{b}_id_{i:03}' for i in range(n)];M=rng.binomial(2,.35,size=(n,p))
    v=qc_genotype/f'{b}.filtered.vcf.gz'
    import gzip
    with gzip.open(v,'wt') as f:
        f.write('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t'+'\t'.join(ids)+'\n')
        for j in range(p):
            calls=[['0/0','0/1','1/1'][g] for g in M[:,j]]
            f.write(f'1\t{j+1}\t.\tA\tG\t.\tPASS\t.\tGT\t'+'\t'.join(calls)+'\n')
    rows=[]
    for si,site in enumerate(['S1','S2','S3']):
        days=np.arange(60);tmin=12+si*2+bi*.5+np.sin(days/7);tmax=tmin+10
        w=pd.DataFrame({'YYYYMMDD':pd.date_range(f'{b[:4]}-06-01',periods=60).strftime('%Y%m%d'),'T2M_MIN':tmin,'T2M_MAX':tmax,'T2M':(tmin+tmax)/2,'PRECTOTCORR':rng.uniform(0,4,size=60),'RH2M':50+np.sin(days/4),'ALLSKY_SFC_SW_DWN':12+si+days/50,'WS2M':2+days/100,'GWETROOT':.4+si*.05+days/1000})
        w.to_csv(weather_dir/f'weather_{site}.csv',index=False)
        for i,s in enumerate(ids):
            low=10+M[i]@effect*.12+rng.normal(0,.2)
            y=low*.7+si*.6+M[i,0]*.3+rng.normal(0,.2)
            rows.append({'offspring_id':s,'female_id':f'F{i%10}','male_id':f'M{i//10}','site':site,'YD_5000':low,'YD_6500':y})
    ph=pd.DataFrame(rows)
    if bi==0:ph.loc[0,'YD_5000']=np.nan
    if bi==1:ph.loc[0,'YD_6500']=np.nan;ph.loc[1,'YD_5000']=np.nan
    ph.to_csv(qc_phenotype/f'{b}.observed.tsv',sep='\t',index=False)
    c['batches'][b]={'vcf':str(v),'phenotype':str(qc_phenotype/f'{b}.observed.tsv'),'weather_pattern':str(weather_dir/'weather_{site}.csv'),'windows':{}}
for file in (qc_genotype/'filter_summary.json',
             root/'results/04_phenotype_qc/tables/imputation_summary.tsv',
             root/'results/05_environment_qc/tables/environment_file_audit.tsv'):
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text('synthetic QC fixture\n')
prior=root/'00_input'/'prior_variants.tsv';pd.DataFrame({'CHROM':['1']*6,'POS':[1,2,3,4,5,99999],'REF':['A']*6,'ALT':['G']*6}).to_csv(prior,sep='\t',index=False)
c['prior_weights']=None;c['prior_variants']=str(prior);config=root/'config.json';config.write_text(json.dumps(c,indent=2))
# The normal run.py entry point writes this run metadata before prediction.
(root/'selection.json').write_text(json.dumps({'train_batch':c['train_batch'],'prediction_batches':c['prediction_batches'],'traits':c['traits']}))
for step in ('01_prepare_data.py','02_split_2023_cv.py','03_train_models.py',
             '04_predict.py','05_evaluate.py','06_selection.py',
             '07_plot_results.py','08_explain.py'):
    subprocess.run([sys.executable,str(module/step),str(root),'--config',str(config)],check=True)
o=root/'results/08_prediction'
f=pd.read_csv(o/'predictions/predictions_all.tsv',sep='\t')
assert np.isfinite(f.prediction).all()
assert set(f.model)==set(c['models'])
status=pd.read_csv(o/'models/training_status.tsv',sep='\t')
full_gd=status[(status.job=='full_2023')&(status.trait=='YD_6500')&(status.model=='GD')].iloc[0]
assert full_gd.status=='trained' and full_gd.used_training_records==full_gd.target_training_records
assert set(f.batch)==set(c['batches'])
weights=pd.read_csv(o/'features/prior_weights.tsv',sep='\t');assert (weights.weight==2).sum()==5
assert len(pd.read_csv(o/'audit/prior_variants_not_in_common.tsv',sep='\t'))==1
sp=pd.read_csv(o/'cv/splits.tsv',sep='\t')
assert not sp.duplicated(['repeat','offspring_id']).any()
m=pd.read_csv(o/'evaluation/metrics.tsv',sep='\t')
assert ((m.top20_recall>=0)&(m.top20_recall<=1)).all()
assert np.allclose(m.top20_recall,m.top20_precision)
assert ((m[m.evaluation_set=='common'].groupby(['batch','job','site']).n.nunique())==1).all()
assert (o/'selection/top_crosses.tsv').is_file()
assert (o/'selection/best_crosses.tsv').is_file()
assert (o/'evaluation/2023_cv_metrics.tsv').is_file()
assert (o/'evaluation/2024_prediction_metrics.tsv').is_file()
assert list((o/'figures/heatmaps').glob('*.pdf'))
assert list((o/'explanation').rglob('top_SNP_effect.pdf'))
assert list((o/'predictions/2024_v1').rglob('prediction.tsv'))
assert len(list((o/'figures').glob('*.pdf')))==12
# A test target permutation must not change predictions from the same saved model.
sys.path.insert(0,str(module))
from core import read,predict
data=read(o/'features/data.pkl');obj=read(o/'models/full_2023/YD_6500/GXE/model.pkl')
d=data['2024_v2'];ix=np.arange(len(d['ph']));before,_=predict(obj,d,ix)
d['ph']['YD_6500']=rng.permutation(d['ph']['YD_6500'].to_numpy());after,_=predict(obj,d,ix)
assert np.array_equal(before,after)
# Training-only centering: shifting test weather must not refit stored means.
means=obj['state']['em'].copy();d['E']=d['E']+1;predict(obj,d,ix)
assert np.array_equal(means,obj['state']['em'])
# Exact environmental SHAP completeness for the linear environment interaction kernel.
fresh=read(o/'features/data.pkl')['2024_v2'];original,_=predict(obj,fresh,ix)
shap=pd.read_csv(o/'explanation/YD_6500/GXE/2024_v2_environment_SHAP.tsv',sep='\t').drop(columns=['site','offspring_id']).sum(axis=1).to_numpy()
background=obj['train_features']['E'].mean(0)
fresh['E'][:,obj['state']['ek']]=obj['state']['em'][obj['state']['ek']]+background*obj['state']['es'][obj['state']['ek']]
baseline,_=predict(obj,fresh,ix)
assert np.allclose(original-baseline,shap,atol=1e-10)
print(f'PASS: 8 models, grouped CV, 3 batches, training-only auxiliary imputation, common-sample metrics, independent prediction, 12 figure sets. {o}',flush=True)
