"""Discover session-owned scientific runs without asking users for internal IDs."""
from pathlib import Path


def _filters(root,state,args=None):
    from decision.dataset_manifest import rows
    from decision.agent_contract import canonical
    args=args or {}
    required=(state.get('chat_task') or {}).get('contract') or {}
    chosen=state.get('selected') or {}
    values={key:args.get(key,required.get(key,chosen.get(key))) for key in ('train','predictions','traits','models')}
    return canonical({key:value for key,value in values.items() if value}, rows(root,state.get('_session_id')))


def _matches(record,filters):
    if filters.get('train') and record.get('train') != filters['train']:
        return False
    for key in ('predictions','traits','models'):
        available=record.get(key) or (record.get('generated_models') if key=='models' else []) or []
        if not set(filters.get(key,[])) <= set(available):
            return False
    return True


def catalog(root,state,args=None):
    import datetime,os,re
    from zoneinfo import ZoneInfo
    from decision.chat_files import available_runs,resolve_run
    from decision.chat_names import metadata,task_label
    from decision.dataset_manifest import rows
    from decision.run_history import describe,read
    root=Path(root);filters=_filters(root,state,args);sid=state.get('_session_id')
    tags={row['batch'] for row in rows(root,sid)}
    known={*state.get('runs',[]),state.get('run')};groups={};candidates=[]
    session=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'/str(sid)
    hidden=set(read(session/'hidden_runs.json').get('names',[]))
    for name in available_runs(root):
        try:
            output=resolve_run(root,name)
            group=groups.setdefault(output.name,{'output':output,'aliases':[]})
            group['aliases'].append(name)
        except (ValueError,OSError,KeyError,TypeError):continue
    for name,group in groups.items():
        output=group['output'];aliases=group['aliases']
        if hidden & {name,*aliases}:continue
        try:
            data,owner=metadata(output);version=read(owner/'run_version.json')
            train=data.get('train_batch') or data.get('train')
            predictions=data.get('prediction_batches',data.get('predictions',[])) or []
            identities={train,*predictions}-{None,''}
            ours=bool(identities and identities<=tags)
            foreign=bool(identities and tags and not ours) or any(
                re.match(r'^s[0-9a-f]{16}_',v) and not v.startswith('s'+str(sid)[:16]+'_') for v in identities) if sid else False
            linked=bool(known & {name,*aliases})
            owner_id=version.get('session')
            conflict=bool(owner_id==sid and foreign or version.get('run') and version['run']!=name)
            if conflict:ownership='conflicting_link'
            elif foreign or owner_id and owner_id!=sid:ownership='linked_other'
            elif ours or owner_id==sid:ownership='owned'
            else:ownership='legacy_link'
            if sid and ownership!='owned' and not linked:continue
            details=describe(root,output,data)
            label=task_label(output)
            for alias in [name,*aliases]:
                custom=read(session/'run_names'/(alias+'.json')).get('label')
                if isinstance(custom,str) and custom.strip():label=custom.strip();break
            stamp=None
            try:stamp=datetime.datetime.fromisoformat(version['created_at']).timestamp()
            except (KeyError,ValueError,TypeError):pass
            if stamp is None:
                stamps=[p.stat().st_mtime for p in (owner/'ui_job.json',output/'selection.json') if p.is_file()]
                if not stamps:continue
                stamp=min(stamps)
            candidates.append({'name':name,'title':label,'train':train,'predictions':predictions,
                'traits':data.get('traits',[]),**details,'recorded_at':stamp,'aliases':aliases,
                'directory':str(output),'launcher_directory':str(owner),'ownership':ownership,
                'ownership_note':{'owned':'本会话批次的运行','legacy_link':'历史关联，尚未核实批次归属',
                    'linked_other':'历史关联，属于其他会话或其他批次','conflicting_link':'启动记录与实际结果的批次归属不一致'}[ownership]})
        except (ValueError,OSError,KeyError,TypeError):continue
    from decision.run_view import indices
    sequence=indices(state,candidates)
    for row in candidates:
        index=sequence[row['name']]
        row['sequence']=index
        row['created_display']=datetime.datetime.fromtimestamp(row['recorded_at'],ZoneInfo('Asia/Shanghai')).strftime('%m-%d %H:%M:%S')
        models='配置'+str(len(row['models']))+'模型' if row['models'] else '模型未记录'
        row['label']=f'第{index}次 · '+row['created_display']+' · '+models+' · '+row['run_status']+' · '+row['title']
        if row['ownership']!='owned':row['label']='[历史关联] '+row['label']
        row['display_name']=row['label']+' · '+row['version_id']
    candidates=[row for row in candidates if _matches(row,filters)]
    candidates.sort(key=lambda row:(row['recorded_at'],row['name']),reverse=True)
    return {'runs':candidates,'total':len(candidates),'filters':filters,
        'message':'找到可查看的运行；以批次归属、实际目录和模型产出区分各次结果。' if candidates else '未找到本会话匹配的科学运行记录。数据登记完成后，仍需提交分析才能产生预测结果。'}


def select(root,state,name,*,manual=True):
    # Selection is read-only association, never a scientific submission.
    result=catalog(root,state,{key:[] if key!='train' else '' for key in ('train','predictions','traits','models')})
    matches=[row for row in result['runs'] if name in (row['name'],row['display_name'],row['label'],*row.get('aliases',[]))]
    if len(matches)!=1:
        raise ValueError('运行不存在、不属于本会话或显示名有歧义，请先读取list_runs提供的候选名称')
    chosen=matches[0]['name']
    state['run']=chosen
    if manual:state['_request_view']=chosen
    if manual and state.get('_session_id'):
        from decision.run_view import choose
        choose(state,chosen)
    if chosen not in state.setdefault('runs',[]):
        state['runs'].append(chosen)
    return {'selected_run':chosen,'display_name':matches[0]['display_name'],'directory':matches[0]['directory'],'ownership':matches[0]['ownership'],
            'message':'已关联已有运行，仅更新本会话查看对象，没有提交或重复运行计算。'}


def ensure(root,state):
    from decision.run_view import read as view
    selected=state.get('_request_view',view(state).get('name'))
    if selected:
        from decision.agent_contract import canonical
        from decision.dataset_manifest import rows
        required=canonical((state.get('chat_task') or {}).get('contract') or {},rows(root,state.get('_session_id')))
        visible=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
        chosen=next((row for row in visible if selected in (row['name'],*row['aliases'])),None)
        if chosen and _matches(chosen,required):
            state['run']=chosen['name']
            return {'run':chosen['name'],'run_state':'user_selected','directory':chosen['directory'],'ownership':chosen['ownership']}
    candidates=catalog(root,state)
    current=next((row for row in candidates['runs'] if row['name']==state.get('run')),None)
    if current:
        return {'run':current['name'],'run_state':'selected'}
    if state.get('run'):
        state['previous_run_selection']=state.pop('run')
    if len(candidates['runs'])==1:
        chosen=candidates['runs'][0]
        select(root,state,chosen['name'],manual=False)
        return {'run':chosen['name'],'run_state':'auto_selected','message':'已自动关联本会话唯一匹配的运行。'}
    if candidates['runs']:
        return {'run':None,'run_state':'selection_needed','run_candidates':candidates['runs'],
                'needs_information':['找到多个匹配运行，请按显示名称选择一次要查看的结果；无需手工查找内部运行编号。']}
    return {'run':None,'run_state':'not_found','files':[],'total':0,'run_candidates':[],
            'next_action':'analyze_if_requested','message':candidates['message']+
            '如果用户已经要求执行，请继续原分析计划；单纯查看时说明目前没有结果，不要求用户提供不存在的运行名称。'}
