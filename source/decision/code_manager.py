"""Trusted queue manager. Only this service sees Docker; generated code never does."""
import contextlib,hashlib,http.client,io,json,os,signal,socket,struct,tarfile,tempfile,time,threading
from pathlib import Path,PurePosixPath
from urllib.parse import quote
from decision.code_common import read,write,digest,folder,relative,artifacts,TERMINAL

PYTHON='/opt/conda/envs/maize_gs_decision/bin/python'
RSCRIPT='/opt/conda/envs/maize_gs_decision/bin/Rscript'
STOP=False

class UnixHTTP(http.client.HTTPConnection):
    def __init__(self,path):super().__init__('localhost',timeout=30);self.path=path
    def connect(self):
        self.sock=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);self.sock.settimeout(self.timeout);self.sock.connect(self.path)

class Docker:
    def __init__(self,path='/var/run/docker.sock'):
        self.socket=path;self.prefix='';self.prefix='/v'+self.request('GET','/version')['ApiVersion']
    def request(self,method,path,data=None,binary=False,destination=None):
        conn=UnixHTTP(self.socket)
        try:
            body=json.dumps(data).encode() if data is not None else None
            conn.request(method,self.prefix+path,body,{'Content-Type':'application/json'} if body else {})
            response=conn.getresponse()
            if response.status>=400:raise RuntimeError('Docker API '+str(response.status)+': '+response.read(2000).decode(errors='replace'))
            if destination:
                count=0
                with Path(destination).open('wb') as stream:
                    while True:
                        chunk=response.read(1024*1024)
                        if not chunk:break
                        count+=len(chunk)
                        if count>300*1024*1024:raise ValueError('产物归档超过300MB')
                        stream.write(chunk)
                return
            raw=response.read(8*1024*1024+1)
            if len(raw)>8*1024*1024:raise ValueError('Docker响应超过读取上限')
            if binary:return raw
            return json.loads(raw) if raw else {}
        finally:conn.close()
    def capture(self,eid,**kwargs):return attach(self,eid,**kwargs)
    def inspect(self,ident):return self.request('GET','/containers/'+quote(ident,safe='')+'/json')

def configuration(image,host_job,request,uid,gid,queue_key):
    language=request['language'];filename='script.py' if language=='python' else 'script.R'
    interpreter=PYTHON if language=='python' else RSCRIPT
    return {'Image':image,'Entrypoint':[PYTHON],'Cmd':['-u','-c','import time; time.sleep(900)'],
        'User':str(uid)+':'+str(gid),'WorkingDir':'/output','NetworkDisabled':True,'Healthcheck':{'Test':['NONE']},
        'Env':['HOME=/tmp/home','MPLCONFIGDIR=/tmp/matplotlib','MPLBACKEND=Agg','PYTHONDONTWRITEBYTECODE=1','TMPDIR=/tmp','OMP_NUM_THREADS=2','OPENBLAS_NUM_THREADS=2','LANG=C.UTF-8','LC_ALL=C.UTF-8','GS_LLM_API_KEY=','OPENAI_API_KEY=','SERPAPI_API_KEY=','WOS_API_KEY=','NCBI_API_KEY='],
        'Labels':{'maizegs.code.job':request['id'],'maizegs.code.queue':queue_key},
        'HostConfig':{'ReadonlyRootfs':True,'NetworkMode':'none','CapDrop':['ALL'],'SecurityOpt':['no-new-privileges:true'],
            'Memory':2*1024**3,'MemorySwap':2*1024**3,'NanoCpus':2*10**9,'PidsLimit':128,
            'Tmpfs':{'/tmp':'rw,nosuid,nodev,size=268435456,mode=1777','/output':'rw,nosuid,nodev,size=268435456,mode=1777'},
            'Mounts':[{'Type':'bind','Source':str(host_job/'inputs'),'Target':'/inputs','ReadOnly':True},
                      {'Type':'bind','Source':str(host_job/'code'),'Target':'/code','ReadOnly':True}],
            'Ulimits':[{'Name':'nofile','Soft':256,'Hard':256},{'Name':'fsize','Soft':64*1024**2,'Hard':64*1024**2}],
            'LogConfig':{'Type':'json-file','Config':{'max-size':'4m','max-file':'2'}}}}

def extract(archive,output,owner):
    output=Path(output);output.mkdir(parents=True,exist_ok=True);total=0;count=0
    with tarfile.open(archive) as stream:
        for member in stream:
            name=PurePosixPath(member.name)
            if not name.parts or name.parts[0]!='output' or name.is_absolute() or '..' in name.parts:raise ValueError('产物归档路径不安全')
            if member.isdir():continue
            if not member.isfile() or member.islnk() or member.issym():raise ValueError('产物包含链接或特殊文件')
            total+=member.size;count+=1
            if member.size>64*1024**2 or total>256*1024**2 or count>100:raise ValueError('产物超过限制')
            path=output.joinpath(*name.parts[1:])
            if path.exists():raise ValueError('重复产物路径')
            path.parent.mkdir(parents=True,exist_ok=True)
            with stream.extractfile(member) as source,path.open('xb') as dest:
                while True:
                    block=source.read(1024*1024)
                    if not block:break
                    dest.write(block)
            os.chmod(path,0o600);os.chown(path,*owner)

class ExecCapture:
    """Docker's attached exec stream: drain stdout/stderr without copying tmpfs."""
    def __init__(self):
        self.started=threading.Event();self.finished=threading.Event();self.error=None;self.stdout=bytearray();self.stderr=bytearray()
    def wait(self,seconds=2):self.finished.wait(seconds)


def read_exact(stream,size,allow_eof=False):
    value=bytearray()
    while len(value)<size:
        chunk=stream.read(size-len(value))
        if not chunk:
            if allow_eof and not value:return None
            raise EOFError('Docker执行通道在完整数据帧返回前断开')
        value.extend(chunk)
    return bytes(value)


def demultiplex(stream,stdout,stderr,maximum):
    count=0
    while True:
        header=read_exact(stream,8,allow_eof=True)
        if header is None:return
        channel=header[0];size=struct.unpack('>I',header[4:8])[0]
        if channel not in (1,2,3) or header[1:4]!=b'\0\0\0' or size>16*1024**2:raise ValueError('Docker执行数据帧格式无效')
        count+=size
        if count>maximum:raise ValueError('Docker执行通道超过大小限制')
        data=read_exact(stream,size) if size else b''
        (stdout if channel==1 else stderr)(data)
        if channel==3:raise RuntimeError('Docker运行时错误：'+data.decode(errors='replace')[:3000])


def retain(buffer,chunk,limit=2*1024**2):
    buffer.extend(chunk)
    if len(buffer)>limit:del buffer[:-limit]


def stream_exec(docker,eid,capture,stdout_path=None,stderr_path=None,destination=None,maximum=16*1024**2):
    connection=UnixHTTP(docker.socket)
    try:
        connection.request('POST',docker.prefix+'/exec/'+eid+'/start',json.dumps({'Detach':False,'Tty':False}).encode(),{'Content-Type':'application/json'})
        if connection.sock:connection.sock.settimeout(None)
        response=connection.getresponse()
        if response.status!=200:raise RuntimeError('Docker ExecStart HTTP '+str(response.status)+': '+response.read(2000).decode(errors='replace'))
        capture.started.set()
        # A valid script can work for minutes without printing. The supervising
        # loop enforces the deadline and kills the container if necessary.
        if connection.sock:connection.sock.settimeout(None)
        output=Path(destination).open('wb') if destination else None
        try:
            def out(chunk):
                if output:output.write(chunk)
                else:
                    retain(capture.stdout,chunk)
                    if stdout_path:Path(stdout_path).write_bytes(capture.stdout)
            def err(chunk):
                retain(capture.stderr,chunk)
                if stderr_path:Path(stderr_path).write_bytes(capture.stderr)
            demultiplex(response,out,err,maximum)
        finally:
            if output:output.close()
    except Exception as error:capture.error=type(error).__name__+': '+str(error)
    finally:
        connection.close();capture.finished.set()


def attach(docker,eid,**kwargs):
    capture=ExecCapture()
    worker=threading.Thread(target=stream_exec,args=(docker,eid,capture),kwargs=kwargs,daemon=True);worker.start()
    return capture


EXPORT = """import os,stat,sys,tarfile
from pathlib import Path
root=Path('/output');files=[];total=0
for path in sorted(root.rglob('*')):
    info=path.lstat()
    if stat.S_ISLNK(info.st_mode):raise ValueError('output symlink rejected')
    if stat.S_ISDIR(info.st_mode):continue
    if not stat.S_ISREG(info.st_mode):raise ValueError('special output rejected')
    total+=info.st_size
    if info.st_size>64*1024**2 or total>256*1024**2 or len(files)>=100:raise ValueError('output limit exceeded')
    files.append(path)
with tarfile.open(fileobj=sys.stdout.buffer,mode='w|',format=tarfile.PAX_FORMAT,dereference=False) as archive:
    archive.add(root,arcname='output',recursive=False)
    for path in files:archive.add(path,arcname=str(Path('output')/path.relative_to(root)),recursive=False)
"""


def export_output(docker,cid,archive,uid,gid,heartbeat,timeout=40):
    eid=docker.request('POST','/containers/'+cid+'/exec',{'Cmd':[PYTHON,'-u','-c',EXPORT],
         'User':str(uid)+':'+str(gid),'WorkingDir':'/output','AttachStdout':True,'AttachStderr':True})['Id']
    capture=docker.capture(eid,destination=archive,maximum=300*1024**2);deadline=time.monotonic()+timeout
    while not capture.finished.wait(.15):
        heartbeat()
        if STOP or time.monotonic()>deadline:raise TimeoutError('容器内产物导出超时；计算退出状态已保留')
    if capture.error:raise RuntimeError('产物执行通道失败：'+capture.error)
    info=docker.request('GET','/exec/'+eid+'/json')
    while info.get('Running') and time.monotonic()<deadline:
        time.sleep(.1);info=docker.request('GET','/exec/'+eid+'/json')
    if info.get('Running') or info.get('ExitCode')!=0:raise RuntimeError('容器内产物导出失败：'+capture.stderr.decode(errors='replace')[-3000:])

def validate_job(job,uid,gid):
    request=read(job/'request.json')
    if request.get('id')!=job.name or request.get('language') not in ('python','r'):raise ValueError('脚本请求结构错误')
    if not isinstance(request.get('timeout'),int) or not 5<=request['timeout']<=600:raise ValueError('脚本超时范围错误')
    for name in ('inputs','code'):
        path=job/name
        if path.is_symlink() or not path.is_dir():raise ValueError('脚本输入目录无效')
        for item in path.rglob('*'):
            if item.is_symlink() or not item.is_file():raise ValueError('输入必须是已复制的普通文件')
    script=job/'code'/('script.py' if request['language']=='python' else 'script.R')
    if digest(script)!=request.get('script_sha256'):raise ValueError('脚本校验值不一致')
    for value in request.get('inputs',[]):
        source=job/'inputs'/relative(value['name'])
        if not source.is_file() or digest(source)!=value['sha256']:raise ValueError('输入快照校验失败')
    return request

BOOTSTRAP = """import contextlib,os,signal,subprocess,sys,traceback
os.makedirs('/tmp/home',exist_ok=True)
process=None
try:
    process=subprocess.Popen(sys.argv[1:],cwd='/output',start_new_session=True)
    code=process.wait()
except BaseException:
    traceback.print_exc();code=127
finally:
    if process:
        with contextlib.suppress(ProcessLookupError):os.killpg(process.pid,signal.SIGKILL)
sys.exit(code if code>=0 else 128-code)
"""


def perform(docker,queue,host_queue,image,ident,uid,gid,heartbeat):
    job=folder(queue,ident);owner=(uid,gid)
    if (job/'cancel.json').exists():write(job/'status.json',{'state':'cancelled','message':'任务在开始前已取消'},owner);return
    request=validate_job(job,uid,gid)
    base_image=image;previous=read(job/'status.json')
    from decision.dependency_recovery import advance,schedule
    if previous.get('state')=='waiting_environment':
        request=advance(queue,job,request,previous,owner)
        if request is None:return
    elif previous.get('dependency_recovery',{}).get('state')=='retrying':
        request={**request,'environment':previous['dependency_recovery']['runtime_environment']}
    custom=request.get('environment') or {}
    if custom:
        from decision.environment_jobs import normalize
        env=folder(queue/'environments',custom['environment_id']);env_req=read(env/'request.json');env_state=read(env/'status.json')
        if env_req.get('session_id')!=request.get('session_id') or env_state.get('state')!='ready' or env_state.get('image_id')!=custom.get('image_id') or env_state.get('manifest_sha256')!=custom.get('manifest_sha256'):
            raise ValueError('运行环境与当前会话完成回执不匹配')
        if hashlib.sha256((env/'manifest.json').read_bytes()).hexdigest()!=custom['manifest_sha256']:raise ValueError('环境版本清单校验失败')
        image=custom['image_id']
    queue_key=hashlib.sha256(str(host_queue).encode()).hexdigest()[:16]
    state=read(job/'status.json');cid=state.get('container_id');owned_container=False;outcome='failed';info={};capture=None
    start=state.get('start_epoch') or time.time();phase='launch'
    try:
        bootstrap=job/'code/bootstrap.py';bootstrap.write_text(BOOTSTRAP);os.chmod(bootstrap,0o644)
        runner=job/'code/python_plot_runner.py'
        runner.write_bytes(Path(__file__).with_name('python_plot_runner.py').read_bytes());os.chmod(runner,0o644)
        if request['language'] == 'python':
            excel_bundle = runner.with_name('excel_runtime.zip')
            excel_bundle.write_bytes(Path(__file__).with_name('excel_runtime.zip').read_bytes())
            os.chmod(excel_bundle, 0o644)
        if cid:
            current=docker.inspect(cid);labels=current['Config'].get('Labels',{})
            if labels.get('maizegs.code.job')!=ident or labels.get('maizegs.code.queue')!=queue_key:raise ValueError('历史容器来源不匹配')
            owned_container=True
            if not current['State'].get('Running'):raise ValueError('执行容器已退出，临时产物无法恢复')
        else:
            name='maizegs-code-'+queue_key+'-'+ident
            try:cid=docker.request('POST','/containers/create?name='+name,configuration(image,host_queue/ident,request,uid,gid,queue_key))['Id']
            except RuntimeError as error:
                if '409' not in str(error):raise
                current=docker.inspect(name);labels=current['Config'].get('Labels',{})
                if labels.get('maizegs.code.job')!=ident or labels.get('maizegs.code.queue')!=queue_key:raise ValueError('同名容器来源不同')
                cid=current['Id']
            owned_container=True;state.update(state='running',container_id=cid,start_epoch=start);write(job/'status.json',state,owner)
            if not docker.inspect(cid)['State'].get('Running'):docker.request('POST','/containers/'+cid+'/start')
        eid=state.get('exec_id')
        if not eid:
            state['runtime_adapter']={'name':'python_plot_runner.py','sha256':digest(runner),'excel_runtime_sha256':digest(excel_bundle)} if request['language']=='python' else {}
            command=[PYTHON,'-u','/code/bootstrap.py',PYTHON,'-u','/code/python_plot_runner.py'] if request['language']=='python' else [PYTHON,'-u','/code/bootstrap.py',RSCRIPT,'--vanilla','/code/script.R']
            eid=docker.request('POST','/containers/'+cid+'/exec',{'Cmd':command,'User':str(uid)+':'+str(gid),'WorkingDir':'/output','AttachStdout':True,'AttachStderr':True})['Id']
            state['exec_id']=eid;write(job/'status.json',state,owner)
            for name in ('stdout.txt','stderr.txt'):
                file=job/name;file.touch();os.chmod(file,0o600);os.chown(file,*owner)
            capture=docker.capture(eid,stdout_path=job/'stdout.txt',stderr_path=job/'stderr.txt')
        else:state['log_capture_incomplete']=True
        phase='execute';deadline=start+request['timeout']
        while True:
            heartbeat()
            if STOP or (job/'cancel.json').exists() or time.time()>deadline:
                outcome='cancelled' if STOP or (job/'cancel.json').exists() else 'timed_out'
                docker.request('POST','/containers/'+cid+'/kill');break
            if capture and capture.error:raise RuntimeError('执行日志流失败：'+capture.error)
            if capture and not capture.started.is_set():
                if capture.finished.is_set():raise RuntimeError('执行通道未成功启动：'+str(capture.error))
                time.sleep(.1);continue
            info=docker.request('GET','/exec/'+eid+'/json')
            if not info.get('Running'):
                if capture and not capture.finished.wait(.2):continue
                break
            time.sleep(.25)
        if capture:capture.wait(2)
        container=docker.inspect(cid)['State'];state['oom_killed']=container.get('OOMKilled',False)
        state['execution_exit_code']=info.get('ExitCode') if not info.get('Running') else None
        if outcome not in ('cancelled','timed_out'):
            if container.get('OOMKilled'):raise RuntimeError('独立脚本容器触发2GB内存限制')
            if capture and capture.error:raise RuntimeError('执行日志流失败：'+capture.error)
            if info.get('ExitCode')!=0:
                state['error']='脚本退出码 '+str(info.get('ExitCode'))+'；'+(job/'stderr.txt').read_text(errors='replace')[-2500:] if (job/'stderr.txt').is_file() else '脚本退出码 '+str(info.get('ExitCode'))+'；重启前的日志不完整'
            else:
                phase='export'
                with tempfile.NamedTemporaryFile(dir=queue,suffix='.tar') as archive:
                    export_output(docker,cid,archive.name,uid,gid,heartbeat)
                    phase='validate';extract(archive.name,job/'output',owner)
                items=artifacts(job/'output',owner);missing=[p for p in request['expected_outputs'] if p not in {i['path'] for i in items}]
                if missing:raise ValueError('退出码为0，但未生成指定产物：'+', '.join(missing))
                if not items:raise ValueError('脚本未生成可用产物')
                outcome='completed';state['artifacts']=items
    except Exception as error:state['error']=type(error).__name__+': '+str(error)[:3500]
    finally:
        if outcome!='completed':state['failure_phase']=phase
        state.update(state=outcome,ended_epoch=time.time(),elapsed_seconds=round(time.time()-start,2),exit_code=info.get('ExitCode') if not info.get('Running') else None)
        if outcome=='timed_out':state['error']='脚本超过 '+str(request['timeout'])+' 秒，执行容器已停止'
        if cid and owned_container:
            with contextlib.suppress(Exception):docker.request('DELETE','/containers/'+cid+'?force=1')
        if capture:capture.wait(2)
        for name in ('stdout.txt','stderr.txt'):
            if (job/name).is_file():os.chmod(job/name,0o600);os.chown(job/name,*owner)
        if state.get('dependency_recovery',{}).get('state')=='retrying':
            state['dependency_recovery']['state']='recovered' if outcome=='completed' else 'failed'
        if state.get('state')=='failed':
            try:schedule(queue,job,request,state,base_image,owner)
            except Exception as error:state['dependency_preparation_error']=type(error).__name__+': '+str(error)[:1200]
        write(job/'status.json',state,owner)


def main():
    queue=Path('/jobs');queue.mkdir(parents=True,exist_ok=True)
    uid=int(os.environ['GS_RUN_UID']);gid=int(os.environ['GS_RUN_GID']);owner=(uid,gid)
    docker=Docker();self_container=docker.inspect(os.environ['HOSTNAME'])
    host_queue=Path(next(m['Source'] for m in self_container['Mounts'] if m['Destination']=='/jobs'))
    image=self_container['Image']
    def heartbeat():write(queue/'health.json',{'state':'ready','heartbeat':time.time(),'image':image,'python':PYTHON,'r':RSCRIPT,'transport':'exec-stream-v1','version':'38','environment_preparation':True,'network':'none','cpu_limit':2,'memory_mb':2048,'max_timeout':600},owner)
    from decision.environment_builder import loop as environment_loop
    threading.Thread(target=environment_loop,args=(docker,queue,image,uid,gid,lambda:STOP),daemon=True).start()
    while not STOP:
        heartbeat()
        for path in sorted(queue.glob('*/request.json'),key=lambda p:p.stat().st_mtime):
            try:
                ident=path.parent.name;folder(queue,ident)
                if read(path.parent/'status.json').get('state','queued') not in TERMINAL:
                    perform(docker,queue,host_queue,image,ident,uid,gid,heartbeat)
            except Exception as error:write(path.parent/'status.json',{'state':'failed','error':type(error).__name__+': '+str(error)},owner)
            if STOP:break
        time.sleep(.5)
    write(queue/'health.json',{'state':'stopped','heartbeat':time.time()},owner)

def stop(*args):
    global STOP
    STOP=True

if __name__=='__main__':
    signal.signal(signal.SIGTERM,stop);signal.signal(signal.SIGINT,stop)
    try:main()
    except Exception as error:
        with contextlib.suppress(Exception):write(Path('/jobs/health.json'),{'state':'failed','heartbeat':time.time(),'error':type(error).__name__+': '+str(error)[:2000]},(int(os.environ['GS_RUN_UID']),int(os.environ['GS_RUN_GID'])))
        raise
