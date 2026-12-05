import csv
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from decision.pedigree import inspect_parents, require_consistent_parents, ParentConflict, conflict_tsv
from decision.uploads import register_cohort
from tests import test_custom_traits as fixtures


class ParentRegistrationTests(unittest.TestCase):
    def table(self,root):
        source=root/'phenotype.tsv'
        source.write_text('offspring_id\tsite\tfemale_id\tmale_id\tTKW\n'
                          'a\tPuC\tF1\tKB243×KB102-2\t30\n'
                          'a\tXuY\tF1\tKB243��KB102-2\t31\n'
                          'b\tPuC\tF2\tM2\t32\n'
                          'b\tXuY\tF2\tM2\t33\n')
        return source

    def test_reports_all_sites_and_encoding_damage_without_changes(self):
        with tempfile.TemporaryDirectory() as tmp:
            source=self.table(Path(tmp));before=source.read_bytes()
            report=inspect_parents(source)
            self.assertEqual(report['conflict_materials'],1)
            self.assertEqual(len(report['conflict_rows']),2)
            self.assertEqual(len(report['encoding_warnings']),1)
            self.assertEqual([r['row_in_input'] for r in report['conflict_rows']],[2,3])
            rows=list(csv.DictReader(io.StringIO(conflict_tsv(report['conflict_rows'])),delimiter='\t'))
            self.assertEqual(rows[1]['male_id'],'KB243��KB102-2')
            self.assertEqual(source.read_bytes(),before)
            with self.assertRaises(ParentConflict):require_consistent_parents(source)

    def test_upload_stream_rewound_and_whitespace_only_differences_accepted(self):
        content=b'offspring_id,site,female_id,male_id\na,S1,F1,M1\na,S2, F1 , M1 \n'
        upload=io.BytesIO(content);upload.seek(10)
        self.assertEqual(require_consistent_parents(upload)['conflict_materials'],0)
        self.assertEqual(upload.tell(),0)

    def test_real_parent_suffix_or_cross_direction_changes_are_conflicts(self):
        for second in ('F1\tM1-2','M1-1\tF1'):
            with tempfile.TemporaryDirectory() as tmp:
                source=Path(tmp)/'p.tsv'
                source.write_text('offspring_id\tsite\tfemale_id\tmale_id\na\tS1\tF1\tM1-1\na\tS2\t'+second+'\n')
                with self.assertRaises(ParentConflict):require_consistent_parents(source)

    def test_training_and_prediction_conflicts_refused_before_genotype_conversion(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf,phenotype,weather=fixtures.CustomTraitsTests().fixtures(root)
            register_cohort(root,'2026_train','train',vcf,phenotype,[weather],[])
            conflict=self.table(root)
            for role,batch in [('train','2026_badtrain'),('predict','2026_badpredict')]:
                with patch('pipeline.hapmap.convert',side_effect=AssertionError('conversion must not start')):
                    with self.assertRaises(ParentConflict):
                        register_cohort(root,batch,role,vcf,conflict,[weather],['TKW'],
                                        train_batch='2026_train' if role=='predict' else None,
                                        genotype_format='hapmap')
                self.assertFalse((root/f'00_input/genotype/offspring_common/{batch}').exists())

    def test_existing_registered_conflict_is_caught_by_run_preflight(self):
        import run
        from pipeline.selection import inventory, validate
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);vcf,phenotype,weather=fixtures.CustomTraitsTests().fixtures(root)
            register_cohort(root,'2026_train','train',vcf,phenotype,[weather],[])
            selection=validate(inventory(root),'2026_train',[],['TKW'],require_prediction=False)
            selection.update(analysis_mode='chip',reference_version='unverified',marker_namespace='fixture')
            config=root/'pipeline/scripts/08_prediction/config/config.json'
            config.parent.mkdir(parents=True);config.write_text(json.dumps({'backend':'none','batches':{}}))
            registered=root/'00_input/phenotype/2026_train/phenotype_raw.tsv'
            with registered.open() as stream:
                reader=csv.DictReader(stream,delimiter='\t');fields=reader.fieldnames;records=list(reader)
            changed=dict(records[0]);changed['site']='S2';changed['male_id']='DIFFERENT'
            with registered.open('w') as stream:
                writer=csv.DictWriter(stream,fieldnames=fields,delimiter='\t');writer.writeheader();writer.writerows([*records,changed])
            with patch.object(run,'ROOT',root),patch('run.shutil.which',return_value='/tool'):
                errors=run.preflight(['01_genotype_qc'],selection)
            self.assertTrue(any('亲本检查失败' in error for error in errors))


if __name__ == '__main__':unittest.main()
