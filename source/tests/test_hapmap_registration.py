"""Registration adapter integration; real samtools is used when available."""
import csv
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pipeline.hapmap import HEADER
from decision.uploads import register_cohort, WEATHER_COLUMNS


class HapMapRegistrationTests(unittest.TestCase):
    def fixture(self, root, bad=False):
        reference=root/'00_input/reference/B73_RefGen_v3.fa'
        reference.parent.mkdir(parents=True);reference.write_text('>1\nATCGATCGATCG\n')
        samples=list('abcde')
        source=root/'source.hmp.txt'
        calls=['AA','AT','TT','AA','TT']
        if bad: calls[1]='XYZ'
        source.write_text('\t'.join(HEADER+tuple(samples))+'\n'+
                          '\t'.join(('s1','A/T','1','1','+','NA','NA','NA','NA','NA','NA',*calls))+'\n')
        phenotype=root/'phenotype.csv'
        with phenotype.open('w') as stream:
            stream.write('offspring_id,site,female_id,male_id,YD_6500\n')
            for number,sample in enumerate(samples):stream.write(f'{sample},S1,F,M,{number+1}\n')
        weather=root/'weather_2026_S1.csv'
        fields=['YYYYMMDD']+sorted(WEATHER_COLUMNS-{'YYYYMMDD'})
        weather.write_text(','.join(fields)+'\n'+','.join(['20260101']+['1']*(len(fields)-1))+'\n')
        return source,phenotype,weather

    def indexing(self,args,**kwargs):
        # Local fallback for the index adapter only; the converter itself is real.
        Path(args[args.index('--fai-idx')+1]).write_text('1\t12\t3\t12\t13\n')
        return subprocess.CompletedProcess(args,0,'','')

    def register(self,root,files):
        if shutil.which('samtools'):
            return register_cohort(root,'2026_train','train',files[0],files[1],[files[2]],['YD_6500'],genotype_format='hapmap')
        with patch('pipeline.hapmap.subprocess.run',side_effect=self.indexing):
            return register_cohort(root,'2026_train','train',files[0],files[1],[files[2]],['YD_6500'],genotype_format='hapmap')

    def test_success_keeps_raw_input_and_both_marker_dictionaries(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);files=self.fixture(root)
            audit=self.register(root,files)
            self.assertEqual(audit['genotype_format'],'hapmap')
            self.assertEqual(audit['hapmap_conversion']['heterozygous_calls'],1)
            folder=root/'00_input/genotype/offspring_common/2026_train'
            for name in ('genotype.vcf.gz','source.hmp.txt','source_marker_dictionary.tsv','marker_dictionary.tsv','hapmap_audit.json'):
                self.assertTrue((folder/name).is_file(),name)
            self.assertEqual((folder/'source.hmp.txt').read_bytes(),files[0].read_bytes())
            with (folder/'marker_dictionary.tsv').open() as stream:
                row=next(csv.DictReader(stream,delimiter='\t'))
            self.assertEqual(row['counted_allele'],'T')

    def test_invalid_calls_do_not_publish_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);files=self.fixture(root,bad=True)
            with self.assertRaises(ValueError):self.register(root,files)
            self.assertFalse((root/'00_input/genotype/offspring_common/2026_train').exists())
            self.assertFalse((root/'00_input/phenotype/2026_train').exists())
            self.assertFalse(list((root/'00_input').glob('.upload_*')))


if __name__ == '__main__':unittest.main()
