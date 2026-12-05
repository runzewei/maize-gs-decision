"""User-controlled, revocable authorization for routine actions in one conversation."""
import re

from decision.chat_requests import lock, read, session_folder, write

from decision.action_registry import ROUTINE_OPERATIONS as OPERATIONS


def enabled(base, sid):
    if not sid:
        return False
    path = session_folder(base, sid) / 'authorization.json'
    return (not path.is_symlink()
            and read(path) == {'session': sid, 'allow_routine_actions': True})


def set_enabled(base, sid, value):
    folder = session_folder(base, sid)
    with lock(folder):
        path = folder / 'authorization.json'
        if value:
            write(path, {'session': sid, 'allow_routine_actions': True})
        else:
            path.unlink(missing_ok=True)


def covers(base, state, question, name, args, *, answered=False):
    """Authorize only actions advancing the user's demonstrated task."""
    if name=='generate_breeding_report' and args.get('control_policy',{}).get('bounds'):return False
    from decision.action_registry import SPECIAL_SCOPES as special
    if name not in OPERATIONS and name not in special:
        return False
    from decision.chat_followup import permitted
    from decision.chat_turn_intent import is_question
    from decision.execution_intent import permission_text
    if name=='declare_coordinates':
        from decision.coordinate_declarations import validate_request
        if not validate_request(question,args):return False
    if answered:
        question = permission_text(question)

    if (not permitted(question, name, args)
            or re.search(r'(?:不要|禁止|先不|暂不|不允许)(?:自动)?(?:执行|写入)|未经我确认', question)):
        return False
    if re.search(r'假设|假如|如果(?:我|用户)|应该怎么|怎么做|怎么操作|如何|原理|需要哪些|有哪些|先问|先确认|确认后', question):
        # A procedural question may become a task after the user fills in the
        # details via the follow-up form, but explicit requests to pause stay.
        if not answered or re.search(r'假设|假如|如果(?:我|用户)|原理|先问|先确认|确认后', question):
            return False
    from decision.action_registry import REGISTRY
    pattern=REGISTRY[name]['intent_pattern']
    if not re.search(pattern, question, re.I):
        return False
    if name == 'analyze':
        from decision.execution_intent import requested
        if not requested(question):
            return False
    elif not answered and (is_question(question) or not re.search(
        r'请|帮我|麻烦|开始|执行|直接|重新|继续|我想|我要|为这|给这', question
    )):
        return False
    if name == 'supplement_batch' and (args.get('replace') or args.get('preview')):
        return False
    if name in special:
        return scopes(base,state.get('_session_id')).get(special[name],False)
    return enabled(base, state.get('_session_id'))


def scopes(base, sid):
    if not sid:
        return {}
    path=session_folder(base,sid)/'execution-scopes.json'
    if path.is_symlink():
        return {}
    data=read(path)
    return {key:data.get(key) is True for key in ('code','environment','download')}


def set_scope(base, sid, key, value):
    if key not in ('code','environment','download'):
        raise ValueError('未知执行授权范围')
    folder=session_folder(base,sid)
    with lock(folder):
        data=scopes(base,sid);data[key]=bool(value)
        write(folder/'execution-scopes.json',data)
