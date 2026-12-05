"""Read-only diagnosis of registration state; no API calls or input writes."""
import argparse
import copy
import json
import os
from pathlib import Path
import re


def self_test():
    from decision.agent_task import Task
    from decision.chat_requests import outcome_for
    state={}
    task=Task('登记 train_350 和 pred_150',state,lambda:None)
    task.declare({'mode':'register','goal':'登记两批','steps':['登记'],
                  'contract':{'batches':['train_350','pred_150']}})
    # Labels are created after the task starts, as in the reported failure.
    state['dataset_plan']={'datasets':[
        {'batch':'s0123456789abcdef_'+n,'display_batch':n} for n in ('train_350','pred_150')]}
    for name,n in (('train_350',350),('pred_150',150)):
        task.observe('register',{'registered':{'batch':'s0123456789abcdef_'+name,'samples':n}}, {'batch':name})
    assert task.satisfied(),task.missing()
    answer,record=task.finish('')
    assert record['result']['state']=='registered'
    assert len(record['result']['receipt']['batches'])==2
    assert outcome_for([record])[0]=='finished'
    assert '350个样本' in answer and '150个样本' in answer
    print('PASS: 别名与实际批次统一、两批登记回执和完成状态一致；未访问或修改用户数据')
    from decision.execution_intent import policy
    from decision.chat_followup import permitted
    goal = ('我想登记预测集，应该怎么操作？\n\n用户补充信息：'
            '批次test_2024_hmp，hybrid，parent_derived，低密度表型确认按辅助并入')
    assert not policy(goal)['read_only']
    assert permitted(goal, 'register', {})
    assert not permitted('只读核对，不要登记。'+goal, 'register', {})
    import io, tempfile
    from decision.chat_files import store_upload
    with tempfile.TemporaryDirectory() as temporary:
        local = {'files':{}}
        versions = []
        for _ in range(2):
            upload = io.BytesIO(b'healthcheck');upload.name = 'same.hmp.txt'
            versions.append(store_upload(upload, Path(temporary), '1'*32, local))
        assert versions[0] != versions[1]
        assert len({row['relative'] for row in local['files'].values()}) == 2
    print('PASS: 回答后恢复执行授权、明确限制保留、重复上传独立保存；仅使用临时测试数据')
    from decision import data_assets
    with tempfile.TemporaryDirectory() as temporary:
        root=Path(temporary);base=root/'files';state={'_session_id':'1'*32,'files':{}}
        def upload(name,content):
            stream=io.BytesIO(content);stream.name=name
            return store_upload(stream,base,state['_session_id'],state)
        source=upload('matrix.h5',b'opaque synthetic matrix')
        asset=data_assets.save(root,state,base,{'name':'RNA','file':source,'role':'custom-omics','metadata':{'any_field':'value'}})['data_asset']
        assert asset['usage']=='store_only' and not asset['analysis_started']
        original=upload('base.tsv',b'sample\tnote\nA\tfield\n')
        first=data_assets.save(root,state,base,{'name':'base','file':original})['data_asset']
        added=upload('new.tsv',b'sample\tarbitrary_column\nA\tadded\n')
        result=data_assets.merge(root,state,base,{'name':'view','base_data_id':first['data_id'],'file':added,
                                'keys':{'sample':'sample'},'columns':['arbitrary_column']})
        assert result['matched_rows']==1 and result['data_saved']
        assert 'arbitrary_column' not in data_assets.table(data_assets.owned(state,base,first['data_id'])[1])[0]
    print('PASS: 任意数据与标签保存、按键追加列、新旧版本独立；未启动分析或修改用户输入')
    mixed=policy('请继续之前的预测与评价任务；没有结果则完成预测，再评价，并提供数据表和原脚本下载。')
    assert mixed['analysis_requested'] and not mixed['source_requested'] and not mixed['read_only'],mixed
    source_only=policy('请提供之前实际运行的原脚本下载。')
    assert source_only['source_requested'] and source_only['read_only'],source_only
    from decision.run_context import ensure
    with tempfile.TemporaryDirectory() as temporary:
        empty=ensure(Path(temporary),{})
        assert empty['run_state']=='not_found' and empty['total']==0 and not empty.get('needs_information'),empty
    print('PASS: 执行与原脚本交付分别识别、无运行返回空状态；未调用模型或提交计算')
    from decision.agent_tools import SPECS,WRITES,validate
    from decision.coordinate_declarations import validate_request
    args={'batches':['train_350','pred_150'],'coordinate_version':'B73 RefGen v3'}
    assert 'declare_coordinates' in SPECS and 'declare_coordinates' in WRITES
    validate('declare_coordinates',args)
    goal='请为 train_350 和 pred_150 写入 B73 RefGen v3 坐标版本声明'
    assert validate_request(goal,args)
    assert not validate_request(goal,{**args,'coordinate_version':'v4'})
    assert not validate_request('只读核对，'+goal,args)
    print('PASS: 已登记坐标声明的正式写入工具、版本来源与只读限制核对通过；未修改用户登记')
    from decision.execution_scope_review import problem
    from pipeline.workflow import STAGE_ORDER
    conflict={'requested_stages':['09_decision_report'],'excluded_stages':list(STAGE_ORDER[:-1])}
    assert problem(conflict)
    assert problem({'requested_stages':['01_genotype_qc'],'excluded_stages':[]}) is None
    assert {'trash_run','restore_run','rename_run'}<=WRITES
    assert 'list_run_trash' in SPECS
    print('PASS: 仅报告任务与科学计算范围分离、运行版本与回收站工具可用；未删除用户结果或提交计算')
    from decision.coordinate_declarations import parse
    from decision.run_history import _trash_root
    assert parse('是因为是hmp格式的数据，因此不能声明坐标版本吗') is None
    with tempfile.TemporaryDirectory() as temporary:
        test_root=Path(temporary)
        assert _trash_root(test_root).parent==(test_root/'runs').resolve()
    print('PASS: 回收站位于运行挂载内，格式问答不触发坐标写入；未修改用户数据或结果')




def diagnose(prefix):
    from decision.request_events import read,scrub
    from decision.registration_review import snapshot
    if not re.fullmatch('[0-9a-f]{8,32}',prefix):
        raise ValueError('请求编号须为8至32位小写十六进制字符')
    base=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
    matches=[p for p in base.glob('*/requests/*/request.json') if p.parent.name.startswith(prefix)]
    if len(matches)!=1:
        raise ValueError('匹配到'+str(len(matches))+'条请求，请使用完整或更长的请求编号')
    path=matches[0];folder=path.parents[2]
    state=read(folder/'state.json');state['_session_id']=folder.name
    root=Path(__file__).resolve().parents[1]
    evidence=snapshot(root,state)
    checkpoint=read(path.parent/'checkpoint.json')
    task=checkpoint.get('task') or {}
    failures=[];ids=[];current=path.parent.name
    while current not in ids and re.fullmatch('[0-9a-f]{32}',current or '') and len(ids)<20:
        ids.append(current)
        current=read(folder/'requests'/current/'request.json').get('resume_of')
    for request_id in ids:
        for item in folder.glob('script-error-'+request_id+'-*.json'):
            record=read(item)
            failures.append({k:record.get(k) for k in ('request_id','time','stage','diagnostic','frames')})
    registered={r['batch'] for r in evidence['registration_evidence']}
    from decision.agent_task import Task
    from decision.dataset_manifest import rows
    inspector=Task('核对登记',copy.deepcopy(state),lambda:None,catalog=rows(root,folder.name))
    requested=inspector.scope(task.get('contract') or {}).get('batches',[])
    print(json.dumps(scrub({'request_id':path.parent.name,'historical_request_state':read(path).get('state'),
        'historical_task_state':task.get('state'),'current_registration':evidence,
        'requested_batches_without_disk_receipt':sorted(set(requested)-registered),
        'historical_errors':failures,
        'note':'只读核对；历史聊天不会被重写。更新后在原会话输入“查看登记状态”可生成新的核验回执。'}),ensure_ascii=False,indent=2))


def main():
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument('--self-test',action='store_true')
    group.add_argument('--request')
    args=parser.parse_args()
    if args.self_test:self_test()
    else:diagnose(args.request)


if __name__=='__main__':
    main()
