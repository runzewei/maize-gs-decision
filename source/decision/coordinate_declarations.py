"""Record explicit coordinate declarations and recheck the selected cohorts."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from pipeline.input_audit import read
from pipeline.input_versions import preserve_runs


VERSION = re.compile(r'(?<![A-Za-z0-9])(?:B73[ ._-]*)?(?:(?:RefGen|AGP)[ ._-]*)?v[ ._-]*([345])(?![A-Za-z0-9])', re.I)
WRITE = re.compile(r'(?:补充|补上|补写|写入|更新|设置|记录|填写|声明|登记)(?=.{0,72}坐标|.{0,15}版本)|坐标.{0,24}(?:写入|设为|设置为|填写为|声明为|更新为|改为)')
IDENTIFIER = re.compile(r'[A-Za-z0-9_][A-Za-z0-9_-]*')


def parse(question):
    from decision.dialogue_context import operation_text
    question=operation_text(question)
    if '坐标' not in question or not WRITE.search(question):
        return None
    if re.match(r'\s*(?:是因为|是不是|是否|能否|能不能|可不可以|为何|为什么|怎么|如何)',question):return None
    if re.search(r'(?:不能|无法|不可以|不可)(?:写入|声明|补充|修改|更新|设置)',question):return None
    if re.search(r'仅(?:做|进行)?核对|只(?:做|进行)?核对|只读|(?:不要|不用|无需|不必|暂不|先别|禁止|不允许|不)(?:再|去)?(?:写入|更新|补充|修改|登记|设置)', question):
        return None
    if re.search(r'(?:如果|假如|若)[^。！？!?；;\n]*(?:写入|补充|更新|登记).{0,72}坐标', question):
        return None
    if question.lstrip().startswith(('「', '“', '"', '`', '>')):
        return None
    parts = re.split(r'[。！？!?；;，,\n]|(?:然后|并且?|再)[ \t]*(?=(?:重新)?(?:核对|检查|查看))', question)
    clauses = []
    for part in parts:
        if re.search(r'先验|位点文件|检查|核对|查看', part, re.I):
            continue
        if re.search(r'怎么|如何|为什么|为何|能否|能不能|可不可以|假设|教程|例如|脚本示例|(?:如果|若|是否).*(?:写入|补充|更新|登记)', part):
            return None
        if WRITE.search(part) or ('坐标' in part and VERSION.search(part)
                                  and re.search(r'基于|采用|使用|(?:都|均)?[是为]', part)):
            clauses.append(part)
    if not any(WRITE.search(part) for part in clauses):
        return None
    statement = ' '.join(clauses)
    versions = sorted(set(VERSION.findall(statement)))
    identifiers = IDENTIFIER.findall(VERSION.sub(' ', statement))
    return versions, identifiers


def _replace(path, content):
    mode = stat.S_IMODE(path.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        try:
            stream.write(content)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
            os.replace(staged, path)
        finally:
            staged.unlink(missing_ok=True)


def _declare(root, state, names, version):
    from decision.registration_review import snapshot
    from pipeline.selection import inventory

    with (root / 'input-revision.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        registration = snapshot(root, state, names)
        if registration.get('needs_information'):
            raise ValueError('；'.join(registration['needs_information']))
        cohorts = inventory(root)
        planned = {}
        for row in registration['registration_evidence']:
            batch = row['batch']
            path = root / row['audit_file']
            if path.is_symlink() or not path.resolve().is_relative_to(root):
                raise ValueError(f'{batch} 的登记回执路径无效')
            old = path.read_bytes()
            audit = read(path)
            current = audit.get('coordinate_version')
            if current not in (None, '', version):
                raise ValueError(f'{batch} 已声明 B73 {current}，请先核实其坐标来源再更正')
            cohort = cohorts[batch]
            if cohort['analysis_mode'] == 'reference' and cohort['reference_version'] != version:
                raise ValueError(f'{batch} 的参考版本为 B73 {cohort["reference_version"]}，与本次声明不同')
            if current == version and str(audit.get('coordinate_evidence') or '').strip() and audit.get('coordinate_status') == 'source_declared':
                new = old
            else:
                audit.update(coordinate_version=version, coordinate_status='source_declared',
                             coordinate_evidence=f'用户在本会话明确声明该批次 SNP 坐标基于 B73 {version}')
                new = (json.dumps(audit, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
            planned[batch] = (path, old, new)
        if set(planned) != set(names):
            raise ValueError('部分指定批次缺少核实过的登记回执')
        # A linked cohort with a known, differently declared version would
        # make a previously usable input pair inconsistent.
        for name, cohort in cohorts.items():
            train = cohort.get('aligned_train_batch')
            if not train or train not in cohorts or not ({name, train} & planned.keys()):
                continue
            if cohort['analysis_mode'] != 'chip':
                continue
            left = version if train in planned else cohorts[train].get('coordinate_version')
            right = version if name in planned else cohort.get('coordinate_version')
            if left and right and left != right:
                raise ValueError(f'{train} 与 {name} 的坐标声明会不一致，请核对两批次的来源')

        changed = []
        if any(old != new for _, old, new in planned.values()):
            preserve_runs(root)
        try:
            for batch, (path, old, new) in planned.items():
                if old != new:
                    _replace(path, new)
                    changed.append(batch)
            receipts = []
            for batch, (path, old, new) in planned.items():
                audit = read(path)
                if audit.get('batch') != batch or audit.get('coordinate_version') != version:
                    raise ValueError(f'{batch} 写入后复核失败')
                receipts.append({
                    'batch': batch, 'state': 'updated' if old != new else 'already_declared',
                    'coordinate_version': version, 'coordinate_evidence': audit['coordinate_evidence'],
                    'audit_file': str(path.relative_to(root)), 'verified_from_disk': True,
                    'audit_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                })
        except (OSError, ValueError, KeyError):
            for batch in reversed(changed):
                path, old, _ = planned[batch]
                _replace(path, old)
            raise
        return receipts, cohorts


def declare(root, state, args):
    """Typed metadata update for existing session cohorts, never re-registration."""
    from decision.chat_registration import coordinate
    from decision.dataset_dialogue import resolve_alias
    from decision.dataset_manifest import rows
    root=Path(root).resolve()
    known={row['batch'] for row in rows(root,state.get('_session_id'))}
    names=list(dict.fromkeys(resolve_alias(root,state,name) for name in args['batches']))
    if not names or not set(names)<=known:
        raise ValueError('请仅选择本会话已有登记批次，不新建批次或引用其他会话')
    version=coordinate(args['coordinate_version'])
    if not version:
        raise ValueError('请提供已向数据来源确认的坐标版本，例如 B73 RefGen v3')
    receipts,_=_declare(root,state,names,version)
    return {'coordinate_receipts':receipts,'message':'坐标声明已写入现有登记并从磁盘复核；没有重新登记、转换SNP坐标或启动计算。'}


def validate_request(question, args):
    """The proposed source version must come from the user's explicit statement."""
    parsed=parse(question)
    if parsed is None or len(parsed[0])!=1:
        return False
    from decision.chat_registration import coordinate
    try:
        return coordinate(args.get('coordinate_version'))=='v'+parsed[0][0]
    except ValueError:
        return False


def claimed_version(question, args):
    """An actual version answer can create a reviewable confirmation, not a write."""
    text=str(question).rsplit('\n\n用户补充信息：',1)[-1].strip()
    if re.search(r'如何|怎么|怎样|是否|能否|[？?]|假设|假如|如果|例如|比如|可能|应该|不确定|也许|不是|不能|不要|只读',text):return False
    if text.startswith(('「','“','"','`','>')):return False
    versions=set(VERSION.findall(text))
    if len(versions)!=1 or not re.search(r'VCF|SNP|坐标|参考|版本|B73|AGP',text,re.I):return False
    if not re.search(r'是|为|确认|基于|采用|使用|都|均',text) and not VERSION.fullmatch(text):return False
    from decision.chat_registration import coordinate
    try:return coordinate(args.get('coordinate_version'))=='v'+next(iter(versions))
    except ValueError:return False


def contextual_question(root, state, question, history=()):
    """Resolve one short source-version answer against one current session scope."""
    if parse(question) is not None:
        return question
    if re.search(r'只读|只(?:核对|查询|解释)|仅(?:核对|查询|解释)|(?:不要|暂不|先不|禁止|不允许|无需|不必|不用).{0,5}(?:写入|修改|更新|设置|补充)|未经.{0,12}确认',question):
        return question
    reply=question.rsplit('\n\n用户补充信息：',1)[-1].strip().rstrip('。.!！')
    match=VERSION.search(reply)
    if not match or len(VERSION.findall(reply))!=1:
        return question
    remainder=VERSION.sub('',reply)
    if not re.fullmatch(r'(?:已确认|确认|两批|两个批次|这两批|这批|VCF|文件|SNP|坐标|参考|基因组|版本|为|是|均|都|采用|基于|使用|[:：,，\s])*',remainder,re.I):
        return question
    contexts=[state.get('model_supplement_request'),(state.get('pending_model_selection') or {}).get('args'),
              (state.get('pending_followup') or {}).get('task',{}).get('contract'),
              (state.get('_resume_task') or {}).get('contract'),(state.get('chat_task') or {}).get('contract'),state.get('selected')]
    context_text=question+' '+str(state.get('pending_model_selection') or {})+' '+str(state.get('model_supplement_request') or {})
    context_text+=' '+next((str(row.get('content','')) for row in reversed(history[-4:])
                           if isinstance(row,dict) and row.get('role')=='assistant'),'')
    if '坐标' not in reply and 'B73' not in reply.upper() and not re.search(r'坐标|参考.{0,8}版本',context_text):
        return question
    from decision.dataset_manifest import rows
    from decision.agent_contract import canonical
    tags=rows(root,state.get('_session_id'));known={row['batch'] for row in tags}
    for scope in contexts:
        if not isinstance(scope,dict):continue
        scope=canonical(scope,tags)
        names=list(dict.fromkeys([*([scope['train']] if scope.get('train') else []),*scope.get('predictions',[])]))
        if not names:names=list(dict.fromkeys(scope.get('batches',[])))
        if names and set(names)<=known:
            return '请为 '+ ' 和 '.join(names)+' 写入 B73 v'+match[1]+' 坐标版本声明，并重新检查 GP 和 FULL 的运行条件。'
    return question


def _readiness_args(root, state, names, cohorts, question):
    from decision.dataset_dialogue import resolve_alias

    pending = state.get('pending_model_selection') or {}
    original = pending.get('args') or state.get('model_supplement_request') or {}
    train = resolve_alias(root, state, original.get('train'))
    predictions = [resolve_alias(root, state, name) for name in original.get('predictions', [])]
    if (train in cohorts and predictions and all(name in cohorts for name in predictions)
            and set(names) <= {train, *predictions}):
        return {**original, 'request': original.get('request') or question,
                'train': train, 'predictions': predictions}, True

    trains = {name if not cohorts[name].get('aligned_train_batch')
              else cohorts[name]['aligned_train_batch'] for name in names}
    if len(trains) != 1 or next(iter(trains)) not in cohorts:
        raise ValueError('请指定一组已登记并关联的训练批次和预测批次，便于检查 GP 和 FULL 的条件')
    train = next(iter(trains))
    predictions = [name for name in names if name != train]
    traits = [trait for trait in cohorts[train]['traits']
              if re.search(r'(?<![A-Za-z0-9_])' + re.escape(trait) + r'(?![A-Za-z0-9_])', question)]
    if not traits:
        from decision.dataset_manifest import rows
        tag = next((row for row in rows(root, state['_session_id']) if row['batch'] == train), {})
        traits = [trait for trait in tag.get('traits', []) if trait in cohorts[train]['traits']]
    return {'train': train, 'predictions': predictions, 'traits': traits or cohorts[train]['traits']}, False


def _summary(report):
    prior = report.get('prior') or {}
    lines = []
    if prior.get('configured_reference_version'):
        version = prior['configured_reference_version']
        origin = '在预测配置中声明为' if prior['reference_version_explicit'] else '使用预测配置默认值'
        lines.append(f'先验表{origin} **B73 {version}**。')
    if 'matched_markers' in prior:
        lines.append(f'先验表匹配到 **{prior["matched_markers"]} / {prior["common_markers"]}** 个共同 SNP，按染色体、位置及无序等位基因对核对。')
    elif prior.get('reason') and not prior.get('available'):
        lines.append(prior['reason'] + '。')
    for model in report.get('models', []):
        if model['model'] not in ('GP', 'FULL'):
            continue
        for trait, cell in model['by_trait'].items():
            if not model['configured']:
                status = '当前预测配置未启用'
            else:
                status = '预检可运行' if cell['eligible'] else '、'.join(cell['missing'])
            lines.append(f'- **{model["model"]} / {trait}**　{status}')
    return '\n\n'.join(lines)


def handle(root, state, base, question, on_tool=None):
    parsed = parse(question)
    if parsed is None:
        return None
    from decision import request_events as events
    from decision.dataset_dialogue import resolve_alias
    from decision.dataset_manifest import rows
    from decision.model_availability import snapshot
    from decision.analysis_options import review

    root = Path(root).resolve()
    versions, identifiers = parsed
    tool = 'declare_coordinates'
    if on_tool:
        on_tool(tool)
    token = events.begin_tool(tool, {})
    try:
        if len(versions) != 1:
            raise ValueError('请明确这批次的一个坐标版本，例如 B73 v3')
        version = 'v' + versions[0]
        tags = rows(root, state.get('_session_id'))
        known = {row['batch'] for row in tags}
        labels = known | {row.get('display_batch') for row in tags} | set(state.get('batch_aliases', {}))
        names = []
        for word in identifiers:
            if word not in labels:
                if '_' in word and not re.fullmatch(r'[A-Za-z]+_[0-9]{4}|coordinate_(?:version|evidence|status)', word):
                    raise ValueError(f'找不到本会话批次 {word}，请核对批次名称')
                continue
            batch = resolve_alias(root, state, word)
            if batch not in known:
                raise ValueError(f'找不到本会话批次 {word}')
            if batch not in names:
                names.append(batch)
        if not names:
            raise ValueError('请在同一句话中指定已登记批次，例如 train_350 和 pred_150')
        receipts, cohorts = _declare(root, state, names, version)
    except (ValueError, OSError, KeyError) as error:
        result = {'error': str(error)}
        events.finish_tool(root, state, base, tool, {}, token, result=result)
        return '坐标声明未写入。' + str(error), [{'tool': tool, 'result': result}]
    result = {'coordinate_receipts': receipts}
    events.finish_tool(root, state, base, tool, {}, token, result=result)
    trace = [{'tool': tool, 'result': result}]
    display = {row['batch']: row.get('display_batch', row['batch']) for row in tags}
    lines = [f'- **{display[row["batch"]]}**　B73 {version}，' +
             ('已写入并复核' if row['state'] == 'updated' else '磁盘记录已一致') for row in receipts]
    answer = '已核实批次坐标声明。\n\n' + '\n'.join(lines)
    if (re.search(r'核对|检查|预检|就绪|先验|\b(?:GP|FULL)\b', question, re.I)
            or state.get('model_supplement_request') or state.get('pending_model_selection')):
        tool = 'analysis_readiness'
        if on_tool:
            on_tool(tool)
        token = events.begin_tool(tool, {'batches': names})
        try:
            args, refresh_offer = _readiness_args(root, state, names, cohorts, question)
            if not args['predictions']:
                raise ValueError('请指定要检查的预测批次')
            report = snapshot(root, state, args)
            if not report.get('models'):
                raise ValueError(report.get('configuration_error') or report.get('needs_selection') or '未获得模型检查结果')
            answer += '\n\n' + _summary(report)
            if refresh_offer:
                _, offer = review(root, state, base, args, confirm_all=True, readiness=report)
                report.update({k: offer[k] for k in ('analysis_offer','scope_offer') if k in offer})
                if 'analysis_offer' in report:
                    state.pop('model_supplement_request', None)
                    answer += '\n\n可在更新后的方案中选择「运行可用组合」。'
                elif 'scope_offer' in report:
                    report['needs_information']=offer['needs_information']
                    answer += '\n\n'+'\n\n'.join(offer['needs_information'])
        except (ValueError, OSError, KeyError) as error:
            report = {'needs_information': [str(error)]}
            answer += '\n\n模型预检待处理。' + str(error)
        events.finish_tool(root, state, base, tool, {'batches': names}, token, result=report)
        trace.append({'tool': tool, 'result': report})
    return answer + '\n\n本轮未提交计算。', trace
