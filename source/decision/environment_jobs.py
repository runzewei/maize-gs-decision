"""Session-owned, content-addressed task environments. No arbitrary shell tool."""
import hashlib,json,re,time,uuid
from pathlib import Path
from decision.code_common import read,write,folder

POLICY_VERSION=1
FINAL={'ready','failed','cancelled','interrupted'}

def root():
    from decision.code_jobs import queue
    path=queue()/'environments'
    if path.is_symlink():raise ValueError('环境队列不能为链接')
    path.mkdir(exist_ok=True);return path

def normalize(packages):
    if not isinstance(packages,list) or len(packages)>30:raise ValueError('每个环境最多30个包')
    out=[];known=set()
    for p in packages:
        if not isinstance(p,dict) or set(p)-{'name','version','manager','import_name'}:raise ValueError('依赖必须使用结构化包名/版本/安装器')
        name=p.get('name','');manager=p.get('manager','pip');version=p.get('version','');imp=p.get('import_name','')
        if manager not in ('pip','conda','r'):raise ValueError('安装器只能为pip、conda或r')
        if not isinstance(name,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}',name):raise ValueError('包名不能包含命令、URL或安装选项')
        if not isinstance(version,str) or version and not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.+-]{0,59}',version):raise ValueError('版本只接受明确版本号，不接受命令或渠道')
        if not isinstance(imp,str) or imp and not re.fullmatch(r'[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*',imp):raise ValueError('import_name须为模块名')
        key=(manager,name.lower())
        if key in known:raise ValueError('依赖重复：'+name)
        known.add(key);out.append({'name':name,'version':version,'manager':manager,'import_name':imp})
    return sorted(out,key=lambda p:(p['manager'],p['name'].lower()))

def owned(state,ident):
    path=folder(root(),ident);request=read(path/'request.json')
    if not request or request.get('session_id')!=state.get('_session_id'):raise ValueError('环境不属于当前会话')
    return path,request

def status(state,args):
    path,request=owned(state,args['environment_id'])
    wait=min(float(args.get('wait_seconds',0)),20)
    from decision.request_budget import remaining
    left=remaining()
    if left is not None:wait=min(wait,max(0,left-2))
    until=time.monotonic()+wait
    while True:
        value=read(path/'status.json')
        if value.get('state') in FINAL or time.monotonic()>=until:break
        time.sleep(.2)
    result={'environment_id':path.name,'title':request['title'],'state':value.get('state','queued'),
            'packages':request['packages'],'phase':value.get('phase'),'image_id':value.get('image_id'),
            'attempt':request.get('attempt',1),'elapsed_seconds':round(time.time()-value.get('start_epoch',time.time()),1)}
    log=path/'build.log';result['log']=log.read_text(errors='replace')[-12000:] if log.is_file() else ''
    if value.get('state')=='ready':
        manifest=read(path/'manifest.json')
        if not re.fullmatch(r'sha256:[0-9a-f]{64}',str(value.get('image_id',''))) or not manifest:raise ValueError('环境完成记录缺少镜像校验或版本清单')
        if value.get('manifest_sha256')!=hashlib.sha256((path/'manifest.json').read_bytes()).hexdigest():raise ValueError('环境版本清单发生变化')
        result.update(manifest={k:manifest[k] for k in ('python','resolved_versions','base_image') if k in manifest},manifest_sha256=value['manifest_sha256'],
                      message='任务环境已构建并验证；run_code传environment_id使用，原科学环境未修改。')
        from decision.request_events import emit
        emit('environment',request['title'],state='finished',tool='environment_status',call_id=path.name,
             entrypoints=['decision/environment_builder.py:perform'],observation={k:result[k] for k in ('environment_id','state','image_id','manifest_sha256')})
    elif value.get('state') in FINAL:result['error']=value.get('error') or '任务环境未完成；请依据安装日志修正依赖，勿让用户手工安装。'
    else:result['message']='后台正在准备任务环境。继续environment_status查询；聊天超时不代表构建停止，不重复提交。'
    return result

def prepare(state,args):
    from decision.code_jobs import environment,queue
    health=environment(state)
    if not health['available']:return {'needs_information':[health['message']]}
    if not health['runner'].get('environment_preparation'):return {'needs_information':['执行器尚未加载环境构建模块，请完成v38部署并重建code-runner服务']}
    packages=normalize(args.get('packages',[]));session=state.get('_session_id')
    if not re.fullmatch('[0-9a-f]{32}',str(session)):raise ValueError('会话标识无效')
    base=read(queue()/'health.json').get('image')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}',str(base)):raise ValueError('执行器未提供可验证的基础镜像')
    signature=hashlib.sha256(json.dumps([POLICY_VERSION,base,packages],sort_keys=True).encode()).hexdigest()
    parent=args.get('parent_environment');attempt=1
    if parent:
        p,prev=owned(state,parent)
        if read(p/'status.json').get('state') not in ('failed','interrupted','cancelled'):raise ValueError('只能修正已失败的环境')
        attempt=prev.get('attempt',1)+1
        if attempt>3:raise ValueError('环境准备已尝试3次（含首次），请返回实际日志与缺项')
    for file in root().glob('*/request.json'):
        req=read(file);value=read(file.with_name('status.json'))
        if req.get('session_id')==session and req.get('signature')==signature and req.get('id')!=parent:
            if value.get('state') in ('queued','building','ready') or not parent:
                result=status(state,{'environment_id':req['id']});result['reused']=True;return result
    ident=uuid.uuid4().hex;path=folder(root(),ident);path.mkdir(mode=0o700)
    from decision.chat_names import safe_name
    request={'id':ident,'session_id':session,'title':safe_name(args.get('title') or '自定义分析环境'),
             'packages':packages,'base_image':base,'signature':signature,'policy_version':POLICY_VERSION,
             'attempt':attempt,'parent_environment':parent,'created_epoch':time.time()}
    write(path/'status.json',{'state':'queued','phase':'queued'});write(path/'request.json',request)
    state.setdefault('environment_jobs',[]).append({'environment_id':ident,'title':request['title']})
    from decision.request_events import emit
    emit('environment',request['title'],state='queued',tool='prepare_environment',call_id=ident,
         entrypoints=['decision/environment_builder.py:perform'],arguments={'packages':packages})
    return status(state,{'environment_id':ident})

def selected(state,ident):
    path,request=owned(state,ident);result=status(state,{'environment_id':ident})
    if result['state']!='ready':raise ValueError('指定环境尚未准备完成：'+result['state'])
    return {'environment_id':ident,'image_id':result['image_id'],'manifest_sha256':result['manifest_sha256']}

def cancel(state,args):
    path,request=owned(state,args['environment_id']);write(path/'cancel.json',{'time':time.time()})
    return {'environment_id':path.name,'message':'已请求取消环境构建；正在进行的Docker步骤退出后将停止，不影响科学任务。'}
