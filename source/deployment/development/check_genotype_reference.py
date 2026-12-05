"""Read-only HapMap/reference comparison. Does not register or modify input files."""
import argparse
import json
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from pipeline.hapmap import HEADER, COMPLEMENT, FastaReader, text_input, normalized_chrom
from pipeline.reference import paths


def inspect(source, fasta):
    result = {'hapmap': str(source), 'reference': str(fasta.resolve()),
              'markers': 0, 'alleles_match_reference': 0, 'complement_only': 0,
              'mismatch': 0, 'unreadable': 0, 'examples': []}
    with tempfile.TemporaryDirectory(prefix='maizegs-reference-') as temp:
        fai = Path(temp)/'reference.fai'
        subprocess.run(['samtools', 'faidx', '--fai-idx', str(fai), str(fasta)], check=True)
        with closing(FastaReader(fasta, fai)) as reference, text_input(source) as stream:
            header = stream.readline().rstrip('\r\n').split('\t')
            if tuple(header[:11]) != HEADER:
                raise ValueError('不是标准 HapMap 表头')
            result['samples'] = len(header)-11
            for number, line in enumerate(stream, 2):
                cells = line.rstrip('\r\n').split('\t')
                result['markers'] += 1
                try:
                    chrom, pos, strand = normalized_chrom(cells[2]), int(cells[3]), cells[4]
                    if strand not in ('+', '-'):
                        raise ValueError('strand 必须明确为 + 或 -')
                    alleles = cells[1].upper().split('/')
                    if len(alleles) != 2 or any(a not in 'ACGT' or len(a) != 1 for a in alleles):
                        raise ValueError('不是双等位 SNP')
                    positive = [a.translate(COMPLEMENT) if strand == '-' else a for a in alleles]
                    base = reference.base(chrom, pos)
                    category = ('alleles_match_reference' if base in positive else
                                'complement_only' if base in [a.translate(COMPLEMENT) for a in positive] else 'mismatch')
                    result[category] += 1
                    if category != 'alleles_match_reference' and len(result['examples']) < 10:
                        result['examples'].append({'line': number, 'chrom': chrom, 'pos': pos,
                                                   'alleles': cells[1], 'strand': strand, 'reference_base': base,
                                                   'category': category})
                except (ValueError, IndexError) as error:
                    result['unreadable'] += 1
                    if len(result['examples']) < 10:
                        result['examples'].append({'line': number, 'error': str(error)})
    result['note'] = 'Compatibility counts cannot establish assembly identity. Complement-only does not authorize strand flipping. No input files changed.'
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--hapmap', type=Path, required=True)
    parser.add_argument('--reference', type=Path, default=paths(ROOT, 'v3')['fasta'])
    args = parser.parse_args()
    print(json.dumps(inspect(args.hapmap, args.reference), ensure_ascii=False, indent=2))
