"""Remove an unused attachment from the active conversation, preserving its bytes."""
from pathlib import Path

def remove(root,base,state,ident):
    import fcntl
    from decision.dataset_manifest import rows
    from decision.chat_runtime import save_state
    folder=(Path(base)/state['_session_id']).resolve()
    lock=folder/'activity.lock'
    with lock.open('a+') as handle:
        try:fcntl.flock(handle,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('当前会话正在处理请求，请结束后再移除文件')
        item=state.get('files',{}).get(ident)
        if not item:raise ValueError('附件已移除，请刷新')
        sha=item.get('sha256')
        used=[r.get('display_batch',r['batch']) for r in rows(root,state['_session_id'])
              if sha and sha in (r.get('genotype_sha256'),r.get('phenotype_sha256'))]
        if ident in state.get('batch_parents',{}).values():used.append('亲本绑定')
        if used:raise ValueError('附件被当前批次引用：'+', '.join(used)+'。请先更正对应批次文件，或在新会话上传更正数据。')
        state.setdefault('removed_files',{})[ident]=dict(item)
        del state['files'][ident]
        if state.get('comparison_reference',{}).get('file')==ident:state.pop('comparison_reference',None)
        state.pop('data_preflight',None)
        state.pop('label_dialogue',None)
        state.pop('pending_comparison_reference',None)
        save_state(folder/'state.json',state)
    return '已从当前会话移除所选附件，可以重新上传。'
