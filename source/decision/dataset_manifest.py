"""Explicit batch assignments and held-out role guards for existing pipelines."""
import csv,hashlib,json,os,re
from contextlib import contextmanager
from pathlib import Path
from decision.conversations import _locked,_read,_write
from decision.data_preflight import scan,compare,text_open,META
ROLES={'train','validation','test','predict'}

@contextmanager
def session_registry(root,session_id):
    if not isinstance(session_id,str) or not re.fullmatch(r'[0-9a-f]{32}',session_id):
        raise ValueError('缺少有效会话ID，请刷新网页后重试')
    with _locked(root,'datasets_'+session_id) as lock_path:
        base=lock_path.parent/'chat_v2';folder=base/session_id
        if base.is_symlink() or folder.is_symlink():raise ValueError('会话目录不能是软链接')
        folder.mkdir(parents=True,exist_ok=True)
        path=folder/'datasets.json'
        if path.is_symlink():raise ValueError('标签文件不能是软链接')
        yield path

def rows(root,session_id=None):
    if session_id is None:return []
    with session_registry(root,session_id) as path:return _read(path)

def resolve_file(files,reference):
    matches=[e for e in files if e['id']==reference or e['name']==reference]
    if len(matches)!=1:
        from decision.input_clarification import InputSelectionRequired
        raise InputSelectionRequired('附件引用未唯一匹配当前会话文件：'+reference,'ambiguous' if matches else 'missing',reference=reference,candidates=[{'id':r['id'],'name':r['name']} for r in matches or files][:8])
    return matches[0]

from decision.input_clarification import InputSelectionRequired

class RegistrationAttachmentError(InputSelectionRequired):
    def __init__(self, message, kind):
        super().__init__(message)
        self.kind = kind


def registration_attachments(state, base, args):
    """Bind the shown attachments to IDs before approval or registration."""
    files = state.get('files', {})
    sid = state.get('_session_id')
    folder = Path(base).resolve()
    if sid:
        folder = folder / sid

    def resolve(value, label):
        from decision.input_clarification import resolve_attachment
        try:return resolve_attachment(state,base,value,label)
        except InputSelectionRequired as error:
            wrapped=RegistrationAttachmentError(str(error),error.kind)
            wrapped.reference=error.reference;wrapped.label=error.label;wrapped.candidates=error.candidates
            raise wrapped from error

    canonical = dict(args)
    if not canonical.get('genotype'):
        raise RegistrationAttachmentError('登记需要指定基因型附件', 'missing')
    for key, label in (('genotype', '基因型'), ('phenotype', '表型')):
        if canonical.get(key):
            canonical[key] = resolve(canonical[key], label)
    if 'weather_files' in canonical:
        canonical['weather_files'] = [resolve(value, '天气文件') for value in canonical['weather_files']]
    return canonical


def compile_manifest(path,files):
    with text_open(path) as stream:
        first=stream.readline();stream.seek(0);reader=csv.DictReader(stream,delimiter='\t' if '\t' in first else ',')
        if not {'batch','dataset_role','genotype','phenotype','train_batches'}.issubset(reader.fieldnames or []):raise ValueError('批次清单缺少batch/dataset_role/genotype/phenotype/train_batches列')
        if len(reader.fieldnames)!=len(set(reader.fieldnames)):raise ValueError('清单有重复列名')
        return _compile_rows(reader, files)


def _compile_rows(records, files, *, analysis_only=False):
    result=[];names=set()
    for line,row in enumerate(records,2):
        if line>101:raise ValueError('一次清单最多100个批次')
        if None in row or any(x is None for x in row.values()):raise ValueError('清单第'+str(line)+'行列数错误')
        row={k:v.strip() for k,v in row.items()};batch=row['batch'];role=row['dataset_role']
        if not re.fullmatch(r'[\w\u4e00-\u9fff-]{1,80}',batch) or len(batch.encode())>128 or batch in names:raise ValueError('批次名无效或重复：'+batch)
        names.add(batch)
        if role not in ROLES:raise ValueError('dataset_role须为train/validation/test/predict')
        parents=[s.strip() for s in row['train_batches'].split(';') if s.strip()]
        if len(parents)!=len(set(parents)) or batch in parents:raise ValueError('训练关联重复或指向自身')
        if role=='train' and parents:raise ValueError('train行的train_batches应为空')
        if role!='train' and not parents:raise ValueError('非训练行必须指定train_batches，多个候选以分号分隔')
        g=resolve_file(files,row['genotype']);gi=scan(g['path'])
        if gi['kind'] not in ('vcf','hapmap') or gi['duplicate_ids'] or gi['blank_ids'] or gi['whitespace_ids']:raise ValueError(batch+'基因型样本ID有重复、空值、首尾空白或格式错误')
        p=resolve_file(files,row['phenotype']) if row['phenotype'] else None;pi=None;pair=None
        column=row.get('id_column') or None;source_batch=row.get('phenotype_batch') or None
        if role in ('train','validation') and p is None and not (role == 'train' and analysis_only):raise ValueError(batch+'的'+role+'用途需要表型文件')
        if p:
            pi=scan(p['path'],column,source_batch)
            if pi.get('kind')!='phenotype':raise ValueError(batch+'无法确定表型样本ID列：'+pi.get('error','格式错误'))
            if pi.get('layout_proposal',{}).get('kind')!='long':raise ValueError(batch+'的地点/宽表需要先通过对话确认并规范化，不能直接按清单猜测')
            if len(pi['batches'])>1:raise ValueError(batch+'表型有多个来源batch，请指定phenotype_batch')
            if pi['blank_ids'] or pi['whitespace_ids'] or pi['duplicate_observation_keys']:raise ValueError(batch+'表型有空/首尾空白ID或重复观测键')
            pair=compare(gi,pi)
            if not pair['matched'] or pair['phenotype_only']:raise ValueError(batch+'表型样本无匹配或存在不在基因型中的ID；先修正核对报告，不自动丢弃')
        traits=[s.strip() for s in row.get('traits','').split(';') if s.strip()]
        if len(traits)!=len(set(traits)):raise ValueError(batch+'性状重复')
        if role in ('train', 'validation') and pi and traits and not set(traits).issubset(pi['trait_columns']):raise ValueError(batch+'指定性状不在含有效数值的表型列中')
        if role=='train' and pi is not None and not pi['trait_columns']:raise ValueError(batch+'训练表型没有有效数值性状')
        result.append({'batch':batch,'dataset_role':role,'genotype':g['id'],'genotype_name':g['name'],'genotype_sha256':g['sha256'],
            'phenotype':p['id'] if p else None,'phenotype_name':p['name'] if p else None,'phenotype_sha256':p['sha256'] if p else None,
            'train_batches':parents,'id_column':pi['id_column'] if pi else None,'phenotype_batch':source_batch,'traits':traits,
            'samples':gi['samples'],'sample_count':gi['unique_samples'],'pair':pair})
    if not result:raise ValueError('清单没有数据行')
    return result


def ensure_registration_label(root, state, base, args, existing):
    """Make a directly registered batch visible to this session and its tools."""
    sid = state.get('_session_id')
    name = args['batch']
    if not sid or name in existing:
        return args
    tags = rows(root, sid)
    if any(tag['batch'] == name for tag in tags):
        return args
    # Keep a newly registered physical batch inside this session's namespace.
    prefix = 's' + sid[:16] + '_'
    display = name.removeprefix(prefix)
    if not re.fullmatch(r'[\w-]{1,60}', display):
        raise ValueError('新批次名须为 1–60 位字母、数字、中文、下划线或连字符')
    files = state['files']
    entries = [
        {'id': key, 'name': files[key]['name'], 'sha256': files[key]['sha256'],
         'path': Path(base) / files[key]['relative']}
        for key in (args.get('genotype'), args.get('phenotype')) if key
    ]
    from decision.dataset_identity import reuse_aliases
    row = _compile_rows([{
        'batch': prefix + display, 'dataset_role': args['role'],
        'genotype': args['genotype'], 'phenotype': args.get('phenotype') or '',
        'train_batches': args.get('train_batch') or '',
        'traits': ';'.join(args.get('traits', [])),
    }], entries, analysis_only=args.get('analysis_only', False))[0]
    row['display_batch'] = display
    saved = apply(root, [row], sid)
    reuse_aliases(state, saved)
    state['dataset_plan'] = summary(rows(root, sid))
    return {**args, 'batch': saved['datasets'][0]['batch']}


def apply(root,new_rows,session_id=None):
    from decision.dataset_identity import same_source
    with session_registry(root,session_id) as path:
        current=_read(path);known={r['batch']:r for r in current};combined=dict(known);accepted=[];reused=[]
        for row in new_rows:
            if row['batch'] in known and row!=known[row['batch']]:raise ValueError('批次用途或来源已定义，不自动覆盖：'+row['batch']+'；请用新的明确批次名')
            matches=[r for r in combined.values() if r['batch']!=row['batch'] and same_source(r,row)]
            if matches:
                if len(matches)!=1:raise ValueError('同一来源存在多个标签，请先说“检查并修复登记状态”')
                old=matches[0]
                if set(old.get('traits',[]))!=set(row.get('traits',[])):raise ValueError('这份数据已经标注为'+old.get('display_batch',old['batch'])+'；新增分析性状请沿用该批次说明，不重复创建同来源标签')
                reused.append({'requested':row['batch'],'requested_name':row.get('display_batch'),
                               'batch':old['batch'],'display_batch':old.get('display_batch',old['batch'])})
                accepted.append(old);continue
            combined[row['batch']]=row;accepted.append(row)
        aliases={r['requested']:r['batch'] for r in reused}
        for name,row in list(combined.items()):
            if any(p in aliases for p in row['train_batches']):
                combined[name]={**row,'train_batches':list(dict.fromkeys(aliases.get(p,p) for p in row['train_batches']))}
        accepted=[combined[r['batch']] for r in accepted]
        for row in combined.values():
            for parent in row['train_batches']:
                if parent not in combined or combined[parent]['dataset_role']!='train':raise ValueError('训练关联不存在或不是train：'+parent+'；先将训练行纳入清单')
        # Disjointness is required only across a held-out/prediction batch and
        # its declared training candidates. Different sites or unrelated
        # experiments may intentionally share IDs; never silently rename them.
        for row in combined.values():
            for parent in row['train_batches']:
                shared=set(row['samples'])&set(combined[parent]['samples'])
                if shared:raise ValueError(row['batch']+'与关联训练批次'+parent+'重叠'+str(len(shared))+'个样本；不能默认为独立验证/测试/新材料预测。请核对划分目的')
        defined=list(combined.values())
        for i,a in enumerate(defined):
            for b in defined[i+1:]:
                if {a['dataset_role'],b['dataset_role']}=={'validation','test'} and set(a['train_batches'])&set(b['train_batches']):
                    shared=set(a['samples'])&set(b['samples'])
                    if shared:raise ValueError('关联同一训练任务的验证集与测试集重叠'+str(len(shared))+'个样本，不能视为独立划分')
        _write(path,list(combined.values()))
    return {**summary(accepted),'reused_batches':reused}

def summary(data):
    return {'datasets':[{k:v for k,v in r.items() if k not in ('samples','pair','genotype_sha256','phenotype_sha256')} for r in data],
            'note':'标签仅属于当前会话，新会话从空标签开始。已保存文件—批次—用途关系，尚未登记到科学流水线、训练或提交分析。每次分析仍选一个训练批次；validation/test标签登记时隔离，不用于训练或模型选择。'}

def render(data):
    lines=['## 本会话批次与用途标签','','| 批次 | 用途 | 基因型 | 表型 | 样本数 | 关联训练 |','|---|---|---|---|---:|---|']
    for r in data['datasets']:lines.append('| '+' | '.join(str((r.get('display_batch',r.get('batch'))+'（'+r['batch']+'）') if k=='batch' and r.get('display_batch') else r.get(k) or '—').replace('|','\\|') for k in ('batch','dataset_role','genotype_name','phenotype_name','sample_count'))+' | '+'; '.join(r['train_batches'])+' |')
    return '\n'.join(lines+['',data['note'],'','验证集：方法开发时评估；测试集：最终保留评估；predict：待预测材料。多个训练关联表示待选关系，不能解释为已完成联合训练。'])

def guard_register(root,state,base,args):
    data=rows(root,state.get('_session_id'));item=next((r for r in data if r['batch']==args.get('batch')),None)
    if item is None:
        fingerprint=state.get('files',{}).get(args.get('genotype'),{}).get('sha256')
        if args.get('role')=='train' and any(r['dataset_role']!='train' and r['genotype_sha256']==fingerprint for r in data):raise ValueError('该基因型已标记为验证/测试/待预测用途，不允许改名后作为训练')
        return dict(args)
    expected='train' if item['dataset_role']=='train' else 'predict'
    if args.get('role') not in (expected,item['dataset_role']):raise ValueError('登记角色与已保存批次用途冲突')
    files=state.get('files',{});args=dict(args)
    # Resolve by verified content fingerprint across conversations, never by an arbitrary path.
    def find_sha(sha):
        matches=[key for key,value in files.items() if value.get('sha256')==sha]
        if not matches:raise ValueError('请在当前会话上传该批次清单指定的源文件')
        return matches[0]
    gid=find_sha(item['genotype_sha256'])
    if args.get('genotype') not in (None,gid) and files.get(args.get('genotype'),{}).get('sha256')!=item['genotype_sha256']:raise ValueError('基因型文件与批次清单冲突')
    args['genotype']=gid;args['role']=expected
    if expected=='predict' and args.get('train_batch') not in item['train_batches']:raise ValueError('请从清单关联训练批次中明确选择一个：'+str(item['train_batches']))
    if item['traits'] and (expected=='train' or item['phenotype_sha256']):
        if args.get('traits') and args['traits']!=item['traits']:raise ValueError('性状与批次清单冲突')
        args['traits']=item['traits']
    if item['phenotype_sha256']:
        pid=find_sha(item['phenotype_sha256']);source=(Path(base)/files[pid]['relative']).resolve()
        if not source.is_relative_to(Path(base).resolve()) or not source.is_file():raise ValueError('表型附件越界')
        if args.get('phenotype') and files.get(args['phenotype'],{}).get('sha256')!=item['phenotype_sha256']:raise ValueError('表型文件与批次清单冲突')
        key=hashlib.sha256(json.dumps(item,sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
        session_folder=Path(files[pid]['relative']).parts[0]
        target=Path(base)/session_folder/'prepared'/key/'phenotype.tsv';target.parent.mkdir(parents=True,exist_ok=True)
        from decision.phenotype_io import table_reader,canonical
        with table_reader(source) as (headers,records,reader_info),target.open('w',encoding='utf8',newline='') as out:
            aliases=canonical(headers);rename={v:k for k,v in aliases.items()};rename[item['id_column']]='offspring_id'
            columns=[rename.get(c,c) for c in headers]
            if len(columns)!=len(set(columns)):raise ValueError('字段映射会产生重复列，请明确样本ID/地点列')
            writer=csv.DictWriter(out,fieldnames=columns,delimiter='\t');writer.writeheader()
            for raw in records:
                row={rename.get(k,k):v for k,v in raw.items()}
                if item['phenotype_batch'] is not None and row.get('batch')!=item['phenotype_batch']:continue
                if item['dataset_role'] in ('validation','test'):row={k:(v if k in META else 'NA') for k,v in row.items()}
                writer.writerow(row)
        prepared='prepared_'+key;files[prepared]={'name':item['batch']+'_prepared.tsv','relative':str(target.relative_to(base)), 'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),'derived':True};args['phenotype']=prepared
    elif args.get('phenotype'):raise ValueError('清单未为该批次指定表型，不能临时混入其他表型')
    return args

def guard_analyze(root,args,session_id=None):
    data={r['batch']:r for r in rows(root,session_id)};train=args.get('train');pred=args.get('predictions') or []
    if not isinstance(train,str) or ';' in train or ',' in train:raise ValueError('当前流水线每次只支持一个训练批次；请分别运行，不能自动合并多个训练集')
    if train in data and data[train]['dataset_role']!='train':raise ValueError('验证/测试/待预测批次不能作为训练集')
    for name in pred:
        if name in data and train not in data[name]['train_batches']:raise ValueError('预测批次关联训练不匹配：'+name)
    return {'datasets':[{k:data[n][k] for k in ('batch','dataset_role','train_batches')} for n in [train,*pred] if n in data],
            'heldout_note':'validation/test实测性状已在登记副本中屏蔽；原标签附件保留。当前补丁不自动执行独立标签解封评分，也不使用它们选模。'}
