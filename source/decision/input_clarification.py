"""Recoverable selections from the current session; no fuzzy auto-binding."""
import difflib
import re
from pathlib import Path


class InputSelectionRequired(ValueError):
    def __init__(self,message,kind='missing',*,reference=None,label='附件',candidates=()):
        super().__init__(message);self.kind=kind;self.reference=reference;self.label=label;self.candidates=list(candidates)

    def result(self):
        options='；'.join(str(r['name'])+'（ID：'+str(r['id'])+'）' for r in self.candidates[:8])
        question=('请选择正确的'+self.label+'：'+options) if options else ('请说明正确的'+self.label+'，或上传本会话缺失的文件。')
        return {'needs_information':[str(self)],'input_selection':{'kind':self.kind,'reference':self.reference,'label':self.label,'candidates':self.candidates[:8]},
                'question':question,'reason':str(self)+'。系统没有猜测替换，也未执行这一步。','executed':False}


def candidates(state,reference,identifiers=None):
    rows=[{'id':key,'name':row.get('name',key),**{k:row[k] for k in ('upload_version','sha256','bytes') if k in row}} for key,row in state.get('files',{}).items() if identifiers is None or key in identifiers]
    rows.sort(key=lambda row:(-difflib.SequenceMatcher(None,str(reference).lower(),str(row['name']).lower()).ratio(),row['name'],row['id']))
    return rows[:8]


def resolve_attachment(state,base,reference,label='附件'):
    files=state.get('files',{})
    if not isinstance(reference,str) or not reference:
        raise InputSelectionRequired('请指定本会话的'+label,'missing',reference=reference,label=label,candidates=candidates(state,''))
    matches=[reference] if reference in files else [k for k,r in files.items() if reference in (r.get('name'),r.get('origin'))]
    if len(matches)>1 and all(files[k].get('sha256') for k in matches) and len({files[k]['sha256'] for k in matches})==1:matches=matches[-1:]
    if len(matches)!=1:
        kind='ambiguous' if matches else 'missing'
        raise InputSelectionRequired(label+'「'+str(reference)+'」'+('对应多个附件（内容不同或尚未核验）' if matches else '未匹配当前会话文件'),kind,reference=reference,label=label,candidates=candidates(state,reference,matches or None))
    key=matches[0];folder=Path(base).resolve()
    if state.get('_session_id'):folder/=state['_session_id']
    path=Path(base)/files[key]['relative']
    if path.is_symlink() or not path.resolve().is_relative_to(folder) or not path.is_file():
        raise InputSelectionRequired(label+'「'+str(files[key].get('name',key))+'」不可读或不在当前会话目录','unavailable',reference=reference,label=label,candidates=candidates(state,reference,[key]))
    return key


def explicit_missing_reference(question,state):
    """Check explicit input names, never proposed output filenames/examples."""
    text=str(question).rsplit('\n\n用户补充信息：',1)[-1]
    files=state.get('files',{})
    if not files:return None
    known={str(v) for key,row in files.items() for v in (key,row.get('name'),row.get('origin')) if v}
    for clause in re.split(r'[，,。；;\n]',text):
        if not re.search(r'使用|读取|检查|核对|刚上传|已上传',clause) or re.search(r'例如|比如|假设|生成|输出|导出|保存为|命名为|重命名',clause):continue
        for name in re.findall(r'[A-Za-z0-9_\-][A-Za-z0-9_.\-]*\.(?:vcf(?:\.gz)?|hmp\.txt|tsv|csv|xlsx|json)(?![A-Za-z0-9_.])',clause,re.I):
            if name not in known:
                return InputSelectionRequired('输入文件名「'+name+'」未匹配当前会话附件，请确认是否写错文件名','missing',reference=name,candidates=candidates(state,name))
    return None
