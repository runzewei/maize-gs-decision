import gzip
import csv
import tempfile
import unittest
from pathlib import Path
from pipeline.hapmap import HEADER, convert, decode_call, registered_dictionary


class HapMapTests(unittest.TestCase):
    def fixture(self, root, rows):
        sequence = 'ATCGATCGATCG'
        fasta = root/'reference.fa'; fasta.write_text('>chr1\n'+sequence+'\n')
        fai = root/'reference.fai'; fai.write_text(f'chr1\t{len(sequence)}\t6\t{len(sequence)}\t{len(sequence)+1}\n')
        source = root/'input.hmp.txt'
        source.write_text('\t'.join(HEADER+('a','b','c'))+'\n'+ '\n'.join('\t'.join(row) for row in rows)+'\n')
        return source, fasta, fai

    def row(self, pos='1', calls=('AA','AT','TT'), strand='+', alleles='A/T', marker='s1', assembly='NA'):
        return (marker,alleles,'chr1',pos,strand,assembly,'NA','NA','NA','NA','NA',*calls)

    def calls(self, output):
        with gzip.open(output, 'rt') as reader:
            return [line.rstrip().split('\t')[9:] for line in reader if not line.startswith('#')]

    def test_iupac_and_diploid_equal_and_reference_counts_not_major_allele(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source, fasta, fai=self.fixture(root, [self.row(), self.row('5', ('A','W','T'), marker='s2')])
            output=root/'converted.vcf'
            stats=convert(source, output, fasta, 'v3', fai=fai)
            self.assertEqual(self.calls(output), [['0/0','0/1','1/1']]*2)
            self.assertEqual(stats['heterozygous_calls'], 2)
            self.assertIn('counted_allele', (root/'marker_dictionary.tsv').read_text())
            self.assertIn('\tT\tALT copies: 0/1/2', (root/'marker_dictionary.tsv').read_text())

    def test_negative_strand_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            source,fasta,fai=self.fixture(root,[self.row('2', ('AA','AT','NN'), strand='-')])
            output=root/'converted.vcf'
            stats=convert(source,output,fasta,'v3',fai=fai)
            self.assertEqual(self.calls(output), [['0/0','0/1','./.']])
            self.assertEqual(stats['negative_strand_markers'], 1)
            self.assertEqual(stats['missing_calls'], 1)

    def test_invalid_inputs_are_atomic(self):
        cases=[self.row(calls=('AA','R','TT')), self.row(alleles='A/AT'), self.row(strand='?'),
               self.row(assembly='B73v5'), self.row(pos='3'), self.row(pos='100')]
        for row in cases:
            with self.subTest(row=row), tempfile.TemporaryDirectory() as tmp:
                root=Path(tmp);source,fasta,fai=self.fixture(root,[row]);output=root/'converted.vcf'
                with self.assertRaises(ValueError): convert(source,output,fasta,'v3',fai=fai)
                self.assertFalse(output.exists())
                self.assertFalse((root/'marker_dictionary.tsv').exists())
                self.assertFalse(list(root.glob('*.partial*')))

    def test_duplicate_marker_coordinates_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source,fasta,fai=self.fixture(root,[self.row(),self.row(marker='different')])
            with self.assertRaisesRegex(ValueError,'重复'): convert(source,root/'out.vcf',fasta,'v3',fai=fai)

    def test_compressed_input_and_heterozygote_symmetry(self):
        self.assertEqual(set(decode_call('TA',['A','T'])), set(decode_call('W',['A','T'])))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source,fasta,fai=self.fixture(root,[self.row()])
            compressed=root/'input.hmp.txt.gz'
            with gzip.open(compressed,'wb') as writer: writer.write(source.read_bytes())
            convert(compressed,root/'out.vcf',fasta,'v3',fai=fai)
            self.assertEqual(self.calls(root/'out.vcf'),[['0/0','0/1','1/1']])

    def test_dictionary_records_training_counting_allele_after_swap(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source,fasta,fai=self.fixture(root,[self.row()])
            convert(source,root/'out.vcf',fasta,'v3',fai=fai)
            aligned=root/'aligned.vcf'
            aligned.write_text('##fileformat=VCFv4.2\n#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\ta\tb\tc\n'
                               '1\t1\ttraining_id\tT\tA\t.\tPASS\t.\tGT\t1/1\t0/1\t0/0\n')
            registered_dictionary(root/'marker_dictionary.tsv',aligned,root/'registered.tsv')
            with (root/'registered.tsv').open() as reader:
                row=next(csv.DictReader(reader,delimiter='\t'))
            self.assertEqual(row['counted_allele'],'A')
            self.assertEqual(row['source_counted_allele'],'T')
            self.assertEqual(row['alignment'],'swapped_to_training')


if __name__ == '__main__': unittest.main()
