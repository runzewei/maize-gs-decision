"""Validate optional conversation metadata without touching scientific inputs."""
import copy
import uuid
from pathlib import Path

# These fields describe chat state, never genotype/phenotype observations.
OBJECTS = ('plan', 'selected', 'pending_analysis', 'pending_registration',
           'label_dialogue', 'registration_preferences', 'registration_status',
           'submission_status', 'batch_aliases', 'batch_parents', 'batch_controls',
           'batch_metadata', 'registration_history', 'batch_supplements',
           'dataset_role_hints', 'comparison_reference', 'pending_followup', 'pending_model_selection', 'confirmed_model_selection', 'model_supplement_request')


def normalize(state, base):
    """Back up malformed metadata before recovery; never infer a pending action."""
    if not isinstance(state, dict):
        raise ValueError('会话 state.json 顶层应为对象；原文件保留，请检查服务器诊断')
    files = state.get('files', {})
    if not isinstance(files, dict) or any(not isinstance(v, dict) for v in files.values()):
        raise ValueError('会话附件索引 files 应为附件ID到对象的映射；原索引保留，不自动删除附件')
    updates = {}
    bindings = {'batch_aliases', 'batch_parents', 'batch_controls', 'batch_metadata',
                'dataset_role_hints', 'comparison_reference'}
    for field in OBJECTS:
        if field not in state or isinstance(state[field], dict):
            continue
        value = state[field]
        # A singleton wrapper is unambiguous for a single object. Multiple
        # objects are retained in the backup, not silently merged or executed.
        if isinstance(value, list) and len(value) == 1 and isinstance(value[0], dict):
            updates[field] = copy.deepcopy(value[0])
        else:
            if field in bindings and value not in (None, []):
                raise ValueError('会话字段 '+field+' 结构不明确，原值保留；不能猜测或删除批次绑定')
            updates[field] = None
    if 'dataset_plan' in state and not isinstance(state['dataset_plan'], dict):
        value = state['dataset_plan']
        if isinstance(value, list) and all(isinstance(r, dict) and 'batch' in r for r in value):
            from decision.dataset_manifest import summary
            updates['dataset_plan'] = summary(value)
        else:
            updates['dataset_plan'] = None
    if not updates:
        return []
    sid = state.get('_session_id', '')
    if not isinstance(sid, str) or len(sid) != 32 or any(c not in '0123456789abcdef' for c in sid):
        raise ValueError('恢复会话结构需要有效会话ID；没有更改原状态')
    folder = (Path(base) / sid)
    if folder.is_symlink():
        raise ValueError('会话目录不能为软链接')
    from decision.chat_runtime import save_state
    backup = folder / ('state.before-v31-' + uuid.uuid4().hex + '.json')
    save_state(backup, state)
    backup.chmod(0o600)
    notices = []
    for field, value in updates.items():
        old_type = type(state[field]).__name__
        if value is None:
            state.pop(field)
            action = '旧值已备份；未采用该字段，不恢复或执行含糊的待办'
        else:
            state[field] = value
            action = '已迁移明确的旧格式'
        notices.append({'field': field, 'previous_type': old_type, 'action': action,
                        'backup': backup.name})
    prior = state.get('state_schema_notices', [])
    state['state_schema_notices'] = (prior if isinstance(prior, list) else []) + notices
    state['state_schema_notices'] = state['state_schema_notices'][-50:]
    save_state(folder / 'state.json', state)
    return notices
