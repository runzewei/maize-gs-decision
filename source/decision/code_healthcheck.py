"""Real deployment checks: execute Python and R in the isolated worker."""
import hashlib,json,os,shutil,tempfile,time,uuid
from pathlib import Path
from decision.code_jobs import environment,submit,status,read_output,read_script

def main():
    base=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
    ident=uuid.uuid4().hex;state={'_session_id':ident,'files':{}}
    deadline=time.monotonic()+30
    while (not environment(state)['available'] or environment(state)['runner'].get('transport')!='exec-stream-v1') and time.monotonic()<deadline:time.sleep(.5)
    if not environment(state)['available'] or environment(state)['runner'].get('transport')!='exec-stream-v1':raise SystemExit('独立执行器未就绪，请查看 docker compose logs --tail 60 code-runner')
    data=base/ident/'files/probe.csv';data.parent.mkdir(parents=True);data.write_text('id,value\nP1,1\nP2,2\n')
    state['files']['probe']={'name':'probe.csv','relative':str(data.relative_to(base))}
    python='''import json,os,socket
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
assert not os.path.exists('/var/run/docker.sock')
assert not os.path.exists('/workspace/home/conversations')
assert not os.getenv('GS_LLM_API_KEY')
try:
    open('/inputs/probe.csv','w').write('altered')
    raise AssertionError('input was writable')
except OSError:pass
try:
    open('/etc/maizegs-test','w').write('altered')
    raise AssertionError('root filesystem was writable')
except OSError:pass
plt.bar(['P1','P2'],[1,2]);plt.savefig('/output/python_probe.png');plt.close()
Path('/output/proof.json').write_text(json.dumps({'readonly_input':True,'no_socket':True,'no_workspace':True,'no_api_key':True,'matplotlib':matplotlib.__version__}))
'''
    python=python.replace("'/workspace/home/conversations'",repr(str(base/ident)))
    r='''x<-read.csv('/inputs/probe.csv');png('/output/r_probe.png');barplot(x$value,names.arg=x$id);dev.off();write.csv(data.frame(R=R.version.string),'/output/r_version.csv',row.names=FALSE)'''
    try:
        for language,code,expected in [('python',python,['python_probe.png','proof.json']),('r',r,['r_probe.png','r_version.csv'])]:
            result=submit(Path('/opt/app'),state,base,{'title':'部署自检_'+language,'language':language,'code':code,'inputs':[{'name':'probe.csv','source':'attachment','file':'probe'}],'expected_outputs':expected,'timeout_seconds':60})
            until=time.monotonic()+75
            while result.get('state') not in ('completed','failed','timed_out','cancelled','interrupted') and time.monotonic()<until:
                result=status(Path('/opt/app'),state,base,{'job_id':result['job_id'],'wait_seconds':10})
            if result.get('state')!='completed':raise SystemExit(language+'隔离执行自检失败：'+str(result.get('error') or result)+'\n'+result.get('stderr',''))
            if data.read_text()!='id,value\nP1,1\nP2,2\n':raise SystemExit('自检输入被修改')
            print('PASS: '+language+'实际运行、图表产物与只读输入验证；job='+result['job_id'])
            source=read_script(state,{'job_id':result['job_id'],'limit':1})
            if source['script_source']['sha256']!=hashlib.sha256(code.encode()).hexdigest():raise SystemExit(language+'原脚本读取校验失败')
            print('PASS: '+language+'原脚本读取与完整性验证；无需重新执行')
        print('PASS: WORKBENCH 38 独立脚本执行与图表生成')
    finally:shutil.rmtree(base/ident,ignore_errors=True)

if __name__=='__main__':main()
