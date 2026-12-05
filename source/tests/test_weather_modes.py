import csv
import gzip
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from decision.uploads import register_cohort
from pipeline.selection import inventory,validate
from pipeline.batch_metadata import configure_weather
from tests import test_custom_traits as fixtures


class WeatherModesTests(unittest.TestCase):
    def register_train(self,root,mode='observed'):
        vcf,pheno,weather=fixtures.CustomTraitsTests().fixtures(root)
        weather.write_text(weather.read_text().replace('20260101','20230101'))
        audit=register_cohort(root,'train','train',vcf,pheno,[weather] if mode=='observed' else [],[],
                               sample_year=2023,weather_mode=mode)
        prediction=root/'prediction.vcf'
        prediction.write_text(vcf.read_text().replace('\ta\tb\tc\td\te\n','\tf\tg\th\ti\tj\n'))
        return prediction,audit

    def test_train_pred_names_years_and_historical_weather_do_not_require_same_year(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prediction,train=self.register_train(root)
            audit=register_cohort(root,'pred','predict',prediction,None,[],[],train_batch='train',
                                   sample_year=2024,weather_mode='historical_scenario')
            self.assertEqual((audit['sample_year'],audit['weather_year']),(2024,2023))
            self.assertEqual(audit['weather_reused_from'],'train')
            old=root/'00_input/environment/daily/train/weather_train_S1.csv'
            new=root/'00_input/environment/daily/pred/weather_pred_S1.csv'
            self.assertEqual(old.read_bytes(),new.read_bytes())
            with (root/'00_input/phenotype/pred/phenotype_raw.tsv').open() as stream:
                self.assertEqual(next(csv.DictReader(stream,delimiter='\t'))['year'],'2024')
            selected=validate(inventory(root),'train',['pred'],['TKW'])
            self.assertEqual(selected['weather_mode'],'environmental')
            self.assertEqual(selected['weather_metadata']['pred']['weather_year'],2023)

    def test_no_weather_registration_and_selection_are_genotype_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prediction,_=self.register_train(root,mode='genotype_only')
            audit=register_cohort(root,'pred','predict',prediction,None,[],[],train_batch='train',
                                   sample_year=2024,weather_mode='genotype_only')
            self.assertEqual(audit['sites'],['UNSPECIFIED'])
            selected=validate(inventory(root),'train',['pred'],['TKW'])
            self.assertEqual(selected['weather_mode'],'genotype_only')
            self.assertIsNone(selected['weather_patterns']['pred'])
            config={'models':['G','GE','GXE','RKHS','GD','DOM','GP','FULL']}
            configure_weather(config,selected)
            self.assertEqual(config['models'],['G','RKHS','GD','DOM','GP'])
            self.assertNotIn('prior_weights',config)  # Weather filtering must preserve independent prior configuration.

    def test_source_batch_relabelled_with_original_preserved_and_year_checked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf,pheno,weather=fixtures.CustomTraitsTests().fixtures(root)
            records=pheno.read_text().splitlines()
            pheno.write_text('year\tbatch\t'+records[0]+'\n'+''.join('2023\told_source\t'+line+'\n' for line in records[1:]))
            raw=pheno.read_bytes()
            audit=register_cohort(root,'train','train',vcf,pheno,[weather],[],sample_year=2023)
            self.assertEqual(audit['phenotype_import']['source_batches'],['old_source'])
            self.assertEqual(audit['phenotype_import']['batch_relabelled_rows'],5)
            self.assertEqual((root/'00_input/phenotype/train'/audit['original_phenotype']).read_bytes(),raw)
            with self.assertRaisesRegex(ValueError,'年份不一致'):
                register_cohort(root,'other','train',vcf,pheno,[weather],[],sample_year=2024)

    def test_no_weather_stage_creates_explicit_not_used_audit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            script=Path(__file__).resolve().parents[1]/'pipeline/scripts/05_environment_qc/05_run_environment_qc.sh'
            env={**os.environ,'GS_WEATHER_MODE':'genotype_only','GS_SITES_JSON':json.dumps({'pred':['UNSPECIFIED']})}
            result=subprocess.run(['bash',str(script),str(root)],env=env,capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            summary=json.loads((root/'results/05_environment_qc/tables/weather_usage.json').read_text())
            self.assertEqual(summary['status'],'not_used')

    def test_historical_weather_refused_when_training_has_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);prediction,_=self.register_train(root,mode='genotype_only')
            with self.assertRaisesRegex(ValueError,'训练批次没有天气'):
                register_cohort(root,'pred','predict',prediction,None,[],[],train_batch='train',sample_year=2024,
                                weather_mode='historical_scenario')


@unittest.skipUnless(importlib.util.find_spec('numpy') is not None and importlib.util.find_spec('pandas') is not None,'numpy/pandas required for model runtime')
class NoWeatherModelRuntimeTests(unittest.TestCase):
    def test_prediction_preflight_accepts_no_weather_pattern(self):
        folder=Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction'
        sys.path.insert(0,str(folder))
        import core
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            files=['results/01_genotype_qc/common_filtered/train.filtered.vcf.gz',
                   'results/04_phenotype_qc/processed/train.observed.tsv',
                   'results/01_genotype_qc/common_filtered/filter_summary.json',
                   'results/04_phenotype_qc/tables/imputation_summary.tsv',
                   'results/05_environment_qc/tables/environment_file_audit.tsv']
            for name in files:
                target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('fixture')
            config={'root':str(root),'out':str(root/'results/08_prediction'),'input_policy':'qc_outputs_v1',
                    'weather_mode':'genotype_only','batches':{'train':{'vcf':str(root/files[0]),'phenotype':str(root/files[1]),'weather_pattern':None}}}
            core.validate_input_paths(config)
            self.assertIsNone(config['batches']['train']['weather_pattern'])

    def test_weather_features_use_historical_year_not_prediction_year(self):
        import datetime
        import copy
        folder=Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction'
        sys.path.insert(0,str(folder))
        import core
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);weather=root/'weather.csv'
            config=json.loads((folder/'config/config.json').read_text())
            columns=['YYYYMMDD','T2M_MAX','T2M_MIN','T2M','PRECTOTCORR','RH2M','ALLSKY_SFC_SW_DWN','WS2M','GWETROOT']
            with weather.open('w',newline='') as stream:
                writer=csv.writer(stream);writer.writerow(columns)
                for index in range(30):
                    date=datetime.date(2023,5,1)+datetime.timedelta(days=index)
                    writer.writerow([date.strftime('%Y%m%d'),30,20,25,1,60,18,2,.4])
            config.update(root=str(root),out=str(root/'results'),batches={'pred':{'weather_pattern':str(weather)}},
                          weather_metadata={'pred':{'sample_year':2024,'weather_year':2023,'weather_mode':'historical_scenario'}})
            features=core.weather(config,'pred','S1')
            self.assertTrue(features)
            self.assertTrue(any(name.startswith('S1_') for name in features))
            wrong=copy.deepcopy(config);wrong['weather_metadata']['pred']['weather_year']=2024
            with self.assertRaisesRegex(ValueError,'天气年份'):
                core.weather(wrong,'pred','S1')

    def test_genotype_models_fit_and_predict_with_zero_climate_columns(self):
        import numpy as np
        import pandas as pd
        folder=Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction'
        sys.path.insert(0,str(folder))
        import core
        rng=np.random.default_rng(19);n=24;m=18
        genotype=rng.binomial(2,.4,size=(n,m)).astype(float)
        frame=pd.DataFrame({'TKW':20+genotype[:,0]*2+genotype[:,1]+rng.normal(size=n),
                            'offspring_id':[f'id{i}' for i in range(n)],'environment':['train_S1']*n})
        d={'M':genotype,'idx':np.arange(n),'E':np.empty((n,0)),'env_names':[],'markers':[f'm{i}' for i in range(m)],'ph':frame}
        config={'train_batch':'train','backend':'kernel_ridge','ridge_alpha':1.,'rkhs_gamma':1.}
        data={'train':d,'weights':np.ones(m),'has_prior':False,'input_signature':'fixture'}
        with tempfile.TemporaryDirectory() as tmp:
            for model in ('G','RKHS','DOM'):
                obj,reason=core.fit(config,data,np.arange(18),'TKW',model,Path(tmp)/model)
                self.assertIsNotNone(obj,reason)
                values,_=core.predict(obj,d,np.arange(18,n))
                self.assertEqual(len(values),6)
                self.assertTrue(np.isfinite(values).all())
        self.assertEqual(core.weather({'weather_mode':'genotype_only'},'pred','S1'),{})


if __name__ == '__main__':unittest.main()
