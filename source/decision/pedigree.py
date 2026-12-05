"""Inspect exact parent identities before registering expensive genotype inputs."""
import csv
import io
from collections import defaultdict
from pathlib import Path

FIELDS = ['offspring_id','site','female_id','male_id','row_in_input','encoding_warning']


def inspect_parents(source):
    if isinstance(source,(str,Path)):
        content=Path(source).read_text(encoding='utf-8-sig')
    else:
        source.seek(0)
        try:content=source.read().decode('utf-8-sig')
        finally:source.seek(0)
    header=content.splitlines()[0] if content.splitlines() else ''
    delimiter='\t' if '\t' in header else ','
    reader=csv.DictReader(io.StringIO(content),delimiter=delimiter)
    required={'offspring_id','site','female_id','male_id'}
    if not required.issubset(reader.fieldnames or []):
        raise ValueError('表型/样本表缺少亲本检查所需字段：'+', '.join(sorted(required-set(reader.fieldnames or []))))
    rows=defaultdict(list)
    for number,record in enumerate(reader,2):
        if None in record or any(value is None for value in record.values()):
            raise ValueError(f'表型第{number}条记录列数与表头不一致')
        row={key:(record.get(key) or '').strip() for key in required}
        row.update(row_in_input=number,encoding_warning='replacement_character' if any('\ufffd' in row[k] for k in ('female_id','male_id')) else '')
        rows[row['offspring_id']].append(row)
    conflicts=[]
    for name,records in sorted(rows.items()):
        if len({(row['female_id'],row['male_id']) for row in records})>1:
            conflicts.extend(sorted(records,key=lambda row:(row['site'],row['row_in_input'])))
    return {'material_count':len(rows),'conflict_materials':len({row['offspring_id'] for row in conflicts}),
            'conflict_rows':conflicts,'encoding_warnings':[row for records in rows.values() for row in records if row['encoding_warning']]}


def conflict_tsv(rows):
    stream=io.StringIO(newline='')
    writer=csv.DictWriter(stream,fieldnames=FIELDS,delimiter='\t');writer.writeheader();writer.writerows(rows)
    return stream.getvalue()


class ParentConflict(ValueError):
    def __init__(self,report):
        self.report=report
        names=list(dict.fromkeys(row['offspring_id'] for row in report['conflict_rows']))
        super().__init__(f"登记前检查发现 {report['conflict_materials']} 个材料、{len(report['conflict_rows'])} 行亲本记录冲突（同一 offspring_id 对应多套母本/父本）："+
                         ', '.join(names[:12])+'。请依据生成基因型的亲本对应表核对，勿按多数地点或自动替换字符合并。')


def require_consistent_parents(source):
    report=inspect_parents(source)
    if report['conflict_materials']:raise ParentConflict(report)
    return report
