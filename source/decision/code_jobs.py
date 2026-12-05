"""Session-scoped script preparation and verified execution receipts."""
import ast,hashlib,json,os,re,shutil,time,uuid
from pathlib import Path
from decision.code_common import read,write,digest,relative,folder,job_id,TERMINAL

def queue():
    path=Path(os.getenv('GS_CODE_QUEUE',str(Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations')).parent/'code_jobs')))
    if path.is_symlink():raise ValueError('脚本任务目录不能为链接')
    path.mkdir(parents=True,exist_ok=True);return path.resolve()

def environment(state):
    health=read(queue()/'health.json');ready=health.get('state')=='ready' and time.time()-health.get('heartbeat',0)<90
    environments=[]
    for file in (queue()/'environments').glob('*/request.json'):
        req=read(file)
        if req.get('session_id')==state.get('_session_id'):
            environments.append({'environment_id':req['id'],'title':req['title'],'packages':req['packages'],'state':read(file.with_name('status.json')).get('state','queued')})
    return {'available':ready,'runner':health,'languages':['python','r'],'task_environments':environments[-20:],
        'environment_preparation':health.get('environment_preparation',False),'message':'独立执行器可用；缺少依赖用prepare_environment构建任务环境，然后run_code传environment_id，不改变科学环境。' if ready else '独立脚本执行器尚未就绪：'+str(health.get('error') or '尚未启动或心跳过期')+'；请查看code-runner服务日志，不回退到主服务内无隔离执行。',
        'session_jobs':[{k:r.get(k) for k in ('job_id','title','state')} for r in state.get('code_jobs',[])[-12:]],
        'paths':{'inputs':'/inputs','outputs':'/output'},'network':'脚本不直接联网；用fetch_data获取公开HTTPS数据后作为输入快照。'}

def owned(state,ident):
    path=folder(queue(),ident);request=read(path/'request.json')
    if request.get('session_id')!=state.get('_session_id') or not request:raise ValueError('脚本任务不属于当前会话')
    return path,request

def list_jobs(state,args):
    """List persisted jobs belonging to this session, including older jobs."""
    rows=[]
    for file in queue().glob('*/request.json'):
        request=read(file)
        if request.get('session_id')!=state.get('_session_id'):continue
        path,request=owned(state,file.parent.name);record=read(path/'status.json')
        rows.append({'job_id':path.name,'title':request.get('title','脚本任务'),
                     'language':request.get('language'),'state':record.get('state','queued'),
                     'created_epoch':request.get('created_epoch',0),'parent_job':request.get('parent_job'),
                     'script_sha256':request.get('script_sha256')})
    rows.sort(key=lambda row:row['created_epoch'],reverse=True)
    offset=args.get('offset',0);limit=args.get('limit',20)
    return {'jobs':rows[offset:offset+limit],'total':len(rows),'offset':offset,
            'more':offset+limit<len(rows),'message':'脚本读取与下载使用read_code_script；不会重新执行。'}

def verified_script(state,ident):
    """Return the exact submitted source bytes; never regenerate or execute."""
    path,request=owned(state,ident)
    language=request.get('language')
    if language not in ('python','r'):raise ValueError('脚本语言元数据无效')
    name='script.py' if language=='python' else 'script.R'
    code=path/'code';file=code/name
    if code.is_symlink() or file.is_symlink() or not file.is_file() or not file.resolve().is_relative_to(code.resolve()):raise ValueError('原脚本文件缺失或路径无效；不能用新生成代码冒充原脚本')
    data=file.read_bytes()
    if len(data)>100000 or hashlib.sha256(data).hexdigest()!=request.get('script_sha256'):raise ValueError('原脚本校验失败；不能提供已变化的文件')
    from decision.chat_names import safe_name
    filename=safe_name(request.get('title') or '本次分析脚本')+('.py' if language=='python' else '.R')
    return request,file,data,filename

def read_script(state,args):
    request,file,data,filename=verified_script(state,args['job_id'])
    path=file.parent.parent;record=read(path/'status.json')
    offset=args.get('offset',0);limit=args.get('limit',6000);chunk=data[offset:offset+limit]
    metadata={'job_id':path.name,'title':request.get('title'),'language':request['language'],
              'filename':filename,'bytes':len(data),'sha256':request['script_sha256'],
              'execution_state':record.get('state','queued'),'exit_code':record.get('exit_code')}
    repair_context = {}
    if record.get('state') in ('failed', 'timed_out', 'cancelled', 'interrupted'):
        log = path / 'stderr.txt'
        repair_context = {'failed_job_id': path.name, 'input_manifest': request.get('inputs', []),
                          'expected_outputs': request.get('expected_outputs', []),
                          'stderr_tail': log.read_text(errors='replace')[-3500:] if log.is_file() else '',
                          'next_step': '核对原脚本及字段，用 parent_job 指定此任务后提交修订。'}
    return {'job_id':path.name, 'repair_context':repair_context,'script_source':metadata,'code':chunk.decode('utf8',errors='replace'),
            'offset':offset,'next_offset':offset+len(chunk),'truncated':offset+len(chunk)<len(data),
            'message':'已提供当时保存并提交的原脚本文件，下载内容为完整原始字节。没有重新绘图或运行脚本；执行是否成功以execution_state和exit_code为准。'}

def source(root,state,base,item):
    kind=item['source'];root=Path(root);base=Path(base)
    if kind=='attachment':
        from decision.chat_runtime import safe_file
        from decision.input_clarification import resolve_attachment
        key=resolve_attachment(state,base,item.get('file'));row=state['files'][key];path=safe_file(base,row['relative'])
        if not path.resolve().is_relative_to((base/state['_session_id']).resolve()):raise ValueError('附件不属于当前会话')
        return path,{'source':'attachment','attachment_id':key,'original_name':row['name']}
    if kind=='result':
        from decision.chat_files import resolve_run,file_index
        name=item.get('run') or state.get('run');allowed={state.get('run'),*state.get('runs',[])}
        if name not in allowed:raise ValueError('请先关联本会话已有分析运行，不读取其他会话结果')
        target=resolve_run(root,name);rel=relative(item['path']);paths=file_index(target)
        if rel not in paths:raise ValueError('运行结果文件不存在，请先list_results确认真实路径')
        return paths[rel],{'source':'result','run':target.name,'path':rel}
    if kind=='reference':
        from decision.reference_assets import resolve
        from decision.chat_files import resolve_run
        name=item.get('run') or state.get('run');target=None
        if name:
            if name not in {state.get('run'),*state.get('runs',[])}:raise ValueError('请先关联本会话已有分析运行')
            target=resolve_run(root,name)
        path,metadata=resolve(root,item.get('file'),target)
        return path,{'source':'reference',**metadata}
    if kind=='dataset':
        from decision.data_assets import owned as data_owned
        row,path=data_owned(state,base,item['data_id'])
        if path is None:raise ValueError('此数据版本只有元数据，没有可复制的附件')
        return path,{'source':'dataset','data_id':row['data_id'],'usage':row['usage'],'sha256':row['sha256'],'batch':row.get('batch')}
    if kind=='registered':
        from decision.dataset_manifest import rows
        from pipeline.selection import inventory
        batch=item['batch']
        if batch not in {r['batch'] for r in rows(root,state['_session_id'])}:raise ValueError('登记批次不属于当前会话')
        value=inventory(root)[batch][item.get('kind','phenotype')];path=(root/value).resolve()
        if not path.is_relative_to((root/'00_input').resolve()):raise ValueError('登记输入路径越界')
        return path,{'source':'registered','batch':batch,'kind':item.get('kind','phenotype')}
    if kind=='artifact':
        path,request=owned(state,item['job_id']);record=read(path/'status.json');rel=output_relative(item['path'])
        found=next((r for r in record.get('artifacts',[]) if r['path']==rel),None)
        result=(path/'output'/rel).resolve()
        if record.get('state')!='completed' or not found or not result.is_relative_to((path/'output').resolve()) or digest(result)!=found['sha256']:raise ValueError('前序脚本产物未通过校验')
        return result,{'source':'artifact','job_id':item['job_id'],'path':rel}
    if kind=='download':
        asset=state.get('code_downloads',{}).get(item['file'])
        if not asset:raise ValueError('公开数据下载记录不存在')
        path=(base/asset['relative']).resolve()
        if not path.is_relative_to((base/state['_session_id']).resolve()) or digest(path)!=asset['sha256']:raise ValueError('下载输入内容已经变化')
        return path,{'source':'download','url':asset['url'],'downloaded_at':asset['downloaded_at']}
    raise ValueError('未知脚本输入来源')

def status(root,state,base,args):
    path,request=owned(state,args['job_id'])
    required=('language','script_sha256','inputs','expected_outputs')
    if any(k not in request for k in required):raise ValueError('脚本任务元数据不完整：'+', '.join(k for k in required if k not in request))
    wait=min(float(args.get('wait_seconds',0)),20)
    from decision.request_budget import remaining
    left=remaining()
    if left is not None:wait=min(wait,max(0,left-2))
    deadline=time.monotonic()+wait
    while True:
        record=read(path/'status.json')
        if record.get('state') in TERMINAL or time.monotonic()>=deadline:break
        time.sleep(.2)
    result={'job_id':path.name,'title':request['title'],'language':request['language'],'state':record.get('state','queued'),
            'elapsed_seconds':record.get('elapsed_seconds',round(time.time()-record.get('start_epoch',time.time()),1)),
            'runtime_adapter':record.get('runtime_adapter',{}),'failure_phase':record.get('failure_phase'),'log_capture_incomplete':record.get('log_capture_incomplete',False),'exit_code':record.get('exit_code'),'artifacts':record.get('artifacts',[]),'script_sha256':request['script_sha256'],
            'environment':request.get('environment',{}),'input_manifest':request['inputs'],'expected_outputs':request['expected_outputs'],'parent_job':request.get('parent_job')}
    result['dependency_recovery']=record.get('dependency_recovery',{})
    result['effective_environment']=result['dependency_recovery'].get('runtime_environment',request.get('environment',{}))
    for name in ('stdout','stderr'):
        file=path/(name+'.txt')
        result[name]=file.read_text(errors='replace')[-16000:] if file.is_file() else ''
    if result['state']=='failed' and 'KeyError:' in result['stderr']:
        result['repair_hint'] = ('核对报错行及上游汇总表的真实字段，修复后用 parent_job 重试。'
                                 '统计值与重复数分别输出；无法核实的重复数标为未知。')
        if "KeyError: 'variety_max_control_n'" in result['stderr']:
            result['repair_hint'] += ('检查报错行对 variety_max_n 的条件判断和对 variety_max_control_n 的读取。'
                                      '确认上界品种的实际重复数列后，只读取该列一次并判断缺失。')
    if result['state']=='waiting_environment':
        result['stderr']='';result['first_attempt_error_archived']=True
    from decision.request_events import emit,history,location
    here=location()
    if here and result['state'] in TERMINAL and not any(r.get('kind')=='script' and r.get('call_id')==request['id'] and r.get('state') in ('finished','failed') for r in history(here)):
        emit('script',request['title'],state='finished' if result['state']=='completed' else 'failed',call_id=request['id'],
             language=request['language'],script=(path/'code'/('script.py' if request['language']=='python' else 'script.R')).read_text(),
             entrypoints=['decision/code_manager.py:perform'],elapsed_seconds=record.get('elapsed_seconds'),
             observation={k:result[k] for k in ('state','stdout','stderr','artifacts','exit_code') if k in result})
    if result['state']=='completed':
        for artifact in result['artifacts']:
            file=(path/'output'/relative(artifact['path'])).resolve()
            if not file.is_relative_to((path/'output').resolve()) or file.is_symlink() or not file.is_file() or digest(file)!=artifact['sha256']:raise ValueError('生成产物已发生变化，不能复用完成回执')
        result['message']='脚本已实际运行并生成校验通过的产物。请读取stdout与统计表解释结果；不是训练流水线重跑。'
        result['_artifact_path']=str(path/'status.json')
    elif result['state']=='waiting_environment':result['message']='已识别缺少依赖，正在已授权的独立环境安装并验证；成功后自动重试原脚本，不重复提交。'
    elif result['state'] in TERMINAL:result['error']=record.get('error') or '脚本执行未完成，请根据实际stderr修正；不会要求育种家手动运行代码。'
    else:result['message']='脚本已排队或正在独立容器执行，尚未获得产物完成回执；继续code_status查询，不重复run_code。'
    for row in state.get('code_jobs',[]):
        if row['job_id']==path.name:row['state']=result['state']
    return result

def submit(root,state,base,args):
    if not environment(state)['available']:return {'needs_information':[environment(state)['message']]}
    language=args['language'];code=args['code']
    if not code.strip() or len(code.encode())>100000:raise ValueError('脚本为空或超过100KB')
    if language=='python':ast.parse(code,filename='script.py')
    expected=[relative(p) for p in args['expected_outputs']]
    if not expected or len(expected)>30:raise ValueError('必须声明1至30个实际输出文件')
    prepared=[];names=set();total=0
    parent=args.get('parent_job')
    if parent:
        p,previous=owned(state,parent)
        if read(p/'status.json').get('state') not in ('failed','timed_out','cancelled','interrupted'):raise ValueError('只能针对已失败或停止的脚本修正，不替换活动任务')
        if previous.get('attempt',1)>=3:raise ValueError('已达到3次运行尝试（含首次），请汇报实际错误与已完成部分')
    if parent and not args.get('inputs'):
        # Reuse the immutable input copies even after the live dataset is revised.
        parent_inputs = (p/'inputs').resolve()
        for entry in previous['inputs']:
            name = entry['name']
            original = p/'inputs'/name
            if (not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,100}', name)
                    or original.is_symlink() or not original.resolve().is_relative_to(parent_inputs)
                    or not original.is_file() or digest(original) != entry['sha256']):
                raise ValueError('原任务输入快照未通过核验：'+name)
            prepared.append((name, original, entry))
    for item in args.get('inputs',[]):
        name=item['name']
        if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9_.-]{0,100}',name) or name in names:raise ValueError('脚本输入别名需为唯一简单文件名')
        names.add(name);path,origin=source(root,state,base,item);size=path.stat().st_size;total+=size
        if size>256*1024**2 or total>512*1024**2:raise ValueError('脚本输入快照超过256MB单文件或512MB总量限制，请先筛选所需结果表')
        prepared.append((name,path,{'name':name,'sha256':digest(path),'bytes':size,**origin}))
    custom_environment={}
    if args.get('environment_id'):
        from decision.environment_jobs import selected
        custom_environment=selected(state,args['environment_id'])
    from decision.dependency_recovery import submission_policy
    dependency_policy=submission_policy(state,base)
    signature=hashlib.sha256(json.dumps([language,code,[v[2] for v in prepared],expected,args.get('timeout_seconds',120),custom_environment,dependency_policy],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    known={row['job_id'] for row in state.get('code_jobs',[])}
    for file in queue().glob('*/request.json'):
        value=read(file)
        if value.get('session_id')==state['_session_id'] and value.get('id') not in known:
            state.setdefault('code_jobs',[]).append({'job_id':value['id'],'title':value.get('title','脚本任务'),'state':read(file.with_name('status.json')).get('state','queued')})
    for old in reversed(state.get('code_jobs',[])):
        old_path,request=owned(state,old['job_id'])
        if request.get('signature')==signature and request.get('parent_job')==args.get('parent_job') and read(old_path/'status.json').get('state') in ('queued','running','waiting_environment','completed'):
            result=status(root,state,base,{'job_id':old['job_id'],'wait_seconds':1});result['reused']=True;return result
    ident=uuid.uuid4().hex;path=folder(queue(),ident);path.mkdir(mode=0o700);(path/'inputs').mkdir();(path/'code').mkdir()
    for name,original,entry in prepared:
        shutil.copyfile(original,path/'inputs'/name);os.chmod(path/'inputs'/name,0o600)
        if digest(path/'inputs'/name)!=entry['sha256']:raise ValueError('复制过程中输入发生变化，请重新读取')
    script=path/'code'/('script.py' if language=='python' else 'script.R');script.write_text(code);os.chmod(script,0o600)
    from decision.chat_names import safe_name
    request={'id':ident,'session_id':state['_session_id'],'title':safe_name(args['title']),'language':language,'script_sha256':digest(script),
             'inputs':[v[2] for v in prepared],'expected_outputs':expected,'signature':signature,'created_epoch':time.time(),
             'dependency_policy':dependency_policy,'environment':custom_environment,'parent_job':parent,'attempt':previous.get('attempt',1)+1 if parent else 1,'timeout':args.get('timeout_seconds',120)}
    write(path/'status.json',{'state':'queued'});write(path/'request.json',request)
    from decision.request_events import emit
    emit('script',request['title'],state='queued',call_id=ident,language=language,script=code,entrypoints=['decision/code_manager.py:perform'])
    state.setdefault('code_jobs',[]).append({'job_id':ident,'title':request['title'],'state':'queued'})
    return status(root,state,base,{'job_id':ident,'wait_seconds':2})

def output_relative(value):
    # Interpret the runner mount as a namespace; never resolve a host absolute path.
    if value in ('/code/script.py', '/code/script.R'):
        raise ValueError('原脚本请使用 read_code_script(job_id)，read_code_output 只读取已完成任务清单中的产物。')
    value = value.removeprefix('/output/').removeprefix('./')
    return relative(value)


def read_output(state,args):
    path,request=owned(state,args['job_id']);record=read(path/'status.json');rel=output_relative(args['path'])
    item=next((row for row in record.get('artifacts',[]) if row['path']==rel),None)
    if record.get('state')!='completed' or not item:raise ValueError('请从此任务的 code_status.artifacts 选择已完成的产物；读取原脚本请使用 read_code_script。可选路径：'+', '.join(row['path'] for row in record.get('artifacts',[])[:30]))
    file=(path/'output'/rel).resolve()
    if not file.is_relative_to((path/'output').resolve()) or digest(file)!=item['sha256']:raise ValueError('产物校验失败')
    if file.suffix.lower() not in ('.csv','.tsv','.json','.md','.txt','.html','.svg'):return {'path':rel,'bytes':item['bytes'],'message':'二进制图表已生成，可在聊天和脚本产物中预览或下载；不能当文本解析。'}
    offset=args.get('offset',0);limit=args.get('limit',12000)
    with file.open('rb') as stream:stream.seek(offset);data=stream.read(limit)
    return {'job_id':request['id'],'path':rel,'offset':offset,'next_offset':offset+len(data),'truncated':offset+len(data)<item['bytes'],'text':data.decode('utf8',errors='replace')}

def cancel(state,args):
    path,request=owned(state,args['job_id']);write(path/'cancel.json',{'requested_at':time.time()})
    return {'job_id':request['id'],'message':'已请求停止指定脚本任务，原始数据和已存在的分析结果保留。'}
