"""HapMap-compatible assembly import and cross-format training alignment."""
import csv,gzip,json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from pipeline.hapmap import convert,HEADER
from pipeline.genotype_audit import compare_exports
from decision.uploads import register_cohort,text_vcf
from pipeline.selection import inventory,validate
from tests import test_vcf_upload_compat as vcf_helpers
from tests import test_expert_controls as ui_helpers
from contextlib import ExitStack

class HapMapCompatibility(unittest.TestCase):
    def hapmap(self,root,name='source.hmp.txt',samples='abcde',strand='+',assembly='NA',bad=False):
        path=root/name
        calls=['G','R','A','GG','AG']
        if bad:calls[1]='XYZ'
        rows=[HEADER+tuple(samples),*[(f'm{pos}','G/A','1',str(pos),strand,assembly,'NA','NA','NA','NA','NA',*calls) for pos in range(1,4)]]
        path.write_text('\n'.join('\t'.join(r) for r in rows)+'\n');return path
    def files(self,root):return vcf_helpers.VcfCompatibility().files(root)
    def register_hmp_train(self,root,hmp,files,**kw):
        return register_cohort(root,'train','train',hmp,files[2],[files[3]],['YD_6500'],genotype_format='hapmap',sample_year=2026,**kw)
    def test_default_hapmap_registers_without_fasta_and_without_false_verified_label(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);h=self.hapmap(root)
            with patch('pipeline.hapmap.subprocess.run',side_effect=AssertionError('Must not index FASTA')):
                audit=self.register_hmp_train(root,h,f)
            self.assertEqual(audit['reference_version'],'v3');self.assertEqual(audit['analysis_mode'],'reference')
            self.assertEqual(audit['reference_status'],'declared_unchecked');self.assertEqual(audit['hapmap_reference_policy'],'compatible')
            folder=root/'00_input/genotype/offspring_common/train'
            self.assertEqual((folder/'source.hmp.txt').read_bytes(),h.read_bytes())
            self.assertTrue(compare_exports(folder/'genotype.vcf.gz',h)['equivalent_unphased_genotypes'])
    def test_old_vcf_training_accepts_hapmap_candidates_and_fixed_training_dictionary(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);vcf_helpers.VcfCompatibility().train(root,f)
            h=self.hapmap(root,samples='fghij')
            audit=register_cohort(root,'pred','predict',h,None,[],[],train_batch='old_train',genotype_format='hapmap',sample_year=2027,weather_mode='historical_scenario')
            self.assertEqual(audit['matched_markers'],3);self.assertEqual(audit['flipped_alleles'],3)
            folder=root/'00_input/genotype/offspring_common/pred'
            with (folder/'marker_dictionary.tsv').open() as s:row=next(csv.DictReader(s,delimiter='\t'))
            self.assertEqual(row['counted_allele'],'A');self.assertEqual(row['source_counted_allele'],'G')
            self.assertEqual(validate(inventory(root),'old_train',['pred'],['YD_6500'])['reference_version'],'v3')
    def test_hapmap_training_accepts_vcf_candidates(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);self.register_hmp_train(root,self.hapmap(root),f)
            a=register_cohort(root,'pred','predict',f[1],None,[],[],train_batch='train',genotype_format='vcf',sample_year=2027)
            self.assertEqual(a['coverage'],1);self.assertEqual(a['samples'],2)
    def test_literal_policy_preserves_negative_and_unknown_strand_letters(self):
        for strand in ('-','NA','?'):
            with self.subTest(strand=strand),TemporaryDirectory() as tmp:
                root=Path(tmp);h=self.hapmap(root,strand=strand)
                a=convert(h,root/'out.vcf.gz',None,'v3',reference_policy='compatible')
                self.assertEqual(a['reference_status'],'declared_unchecked')
                with text_vcf(root/'out.vcf.gz') as stream:
                    row=next(line for line in stream if not line.startswith('#')).strip().split('\t')
                self.assertEqual(row[3:5],['A','G']);self.assertEqual(row[9:12],['1/1','0/1','0/0'])
    def test_strict_hapmap_remains_optional_and_refuses_mismatch(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);h=self.hapmap(root)
            fai=root/'ref.fai';fai.write_text('1\t12\t3\t12\t13\n')
            with self.assertRaisesRegex(ValueError,'等位基因与参考不符'):
                convert(h,root/'strict.vcf.gz',root/'00_input/reference/B73_RefGen_v3.fa','v3',fai=fai,reference_policy='strict')
            self.assertFalse((root/'strict.vcf.gz').exists())
    def test_registration_passes_explicit_strict_policy_to_converter(self):
        from tests.test_hapmap_registration import HapMapRegistrationTests
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);h=self.hapmap(root)
            with patch('pipeline.hapmap.subprocess.run',side_effect=HapMapRegistrationTests().indexing):
                with self.assertRaisesRegex(ValueError,'等位基因与参考不符'):
                    self.register_hmp_train(root,h,f,hapmap_reference_policy='strict')
            self.assertFalse((root/'00_input/phenotype/train').exists())

    def test_compressed_hapmap_invalid_calls_and_assembly_conflict(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);h=self.hapmap(root)
            gz=root/'input.hmp.txt.gz'
            with gzip.open(gz,'wb') as s:s.write(h.read_bytes())
            self.assertEqual(self.register_hmp_train(root,gz,f)['samples'],5)
        for options in ({'bad':True},{'assembly':'B73v4'}):
            with TemporaryDirectory() as tmp:
                root=Path(tmp);f=self.files(root);h=self.hapmap(root,**options)
                with self.assertRaises(ValueError):self.register_hmp_train(root,h,f)
                self.assertFalse((root/'00_input/phenotype/train').exists())
    def test_standalone_preparation_defaults_to_compatible_declared_assembly(self):
        import subprocess,sys
        script=Path(__file__).resolve().parents[1]/'scripts/prepare_hapmap_input.py'
        with TemporaryDirectory() as tmp:
            root=Path(tmp);h=self.hapmap(root)
            result=subprocess.run([sys.executable,str(script),'--input',str(h),'--output-dir',str(root/'converted'),'--coordinate-version','v3'],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stderr)
            audit=json.loads((root/'converted/input_manifest.json').read_text())
            self.assertEqual(audit['reference_status'],'declared_unchecked');self.assertEqual(audit['reference_version'],'v3')
            self.assertTrue(compare_exports(root/'converted/genotype.vcf.gz',h)['equivalent_unphased_genotypes'])

    def test_expert_offers_same_optional_strict_check_for_hapmap(self):
        with TemporaryDirectory() as tmp,ExitStack() as stack:
            root=Path(tmp);helper=ui_helpers.ExpertControls();helper.workspace(root);helper.contexts(stack,root)
            app=helper.app(root,True).run();self.assertFalse(app.exception)
            fmt=next(r for r in app.radio if r.label=='基因型文件格式')
            fmt.set_value('hapmap').run();self.assertFalse(app.exception)
            self.assertFalse(app.checkbox(key='upload_strict_genotype_reference').value)
            self.assertTrue(any('默认兼容导入' in c.value for c in app.caption))

if __name__=='__main__':unittest.main()
