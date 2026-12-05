"""Default VCF registration retains the original training-VCF alignment contract."""
import gzip,json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
import unittest
from decision.uploads import register_cohort,text_vcf
from pipeline.selection import inventory,validate
from tests import test_hapmap_registration as hmp

class VcfCompatibility(unittest.TestCase):
    def files(self,root):
        _,phenotype,weather=hmp.HapMapRegistrationTests().fixture(root)
        (root/'00_input/reference/B73_RefGen_v3.fa').write_text('>1\nCCCCCCCCCCCC\n')
        def vcf(name,samples,swap=False):
            p=root/name
            records=['##fileformat=VCFv4.2','#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t'+'\t'.join(samples)]
            for pos in range(1,4):
                ref,alt=('A','G') if swap else ('G','A')
                records.append(f'1\t{pos}\tm{pos}\t{ref}\t{alt}\t.\t.\t.\tGT\t'+'\t'.join(['1|1' if swap else '0|0']*len(samples)))
            p.write_text('\n'.join(records)+'\n');return p
        return vcf('train.vcf',list('abcde')),vcf('pred.vcf',['p1','p2'],True),phenotype,weather
    def train(self,root,files):
        return register_cohort(root,'old_train','train',files[0],files[2],[files[3]],['YD_6500'],genotype_format='vcf',sample_year=2026)
    def test_default_does_not_invoke_new_fasta_gate_or_recode_training(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root)
            with patch('pipeline.genotype_audit.audit_reference',side_effect=AssertionError('must not call strict FASTA gate')):
                audit=self.train(root,f)
            self.assertEqual(audit['reference_status'],'declared_unchecked');self.assertIsNone(audit['reference_audit'])
            self.assertEqual(audit['vcf_reference_policy'],'compatible');self.assertEqual(audit['analysis_mode'],'reference')
            with text_vcf(root/'00_input/genotype/offspring_common/old_train/genotype.vcf.gz') as s:self.assertEqual(s.read(),f[0].read_text())
    def test_candidate_no_phenotype_with_parent_map_and_legacy_training(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);self.train(root,f)
            # Existing registered batches need no re-registration or new audit fields.
            p=root/'00_input/phenotype/old_train/upload_audit.json';old=json.loads(p.read_text());old.pop('vcf_reference_policy');p.write_text(json.dumps(old))
            parents=root/'match.tsv';parents.write_text('offspring_id\tfemale_id\tmale_id\np1\tF1\tM1\np2\tF2\tM2\n')
            compressed=root/'pred.vcf.gz'
            with gzip.open(compressed,'wb') as s:s.write(f[1].read_bytes())
            a=register_cohort(root,'pred','predict',compressed,None,[],[],train_batch='old_train',parent_file=parents,genotype_format='vcf',sample_year=2027,weather_mode='historical_scenario',genotype_origin='parent_derived')
            self.assertTrue(a['metadata_generated']);self.assertTrue(a['parent_map_uploaded']);self.assertEqual(a['coverage'],1)
            self.assertEqual(a['flipped_alleles'],3);self.assertEqual(a['traits'],['YD_6500'])
            with text_vcf(root/'00_input/genotype/offspring_common/pred/genotype.vcf.gz') as s:
                data=[line for line in s if not line.startswith('#')]
            self.assertTrue(all(line.rstrip().endswith('0|0\t0|0') for line in data))
            self.assertEqual(validate(inventory(root),'old_train',['pred'],['YD_6500'])['prediction_batches'],['pred'])
    def test_strict_is_optional_and_still_rejects_fasta_mismatch(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root)
            with patch('pipeline.hapmap.subprocess.run',side_effect=hmp.HapMapRegistrationTests().indexing):
                with self.assertRaisesRegex(ValueError,'原始VCF也与所选FASTA不符'):
                    register_cohort(root,'strict','train',f[0],f[2],[f[3]],['YD_6500'],genotype_format='vcf',vcf_reference_policy='strict',sample_year=2026)
            self.assertFalse((root/'00_input/phenotype/strict').exists())
    def test_version_mismatch_remains_a_hard_error(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp);f=self.files(root);self.train(root,f)
            with self.assertRaisesRegex(ValueError,'同一参考版本'):
                register_cohort(root,'wrong','predict',f[1],None,[],[],train_batch='old_train',reference_version='v4',sample_year=2027)

if __name__=='__main__':unittest.main()
