"""Bounded table readers and explicit phenotype layout normalization."""
import csv,gzip,io,re,zipfile,xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from contextlib import contextmanager

ALIASES={'offspring_id':['offspring_id','sample_id','sample','iid','taxa','id','样本id','材料编号','样本编号','材料id'],
         'site':['site','location','loc','environment','env','地点','试验地点','环境'],
         'batch':['batch','cohort','批次'],'female_id':['female_id','female','母本'],'male_id':['male_id','male','父本'],'year':['year','年份']}

def canonical(headers):
    out={}
    for target,names in ALIASES.items():
        hits=[h for h in headers if h.strip().lower() in names]
        if len(hits)==1:out[target]=hits[0]
    return out

def excel_rows(path,sheet=None):
    ns={'m':'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist())>300*1024*1024:raise ValueError('XLSX展开大小超过300MB，请转为CSV/TSV分批上传')
        shared=[]
        if 'xl/sharedStrings.xml' in z.namelist():
            tree=ET.fromstring(z.read('xl/sharedStrings.xml'));shared=[''.join(n.itertext()) for n in tree.findall('m:si',ns)]
        wb=ET.fromstring(z.read('xl/workbook.xml'));sheets=wb.find('m:sheets',ns)
        values=[s.attrib['name'] for s in sheets]
        if sheet is None and len(values)>1:raise ValueError('Excel含多个工作表，请先拆为CSV/TSV或明确sheet，现有工作表：'+str(values))
        wanted=sheet or values[0]
        if wanted not in values:raise ValueError('工作表不存在：'+wanted)
        rels=ET.fromstring(z.read('xl/_rels/workbook.xml.rels'));mapping={r.attrib['Id']:r.attrib['Target'] for r in rels}
        s=next(s for s in sheets if s.attrib['name']==wanted);target=mapping[s.attrib['{http://schemas.openxmlformats.org/officeDocument/2006/relationships}id']]
        target=target.lstrip('/') if target.startswith('/') else 'xl/'+target
        if '..' in Path(target).parts:raise ValueError('异常XLSX工作表路径')
        with z.open(target) as f:
            for event,row in ET.iterparse(f,events=('end',)):
                if row.tag!='{'+ns['m']+'}row':continue
                result={}
                for c in row.findall('m:c',ns):
                    col=re.match('[A-Z]+',c.attrib.get('r','A1'))[0];index=0
                    for char in col:index=index*26+ord(char)-64
                    typ=c.attrib.get('t');v=c.find('m:v',ns);value=v.text if v is not None and v.text else ''
                    if typ=='s':value=shared[int(value)] if value else ''
                    elif typ=='inlineStr':value=''.join(c.find('m:is',ns).itertext())
                    result[index-1]=value
                yield [result.get(i,'') for i in range(max(result,default=-1)+1)];row.clear()

@contextmanager
def table_reader(path,sheet=None):
    path=Path(path)
    if path.suffix.lower()=='.xlsx':
        iterator=iter(excel_rows(path,sheet));headers=next(iterator,[])
        def records():
            for values in iterator:
                if len(values)>len(headers):raise ValueError('Excel记录列数超出表头')
                yield dict(zip(headers,values+['']*(len(headers)-len(values))))
        yield headers,records(),{'encoding':'xlsx cached values','delimiter':'worksheet'};return
    opener=gzip.open if path.suffix.lower()=='.gz' else open
    encoding=None
    # Validate the full byte stream so a later Chinese row cannot break a
    # UTF-8 choice based only on an ASCII header. This preserves exact IDs.
    with opener(path,'rb') as sample_file:bom=sample_file.read(3)
    candidates=('utf-16',) if bom[:2] in (b'\xff\xfe',b'\xfe\xff') else ('utf-8-sig','gb18030')
    for enc in candidates:
        try:
            with opener(path,'rt',encoding=enc,newline='') as f:
                for line in f:pass
            encoding=enc;break
        except UnicodeError:continue
    if encoding is None:raise ValueError('表格编码不是UTF-8或GB18030，请明确编码后转换')
    with opener(path,'rt',encoding=encoding,newline='') as f:
        sample=f.read(65536);f.seek(0)
        if not sample.strip():raise ValueError('空表型文件')
        try:delimiter=csv.Sniffer().sniff(sample,delimiters='\t,;').delimiter
        except csv.Error:delimiter='\t' if '\t' in sample.splitlines()[0] else ','
        reader=csv.DictReader(f,delimiter=delimiter)
        yield reader.fieldnames or [],reader,{'encoding':encoding,'delimiter':repr(delimiter)}

def describe(path,id_column=None,batch_filter=None,sheet=None,site_column=None):
    from decision.data_preflight import META,MISSING
    import math
    with table_reader(path,sheet) as (headers,records,info):
        if not headers or len(headers)!=len(set(headers)):raise ValueError('表头为空或重复')
        if {'batch','dataset_role','genotype'}.issubset(headers):return {'kind':'manifest','columns':headers,**info}
        from pipeline.weather_tables import looks_like_weather,describe_weather
        if looks_like_weather(headers,id_column):return describe_weather(path,headers,records,info)
        mapping=canonical(headers)
        if site_column:
            if site_column not in headers:raise ValueError('指定地点列不存在：'+site_column)
            mapping['site']=site_column
        ident=id_column or mapping.get('offspring_id')
        if not ident or ident not in headers:return {'kind':'table','columns':headers,'id_candidates':[h for h in headers if h.strip().lower() in ALIASES['offspring_id']],'error':'样本ID列不明确，请指定列名',**info}
        numeric={h:{'numeric':0,'missing':0,'invalid':0} for h in headers if h not in mapping.values() and h not in META and h!=ident}
        samples=[];keys=[];sites=Counter();batches=Counter();count=0;suspect=Counter()
        for index,row in enumerate(records,2):
            if index>2000001:raise ValueError('表型超过200万行，请分批处理，不提供截断统计')
            if None in row or any(v is None for v in row.values()):raise ValueError('表格第'+str(index)+'行列数错误')
            batch=row.get(mapping.get('batch','batch'),'')
            if batch_filter is not None and batch!=batch_filter:continue
            count+=1;sample=row[ident];site=row.get(mapping.get('site','site'),'');samples.append(sample);keys.append((batch,site,sample));sites[site]+=1;batches[batch]+=1
            for name,counts in numeric.items():
                raw=row[name].strip()
                if raw in ('-9','-99','-999','999','9999'):suspect[raw]+=1
                if raw.lower() in MISSING:counts['missing']+=1;continue
                try:value=float(raw)
                except ValueError:counts['invalid']+=1;continue
                counts['numeric' if math.isfinite(value) else 'invalid']+=1
    if batch_filter is not None and not count:raise ValueError('来源batch筛选后为空')
    layout=propose_layout(headers,mapping)
    return {'kind':'phenotype','columns':headers,'id_column':ident,'column_aliases':mapping,'row_count':count,'samples':samples,'unique_samples':len(set(samples)),
            'blank_ids':sum(not x.strip() for x in samples),'whitespace_ids':list(dict.fromkeys(x for x in samples if x!=x.strip())),
            'repeated_sample_ids':{k:v for k,v in Counter(samples).items() if v>1},
            'duplicate_observation_keys':[list(k)+[v] for k,v in Counter(keys).items() if v>1],
            'batches':dict(batches),'sites':dict(sites),'trait_columns':{k:v for k,v in numeric.items() if v['numeric']},'other_columns':{k:v for k,v in numeric.items() if not v['numeric']},
            'missing_registration_columns':[k for k in ('offspring_id','site','female_id','male_id') if k not in mapping],
            'layout_proposal':layout,'possible_missing_codes':dict(suspect),**info}

def propose_layout(headers,mapping):
    if mapping.get('site'):return {'kind':'long','site_column':mapping['site'],'requires_confirmation':False}
    plans={}
    known='PH|EH|YD|HWG|ED|EL|FL|RNPE|KPR|KWE'
    for h in headers:
        m=re.fullmatch(r'([A-Za-z][A-Za-z0-9-]*)[_.]([A-Za-z][A-Za-z0-9]*[_.]\d+)',h)
        n=re.fullmatch(r'([A-Za-z][A-Za-z0-9]*[_.]\d+)[_.]([A-Za-z][A-Za-z0-9-]*)',h)
        middle=re.fullmatch(r'('+known+r')_([A-Za-z][A-Za-z0-9-]*)_(\d+)',h)
        if middle:plans[h]={'site':middle[2],'trait':middle[1]+'_'+middle[3]};continue
        if m:plans[h]={'site':m[1],'trait':m[2].replace('.','_')}
        elif n:plans[h]={'site':n[2],'trait':n[1].replace('.','_')}
    if len({v['site'] for v in plans.values()})>=2:return {'kind':'wide_sites','mapping':plans,'requires_confirmation':True}
    return {'kind':'site_missing','requires_confirmation':True}

def normalize(sources,destination,merge_mode='rows'):
    """Merge explicit long/file-site/wide-site mappings without inventing parents."""
    import csv
    all_rows=[];all_traits=[];seen={};audit=[]
    for source in sources:
        path=Path(source['path']);info=describe(path,source.get('id_column'),source.get('phenotype_batch'),source.get('sheet'),source.get('site_column'))
        mapping=info['column_aliases'];layout=source.get('layout') or info['layout_proposal'];wide=layout.get('mapping') if layout.get('kind')=='wide_sites' else None
        unmapped=set(info['trait_columns'])-set(wide or {}) if wide else set()
        if unmapped-set(layout.get('excluded_columns',[])):raise ValueError('宽表存在未映射数值列：'+str(sorted(unmapped))+'；请明确映射或明确排除，不自动丢弃')
        if wide and not layout.get('confirmed'):raise ValueError('地点宽表映射尚未在对话中确认')
        with table_reader(path,source.get('sheet')) as (headers,records,reader_info):
            for row in records:
                if source.get('phenotype_batch') is not None and row.get(mapping.get('batch','batch'))!=source['phenotype_batch']:continue
                ident=row[info['id_column']]
                if ident!=ident.strip() or not ident.strip():raise ValueError('样本ID含首尾空白或为空；不自动改名')
                for name in info['trait_columns']:
                    if row[name].strip() in source.get('missing_codes',[]):row[name]='NA'
                meta={k:row[v] for k,v in mapping.items() if k not in ('site','offspring_id')};meta['offspring_id']=ident
                sites=sorted({v['site'] for v in wide.values()}) if wide else [row[mapping['site']] if mapping.get('site') else source.get('site')]
                for site in sites:
                    if not site:raise ValueError('缺少地点；请在对话中明确该文件的地点')
                    if not re.fullmatch(r'[A-Za-z0-9_-]+',site):raise ValueError('地点编码请用字母、数字、下划线或连字符；中文名称需用户给出明确编码')
                    out={**meta,'site':site}
                    if wide:
                        for column,spec in wide.items():
                            if spec['site']==site:out[spec['trait']]=row[column]
                    else:out.update({c:row[c] for c in info['trait_columns']})
                    key=(out.get('batch',''),site,ident)
                    if key in seen:
                        if merge_mode!='columns':raise ValueError('合并后出现重复batch/地点/样本：'+str(key)+'；不自动平均或覆盖')
                        previous=seen[key]
                        for k,v in out.items():
                            if k in previous and previous[k] not in ('','NA','.') and v not in ('','NA','.') and previous[k]!=v:
                                raise ValueError('按列合并存在冲突：'+str(key)+' / '+k)
                            if v not in ('','NA','.'):previous[k]=v
                        all_traits.extend(k for k in out if k not in ('batch','year','site','offspring_id','female_id','male_id'))
                        continue
                    seen[key]=out;all_traits.extend(k for k in out if k not in ('batch','year','site','offspring_id','female_id','male_id'));all_rows.append(out)
        audit.append({'source':source.get('name',path.name),'mapping':mapping,'id_column':info['id_column'],'layout':layout,'site':source.get('site'),'missing_codes':source.get('missing_codes',[]),'reader':reader_info})
    traits=list(dict.fromkeys(all_traits));meta=[k for k in ('year','batch','offspring_id','site','female_id','male_id') if any(k in r for r in all_rows)];columns=meta+traits
    destination=Path(destination);destination.parent.mkdir(parents=True,exist_ok=True)
    with destination.open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=columns,delimiter='\t');writer.writeheader()
        for row in all_rows:writer.writerow({k:row.get(k,'NA' if k in traits else '') for k in columns})
    destination.with_suffix('.audit.json').write_text(__import__('json').dumps({'sources':audit,'rows':len(all_rows),'unique_samples':len({r['offspring_id'] for r in all_rows}),'traits':traits},ensure_ascii=False,indent=2))
    return describe(destination)
