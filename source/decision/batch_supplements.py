"""Scoped, transactional additions to an already registered material batch."""
import csv,datetime,fcntl,hashlib,io,json,math,os,re,shutil,tempfile,uuid
from pathlib import Path
from pipeline.trait_schema import split_trait,valid_trait
from pipeline.phenotype_values import parse_phenotype

META=('year','batch','site','offspring_id','female_id','male_id')
UNKNOWN={'','UNKNOWN','UNRECORDED','NA','NAN','NULL','.'}

def _finite(value):
    try:return math.isfinite(float(value))
    except (ValueError,TypeError):return False

def _read(path):
    from decision.phenotype_io import table_reader,canonical
    with table_reader(path) as (headers,records,info):
        aliases=canonical(headers);rename={h:h.strip().lstrip('\ufeff') for h in headers};rename.update({v:k for k,v in aliases.items()})
        columns=[rename.get(k,k) for k in headers]
        if len(columns)!=len(set(columns)):raise ValueError('字段映射产生重复列')
        result=[]
        for row in records:
            if None in row or any(v is None for v in row.values()):raise ValueError('记录列数与表头不同，请核对分隔符')
            result.append({rename.get(k,k):str(v or '').strip() for k,v in row.items()})
        return columns,result

def _write(path,columns,records):
    with Path(path).open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=columns,delimiter='\t');writer.writeheader()
        writer.writerows({k:r.get(k,'NA' if k not in META else '') for k in columns} for r in records)

def _attachment(state,base,ident):
    from decision.chat_runtime import safe_file
    matches=[(k,v) for k,v in state.get('files',{}).items() if not v.get('derived') and ident in (k,v.get('name'))]
    if len(matches)!=1:raise ValueError('附件需唯一，请从工作区使用完整附件ID：'+str(ident))
    key,item=matches[0];path=safe_file(base,item['relative']);sha=hashlib.sha256(path.read_bytes()).hexdigest()
    if item.get('sha256') and item['sha256']!=sha:raise ValueError('附件内容改变，请重新上传：'+item['name'])
    return key,item,path,sha

def _parents(records):
    result={}
    for row in records:
        sample=row['offspring_id'];pair=(row['female_id'],row['male_id'])
        if sample in result and result[sample]!=pair:raise ValueError('已登记亲本存在冲突：'+sample)
        result[sample]=pair
    return result

def _sites(columns,records,sites,batch,year):
    parents=_parents(records);lookup={(r['offspring_id'],r['site']):r for r in records}
    old_sites={r['site'] for r in records}
    if old_sites=={'UNSPECIFIED'}:
        if any(_finite(r.get(c)) for r in records for c in columns if c not in META):
            raise ValueError('已有无地点实测值，不能自动复制到多个地点；请提供地点对应关系')
    else:sites=sorted(set(sites)|old_sites)
    result=[{**{k:('NA' if k not in META else '') for k in columns},
             'year':str(year) if year else 'NA','batch':batch,'site':site,'offspring_id':sample,
             'female_id':pair[0],'male_id':pair[1],**lookup.get((sample,site),{})}
            for sample,pair in parents.items() for site in sites]
    for row in result:
        if year and row.get('year','').upper() in UNKNOWN:row['year']=str(year)
    return result

def _weather_frame(path,year,start=None,end=None):
    """Validate the supplied crop-season window, never an assumed 365 days."""
    import importlib.util
    import pandas as pd
    from decision.uploads import WEATHER_COLUMNS
    headers,rows=_read(path);frame=pd.DataFrame(rows,columns=headers)
    parser=Path(__file__).resolve().parents[1]/'pipeline/scripts/08_prediction/weather_dates.py'
    spec=importlib.util.spec_from_file_location('_maizegs_weather_dates',parser);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    dates,_=module.parse_weather_dates(frame,'YYYYMMDD')
    if dates.isna().any() or dates.duplicated().any():raise ValueError(path.name+'日期无法解析或重复')
    frame['YYYYMMDD']=dates.dt.strftime('%Y%m%d');dates=pd.to_datetime(frame['YYYYMMDD'],format='%Y%m%d')
    missing=WEATHER_COLUMNS-set(frame)
    if missing:raise ValueError(path.name+'缺少环境字段：'+str(sorted(missing)))
    order=dates.argsort();frame=frame.iloc[order].reset_index(drop=True);dates=dates.iloc[order].reset_index(drop=True)
    if (start is None)!=(end is None):raise ValueError('生育期需同时提供播种日期start与收获日期end')
    if start is not None:
        first,last=pd.Timestamp(start),pd.Timestamp(end)
        if first>last:raise ValueError('播种日期晚于收获日期')
        if first<dates.min() or last>dates.max():raise ValueError('天气文件未覆盖声明的播种至收获窗口')
        mask=dates.between(first,last);frame=frame.loc[mask].reset_index(drop=True);dates=dates.loc[mask].reset_index(drop=True)
    if len(frame)<5:raise ValueError('生育期天气不足5天，无法完成现有积温分段')
    if dates.dt.year.nunique()!=1 or (dates.dt.year!=int(year)).any():raise ValueError('天气日期与声明的来源年份不一致')
    if not (dates.diff().dropna().dt.days==1).all():raise ValueError('生育期内部缺少日期；无需补全年365天，请补齐窗口内日期')
    numeric={}
    for name in WEATHER_COLUMNS-{'YYYYMMDD'}:
        values=pd.to_numeric(frame[name],errors='coerce')
        if values.isna().any() or not values.map(math.isfinite).all() or values.isin([-999,-9999]).any():raise ValueError(path.name+'环境列存在缺失或非数值：'+name)
        numeric[name]=values
    if (numeric['T2M_MAX']<numeric['T2M_MIN']).any():raise ValueError('Tmax小于Tmin')
    return frame,{'start':dates.min().date().isoformat(),'end':dates.max().date().isoformat(),'days':len(frame),
                  'window_basis':'explicit_sowing_harvest' if start else 'entire_supplied_crop_season'}

def _same_weather(existing, candidate, year):
    """Compare dates and all observations, allowing serialization differences."""
    import pandas as pd
    from decimal import Decimal,InvalidOperation
    try:old,_=_weather_frame(existing,year)
    except (ValueError,OSError):return False
    new=pd.read_csv(io.BytesIO(candidate),dtype=str,keep_default_na=False)
    if set(old.columns)!=set(new.columns) or len(old)!=len(new):return False
    def scalar(value):
        raw=str(value).strip()
        try:
            number=Decimal(raw)
            if number.is_finite():return number
        except InvalidOperation:pass
        return raw
    # Both frames have canonical dates in sorted order. No tolerance that
    # could silently equate changed weather observations is introduced.
    return all([scalar(v) for v in old[c]]==[scalar(v) for v in new[c]] for c in old.columns)

def supplement(root,state,base,args):
    from decision.agent_tools import validate
    validate('supplement_batch',args)
    if args.get('kind') not in ('weather','auxiliary','historical_scenario'):
        from decision.data_assets import save
        return save(root,state,base,{**args,'name':args.get('name') or args['kind'],
                    'role':args.get('role') or args['kind'],
                    'usage':'evaluation' if args['kind']=='evaluation' else args.get('usage','store_only')})
    from decision.dataset_dialogue import resolve_alias
    from decision.dataset_manifest import rows as tag_rows
    from pipeline.selection import inventory
    root=Path(root);batch=resolve_alias(root,state,args.get('batch'));tags={r['batch']:r for r in tag_rows(root,state.get('_session_id'))}
    if batch not in tags:raise ValueError('批次不属于当前会话')
    cohort=inventory(root).get(batch)
    if not cohort:raise ValueError('请先完成该材料批次登记，再追加输入')
    folder=root/Path(cohort['phenotype']).parent;weather_dir=root/'00_input/environment/daily'/batch
    if folder.is_symlink() or weather_dir.is_symlink():raise ValueError('批次目录不能为软链接')
    for flag in ('replace','preview'):
        if flag in args and not isinstance(args[flag],bool):raise ValueError(flag+'必须为JSON布尔值true或false，不能使用字符串')
    kind=args.get('kind');replace=args.get('replace',False);preview=args.get('preview',False)
    if kind not in ('weather','auxiliary','historical_scenario'):raise ValueError('kind允许weather、auxiliary、historical_scenario')
    with (folder/'inputs-update.lock').open('a+') as lock,(root/'input-revision.lock').open('a+') as global_lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        fcntl.flock(global_lock,fcntl.LOCK_EX)
        from pipeline.input_audit import read as read_audit
        audit=read_audit(folder/'upload_audit.json');columns,records=_read(folder/'phenotype_raw.tsv')
        receipt={'batch':batch,'kind':kind,'preview':preview,'sources':[]};staged_weather={};source_files=[]
        selected=args.get('targets')
        if not selected:
            selected=state.get('plan',{}).get('traits')
        if not selected:
            levels={}
            for code in tags[batch].get('traits',[]):
                name,density=split_trait(code)
                if density is not None:levels.setdefault(name,[]).append((density,code))
            if any(len(v)>2 for v in levels.values()):raise ValueError('存在三个或更多密度，请明确targets高密度目标与auxiliary_traits辅助列')
            selected=[max(v)[1] for v in levels.values()]
        targets=set(selected);year=audit.get('sample_year')
        if args.get('sample_year') is not None:
            if year and int(args['sample_year'])!=int(year):raise ValueError('声明年份与已有材料年份不同')
            year=int(args['sample_year']);audit['sample_year']=year
        if kind=='auxiliary':
            if cohort.get('role')!='predict':raise ValueError('此工具只向预测批次追加辅助表型；训练表更正需明确修订')
            key,item,path,sha=_attachment(state,base,args.get('file'));headers,new=_read(path)
            aux=args.get('auxiliary_traits') or []
            if not aux:
                aux=[c for c in headers if valid_trait(c) and split_trait(c)[1] is not None and any(split_trait(t)[0]==split_trait(c)[0] and split_trait(t)[1] is not None and split_trait(c)[1]<split_trait(t)[1] for t in targets)]
            if not aux:raise ValueError('请指定辅助列，例如PH_5000、EH_5000、YD_5000；不将高密度目标作为输入')
            for c in aux:
                if c not in headers or not valid_trait(c):raise ValueError('辅助列不存在或无效：'+c)
                same=[t for t in targets if split_trait(t)[0]==split_trait(c)[0]]
                if not same or any(split_trait(t)[1] is None or split_trait(c)[1] is None or split_trait(c)[1]>=split_trait(t)[1] for t in same):
                    raise ValueError('辅助列与本批次保留目标角色冲突，请明确本次高密度目标：'+c)
            if not {'offspring_id','site'}<=set(headers):raise ValueError('辅助表需offspring_id与site，不按行号匹配')
            years={r.get('year','') for r in new}-{None,'','NA'}
            if any(not re.fullmatch(r'\d{4}',y) for y in years) or len(years)>1:raise ValueError('辅助表包含无效或多个年份，请分批追加')
            if year is None and years:year=int(next(iter(years)));audit['sample_year']=year
            parents=_parents(records);seen=set();sites=set();counts={c:0 for c in aux}
            for row in new:
                sample,site=row['offspring_id'],row['site'];pair=(sample,site)
                if sample not in parents:raise ValueError('辅助表含批次VCF外样本：'+sample)
                if not re.fullmatch(r'[A-Za-z0-9_-]+',site) or site=='UNSPECIFIED':raise ValueError('辅助表须提供明确地点')
                if pair in seen:raise ValueError('辅助表同一材料地点重复：'+str(pair))
                seen.add(pair);sites.add(site)
                if year and row.get('year') not in (None,'','NA',str(year)):raise ValueError('辅助表year与材料年份不同')
                for i,c in enumerate(('female_id','male_id')):
                    if row.get(c,'').upper() not in UNKNOWN and parents[sample][i].upper() not in UNKNOWN and row[c]!=parents[sample][i]:raise ValueError('辅助表亲本与登记不一致：'+sample+'/'+c)
            records=_sites(columns,records,sites,batch,year);lookup={(r['offspring_id'],r['site']):r for r in records}
            # Only whitelisted auxiliary columns are merged; retained high-density labels never enter inputs.
            columns+= [c for c in aux if c not in columns]
            for row in new:
                dest=lookup[(row['offspring_id'],row['site'])]
                for c in aux:
                    value,classification=parse_phenotype(row.get(c))
                    if classification not in ('numeric','missing_token'):raise ValueError('辅助表存在无法识别数值：'+c+' / '+row['offspring_id'])
                    if value=='NA':continue
                    if _finite(dest.get(c)) and float(dest[c])!=float(value) and not replace:raise ValueError('已有不同辅助实测值，请明确更正replace=true：'+c)
                    dest[c]=value;counts[c]+=1
            coverage={c:{'observed':sum(_finite(r.get(c)) for r in records),'missing':sum(not _finite(r.get(c)) for r in records),'total':len(records)} for c in aux}
            receipt.update(auxiliary_traits=aux,observed_values=counts,coverage=coverage,matched_materials=len({r['offspring_id'] for r in new}),matched_rows=len(new),ignored_columns=[c for c in headers if c not in META and c not in aux])
            source_files=[(key,item,path,sha)];audit.setdefault('auxiliary_inputs',[]).append({'file':item['name'],'attachment_id':key,'sha256':sha,'traits':aux,'counts':counts})
        else:
            entries=args.get('weather') or [];source_batch=None
            if kind=='historical_scenario':
                source_batch=resolve_alias(root,state,args.get('source_batch'))
                if source_batch not in tags:raise ValueError('历史天气来源批次不属于当前会话')
                source_cohort=inventory(root).get(source_batch)
                if not source_cohort or source_cohort.get('weather_mode')=='genotype_only':raise ValueError('来源批次没有已登记天气')
                sites=args.get('sites') or cohort['sites']
                if sites==['UNSPECIFIED']:raise ValueError('请指定历史天气的预测地点')
                year=source_cohort['weather_year'];entries=[{'site':site,'year':year,'source_path':str(root/'00_input/environment/daily'/source_batch/('weather_'+source_batch+'_'+site+'.csv'))} for site in sites]
            if not entries:raise ValueError('请提供天气附件及对应地点、年份')
            weather_receipts={};weather_years=set()
            for entry in entries:
                site=entry.get('site','')
                if not re.fullmatch(r'[A-Za-z0-9_-]+',site) or site in weather_receipts:raise ValueError('天气地点无效或重复')
                weather_year=int(entry['year']);weather_years.add(weather_year)
                if kind=='weather' and audit.get('sample_year') and int(audit['sample_year'])!=weather_year:raise ValueError('实测天气年份与材料年份不同；往年天气请用historical_scenario')
                if kind=='weather':
                    key,item,path,sha=_attachment(state,base,entry.get('file'));source_files.append((key,item,path,sha))
                else:path=Path(entry['source_path']);key=None;item={'name':path.name};sha=hashlib.sha256(path.read_bytes()).hexdigest()
                frame,info=_weather_frame(path,weather_year,entry.get('start'),entry.get('end'))
                target_name='weather_'+batch+'_'+site+'.csv';staged_weather[target_name]=frame.to_csv(index=False).encode()
                info.update(source=item['name'],attachment_id=key,sha256=sha,weather_year=weather_year)
                weather_receipts[site]=info
            if len(weather_years)!=1:raise ValueError('一次环境情景需同一来源年份；多个年份请分别运行')
            if kind=='weather' and audit.get('sample_year') is None:audit['sample_year']=next(iter(weather_years))
            records=_sites(columns,records,weather_receipts,batch,audit.get('sample_year'))
            desired={r['site'] for r in records}
            existing={p.name:p.read_bytes() for p in weather_dir.glob('weather*.csv')}
            mode='historical_scenario' if kind=='historical_scenario' else 'observed'
            if audit.get('weather_mode') not in ('genotype_only',mode) and not replace:raise ValueError('正在切换已登记天气情景，请明确replace=true；历史运行保留')
            for name,content in staged_weather.items():
                if name in existing and existing[name]!=content:
                    if _same_weather(weather_dir/name,content,next(iter(weather_years))):
                        staged_weather[name]=existing[name]
                    elif not replace:raise ValueError('已有不同天气，明确更正replace=true后才能替换：'+name)
            missing=[s for s in desired if 'weather_'+batch+'_'+s+'.csv' not in set(existing)|set(staged_weather)]
            if missing:raise ValueError('这些已登记地点仍缺天气：'+str(missing)+'；请补齐，不会丢弃地点或静默关闭环境核')
            audit.update(weather_mode=mode,weather_year=next(iter(weather_years)),weather_reused_from=source_batch,
                         weather_source_names={**audit.get('weather_source_names',{}),**{s:r['source'] for s,r in weather_receipts.items()}},
                         weather_windows={**audit.get('weather_windows',{}),**{s:[r['start'],r['end']] for s,r in weather_receipts.items()}},
                         weather_receipts={**audit.get('weather_receipts',{}),**weather_receipts})
            receipt.update(weather_mode=mode,weather=weather_receipts,source_batch=source_batch)
        audit['sites']=sorted({r['site'] for r in records});receipt.update(sites=audit['sites'],unique_samples=len({r['offspring_id'] for r in records}),prediction_rows=len(records))
        receipt['sources']=[{'attachment_id':k,'file':i['name'],'sha256':sha} for k,i,p,sha in source_files]
        signature=hashlib.sha256(json.dumps({'kind':kind,'records':records,'weather':{k:hashlib.sha256(v).hexdigest() for k,v in staged_weather.items()}},sort_keys=True).encode()).hexdigest()
        if signature in audit.get('supplement_signatures',[]):return {**receipt,'reused':True,'message':'相同追加内容已登记，直接复用'}
        if preview:return {**receipt,'message':'仅核对，尚未修改批次；确认来源与列映射后可执行追加'}
        if audit.get('weather_mode')!='genotype_only':
            missing=[s for s in audit['sites'] if not (weather_dir/('weather_'+batch+'_'+s+'.csv')).is_file() and 'weather_'+batch+'_'+s+'.csv' not in staged_weather]
            if missing:raise ValueError('追加地点后缺少对应天气：'+str(missing)+'；请先明确环境覆盖')
        from pipeline.input_versions import preserve_runs
        preserve_runs(root)
        revision=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S')+'-'+uuid.uuid4().hex[:8]
        backup=folder/'input_revisions'/revision;backup.mkdir(parents=True)
        changed=[folder/'phenotype_raw.tsv',folder/'upload_audit.json',*(weather_dir/n for n in staged_weather)]
        originals={p:p.read_bytes() if p.exists() else None for p in changed};weather_dir.mkdir(parents=True,exist_ok=True)
        audit.setdefault('supplement_signatures',[]).append(signature)
        audit.setdefault('input_supplements',[]).append({**receipt,'revision':revision,'signature':signature})
        for k,item,path,sha in source_files:shutil.copy2(path,backup/(sha[:12]+'_'+Path(item['name']).name))
        for p,content in originals.items():
            if content is not None:(backup/p.name).write_bytes(content)
        try:
            with tempfile.TemporaryDirectory(dir=folder) as temp:
                staged=Path(temp)/'phenotype.tsv';_write(staged,columns,records);os.replace(staged,folder/'phenotype_raw.tsv')
                for name,content in staged_weather.items():
                    staged=Path(temp)/name;staged.write_bytes(content);os.replace(staged,weather_dir/name)
                from decision.chat_runtime import save_state
                save_state(folder/'upload_audit.json',audit)
                # Validate resulting inventory before reporting a completed registration.
                verified=inventory(root)[batch]
        except Exception:
            for p,content in originals.items():
                if content is None:p.unlink(missing_ok=True)
                else:
                    tmp=p.with_name(p.name+'.restore-'+uuid.uuid4().hex);tmp.write_bytes(content);os.replace(tmp,p)
            raise
        state.setdefault('batch_supplements',{})[batch]=receipt
        return {**receipt,'revision':revision,'message':'已向原批次追加并登记；基因型与保留目标标签未重新导入，尚未启动分析'}
