"""Trusted Docker build path: fixed recipe, package names only, no user files."""
import hashlib,io,json,os,re,tarfile,threading,time
from pathlib import Path
from urllib.parse import urlencode
from decision.code_common import read,write,folder
from decision.environment_jobs import normalize,POLICY_VERSION

INSTALLER=r'''
import csv,importlib,importlib.metadata,json,os,subprocess,sys
from pathlib import Path
packages=json.loads(Path('/tmp/maizegs-packages.json').read_text())
prefix='/opt/conda/envs/maize_gs_decision'
python=prefix+'/bin/python';rscript=prefix+'/bin/Rscript'
def run(argv):subprocess.run(argv,check=True,timeout=1500)
conda=[p['name']+('='+p['version'] if p['version'] else '') for p in packages if p['manager']=='conda']
if conda:run(['/opt/conda/bin/conda','install','--yes','--prefix',prefix,'--override-channels','--channel','conda-forge','--channel','bioconda','--strict-channel-priority','--freeze-installed',*conda])
pip=[p['name']+('=='+p['version'] if p['version'] else '') for p in packages if p['manager']=='pip']
if pip:run([python,'-m','pip','install','--no-input','--disable-pip-version-check','--index-url','https://pypi.org/simple','--only-binary=:all:',*pip])
for p in packages:
 if p['manager']=='r':
  target=('https://cran.r-project.org/src/contrib/Archive/'+p['name']+'/'+p['name']+'_'+p['version']+'.tar.gz') if p['version'] else p['name']
  expr='install.packages('+json.dumps(target)+', repos='+('NULL' if p['version'] else '"https://cloud.r-project.org"')+', type="source"); if (!requireNamespace('+json.dumps(p['name'])+', quietly=TRUE)) quit(status=3)'
  run([rscript,'--vanilla','-e',expr])
probe=r"""import importlib,importlib.metadata,json,platform,subprocess,sys
from pathlib import Path
spec=json.loads(Path('/tmp/maizegs-packages.json').read_text())
versions={}
for p in spec:
 if p['manager']=='pip':
  versions[p['name']]=importlib.metadata.version(p['name'])
  if p['import_name']:importlib.import_module(p['import_name'])
 elif p['manager']=='r':
  versions[p['name']]=subprocess.check_output(['/opt/conda/envs/maize_gs_decision/bin/Rscript','--vanilla','-e','cat(as.character(packageVersion('+json.dumps(p['name'])+')))'],text=True).strip()
 elif p['import_name']:importlib.import_module(p['import_name'])
conda=json.loads(subprocess.check_output(['/opt/conda/bin/conda','list','--prefix','/opt/conda/envs/maize_gs_decision','--json'],text=True))
for p in spec:
 if p['manager']=='conda':
  match=next((v for v in conda if v['name'].lower()==p['name'].lower()),None)
  if not match:raise RuntimeError('Conda package absent: '+p['name'])
  versions[p['name']]=match['version']
 for_version=versions.get(p['name'])
 if p['version'] and for_version!=p['version']:raise RuntimeError('Version mismatch: '+p['name']+' '+str(for_version))
manifest={'python':platform.python_version(),'r_version':subprocess.check_output(['/opt/conda/envs/maize_gs_decision/bin/Rscript','--vanilla','-e','cat(R.version.string)'],text=True).strip(),'requested_packages':spec,'resolved_versions':versions,'conda_packages':conda,'pip_freeze':subprocess.check_output([sys.executable,'-m','pip','freeze'],text=True).splitlines()}
Path('/opt/maizegs-environment.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2))
"""
run([python,'-c',probe])
'''

def context(request):
    if not re.fullmatch(r'sha256:[0-9a-f]{64}',str(request.get('base_image',''))):raise ValueError('基础镜像标识无效')
    packages=normalize(request['packages'])
    recipe=('FROM '+request['base_image']+'\nUSER 0:0\n'
      'ENV GS_LLM_API_KEY="" OPENAI_API_KEY="" SERPAPI_API_KEY="" WOS_API_KEY="" NCBI_API_KEY=""\n'
      'LABEL org.maizegs.environment="1"\nCOPY packages.json /tmp/maizegs-packages.json\nCOPY install.py /tmp/maizegs-install.py\n'
      'RUN ["/opt/conda/envs/maize_gs_decision/bin/python", "/tmp/maizegs-install.py"]\n')
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode='w') as tar:
        for name,data in [('Dockerfile',recipe.encode()),('packages.json',json.dumps(packages).encode()),('install.py',INSTALLER.encode())]:
            entry=tarfile.TarInfo(name);entry.size=len(data);entry.mode=0o644;tar.addfile(entry,io.BytesIO(data))
    return out.getvalue()

def build(docker,request,job):
    from decision.code_manager import UnixHTTP
    tag='maizegs-environment:'+request['signature']
    data=context(request);conn=UnixHTTP(docker.socket);conn.timeout=1800
    try:
        query=urlencode({'t':tag,'rm':1,'forcerm':1,'networkmode':'default','memory':4*1024**3,'version':'1'})
        conn.request('POST',docker.prefix+'/build?'+query,data,{'Content-Type':'application/x-tar'})
        response=conn.getresponse()
        if response.status>=400:raise RuntimeError('Docker构建接口 '+str(response.status)+': '+response.read(2000).decode(errors='replace'))
        started=time.monotonic()
        with (job/'build.log').open('w') as log:
            while True:
                if (job/'cancel.json').exists():raise RuntimeError('用户已请求取消环境构建')
                if time.monotonic()-started>1800:raise TimeoutError('环境构建超过1800秒')
                line=response.readline(1024*1024)
                if not line:break
                event=json.loads(line);message=event.get('stream') or event.get('status') or ''
                log.write(message);log.flush()
                if log.tell()>2*1024**2:log.seek(0);log.truncate();log.write('[较早日志已截断]\n')
                if event.get('error'):raise RuntimeError(event['error'])
        image=docker.request('GET','/images/'+tag+'/json')['Id']
        return image
    finally:conn.close()

def manifest_from_image(docker,image,uid,gid):
    from decision.code_manager import PYTHON
    conf={'Image':image,'Entrypoint':[PYTHON],'Cmd':['-c',"import pathlib; print(pathlib.Path('/opt/maizegs-environment.json').read_text())"],
          'User':str(uid)+':'+str(gid),'NetworkDisabled':True,'HostConfig':{'ReadonlyRootfs':True,'NetworkMode':'none','CapDrop':['ALL'],'SecurityOpt':['no-new-privileges:true'],'Memory':512*1024**2}}
    ident=docker.request('POST','/containers/create',conf)['Id']
    try:
        docker.request('POST','/containers/'+ident+'/start');result=docker.request('POST','/containers/'+ident+'/wait')
        if result.get('StatusCode')!=0:raise RuntimeError('环境版本清单读取失败')
        raw=docker.request('GET','/containers/'+ident+'/logs?stdout=1&stderr=1',binary=True)
        from decision.code_manager import demultiplex
        out=bytearray();err=bytearray();demultiplex(io.BytesIO(raw),out.extend,err.extend,2*1024**2)
        value=json.loads(out.decode())
        if not value.get('python'):raise ValueError('环境清单无Python版本')
        return value
    finally:docker.request('DELETE','/containers/'+ident+'?force=1')

def perform(docker,job,image,uid,gid):
    owner=(uid,gid);request=read(job/'request.json');status=read(job/'status.json')
    try:
        if request.get('id')!=job.name or request.get('policy_version')!=POLICY_VERSION:raise ValueError('环境请求版本无效')
        if request.get('base_image')!=image:raise ValueError('基础镜像变化，请重新准备环境')
        if not re.fullmatch('[0-9a-f]{32}',str(request.get('session_id'))):raise ValueError('环境会话标识无效')
        packages=normalize(request['packages'])
        signature=hashlib.sha256(json.dumps([POLICY_VERSION,image,packages],sort_keys=True).encode()).hexdigest()
        if signature!=request.get('signature'):raise ValueError('环境依赖内容校验失败')
        status.update(state='building',phase='install',start_epoch=time.time());write(job/'status.json',status,owner)
        if (job/'cancel.json').exists():raise RuntimeError('用户取消环境准备')
        tag='maizegs-environment:'+signature
        try:built=docker.request('GET','/images/'+tag+'/json')['Id']
        except RuntimeError:built=build(docker,request,job)
        manifest=manifest_from_image(docker,built,uid,gid)
        manifest.update(base_image=image,image_id=built,created_epoch=time.time(),policy_version=POLICY_VERSION)
        write(job/'manifest.json',manifest,owner)
        status.update(state='ready',phase='verified',image_id=built,
                      manifest_sha256=hashlib.sha256((job/'manifest.json').read_bytes()).hexdigest())
    except Exception as error:
        status.update(state='cancelled' if (job/'cancel.json').exists() else 'failed',error=type(error).__name__+': '+str(error)[:3500])
    status['ended_epoch']=time.time();write(job/'status.json',status,owner)
    if (job/'build.log').exists():os.chmod(job/'build.log',0o600);os.chown(job/'build.log',*owner)

def loop(docker,queue,image,uid,gid,stop):
    path=queue/'environments';path.mkdir(exist_ok=True);os.chown(path,uid,gid);os.chmod(path,0o700)
    while not stop():
        for file in sorted(path.glob('*/request.json'),key=lambda p:p.stat().st_mtime):
            if read(file.with_name('status.json')).get('state') not in ('queued','building'):continue
            try:perform(docker,folder(path,file.parent.name),image,uid,gid)
            except Exception as error:write(file.with_name('status.json'),{'state':'failed','error':str(error)},(uid,gid))
            if stop():break
        time.sleep(.5)
