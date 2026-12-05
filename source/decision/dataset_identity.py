"""Canonical session dataset identities and conservative duplicate-label repair.

Only verified file fingerprints establish identity. Equal sample counts never do.
No scientific input, result or attachment bytes are changed by reconciliation.
"""
import copy,fcntl,uuid
from pathlib import Path


def source_key(row):
    origin=row.get('genotype_sha256')
    if not origin:return None
    role=row.get('dataset_role')
    if role in ('test','predict') and not row.get('phenotype_sha256'):role='unlabelled_prediction'
    return (origin,row.get('phenotype_sha256'),row.get('phenotype_batch'),row.get('id_column'),
            role,tuple(sorted(row.get('train_batches',[]))))


def same_source(a,b):
    return source_key(a) is not None and source_key(a)==source_key(b)


def _binding(state,field,batch):
    value=state.get(field,{}).get(batch)
    if field=='batch_parents' and value:
        return state.get('files',{}).get(value,{}).get('sha256') or value
    return value


def reconcile(root,state):
    """Run under the conversation activity lock; retain conflicting records."""
    from decision.dataset_manifest import session_registry,summary
    from decision.conversations import _read,_write
    from pipeline.selection import inventory
    sid=state.get('_session_id')
    if not sid:return []
    # An unreadable scientific registry is not evidence that a batch is unregistered.
    try:registered=inventory(root)
    except (ValueError,OSError,KeyError):return []
    replacements={};warnings=[];events=[]
    with session_registry(root,sid) as path:
        current=_read(path);groups={}
        for row in current:
            key=source_key(row)
            if key is not None:groups.setdefault(key,[]).append(row)
        for group in groups.values():
            if len(group)<2:continue
            names={r['batch'] for r in group};existing=names&set(registered)
            if len(existing)>1:
                warnings.append('同一来源已有多个科学登记，保留原记录：'+', '.join(r.get('display_batch',r['batch']) for r in group));continue
            if len({tuple(sorted(r.get('traits',[]))) for r in group})!=1:
                warnings.append('同一来源的标签性状不同，保留待核对：'+', '.join(r.get('display_batch',r['batch']) for r in group));continue
            if any(any(_binding(state,field,r['batch'])!=_binding(state,field,s['batch'])
                       for r in group for s in group if _binding(state,field,r['batch']) and _binding(state,field,s['batch']))
                   for field in ('batch_parents','batch_controls','batch_metadata')):
                warnings.append('同一来源的亲本/对照/材料说明存在不同配置，保留待核对：'+', '.join(r.get('display_batch',r['batch']) for r in group));continue
            keep=next((r for r in group if r['batch'] in existing),group[0])
            for row in group:
                if row is keep:continue
                replacements[row['batch']]=keep['batch']
                events.append({'removed':row['batch'],'removed_name':row.get('display_batch',row['batch']),
                               'canonical':keep['batch'],'canonical_name':keep.get('display_batch',keep['batch'])})
        if replacements:
            # Save the complete previous label list before an atomic replacement.
            backup=path.with_name('datasets.before-v27-'+uuid.uuid4().hex+'.json');_write(backup,current)
            kept=[]
            for original in current:
                if original['batch'] in replacements:continue
                row=copy.deepcopy(original)
                row['train_batches']=list(dict.fromkeys(replacements.get(n,n) for n in row.get('train_batches',[])))
                kept.append(row)
            _write(path,kept)
    changed=bool(replacements)
    if changed:
        aliases=state.setdefault('batch_aliases',{})
        for row in current:
            if row['batch'] in replacements:
                aliases[row['batch']]=replacements[row['batch']]
                if row.get('display_batch'):aliases[row['display_batch']]=replacements[row['batch']]
        for field in ('batch_parents','batch_controls','batch_metadata','registration_history'):
            values=state.get(field,{})
            for old,new in replacements.items():
                if old not in values:continue
                if new not in values:values[new]=copy.deepcopy(values[old])
                values.pop(old,None)
        last=state.get('registration_status',{})
        if last.get('batch') in replacements:last['batch']=replacements[last['batch']]
        pending=state.get('pending_analysis',{})
        if pending.get('train') in replacements:pending['train']=replacements[pending['train']]
        if isinstance(pending.get('predictions'),list):pending['predictions']=list(dict.fromkeys(replacements.get(n,n) for n in pending['predictions']))
        pending_registration=state.get('pending_registration',{})
        if isinstance(pending_registration.get('targets'),list):pending_registration['targets']=list(dict.fromkeys(replacements.get(n,n) for n in pending_registration['targets']))
        state['dataset_plan']=summary(kept)
        state.setdefault('batch_reconciliation',[]).extend(events)
        state['batch_reconciliation']=state['batch_reconciliation'][-100:]
    if state.get('batch_identity_warnings',[])!=warnings:
        state['batch_identity_warnings']=warnings;changed=True
    if changed:
        from decision.chat_runtime import save_state
        # Use the same conversation root as the dataset registry, including custom deployments.
        with session_registry(root,sid) as label_path:save_state(label_path.parent/'state.json',state)
    return events


def reconcile_idle(root,base,state):
    """Refresh old labels only when no request is editing this conversation."""
    sid=state.get('_session_id')
    if not sid:return []
    folder=Path(base)/sid;folder.mkdir(parents=True,exist_ok=True)
    with (folder/'activity.lock').open('a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return []
        from decision.chat_state import normalize
        normalize(state,base)
        return reconcile(root,state)


def reuse_aliases(state,result):
    for row in result.get('reused_batches',[]):
        state.setdefault('batch_aliases',{})[row['requested']]=row['batch']
        if row.get('requested_name'):state['batch_aliases'][row['requested_name']]=row['batch']


def registration_target(root,state,args):
    """A model must reuse an existing identity instead of inventing a new batch."""
    from decision.dataset_manifest import rows
    data=rows(root,state.get('_session_id'))
    if any(r['batch']==args.get('batch') for r in data):return args
    files=state.get('files',{});sha=files.get(args.get('genotype'),{}).get('sha256')
    if not sha:return args
    candidates=[r for r in data if r.get('genotype_sha256')==sha]
    if not candidates:return args
    expected='train' if args.get('role')=='train' else 'predict'
    candidates=[r for r in candidates if ('train' if r['dataset_role']=='train' else 'predict')==expected]
    pid=args.get('phenotype');psha=files.get(pid,{}).get('sha256') if pid else None
    candidates=[r for r in candidates if r.get('phenotype_sha256')==psha]
    if len(candidates)!=1:raise ValueError('该基因型已有批次标签，不能另起名字重复登记；请从当前批次清单选择对应文件和用途')
    canonical=candidates[0]
    if args.get('train_batch') and args['train_batch'] not in canonical['train_batches']:raise ValueError('请求关联训练与已保存批次不同')
    return {**args,'batch':canonical['batch']}
