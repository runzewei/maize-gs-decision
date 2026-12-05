"""Read-only sample audit for VCF/HapMap and phenotype CSV/TSV; no LLM."""
import argparse,csv,gzip,hashlib,json,math,re
from collections import Counter
from contextlib import contextmanager
from pathlib import Path

IDS=('offspring_id','sample_id','sample','IID','Taxa','ID','id','样本ID','材料编号')
META={'year','batch','site','offspring_id','female_id','male_id','sample_id','sample','IID','Taxa','ID','id','样本ID','材料编号','dataset_role','genotype','phenotype','train_batches','id_column','traits','phenotype_batch'}
MISSING={'','na','nan','n/a','.','-','null','none'}

@contextmanager
def text_open(path):
    path=Path(path)
    with (gzip.open(path,'rt',encoding='utf-8-sig',newline='') if path.suffix.lower()=='.gz' else path.open(encoding='utf-8-sig',newline='')) as stream:yield stream

def duplicates(values):return {k:v for k,v in Counter(values).items() if v>1}

def genotype(path):
    with text_open(path) as stream:
        for number,line in enumerate(stream,1):
            if number>100000:raise ValueError('未在前100000行找到基因型表头')
            if line.startswith('##'):continue
            if line.startswith('#CHROM\t'):
                fields=line.rstrip('\r\n').split('\t');samples=fields[9:];kind='vcf';break
            fields=line.rstrip('\r\n').split('\t')
            if fields[:2]==['rs#','alleles'] and len(fields)>=12:
                samples=fields[11:];kind='hapmap';break
            raise ValueError('不是可识别的VCF/HapMap表头')
        else:raise ValueError('空基因型文件或缺少表头')
    if not samples:raise ValueError('基因型表头无样本')
    return {'kind':kind,'samples':samples,'sample_count':len(samples),'unique_samples':len(set(samples)),
            'duplicate_ids':duplicates(samples),'blank_ids':sum(not x.strip() for x in samples),'whitespace_ids':[x for x in samples if x!=x.strip()]}

def table(path,id_column=None,batch_filter=None):
    from decision.phenotype_io import describe
    return describe(path,id_column,batch_filter)

def _scan_impl(path,id_column=None,batch_filter=None):
    path=Path(path)
    if path.suffix.lower()=='.xlsx':return table(path,id_column,batch_filter)
    opener=gzip.open if path.suffix.lower()=='.gz' else open
    with opener(path,'rb') as stream:first=stream.readline()
    if first.startswith((b'##',b'#CHROM\t',b'rs#\talleles\t')):return genotype(path)
    from decision.phenotype_io import table_reader
    with table_reader(path) as (headers, records, _):
        if set(headers)=={'offspring_id','female_id','male_id'}:
            children=[row['offspring_id'] for row in records]
            return {'kind':'pedigree','samples':children,'id_column':'offspring_id','unique_samples':len(set(children))}
    return table(path,id_column,batch_filter)

from functools import lru_cache
from copy import deepcopy
@lru_cache(maxsize=16)
def _cached_scan(path,mtime,size,id_column,batch_filter):
    return _scan_impl(path,id_column,batch_filter)
def scan(path,id_column=None,batch_filter=None):
    path=Path(path);stat=path.stat()
    # Keep small interactive attachments hot. Large files avoid retained cache
    # copies of millions of sample strings.
    if stat.st_size>20*1024*1024:return _scan_impl(path,id_column,batch_filter)
    return deepcopy(_cached_scan(str(path.resolve()),stat.st_mtime_ns,stat.st_size,id_column,batch_filter))

def compare(g,p):
    a={s for s in g['samples'] if s.strip()};b={s for s in p['samples'] if s.strip()};common=a&b
    return {'genotype_samples':len(a),'phenotype_samples':len(b),'phenotype_rows':p['row_count'],'matched':len(common),
            'genotype_only':sorted(a-b),'phenotype_only':sorted(b-a),'exact_sample_set':a==b,
            'phenotype_coverage':len(common)/len(b) if b else 0,'genotype_coverage':len(common)/len(a) if a else 0,
            'same_order':g['samples']==p['samples'],'note':'按原始字符串精确匹配，保留前导零，不自动改名；多地点重复材料不等于重复观测。'}

def public(row):
    return {k:v for k,v in row.items() if k not in ('samples','path')}

def audit_entries(entries):
    if len(entries)>100:raise ValueError('一次最多核对100个附件，请分批')
    files=[];raw={}
    for entry in entries:
        try:info=scan(entry['path']);raw[entry['id']]=info
        except (ValueError,OSError,UnicodeError,EOFError,csv.Error) as error:info={'error':str(error),'kind':'unreadable'}
        files.append({'id':entry['id'],'name':entry.get('origin',entry['name']),'bytes':Path(entry['path']).stat().st_size,**public(info)})
    gs=[e for e in entries if raw.get(e['id'],{}).get('kind') in ('vcf','hapmap')]
    ps=[e for e in entries if raw.get(e['id'],{}).get('kind')=='phenotype']
    if len(gs)*len(ps)>400:raise ValueError('候选配对超过400组，请按实验分会话/文件夹核对')
    pairs=[{'genotype':g['id'],'genotype_name':g.get('origin',g['name']),'phenotype':p['id'],'phenotype_name':p.get('origin',p['name']),**compare(raw[g['id']],raw[p['id']])} for g in gs for p in ps]
    overlaps=[]
    for i,g in enumerate(gs):
        for h in gs[i+1:]:
            common=set(raw[g['id']]['samples'])&set(raw[h['id']]['samples'])
            if common:overlaps.append({'a':g['id'],'b':h['id'],'shared_count':len(common),'sample_ids':sorted(common)})
    return {'files':files,'pairs':pairs,'genotype_overlaps':overlaps,'note':'配对矩阵仅提供候选关系，不自动指定用途、合并或登记批次。样本集合相同也不能证明批次、年份、表型含义或参考版本一致。'}

def report(result):
    lines=['## 附件与数据核对报告','', '| 文件 | 附件ID | 格式 | 样本ID列 | 唯一样本数 | 数据行数 |','|---|---|---|---|---:|---:|']
    for f in result['files']:lines.append('| '+f['name'].replace('|','\\|')+' | `'+f['id']+'` | '+f.get('kind','未知')+' | '+str(f.get('id_column','VCF/HMP表头' if f.get('kind') in ('vcf','hapmap') else '—'))+' | '+str(f.get('unique_samples','—'))+' | '+str(f.get('row_count','—'))+' |')
    for f in result['files']:
        if f.get('kind')=='weather':
            lines+=['','**'+f['name']+' · 生育期天气**',
                    '日期：'+str(f.get('date_start'))+' 至 '+str(f.get('date_end'))+'；'+str(f.get('unique_days',0))+'天，'+str(f.get('row_count',0))+'条记录，'+str(f.get('factor_count',0))+'个数值气象变量。',
                    '日期来源：'+str(f.get('date_column'))+'；无效日期 '+str(f.get('invalid_dates',0))+'，重复日期 '+str(f.get('duplicate_dates',0))+'，窗口内缺少日期 '+str(f.get('missing_calendar_days',0))+'。',
                    f.get('association',''),'默认气象列检查：'+('通过' if f.get('registration_ready') else '待处理，请见下方诊断')+'。'+f.get('note','')]
        for key,label in [('error','读取问题'),('duplicate_ids','基因型重复ID'),('blank_ids','空ID数量'),('whitespace_ids','首尾空白ID'),('duplicate_observation_keys','重复的batch/site/ID观测键'),('missing_registration_columns','原登记流程缺少字段')]:
            if f.get(key):lines+=['','**'+f['name']+' · '+label+'**：'+str(f[key])[:1500]]
        if f.get('trait_columns'):
            lines+=['','**'+f['name']+' · 性状完整度**','','| 性状 | 数值记录 | 缺失 | 异常 |','|---|---:|---:|---:|']
            for trait,c in f['trait_columns'].items():lines.append('| '+trait+' | '+str(c['numeric'])+' | '+str(c['missing'])+' | '+str(c['invalid'])+' |')
        if f.get('possible_missing_codes'):lines+=['','可能的缺失码：'+str(f['possible_missing_codes'])+'；需用户确认，不自动替换。']
        if f.get('sites'):lines+=['','地点/环境行数：'+str(f['sites'])+'。唯一样本数与表型行数分开统计。']
        if f.get('layout_proposal',{}).get('kind')=='wide_sites':lines+=['','检测到可能的“地点—性状”宽表列，需在聊天中确认拆分规则：'+str(f['layout_proposal']['mapping'])]
        if len(f.get('batches',{}))>1:lines+=['','该表包含多个来源batch：'+str(f['batches'])+'；请在清单指定phenotype_batch，不自动混为一批。']
    if result['pairs']:
        lines+=['','### 基因型—表型配对矩阵','','| 基因型 | 表型 | 交集 | 基因型独有 | 表型独有 | 集合一致 |','|---|---|---:|---:|---:|---|']
        for p in result['pairs']:lines.append('| '+p['genotype_name'].replace('|','\\|')+' | '+p['phenotype_name'].replace('|','\\|')+' | '+str(p['matched'])+' | '+str(len(p['genotype_only']))+' | '+str(len(p['phenotype_only']))+' | '+('是' if p['exact_sample_set'] else '否')+' |')
        lines+=['','多文件情况下，交集最多仅是配对候选；最终批次和用途请用明确清单指定。ID顺序不同可按ID对齐，不应直接按行拼接。']
    if result['genotype_overlaps']:lines+=['','**跨基因型文件样本重叠**：'+str([{'文件A':r['a'],'文件B':r['b'],'重叠数':r['shared_count']} for r in result['genotype_overlaps']])+'。训练/验证/测试间重叠需核对划分目的，不能默认为独立验证。']
    lines+=['',result['note'],'','完整JSON报告含全部差异ID，可在“本会话数据核对报告”下载。']
    return '\n'.join(lines)

def inspection_question(q):
    q=str(q)
    return bool(re.search(r'核对|检查|匹配|配对|统计.*样本|样本.*统计|一致|多少.*样本|样本.*多少|对应.*批次|批次.*对应',q) and re.search(r'基因型|表型|样本|附件|数据|批次',q)) and not bool(re.search(r'并运行|然后运行|开始分析|执行分析',q))

def missing_request(q):
    return bool(re.search(r'基因组选择|基因组预测|GS',str(q),re.I) and re.search(r'还没|没有确定|尚未确定|不确定',str(q)) and re.search(r'训练|预测|性状|数据',str(q)))

def main():
    p=argparse.ArgumentParser();p.add_argument('--folder',required=True,type=Path);p.add_argument('--output',required=True,type=Path);a=p.parse_args()
    paths=sorted(p for p in a.folder.rglob('*') if p.is_file() and not p.is_symlink() and p.name.lower().endswith(('.vcf','.vcf.gz','.hmp','.hmp.txt','.hmp.txt.gz','.csv','.tsv','.txt','.xlsx')))
    entries=[{'id':str(i+1),'name':str(p.relative_to(a.folder)),'path':p} for i,p in enumerate(paths)];result=audit_entries(entries)
    a.output.mkdir(parents=True,exist_ok=True);(a.output/'sample_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2));(a.output/'sample_audit.md').write_text(report(result));print(report(result))
if __name__=='__main__':main()
