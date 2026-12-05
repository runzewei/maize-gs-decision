"""Read-only comparison of genotype encodings and reference alleles; never flips strands."""
from pathlib import Path
from collections import Counter
import hashlib
import tempfile
import subprocess
from pipeline.hapmap import text_input,HEADER,FastaReader,normalized_chrom,decode_call,COMPLEMENT


def records(path):
    with text_input(path) as stream:
        header=None;kind=None
        for line in stream:
            if line.startswith('##'):continue
            cells=line.rstrip('\r\n').split('\t')
            if cells[0]=='#CHROM':kind='vcf';header=cells;continue
            if tuple(cells[:11])==HEADER:kind='hapmap';header=cells;continue
            if header is None:raise ValueError('未识别VCF/HapMap表头')
            if kind=='vcf':
                yield {'kind':kind,'chrom':normalized_chrom(cells[0]),'pos':int(cells[1]),'alleles':cells[3:5],
                       'strand':'+','samples':header[9:],'calls':cells[9:],'format':cells[8]}
            else:
                yield {'kind':kind,'chrom':normalized_chrom(cells[2]),'pos':int(cells[3]),'alleles':cells[1].upper().split('/'),
                       'strand':cells[4],'samples':header[11:],'calls':cells[11:],'format':'HMP'}


def decoded(record):
    if record['kind']=='hapmap':
        return [None if (x:=decode_call(v,record['alleles'],record['strand'])) is None else ''.join(sorted(x)) for v in record['calls']]
    slot=record['format'].split(':').index('GT');result=[]
    for sample in record['calls']:
        calls=sample.split(':')[slot].replace('|','/').split('/')
        if any(v=='.' for v in calls):result.append(None);continue
        if len(calls)!=2:raise ValueError('比较仅支持二倍体GT')
        result.append(''.join(sorted(record['alleles'][int(v)] for v in calls)))
    return result


def compare_exports(vcf,hapmap):
    import itertools
    total=0;calls=0;different=0;examples=[]
    for a,b in itertools.zip_longest(records(vcf),records(hapmap)):
        if a is None or b is None:raise ValueError('VCF与HapMap位点数量不同')
        if (a['chrom'],a['pos'])!=(b['chrom'],b['pos']):raise ValueError('位点顺序或坐标不同，不能按行判断转换一致')
        if a['samples']!=b['samples']:raise ValueError('样本顺序或样本集合不同')
        aa=decoded(a);bb=decoded(b)
        for sample,x,y in zip(a['samples'],aa,bb):
            calls+=1
            if x!=y:
                different+=1
                if len(examples)<10:examples.append({'chrom':a['chrom'],'pos':a['pos'],'sample':sample,'vcf':x,'hapmap':y})
        total+=1
    return {'markers':total,'calls':calls,'different_calls':different,'equivalent_unphased_genotypes':different==0,'examples':examples}


def audit_reference(source,fasta,fai=None):
    source=Path(source);fasta=Path(fasta)
    with tempfile.TemporaryDirectory(prefix='maize-ref-audit-') as tmp:
        if fai is None:
            fai=Path(tmp)/'reference.fai'
            subprocess.run(['samtools','faidx','--fai-idx',str(fai),str(fasta)],check=True,capture_output=True)
        reader=FastaReader(fasta,fai);counts=Counter();examples=[]
        try:
            for r in records(source):
                alleles=r['alleles']
                if any(len(a)!=1 or a not in 'ACGT' for a in alleles):counts['unsupported_non_biallelic_snp']+=1;continue
                try:base=reader.base(r['chrom'],r['pos'])
                except ValueError as error:
                    counts['coordinate_or_base_error']+=1
                    if len(examples)<20:examples.append({'chrom':r['chrom'],'pos':r['pos'],'error':str(error)})
                    continue
                positive=[a.translate(COMPLEMENT) for a in alleles] if r['strand']=='-' else alleles
                status=('ref_matches' if base==positive[0] else 'ref_is_other_allele' if base in positive else
                        'complement_possible_but_not_verified' if base in [a.translate(COMPLEMENT) for a in positive] else 'alleles_incompatible')
                counts[status]+=1
                if status!='ref_matches' and len(examples)<20:examples.append({'chrom':r['chrom'],'pos':r['pos'],'fasta_base':base,'source_alleles':alleles,'strand':r['strand'],'status':status})
        finally:reader.close()
    return {'source':str(source),'fasta':str(fasta),'counts':dict(counts),'examples':examples,
            'note':'Complement compatibility alone is not evidence of strand orientation; no recoding was performed.'}
