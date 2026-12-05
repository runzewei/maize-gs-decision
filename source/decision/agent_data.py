"""Scoped, paged observations for the model; no arbitrary host paths."""
import csv,gzip,itertools,math
from pathlib import Path

def read_result(target,args):
    from decision.chat_files import file_index
    path=file_index(target).get(args['path'])
    if path is None or path.suffix.lower() not in ('.txt','.md','.csv','.tsv','.json','.log'):raise ValueError('请选择实际结果目录中的文本文件')
    offset=int(args.get('offset',0));limit=min(65536,max(1,int(args.get('limit',16000))))
    if offset<0:raise ValueError('offset不得为负')
    with path.open('rb') as f:f.seek(offset);data=f.read(limit+1)
    return {'file':args['path'],'text':data[:limit].decode('utf8',errors='replace'),'offset':offset,
            'next_offset':offset+min(limit,len(data)),'truncated':len(data)>limit,'bytes':path.stat().st_size}

def query_result(target,args):
    from decision.chat_files import file_index
    path=file_index(target).get(args['path'])
    if path is None or path.suffix.lower() not in ('.csv','.tsv'):raise ValueError('请选择实际结果目录中的CSV或TSV文件')
    filters=args.get('filters',{});sort=args.get('sort_by');offset=int(args.get('offset',0));limit=min(100,max(1,int(args.get('limit',20))))
    if offset<0 or offset>100000:raise ValueError('offset须在0至100000之间')
    with path.open(encoding='utf-8-sig',newline='') as f:
        first=f.readline();f.seek(0);reader=csv.DictReader(f,delimiter='\t' if '\t' in first else ',');headers=reader.fieldnames or []
        if set(filters)-set(headers) or sort and sort not in headers:raise ValueError('实际结果列名：'+str(headers))
        found=[];scanned=0;matched=0;truncated=False
        # Bounded scan is reported, never misrepresented as a complete result.
        for row in reader:
            scanned+=1
            if scanned>1000000:truncated=True;break
            if any(str(row.get(k,''))!=str(v) for k,v in filters.items()):continue
            matched+=1
            if sort or offset<matched<=offset+limit:found.append(row)
        if sort:
            numeric=True
            for row in found:
                try:float(row.get(sort,''))
                except (TypeError,ValueError):numeric=False;break
            def key(row):
                if not numeric:return (row.get(sort) or '')
                value=float(row.get(sort,''));return value if math.isfinite(value) else float('-inf')
            found.sort(key=key,reverse=args.get('descending',True));found=found[offset:offset+limit]
    return {'file':args['path'],'columns':headers,'rows':found,'matched_rows':matched,'scanned_rows':min(scanned,1000000),
            'scan_truncated':truncated,'offset':offset,'next_offset':offset+len(found),'more':matched>offset+len(found),
            'sorting':'numeric' if sort and numeric else 'text' if sort else 'file_order'}

def read_input(root,state,base,args):
    from decision.chat_runtime import safe_file
    if args.get('data_id'):
        from decision.data_assets import owned
        row,path=owned(state,base,args['data_id'])
        if path is None:return {'data_asset':row,'message':'该版本仅含自定义标签和元数据'}
        name=row['name']
    elif args.get('file'):
        from decision.input_clarification import resolve_attachment
        key=resolve_attachment(state,base,args['file']);row=state['files'][key];path=safe_file(base,row['relative']);name=row['name']
    elif args.get('batch'):
        from decision.dataset_dialogue import resolve_alias
        from decision.dataset_manifest import rows
        from pipeline.selection import inventory
        batch=resolve_alias(root,state,args['batch'])
        if batch not in {r['batch'] for r in rows(root,state.get('_session_id'))}:raise ValueError('批次不属于当前会话')
        cohort=inventory(root).get(batch)
        if not cohort:raise ValueError('批次尚未登记，先读取源附件')
        kind=args.get('kind','phenotype')
        if kind=='weather':
            files=sorted((Path(root)/'00_input/environment/daily'/batch).glob('weather*.csv'))
            return {'batch':batch,'weather_files':[p.name for p in files],
                    'note':'天气原附件ID请从inventory选择，再用file读取。'}
        path=Path(root)/cohort['genotype' if kind=='genotype' else 'phenotype'];name=path.name
    else:raise ValueError('请指定当前会话附件file或已登记batch')
    if path.suffix.lower() in {'.h5','.hdf5','.npz','.npy','.rds','.rdata','.parquet','.png','.jpg','.jpeg','.tif','.tiff','.bam','.cram','.bin'}:
        return {'file':name,'format':path.suffix.lower(),'bytes':path.stat().st_size,
                'message':'该文件已保存；特殊格式内容可由隔离脚本读取，文本预览不代表结构解析。'}
    offset=int(args.get('offset',0));limit=min(100,max(1,int(args.get('limit',20))))
    if offset<0 or offset>1000000:raise ValueError('offset超出范围')
    if path.suffix.lower()=='.xlsx':
        from decision.phenotype_io import table_reader
        with table_reader(path) as (headers,records,info):
            page=list(itertools.islice(records,offset,offset+limit+1))
        return {'file':name,'columns':headers,'rows':page[:limit],'offset':offset,'next_offset':offset+min(len(page),limit),'more':len(page)>limit}
    opener=gzip.open if path.suffix.lower()=='.gz' else open
    with opener(path,'rt',encoding='utf-8-sig',errors='replace') as f:
        lines=list(itertools.islice(f,offset,offset+limit+1))
    text=''.join(lines[:limit]);clipped=len(text)>16000
    return {'file':name,'text':text[:16000],'offset':offset,'next_offset':offset+min(len(lines),limit),'more':len(lines)>limit,'line_text_truncated':clipped}
