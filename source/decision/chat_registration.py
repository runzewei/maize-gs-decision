"""Registration input normalization and truthful persisted lifecycle records."""
import datetime,re
from pathlib import Path

ORIGINS={'measured':'实测基因型（可含填补/定相）','parent_derived':'根据亲本推算的后代基因型','unknown':'获得方式暂未知，可先登记'}
MATERIALS={'hybrid':'杂交种','inbred':'自交系','unknown':'材料类型暂未知'}

def schema():
    return {'genotype_origin':ORIGINS,'material_type':MATERIALS,
            'weather_mode':['genotype_only','observed','historical_scenario'],
            'note':'材料类型和基因型获得方式是不同字段。hybrid只说明杂交种，不代表由亲本推算。来源暂未知允许登记，不必追问单交/双交等亚型。'}

def normalize_origin(args):
    args=dict(args)
    origin=str(args.get('genotype_origin') or 'unknown').strip().lower()
    materials={'hybrid':'hybrid','f1':'hybrid','杂交种':'hybrid','杂交组合':'hybrid','inbred':'inbred','自交系':'inbred'}
    material=str(args.get('material_type') or 'unknown').strip().lower()
    material=materials.get(material,material)
    if origin in materials:
        claimed=materials[origin]
        if material not in ('unknown',claimed):raise ValueError('material_type与材料类型声明不同，请保留用户已确认的类型')
        material=claimed;origin='unknown'
        args['normalization_note']='已将材料类型记为'+MATERIALS[material]+'；基因型获得方式暂记未知，不阻止登记。'
    aliases={'实测':'measured','实测基因型':'measured','observed':'measured',
             '亲本推算':'parent_derived','由亲本推算':'parent_derived','parent-derived':'parent_derived','未知':'unknown'}
    origin=aliases.get(origin,origin)
    if origin not in ORIGINS:raise ValueError('genotype_origin取值无效：允许 measured（实测）、parent_derived（亲本推算）、unknown（未知）；杂交种请填material_type=hybrid，来源不清可用unknown继续登记')
    if material not in MATERIALS:raise ValueError('material_type取值无效：允许 hybrid（杂交种）、inbred（自交系）、unknown（未知）')
    args.update(genotype_origin=origin,material_type=material)
    return args

def coordinate(value):
    if value is None:return None
    text=re.sub(r'[\s_.-]+','',str(value)).lower()
    if text in ('','unknown','unverified','none','null','未知','版本未知','暂未知'):return None
    match=re.fullmatch(r'(?:b73)?(?:refgen|agp)?v?([345])',text)
    if not match:raise ValueError('坐标版本声明无效：请使用 v3/v4/v5 或 B73 RefGen v3/v4/v5；未知时用 null，不自动猜测')
    return 'v'+match[1]

def normalize(args):
    args=normalize_origin(args);args['coordinate_version']=coordinate(args.get('coordinate_version'))
    if args['coordinate_version'] is None:args['coordinate_evidence']=''
    declared=set(re.findall(r'(?i)(?<![A-Za-z0-9])v([345])(?![0-9])',str(args.get('coordinate_evidence',''))))
    if len(declared)==1 and args['coordinate_version'] and args['coordinate_version'][1:] not in declared:
        raise ValueError('来源说明中的源坐标版本与登记字段不同；不能把源v3直接标成目标v5，需完成坐标映射或保持源版本登记')
    if args.get('weather_mode') not in ('genotype_only','observed','historical_scenario'):
        raise ValueError('天气模式须为 genotype_only、observed 或 historical_scenario；无天气可选 genotype_only')
    return args

def record(state,base,phase,batch,message,details=None):
    row={'state':phase,'batch':batch,'message':message,'updated_at':datetime.datetime.now(datetime.timezone.utc).isoformat()}
    if details:row['diagnostic']=details
    from decision.chat_activity import mark_current
    mark_current('registration_'+phase,message)
    state['registration_status']=row
    state.setdefault('registration_history',{})[batch or 'unknown']=row
    if state.get('_session_id'):
        from decision.chat_runtime import save_state
        save_state(Path(base)/state['_session_id']/'state.json',state)

def weather_files_present(state,base):
    for row in state.get('files',{}).values():
        if row.get('derived'):continue
        name=row.get('name','')
        if re.search(r'weather|气象|天气',name,re.I):return True
        if not name.lower().endswith(('.csv','.tsv','.txt','.xlsx')):continue
        try:
            from decision.phenotype_io import table_reader
            path=(Path(base)/row['relative']).resolve()
            if not path.is_relative_to(Path(base).resolve()):continue
            with table_reader(path) as (headers,_,info):
                cols={str(c).lower() for c in headers}
                if cols&{'yyyymmdd','date','日期'} and cols&{'t2m','t2m_max','t2m_min','prectotcorr','tmean','tmax','tmin','temp','temperature','rain','precipitation'}:return True
        except (ValueError,OSError,UnicodeError):continue
    return False

def without_weather(text):
    return bool(re.search(r'纯基因型|(?:仅|只)(?:用|使用)?基因型|不(?:使用|用|加|添加)(?:环境|天气|气象)|无(?:环境|天气|气象)',str(text)))

def wants_environment(text):
    return bool(re.search(r'G\s*[×xX*]\s*E|GXE|环境模型|环境效应|(?:使用|加入|结合|融合).{0,6}(?:环境|天气|气象)',str(text),re.I))

def register_only(root,state,base,question,execute,targets=None):
    """Reuse all source/hash/role/importer guards, without ever creating a plan."""
    from decision.dataset_manifest import rows
    from decision.chat_submission import prepare
    tags=rows(root,state.get('_session_id'))
    if targets:
        from decision.dataset_dialogue import resolve_alias
        from pipeline.selection import inventory
        wanted=[resolve_alias(root,state,n) for n in targets];known={r['batch']:r for r in tags}
        if any(n not in known for n in wanted):return {'needs_information':['指定批次不属于当前会话标签。请说“查看批次清单”，核对名称。']}
        selected=[known[n] for n in wanted];parents={n for r in selected if r['dataset_role']!='train' for n in r['train_batches']}
        existing=inventory(root)
        if any(n not in existing and n not in wanted for n in parents):return {'needs_information':['关联训练批次尚未登记，请先登记训练批次；不会隐式登记其他批次。']}
        tags=[r for r in tags if r['batch'] in set(wanted)|parents]
    trains=[r for r in tags if r['dataset_role']=='train']
    if not trains:return {'needs_information':['尚无训练批次标签。先上传文件并说“开始数据标注”，在对话中指定训练/验证/测试用途、配对文件和目标性状。']}
    if any(len(r['train_batches'])!=1 for r in tags if r['dataset_role']!='train'):
        return {'needs_information':['有预测/验证/测试批次关联多个训练批次，请先在对话中明确本次采用哪一个；登记不等于联合训练。']}
    state['pending_registration']={'request':question,'targets':targets}
    done=[]
    for train in trains:
        names=[r['batch'] for r in tags if r['dataset_role']!='train' and train['batch'] in r['train_batches']]
        args={'request':question,'train':train['batch'],'predictions':names,'traits':train['traits'],'purpose':'analyze'}
        _,cohorts,issues=prepare(root,state,base,args,execute)
        state.pop('pending_analysis',None)
        if issues:
            state['submission_status']={'state':'waiting_information','message':'\n'.join(issues)}
            return {'registered':done,'needs_information':issues,'message':'仅登记数据，没有生成计划或启动训练。'}
        done.extend(cohorts)
    state.pop('pending_registration',None)
    return {'registered':list(dict.fromkeys(done)),'display_batches':[next((r.get('display_batch',n) for r in tags if r['batch']==n),n) for n in dict.fromkeys(done)],'message':'数据登记已完成；没有生成计划或启动训练。可说“查看登记状态”或说明要运行的分析。'+state.get('registration_mode_note','')}

UPLOAD_HELP='''通过输入框回形针上传文件即可，无需上传清单。\n\n1. 说“核对所有附件的样本ID和配对关系”，检查唯一样本数、匹配与差异。\n2. 说“开始数据标注”，在对话中指定训练/验证/测试用途、批次、表型地点和目标性状。\n3. 说“按现有标签登记全部数据，先不训练”；无天气时可走仅基因型流程，有天气但未明确用途时会追问。\n4. 说“查看登记状态”，确认批次已登记；再说明训练、交叉验证或外部预测目标。\n\n上传是保存附件，标注是说明用途，登记是生成并校验计算输入，训练是提交科学计算。这四步状态不同。'''


def same_registered_weather(root, state, base, batch, attachments):
    """Compare actual CSV/TSV contents before reusing a repeated upload."""
    import csv
    from decision.uploads import table_delimiter
    from decision.chat_runtime import safe_file

    def contents(path):
        with path.open(encoding='utf-8-sig', newline='') as stream:
            return tuple(tuple(row) for row in csv.reader(stream, delimiter=table_delimiter(path)))

    folder = Path(root) / '00_input/environment/daily' / batch
    current = sorted(folder.glob('weather*.csv'))
    supplied = [safe_file(base, state['files'][ident]['relative']) for ident in attachments]
    return bool(current) and sorted(map(contents, current)) == sorted(map(contents, supplied))
