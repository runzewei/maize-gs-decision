"""Build the same command, directory and requirements for all launch interfaces."""
from pathlib import Path
import uuid
from pipeline.selection import run_id


def problems(stages,predictions,traits,controls=None,controls_error='',force=False,reason=''):
    issues=[]
    if not stages:issues.append('请至少选择一项分析或有效的阶段范围')
    if '08_prediction' in stages and not predictions:issues.append('尚未选择预测批次：请在上方训练批次右侧选择本次待预测数据')
    if set(stages)&{'06_heritability','07_gwas','08_prediction'} and not traits:issues.append('请至少选择一个目标性状')
    if controls_error:issues.append(controls_error)
    if controls and '09_decision_report' not in stages:issues.append('已上传对照，请选择包含预测与决策报告的分析')
    if force and not reason.strip():issues.append('请填写新建重算的原因')
    return issues


def specification(root,selection,stages,controls=None,force=False):
    from decision.dashboard import command
    base={k:v for k,v in selection.items() if k!='field_controls'}
    instance=uuid.uuid4().hex[:12] if force else ('controls_'+controls['id'][:12] if controls else None)
    args=command(root,base,force=force,stages=stages,run_instance=instance)
    if controls:args+=['--controls-id',controls['id']]
    target=Path(root)/'runs'/(run_id({**base,'requested_stages':stages})+('__'+instance if instance else ''))
    args += ['--run-dir', str(target)]
    return args,target
