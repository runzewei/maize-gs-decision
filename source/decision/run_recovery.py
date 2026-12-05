"""Resume an explicitly selected inactive task using its saved configuration."""
import json
from pathlib import Path
from decision.dashboard import command,_launch_registered
from decision.job_control import inspect_job
from decision.run_paths import output_directory,launcher_directory


def resume(root,name):
    from decision.chat_files import resolve_run
    folder=resolve_run(root,name)
    selection=json.loads((folder/'selection.json').read_text())
    config=json.loads((folder/'config.json').read_text())
    owner=launcher_directory(folder)
    stages=[]
    for candidate in (owner/'ui_job.json',owner/'reviewed_plan.json'):
        if candidate.is_file():
            value=json.loads(candidate.read_text())
            stages=value.get('stages') or value.get('resolved_stages') or stages
    if not stages:
        raise ValueError('缺少原任务的阶段范围，请先核对该任务记录')
    scope={'train':selection['train_batch'],'predictions':selection['prediction_batches'],
           'traits':selection['traits'],'models':config.get('models',[]),
           'workflow_scope':'complete' if len(stages)==9 else 'fast'}
    if inspect_job(folder)['active']:
        return {'existing_run':folder.name,'status':'running','scope':scope,'message':'已有计算进程正在运行'}
    if not (folder/'00_input').is_dir():
        raise ValueError('原任务输入快照不可用，请核对资源挂载')
    selection['model_variants']=config.get('models',[])
    if 'models_by_trait' in config:
        selection['models_by_trait'] = config['models_by_trait']
    selection['auxiliary_traits']=config.get('auxiliary_traits',{})
    selection['auxiliary_policy']=config.get('auxiliary_policy','observed_or_imputed')
    args=command(root,selection,stages=stages)+['--run-dir',str(folder),'--resume-config']
    pid=_launch_registered(root,folder,args,int(config.get('threads',8)), '继续已有分析',20,selection,'',{},'',preserve_identity=True)
    return {'submitted':folder.name,'pid':pid,'scope':scope,
            'message':'已提交原任务续跑，输入与脚本签名匹配的已完成阶段将复用'}
