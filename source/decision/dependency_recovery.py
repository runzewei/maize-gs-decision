"""Bounded worker-side dependency repair using the ordinary environment queue."""
import hashlib
import json
import os
import re
import shutil
import time
import uuid
from decision.code_common import read, write, folder

PACKAGES = {'openpyxl': {'name':'openpyxl','version':'3.1.5','manager':'pip','import_name':'openpyxl'}}


def submission_policy(state, base):
    from decision.chat_authorization import scopes
    from decision.execution_intent import policy
    # Capture consent for this submitted task; never infer permission from stderr.
    enabled = bool(scopes(base, state.get('_session_id')).get('environment',False))
    enabled = enabled and 'prepare_environment' not in policy(state.get('_active_user_request',''))['denied_tools']
    return {'version':1, 'enabled':enabled, 'allowed_modules':list(PACKAGES), 'max_repairs':1}


def missing_module(stderr):
    if 'Traceback (most recent call last)' not in stderr:return None
    for pattern in (r"ModuleNotFoundError: No module named ['\"]([^'\"]+)", r"Missing optional dependency ['\"]([^'\"]+)"):
        found = re.search(pattern, stderr)
        if found and found[1] in PACKAGES:return found[1]
    return None


def _directory(path, owner):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700);os.chown(path, *owner)


def schedule(queue, job, request, state, base_image, owner):
    policy = request.get('dependency_policy', {})
    if request.get('language')!='python' or policy.get('enabled') is not True or policy.get('version')!=1:return False
    if state.get('state')!='failed' or state.get('failure_phase')!='execute' or state.get('dependency_recovery') or state.get('oom_killed'):return False
    if (job/'cancel.json').exists() or not re.fullmatch(r'sha256:[0-9a-f]{64}', base_image):return False
    stderr = (job/'stderr.txt').read_text(errors='replace') if (job/'stderr.txt').is_file() else ''
    module = missing_module(stderr)
    if not module or module not in policy.get('allowed_modules', []):return False
    from decision.environment_jobs import normalize, POLICY_VERSION
    packages=[]
    custom=request.get('environment') or {}
    if custom:
        original=read(folder(queue/'environments',custom['environment_id'])/'request.json')
        if original.get('session_id')!=request.get('session_id'):return False
        packages=original.get('packages',[])
        if any(p.get('name','').lower()==module for p in packages):return False
    packages=normalize([*packages,PACKAGES[module]])
    signature=hashlib.sha256(json.dumps([POLICY_VERSION,base_image,packages],sort_keys=True).encode()).hexdigest()
    envroot=queue/'environments';_directory(envroot,owner)
    environment=None
    for file in sorted(envroot.glob('*/request.json')):
        candidate=read(file);status=read(file.with_name('status.json'))
        if candidate.get('session_id')==request['session_id'] and candidate.get('signature')==signature and status.get('state') in ('queued','building','ready'):
            environment=file.parent;break
    if environment is None:
        environment=folder(envroot,uuid.uuid4().hex);_directory(environment,owner)
        write(environment/'request.json',{'id':environment.name,'session_id':request['session_id'],
              'title':'自动补齐 '+module,'packages':packages,'signature':signature,'base_image':base_image,
              'created_epoch':time.time(),'policy_version':POLICY_VERSION,'attempt':1,'recovery_job_id':request['id']},owner)
        write(environment/'status.json',{'state':'queued'},owner)
    archive=job/'attempts'/'01_missing_dependency';_directory(job/'attempts',owner);_directory(archive,owner)
    for name in ('stdout.txt','stderr.txt','status.json'):
        if (job/name).is_file():
            shutil.copyfile(job/name,archive/name);os.chmod(archive/name,0o600);os.chown(archive/name,*owner)
    write(archive/'status.json',state,owner)
    state.update(state='waiting_environment',dependency_recovery={'state':'installing','missing_module':module,
        'environment_id':environment.name,'archive':'attempts/01_missing_dependency','repair_attempt':1})
    state.pop('error',None)
    write(job/'status.json',state,owner)
    return True


def advance(queue, job, request, state, owner):
    recovery=state['dependency_recovery'];env=folder(queue/'environments',recovery['environment_id'])
    er=read(env/'request.json');es=read(env/'status.json')
    if er.get('session_id')!=request.get('session_id'):raise ValueError('依赖修复环境不属于当前任务会话')
    if es.get('state') in ('queued','building'):return None
    if es.get('state')!='ready':
        state.update(state='failed',failure_phase='dependency_install',error='依赖环境未构建成功，请查看对应环境日志；原脚本与输入保留。')
        recovery['state']='failed';write(job/'status.json',state,owner);return None
    manifest=read(env/'manifest.json');sha=hashlib.sha256((env/'manifest.json').read_bytes()).hexdigest()
    if not re.fullmatch(r'sha256:[0-9a-f]{64}',str(es.get('image_id',''))) or sha!=es.get('manifest_sha256'):raise ValueError('依赖环境完成回执校验失败')
    module=recovery['missing_module'];wanted=PACKAGES[module]
    # Builder probes import_name and records the exact installed distribution.
    if wanted not in er.get('packages',[]) or str(manifest.get('resolved_versions',{}).get(module))!=wanted['version']:
        raise ValueError('依赖环境未验证所需包版本')
    runtime={'environment_id':env.name,'image_id':es['image_id'],'manifest_sha256':sha}
    recovery.update(state='retrying',runtime_environment=runtime)
    for key in ('container_id','exec_id','start_epoch','ended_epoch','elapsed_seconds','exit_code','execution_exit_code','failure_phase','error','artifacts','log_capture_incomplete'):
        state.pop(key,None)
    state['state']='queued';write(job/'status.json',state,owner)
    return {**request,'environment':runtime}
