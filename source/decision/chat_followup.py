"""Session-scoped clarification and one-time consent for a validated tool call."""
import copy
import re
import uuid
from urllib.parse import parse_qsl, urlsplit

from decision import request_events as events
from decision.execution_intent import denied_tools, source_requested, permission_text

APPROVE = '同意本次操作'
DECLINE = '跳过本次操作'
REPLY = '补充信息'
KEY = 'pending_followup'

from decision.action_registry import ACTIONS


def permitted(question, name, args):
    from decision.action_permissions import can_propose
    return can_propose(question,name,args)


def _signature(root, state, base, name=None, args=None):
    from decision.dataset_manifest import rows
    signature = {'files': events.input_signature(root, state, base),
                 'batches': rows(root, state.get('_session_id')),
                 'run': state.get('run')}
    if name == 'run_code' or name == 'attach_data' and (args or {}).get('source'):
        from decision.code_jobs import source
        inputs = []
        for item in (args['inputs'] if name=='run_code' else [args['source']]):
            path, _ = source(root, state, base, item)
            stamp = path.stat()
            inputs.append([str(path), stamp.st_size, stamp.st_mtime_ns])
        signature['script_inputs'] = inputs
    if name=='generate_breeding_report' and (args or {}).get('control_policy'):
        from decision.control_breeding_service import inputs,sha
        target,_,_,_,_,_,_,sources=inputs(root,state,base,args)
        for rel in ('results/08_prediction/selection/cv_selected_strategy.tsv','results/08_prediction/evaluation/metrics.tsv'):
            if (target/rel).is_file():sources[str(target/rel)]=sha(target/rel)
        signature['control_report_sources']=sources
    from decision.data_assets import catalog
    assets = catalog(state,base)['assets']
    if assets:
        signature['data_assets'] = assets
    return signature


def _names(state, args):
    files = state.get('files', {})
    return '、'.join(str(files.get(value, {}).get('name', value)) for value in args if value)


def _scope(state, name, args):
    if name=='apply_dataset_manifest':return '批次清单附件 '+_names(state,[args['file']])
    if name=='resume_analysis':return '续跑已存在运行 '+args['name']+'；保持原配置'
    if name=='cancel_code':return '停止脚本任务 '+args['job_id']
    if name=='cancel_environment':return '停止环境安装 '+args['environment_id']
    if name=='compare_parent_recommendations':return (args.get('run') or state.get('run') or '所选运行')+' · 测试真实值 '+args['data_id']+' · '+args.get('mode','compare')+' · 仅验证亲本推荐，不重训'
    if name=='generate_breeding_report':return (args.get('run') or state.get('run') or '本会话待选择运行')+' · 对照版本 '+str(args.get('control_data_id') or '运行对照快照')+' · 仅按育种目标生成独立报告，不重训；联合筛选默认产量优先，PH/EH只在确认范围内偏低 · '+str(args.get('control_policy') or args.get('objectives') or '产量提高、穗位降低、株高等待适宜区间')
    if name in ('unlink_run','relink_run'):return args['name']+' · 仅修改本会话关联，不移动实际结果'
    if name in ('trash_run','rename_run'):
        return args['name']+(' · 新名称 '+args['title'] if name=='rename_run' else ' · 可恢复；保留原始附件与登记批次')
    if name=='restore_run':return '恢复结果回收站项目 '+args['trash_id']+'，不覆盖其他运行'
    if name=='declare_coordinates':
        return '、'.join(args['batches'])+' · 源坐标 '+args['coordinate_version']+' · 只更新坐标声明，不重新登记或转换坐标'
    if name=='select_run':
        return args['name']+' · 仅读取已有结果，不提交计算'
    if name in ('attach_data','merge_data'):
        return args.get('name','数据')+' · '+str(args.get('batch') or '本会话')+' · '+_names(state,[args.get('file')])+' · 用途 '+args.get('usage','store_only')+' · '+str(args.get('source') or '')
    if name == 'evaluate_predictions':
        return args['run']+'/'+args['path']+' · 真实值版本 '+args['data_id']+' · 仅评价，不重训'
    if name == 'analyze':
        batches = [args['train'], *args['predictions']]
        stages = args.get('requested_stages') or [args['workflow_scope']]
        return '；'.join([
            '批次 ' + '、'.join(batches),
            '范围 ' + '、'.join(stages) + ('，排除 ' + '、'.join(args['excluded_stages']) if args.get('excluded_stages') else ''),
            '性状 ' + ('、'.join(args['traits']) or '依阶段要求'),
            '模型 ' + ('、'.join(args.get('models') or []) or '以预检为准'),
            *(['新建独立重跑，保留原结果'] if args.get('recompute') else []),
        ])
    if name in ('register', 'label_dataset', 'supplement_batch'):
        return args['batch'] + ' · ' + _names(state, [
            args.get('genotype'), args.get('phenotype'), args.get('file'),
            *args.get('weather_files', []), *[row['file'] for row in args.get('weather', [])],
            args.get('source_batch'),
        ]) + (' · ' + args['kind'] if args.get('kind') else '')
    if name == 'run_code':
        inputs = '、'.join(
            '/'.join(str(row[key]) for key in ('run', 'batch', 'kind', 'job_id', 'path') if row.get(key))
            or _names(state, [row.get('file')]) or row['name'] for row in args['inputs']
        )
        return args['title'][:120] + ' · 输入 ' + (inputs or '无') + ' · 产物 ' + '、'.join(args['expected_outputs'])
    if name == 'prepare_environment':
        return '、'.join(row['name'] + (' ' + row['version'] if row.get('version') else '') for row in args['packages'])
    if name == 'fetch_data':
        url = urlsplit(args['url'])
        if url.scheme != 'https' or not url.hostname or url.username or url.password or any(
            re.search(r'token|credential|api.?key|password|secret|signature', key, re.I)
            for key, _ in parse_qsl(url.query)
        ):
            raise ValueError('请使用不含访问凭据的公开 HTTPS 地址')
        return url.hostname + url.path + ('?' + url.query if url.query else '')
    return '亲本核对回执 ' + args['audit_id']


def _proposal(root, state, base, question, task, name, args):
    from decision.agent_tools import normalize, validate
    args = normalize(name, args)
    validate(name, args)
    if not permitted(question, name, args):
        raise ValueError('当前指令限制此操作，或此操作没有对话授权入口。请先完成允许的部分并说明限制。')
    args = task.prepare_call(name, args, for_confirmation=True)
    if name in ('attach_data','merge_data') and args.get('file'):
        from decision.data_assets import attachment
        args['file'] = attachment(state,base,args['file'])[0]
    if name == 'register':
        from decision.dataset_manifest import registration_attachments
        args = registration_attachments(state, base, args)
    if name == 'analyze':
        from decision.chat_submission import resolve_request
        from decision.dataset_manifest import guard_analyze, rows
        from pipeline.selection import inventory
        cohorts = inventory(root)
        args['request'] = question + '\n本次使用已登记数据。'
        args, blockers = resolve_request(root, state, args, cohorts)
        if blockers:
            raise ValueError('；'.join(blockers))
        registered = set(cohorts) & {r['batch'] for r in rows(root, state.get('_session_id'))}
        if not {args['train'], *args['predictions']} <= registered:
            raise ValueError('请先核对所选批次的登记状态，分析确认仅覆盖已登记批次')
        guard_analyze(root, args, state.get('_session_id'))
    validate(name, args)
    return args


def request(root, state, base, question, task, args, *, auto_execute=None, answered=False):
    text = args['question'].strip()
    reason = args['reason'].strip()
    if not text or not reason:
        raise ValueError('请简洁说明遇到的具体问题和原因后再提问')
    pending = {'id': uuid.uuid4().hex, 'goal': question, 'question': text, 'reason': reason,
               'task': copy.deepcopy(task.row)}
    name = args.get('operation')
    if name:
        proposed = _proposal(root, state, base, question, task, name, args.get('arguments') or {})
        pending.update(operation=name, arguments=proposed, scope=_scope(state, name, proposed))
    elif 'arguments' in args:
        raise ValueError('补充信息仅需问题与原因，有操作参数时须指定待确认操作')
    if name=='select_run' and auto_execute is not None:
        result=auto_execute(name,pending['arguments'])
        return _answer(name,result),{'executed':name,'arguments':pending['arguments'],'result':result}
    if name and auto_execute is not None:
        from decision.chat_authorization import covers
        if covers(base, state, question, name, pending['arguments'], answered=answered):
            events.emit('authorization', '使用本会话常用操作授权', state='finished', tool=name,
                        observation={'scope': pending['scope']})
            result = auto_execute(name, pending['arguments'])
            return _answer(name, result), {'executed': name, 'arguments': pending['arguments'], 'result': result}
    pending['signature'] = _signature(root, state, base, name, pending.get('arguments'))
    state[KEY] = pending
    result = {'followup_id': pending['id'], 'question': text, 'reason': reason}
    if name:
        result.update(approval=ACTIONS[name], scope=pending['scope'])
        answer = f'需要你确认 **{ACTIONS[name]}**。\n\n{reason}\n\n确认范围：{pending["scope"]}\n\n可选「同意本次操作」或「跳过本次操作」。'
    else:
        answer = f'{reason}\n\n**{text}**\n\n请在「补充信息」处回复，我会接着原任务处理。'
    events.emit('followup', '等待用户确认' if name else '等待补充信息', state='waiting',
                tool='ask_user', observation=result)
    return answer, result


def handle(root, state, base, question, persist, execute, on_tool):
    """Return a response, an updated effective question, or neither."""
    pending = state.get(KEY) or {}
    from decision.dialogue_context import natural_reply,abandons_pending
    question = natural_reply(pending,question) or question
    choice = re.fullmatch(r'(同意本次操作|跳过本次操作)(?: ([0-9a-f]{32}))?[。！!]?', question)
    reply = re.fullmatch(r'补充信息[：:](?:([0-9a-f]{32})[：:])?\s*(\S[\s\S]*)', question)
    if not choice and not reply:
        if pending and abandons_pending(question):
            state.pop(KEY)
            persist(state)
        return None, None
    supplied = (choice[2] if choice else reply[1])
    if not pending or supplied and supplied != pending.get('id'):
        return ('这条确认或补充信息已失效。请查看当前对话里的最新问题。', []), None
    name = pending.get('operation')
    if bool(choice) != bool(name):
        return ('请使用这条待办提供的回复方式。', []), None
    if reply:
        state.pop(KEY)
        state['_resume_task'] = pending['task']
        state['_resume_inputs_changed'] = _signature(root, state, base) != pending['signature']
        effective = pending['goal'] + '\n\n用户补充信息：' + reply[2].strip()
        events.update_checkpoint(goal=pending['goal'], effective_question=effective)
        events.emit('followup', '已收到补充信息，恢复原任务', state='resumed',
                    tool='ask_user', observation={'followup_id': pending['id']})
        persist(state)
        return None, effective
    if choice[1] == DECLINE:
        state.pop(KEY)
        persist(state)
        events.emit('followup', '用户跳过本次操作', state='finished', tool=name,
                    observation={'followup_id': pending['id']})
        return (f'已跳过{ACTIONS[name]}。已完成的步骤和结果都已保留。你可以继续补充数据或选择其他方案。', []), None

    # Consume once before any side effect. After an interrupted operation,
    # the ordinary execution journal can be used to inspect its actual status.
    state.pop(KEY)
    persist(state)
    args = pending['arguments']
    try:
        if not permitted(pending['goal'], name, args):
            raise ValueError('原任务的限制与这条确认不一致，请重新说明希望执行的操作')
        if pending['signature'] != _signature(root, state, base, name, args):
            raise ValueError('待办所用的附件、批次或运行已变动，请重新核对当前数据')
        from decision.agent_tools import validate
        validate(name, args)
        if on_tool:
            on_tool(name)
        events.emit('followup', '用户确认本次操作', state='finished', tool=name,
                    observation={'followup_id': pending['id'], 'scope': pending['scope']})
        result = execute(name, args)
    except (ValueError, OSError, KeyError) as error:
        from decision.chat_diagnostics import diagnostic, record_current_failure
        result = {'diagnostic': diagnostic(error, name)}
        failure = record_current_failure(base, state.get('_session_id'), error, name)
        if failure:
            result['script_failure'] = failure
        result['error'] = result['diagnostic']['message']
    persist(state)
    return (_answer(name, result), [{'tool': name, 'result': result}]), None


def _answer(name, result):
    if name == 'analyze' and not result.get('error'):
        from decision.analysis_options import answer
        return answer(result)
    if result.get('error') or result.get('blocked'):
        from decision.chat_diagnostics import tool_error
        return ACTIONS[name] + '未完成。\n\n' + tool_error(result)
    if result.get('needs_information'):
        return ACTIONS[name] + '还需要补充：\n\n' + '\n'.join('- ' + item for item in result['needs_information'])
    if result.get('job_id') or result.get('environment_id'):
        ident = result.get('job_id') or result['environment_id']
        return f'{ACTIONS[name]}已受理，编号 `{ident}`。当前状态为 {result.get("state", "已受理")}。可在右侧「任务」查看。'
    receipt = result.get('message') or result.get('answer')
    if result.get('revision_id'):
        receipt = '新版决策报告已生成，版本 ' + result['revision_id'] + '。'
    if result.get('download_id'):
        receipt = '公开数据已下载并保存到本会话。'
    return receipt or ACTIONS[name] + '已返回执行结果，可在本轮工具记录中核对。'
