"""Diploid HapMap ingestion with literal or strictly reference-anchored dosage.

Input letters are never recoded using population major/minor frequencies.
Original upload and marker dictionary are retained by the registration adapter.
"""
from __future__ import annotations
import csv
import gzip
import json
import re
import sqlite3
import subprocess
from contextlib import contextmanager, closing
from pathlib import Path

HEADER = ('rs#', 'alleles', 'chrom', 'pos', 'strand', 'assembly#', 'center', 'protLSID', 'assayLSID', 'panelLSID', 'QCcode')
IUPAC = {'A':'AA', 'C':'CC', 'G':'GG', 'T':'TT', 'R':'AG', 'Y':'CT', 'S':'CG', 'W':'AT', 'K':'GT', 'M':'AC'}
MISSING = {'N', 'NN', '.', './.', '?', '??', '-', '--'}
COMPLEMENT = str.maketrans('ACGT', 'TGCA')


@contextmanager
def text_input(path):
    with Path(path).open('rb') as probe:
        compressed = probe.read(2) == b'\x1f\x8b'
    with (gzip.open(path, 'rt', encoding='utf-8-sig') if compressed else Path(path).open(encoding='utf-8-sig')) as stream:
        yield stream


def normalized_chrom(value):
    value = re.sub(r'^chr', '', str(value).strip(), flags=re.I)
    return str(int(value)) if value.isdigit() else value


def decode_call(value, alleles, strand='+'):
    value = value.strip().upper()
    if value in MISSING:
        return None
    letters = IUPAC.get(value, value)
    if len(letters) != 2 or any(letter not in 'ACGT' for letter in letters):
        raise ValueError(f'非法或非二倍体 SNP 编码：{value!r}')
    if not set(letters) <= set(alleles):
        raise ValueError(f'基因型 {value!r} 不属于声明的等位基因 {alleles}')
    return letters.translate(COMPLEMENT) if strand == '-' else letters


class FastaReader:
    def __init__(self, fasta, fai):
        self.handle = Path(fasta).open('rb')
        self.index = {}
        try:
            for line in Path(fai).read_text().splitlines():
                cells = line.split('\t')
                key = normalized_chrom(cells[0])
                if key in self.index:
                    raise ValueError(f'参考 FASTA 染色体别名不唯一：{key}')
                self.index[key] = tuple(map(int, cells[1:5]))
        except Exception:
            self.handle.close()
            raise

    def base(self, chrom, pos):
        if chrom not in self.index:
            raise ValueError(f'参考 FASTA 中没有染色体：{chrom}')
        length, offset, bases, width = self.index[chrom]
        if not 1 <= pos <= length or bases <= 0 or width < bases:
            raise ValueError(f'坐标超出参考范围或索引无效：{chrom}:{pos}')
        self.handle.seek(offset + ((pos-1)//bases)*width + (pos-1) % bases)
        base = self.handle.read(1).decode('ascii').upper()
        if base not in 'ACGT':
            raise ValueError(f'参考碱基无法确定：{chrom}:{pos} ({base!r})')
        return base

    def close(self):
        self.handle.close()


def convert(source, output, fasta, reference_version, *, fai=None, analysis_mode='reference', reference_policy='strict'):
    """Publish VCF/dictionary only after every marker validates successfully."""
    source, output = Path(source), Path(output)
    chip = analysis_mode == 'chip'
    if reference_policy not in ('compatible','strict'):
        raise ValueError('HapMap导入校验方式无效')
    literal = chip or reference_policy=='compatible'
    if chip:
        reference_version = 'unverified'
    if analysis_mode not in ('chip', 'reference'):
        raise ValueError('未知分析模式')
    fasta = Path(fasta) if fasta is not None else None
    if not chip and reference_version not in ('v3', 'v4', 'v5'):
        raise ValueError('必须明确声明 B73 v3/v4/v5 参考版本')
    if not literal and (fasta is None or not fasta.is_file()):
        raise ValueError(f'缺少同版本参考 FASTA：{fasta}')
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists() or output.with_name('marker_dictionary.tsv').exists():
        raise ValueError('转换目标已存在，不覆盖已有 VCF 或标记字典')
    local_fai = output.with_suffix('.reference.fai')
    if not literal and fai is None:
        result = subprocess.run(['samtools', 'faidx', '--fai-idx', str(local_fai), str(fasta)], capture_output=True, text=True)
        if result.returncode:
            raise ValueError('参考 FASTA 索引失败：' + result.stderr[-1200:])
        fai = local_fai
    reference = None if literal else FastaReader(fasta, fai)
    temp_vcf = output.with_suffix('.partial.gz')
    dictionary = output.with_name('marker_dictionary.tsv')
    temp_dictionary = dictionary.with_suffix('.partial.tsv')
    database = output.with_suffix('.markers.sqlite')
    counts = {'markers':0, 'missing_calls':0, 'heterozygous_calls':0, 'total_calls':0, 'negative_strand_markers':0}
    try:
        with text_input(source) as reader, gzip.open(temp_vcf, 'wt', encoding='utf-8') as writer, temp_dictionary.open('w', encoding='utf-8', newline='') as marker_file, closing(sqlite3.connect(database)) as db:
            header = reader.readline().rstrip('\r\n').split('\t')
            if tuple(header[:11]) != HEADER or len(header) < 12:
                raise ValueError('HapMap 须为 TAB 分隔，前 11 列使用标准表头，后面为样本列')
            samples = header[11:]
            if any(not value.strip() or value != value.strip() for value in samples) or len(samples) != len(set(samples)):
                raise ValueError('HapMap 样本名为空、重复或包含首尾空格')
            db.execute('PRAGMA journal_mode=OFF')
            db.execute('PRAGMA synchronous=OFF')
            db.execute('CREATE TABLE markers (chrom TEXT, pos INTEGER, id TEXT UNIQUE, PRIMARY KEY(chrom,pos))')
            fields = ['marker_id','chromosome','position','source_alleles','source_strand','reference_version','reference_allele','counted_allele','dosage_rule']
            table = csv.DictWriter(marker_file, fieldnames=fields, delimiter='\t')
            table.writeheader()
            writer.write('##fileformat=VCFv4.2\n##source=MaizeGS_HapMap_'+('chip_unverified' if chip else 'assembly_declared_literal' if literal else 'reference_anchored')+'\n')
            if literal:
                status='unverified' if chip else 'declared_unchecked'
                writer.write('##INFO=<ID=HMS,Number=1,Type=String,Description="Original literal HapMap strand declaration; not FASTA verified">\n##MaizeGS_reference_status='+status+'\n##INFO=<ID=PR,Number=0,Type=Flag,Description="Provisional REF; literal counting label, not FASTA verified">\n')
                writer.write('##MaizeGS_reference_version='+reference_version+'\n')
            writer.write('##FORMAT=<ID=GT,Number=1,Type=String,Description="Diploid genotype; ALT is fixed counted allele">\n')
            writer.write('#CHROM\tPOS\tID\tREF\tALT\tQUAL\tFILTER\tINFO\tFORMAT\t' + '\t'.join(samples) + '\n')
            for line_number, line in enumerate(reader, 2):
                if not line.strip():
                    continue
                cells = line.rstrip('\r\n').split('\t')
                if len(cells) != len(header):
                    raise ValueError(f'第 {line_number} 行列数与表头不一致')
                marker, allele_text, chrom, pos_text, strand, assembly = cells[:6]
                if not marker or marker == '.' or re.search(r'\s|;', marker):
                    raise ValueError(f'第 {line_number} 行位点 ID 为空或包含非法分隔符')
                if not re.fullmatch(r'[ACGT]/[ACGT]', allele_text.upper()) or allele_text[0].upper() == allele_text[2].upper():
                    raise ValueError(f'第 {line_number} 行不是明确的双等位 SNP：{allele_text!r}')
                if strand not in (('+', '-', 'NA', '.', '?') if literal else ('+', '-')):
                    raise ValueError(f'第 {line_number} 行必须明确 strand 为 + 或 -，不能猜测链方向')
                declared = re.search(r'(?:refgen[_ -]?|agp|v)([345])', assembly, flags=re.I)
                if not chip and declared and 'v'+declared[1] != reference_version:
                    raise ValueError(f'第 {line_number} 行 assembly 与所选 {reference_version} 不一致；不执行跨版本转换')
                if not pos_text.isdigit() or int(pos_text) < 1:
                    raise ValueError(f'第 {line_number} 行 pos 必须为正整数')
                chrom, pos = normalized_chrom(chrom), int(pos_text)
                if not chrom or re.search(r'\s|;',chrom):raise ValueError(f'第 {line_number} 行染色体名称为空或含非法分隔符')
                alleles = allele_text.upper().split('/')
                positive = alleles if literal else [value.translate(COMPLEMENT) if strand == '-' else value for value in alleles]
                ref = sorted(alleles)[0] if literal else reference.base(chrom, pos)
                if not literal and ref not in positive:
                    raise ValueError(f'第 {line_number} 行等位基因与参考不符：{chrom}:{pos} 参考={ref}，声明={allele_text}，strand={strand}。当前启用了严格参考锚定；若要使用默认兼容导入，请取消界面中的额外严格校验，或在转换脚本中选择 --reference-policy compatible。兼容方式保留原始碱基，不宣称FASTA已验证。')
                alt = next(value for value in positive if value != ref)
                try:
                    db.execute('INSERT INTO markers VALUES (?,?,?)', (chrom, pos, marker))
                except sqlite3.IntegrityError as error:
                    raise ValueError(f'第 {line_number} 行位点 ID 或坐标重复：{marker} {chrom}:{pos}') from error
                calls = []
                for sample, raw in zip(samples, cells[11:]):
                    try:
                        letters = decode_call(raw, alleles, '+' if literal else strand)
                    except ValueError as error:
                        raise ValueError(f'第 {line_number} 行样本 {sample}: {error}') from error
                    counts['total_calls'] += 1
                    if letters is None:
                        calls.append('./.'); counts['missing_calls'] += 1
                    else:
                        dosage = letters.count(alt)
                        calls.append(('0/0','0/1','1/1')[dosage])
                        counts['heterozygous_calls'] += dosage == 1
                writer.write(f'{chrom}\t{pos}\t{marker}\t{ref}\t{alt}\t.\tPASS\t'+('PR;HMS='+strand if literal else '.')+'\tGT\t' + '\t'.join(calls) + '\n')
                table.writerow(dict(zip(fields, (marker,chrom,pos,allele_text,strand,reference_version,ref,alt,'ALT copies: 0/1/2'))))
                counts['markers'] += 1
                counts['negative_strand_markers'] += strand == '-'
            if not counts['markers']:
                raise ValueError('HapMap 没有有效位点')
        temp_vcf.replace(output)
        temp_dictionary.replace(dictionary)
        counts.update(samples=len(samples), reference_version='unverified' if chip else reference_version,
                      analysis_mode=analysis_mode, reference_status='unverified' if chip else 'declared_unchecked' if literal else 'alleles_checked',
                      reference_policy='not_applicable' if chip else reference_policy,
                      counted_allele='lexically fixed literal allele; no strand transformation' if literal else 'reference-anchored ALT',
                      unsupported_policy='reject whole batch', dictionary=dictionary.name)
        (output.with_name('hapmap_audit.json')).write_text(json.dumps(counts, ensure_ascii=False, indent=2))
        return counts
    finally:
        if reference is not None:
            reference.close()
        for path in (temp_vcf, temp_dictionary, database, local_fai):
            path.unlink(missing_ok=True)


def template():
    return '\t'.join(HEADER+('sample_1','sample_2','sample_3'))+'\n'+'\t'.join(('example_snp','A/T','1','100','+','NA','NA','NA','NA','NA','NA','AA','AT','TT'))+'\n'


def registered_dictionary(source_dictionary, registered_vcf, destination):
    """Record the final training-aligned counting allele, including absent SNPs."""
    database = Path(destination).with_suffix('.sqlite')
    try:
        with closing(sqlite3.connect(database)) as db:
            db.execute('CREATE TABLE source (chrom TEXT,pos INTEGER,metadata TEXT,PRIMARY KEY(chrom,pos))')
            with Path(source_dictionary).open() as stream:
                for row in csv.DictReader(stream, delimiter='\t'):
                    db.execute('INSERT INTO source VALUES (?,?,?)', (row['chromosome'],int(row['position']),json.dumps(row)))
            with text_input(registered_vcf) as reader, Path(destination).open('w', newline='') as writer:
                columns = ['marker_id','chromosome','position','registered_ref','counted_allele','dosage_rule',
                           'source_marker_id','source_alleles','source_strand','reference_version','reference_allele',
                           'source_counted_allele','alignment']
                table = csv.DictWriter(writer,fieldnames=columns,delimiter='\t');table.writeheader()
                for line in reader:
                    if line.startswith('#'): continue
                    cells=line.rstrip().split('\t');chrom=normalized_chrom(cells[0]);pos=int(cells[1])
                    record=db.execute('SELECT metadata FROM source WHERE chrom=? AND pos=?',(chrom,pos)).fetchone()
                    source=json.loads(record[0]) if record else {}
                    shared=set((cells[3],cells[4])) == set((source.get('reference_allele'),source.get('counted_allele')))
                    alignment = 'direct' if shared and cells[4] == source.get('counted_allele') else 'swapped_to_training' if shared else 'missing_in_candidate_or_allele_mismatch'
                    table.writerow(dict(zip(columns, (cells[2],chrom,pos,cells[3],cells[4],'registered ALT copies: 0/1/2',
                        source.get('marker_id',''),source.get('source_alleles',''),source.get('source_strand',''),source.get('reference_version',''),
                        source.get('reference_allele',''),source.get('counted_allele',''),alignment))))
    finally:
        database.unlink(missing_ok=True)


def literal_vcf_to_hapmap(source, destination):
    """Decode VCF GTs to original literal bases, without assuming FASTA anchoring."""
    with text_input(source) as reader, Path(destination).open('w') as writer:
        samples=None
        for number,line in enumerate(reader,1):
            if line.startswith('##'):continue
            cells=line.rstrip('\r\n').split('\t')
            if cells[0]=='#CHROM':
                samples=cells[9:]
                if not samples or len(samples)!=len(set(samples)):raise ValueError('VCF样本名为空或重复')
                writer.write('\t'.join(HEADER+tuple(samples))+'\n');continue
            if samples is None:raise ValueError('VCF缺少#CHROM表头')
            if len(cells)!=9+len(samples):raise ValueError(f'VCF第{number}行列数不符')
            alleles=[cells[3].upper(),cells[4].upper()]
            if len(set(alleles))!=2 or any(a not in ('A','C','G','T') for a in alleles):
                raise ValueError(f'VCF第{number}行非双等位SNP；不默默过滤位点')
            formats=cells[8].split(':')
            if 'GT' not in formats:raise ValueError('VCF缺少GT字段')
            slot=formats.index('GT');calls=[]
            for sample,raw in zip(samples,cells[9:]):
                fields=raw.split(':')
                if len(fields)<=slot:raise ValueError(f'{sample}缺少GT')
                gt=fields[slot].replace('|','/').split('/')
                if any(v=='.' for v in gt):calls.append('NN');continue
                if len(gt)!=2 or any(v not in ('0','1') for v in gt):raise ValueError(f'{sample}不是双等位二倍体GT')
                calls.append(''.join(alleles[int(v)] for v in gt))
            info=dict(v.split('=',1) for v in cells[7].split(';') if '=' in v)
            strand=info.get('HMS','+')
            marker=cells[2] if cells[2]!='.' else f'{normalized_chrom(cells[0])}_{cells[1]}'
            writer.write('\t'.join((marker,'/'.join(alleles),cells[0],cells[1],strand,'NA','NA','NA','NA','NA','NA',*calls))+'\n')
        if samples is None:raise ValueError('VCF没有样本表头')
