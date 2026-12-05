"""Target-server test: build child image, run code, check version/isolation.

Default verifies an offline child image; --install also installs pyfiglet from
PyPI and therefore verifies real network/package installation, not a mock.
"""
import argparse,json,os,time,uuid
from pathlib import Path
from decision.environment_jobs import prepare,status
from decision.code_jobs import submit,status as code_status,queue

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--install',action='store_true');args=parser.parse_args()
    state={'_session_id':uuid.uuid4().hex,'files':{}}
    packages=[{'name':'pyfiglet','version':'1.0.2','manager':'pip','import_name':'pyfiglet'}] if args.install else []
    value=prepare(state,{'title':'环境安装自检' if args.install else '独立环境构建自检','packages':packages})
    if not value.get('environment_id'):raise SystemExit(str(value))
    until=time.monotonic()+1850
    while value['state'] not in ('ready','failed','cancelled') and time.monotonic()<until:
        value=status(state,{'environment_id':value['environment_id'],'wait_seconds':10})
        print('环境状态：'+value['state'],flush=True)
    if value['state']!='ready':raise SystemExit('环境自检失败：'+str(value.get('error'))+'\n'+value.get('log',''))
    code="from pathlib import Path\nimport json,os\nassert not os.path.exists('/var/run/docker.sock')\nassert not os.getenv('GS_LLM_API_KEY')\nmanifest=json.loads(Path('/opt/maizegs-environment.json').read_text())\n"
    if args.install:code+="import pyfiglet\nassert pyfiglet.figlet_format('MaizeGS').strip()\nassert manifest['resolved_versions']['pyfiglet']=='1.0.2'\n"
    code+="Path('/output/environment_proof.json').write_text(json.dumps(manifest))\n"
    base=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
    result=submit(Path('/opt/app'),state,base,{'title':'任务环境实际运行验证','language':'python','code':code,'inputs':[],
                  'expected_outputs':['environment_proof.json'],'timeout_seconds':60,'environment_id':value['environment_id']})
    end=time.monotonic()+90
    while result.get('state') not in ('completed','failed','timed_out','cancelled') and time.monotonic()<end:
        result=code_status(Path('/opt/app'),state,base,{'job_id':result['job_id'],'wait_seconds':10})
    if result.get('state')!='completed':raise SystemExit('新环境运行失败：'+str(result))
    # The deployment's existing frozen check remains authoritative.
    print('PASS: 独立环境构建、版本记录及新环境实际脚本执行'+('；已实际安装PyPI依赖' if args.install else '；未测试联网安装'),flush=True)
    print(json.dumps({'environment_id':value['environment_id'],'job_id':result['job_id'],'image_id':value['image_id']}),flush=True)

if __name__=='__main__':main()
