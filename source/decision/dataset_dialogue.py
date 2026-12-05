"""Session-local dataset tagging by questions, with deterministic validation."""
import csv,io,json,re,uuid
from pathlib import Path
from decision.data_preflight import scan,audit_entries,report
from decision.dataset_manifest import rows,apply,compile_manifest,render,summary
from decision.conversations import _locked,_read,_write,fresh_record

ROLE_WORDS={'train':['训练','train'],'validation':['验证','validation','valid'],'test':['测试','test'],'predict':['待预测','想要预测','用于预测','预测集','候选','predict']}

def fresh_session(root):
    with _locked(root,'chat_v2') as path:
        row=fresh_record();ident=row['id']
        _write(path,[row]+_read(path))
        return ident

def entries(state,base):
    from decision.chat_runtime import safe_file
    return [dict(id=k,name=v['name'],path=safe_file(base,v['relative']),sha256=v['sha256'],origin=v.get('origin',v['name'])) for k,v in state.get('files',{}).items() if not v.get('derived')]

def lookup(value,choices):
    value=str(value).strip().strip('`"“”。.!！')
    number=re.fullmatch(r'(?:第)?([一二三四五六七八九十]|\d+)(?:个|号)?',value)
    if number:
        token=number[1];index=int(token) if token.isdigit() else '一二三四五六七八九十'.index(token)+1
        if 1<=index<=len(choices):return choices[index-1]
    matches=[r for r in choices if value in (r['id'],r['name'],r.get('origin')) or r['id'] in value or (r['name'] in value and sum(c['name']==r['name'] for c in choices)==1)]
    if len(matches)==1:return matches[0]
    count=re.search(r'(\d+)\s*(?:个)?\s*(?:样本|材料)',value)
    if count:
        candidates=[r for r in choices if r.get('sample_count')==int(count[1])]
        if len(candidates)==1:return candidates[0]
    raise ValueError('仍有多个候选，请用“350个样本的那个”、序号或短附件ID区分；同名文件不按名字猜测')

def role(value):
    value=value.lower().strip()
    for token,words in ROLE_WORDS.items():
        if value in words:return token
    # Match role words only; a sentence mentioning two roles needs clarification.
    matches=[token for token,words in ROLE_WORDS.items() if any(w in value for w in words)]
    if len(matches)==1:return matches[0]
    raise ValueError('请明确选择：训练、验证、测试、待预测')

def available(state,base):
    result=[]
    for e in entries(state,base):
        try:
            draft=state.get('label_dialogue') or {};info=scan(e['path'],draft.get('id_columns',{}).get(e['id']))
            if draft.get('site_columns',{}).get(e['id']):
                from decision.phenotype_io import describe
                info=describe(e['path'],draft.get('id_columns',{}).get(e['id']),site_column=draft['site_columns'][e['id']])
        except (ValueError,OSError,UnicodeError) as error:info={'kind':'unreadable','error':str(error)}
        result.append({**e,'info':info,'kind':info.get('kind'),'sample_count':info.get('unique_samples'),'origin':state['files'][e['id']].get('origin',e['name'])})
    return result

def infer_pairs(items):
    gs=[e for e in items if e['kind'] in ('vcf','hapmap')];ps=[e for e in items if e['kind']=='phenotype']
    out={g['id']:[] for g in gs}
    for p in ps:
        sample=set(p['info']['samples'])
        matches=[g for g in gs if sample and sample<=set(g['info']['samples'])]
        if len(matches)==1:out[matches[0]['id']].append(p['id'])
    return out

def describe_group(g,ps):
    sites=set();rows_count=0
    for p in ps:
        sites.update(x for x in p['info'].get('sites',{}) if x);rows_count+=p['info'].get('row_count',0)
    return '**'+g['name']+' · '+str(g['sample_count'])+'个唯一样本**（附件ID `'+g['id']+'`），配对 '+str(len(ps))+' 个表型文件、'+str(rows_count)+' 行记录'+('、'+str(len(sites))+'个地点：'+', '.join(sorted(sites)) if sites else '')+'。'

def next_question(root,state,base):
    from decision.phenotype_io import normalize
    draft=state['label_dialogue'];items=available(state,base);gs=[e for e in items if e['kind'] in ('vcf','hapmap')];ps=[e for e in items if e['kind'] in ('phenotype','table')]
    weather_ids={e['id'] for e in items if e['kind']=='weather'}
    # Recover old drafts that accidentally selected weather as a phenotype.
    previous=draft.get('phenotypes',[]) or ([draft['phenotype']] if draft.get('phenotype') else [])
    if weather_ids&set(previous) or draft.get('pending_file') in weather_ids:
        remaining=[x for x in previous if x not in weather_ids]
        draft.pop('phenotype',None);draft.pop('phenotypes',None)
        if remaining:draft['phenotypes']=remaining
        for key in ('normalized','normalized_info','pending_file'):draft.pop(key,None)
        for key in ('id_columns','site_columns','sites','layouts'):
            if isinstance(draft.get(key),dict):draft[key]={k:v for k,v in draft[key].items() if k not in weather_ids}
        state['weather_classification_note']='天气附件已按内容识别，已从表型候选移出；天气无需样本ID，原文件保留。'
    if not gs:draft['step']='waiting_upload';return '请上传VCF/HapMap，可同时上传CSV/TSV/XLSX表型或含地点子目录的ZIP。收到后我会在聊天中继续。'
    if draft.get('genotype') not in [g['id'] for g in gs]:
        known={r['genotype_sha256'] for r in rows(root,state['_session_id'])};fresh=[g for g in gs if g['sha256'] not in known]
        pairs=infer_pairs(items)
        # Unique ID-based pairings establish candidates, never biological roles.
        automatic=sorted([g for g in fresh if pairs[g['id']]],key=lambda e:state.get('dataset_role_hints',{}).get(e['id'])!='train')
        if automatic or len(fresh)==1:
            g=(automatic or fresh)[0];draft['genotype']=g['id']
        elif len(gs)==1:draft['genotype']=gs[0]['id']
        else:
            draft['step']='genotype';return '有多个不能唯一配对的基因型，请选一组（可回复“350个样本的那个”）：\n\n'+'\n'.join(str(i+1)+'. '+g['origin']+' · '+str(g['sample_count'])+'样本 · ID `'+g['id']+'`' for i,g in enumerate(gs))
    g=next(g for g in gs if g['id']==draft['genotype'])
    if draft.get('phenotype') and 'phenotypes' not in draft:draft['phenotypes']=[draft['phenotype']]
    if 'phenotypes' not in draft:
        matches=infer_pairs(items).get(g['id'],[])
        if matches:draft['phenotypes']=matches
        elif state.get('dataset_role_hints',{}).get(g['id']) in ('predict','test') and re.search(r'无表型|没有表型|只有基因型',draft.get('user_description','')):
            draft['phenotypes']=[]
        else:
            draft['step']='phenotype';return '为'+g['name']+'（'+str(g['sample_count'])+'样本）选择表型，可回复多个序号如“1,2”，或“无表型”：\n\n'+'\n'.join(str(i+1)+'. '+p['origin']+' · '+str(p['sample_count'] or '待指定ID列')+'样本 · ID `'+p['id']+'`' for i,p in enumerate(ps))
    selected=[p for p in ps if p['id'] in draft['phenotypes']]
    if len(selected)!=len(draft['phenotypes']):raise ValueError('已选表型缺失或不可读取，请重新选择表型')
    for p in selected:
        if p['info'].get('error'):
            draft.update(step='id_column',pending_file=p['id']);return '文件'+p['origin']+'的样本ID列不明确，请回复准确列名；已选配对保留。'
        if len(p['info'].get('batches',{}))>1 and p['id'] not in draft.get('source_batches',{}):
            draft.update(step='source_batch',pending_file=p['id']);return '文件'+p['origin']+'有多个来源batch，请选一个原始值：'+str(list(p['info']['batches']))
        if p['info'].get('possible_missing_codes') and p['id'] not in draft.get('missing_codes',{}):
            draft.update(step='missing_codes',pending_file=p['id']);return '文件'+p['origin']+'检测到可能的缺失码：'+str(p['info']['possible_missing_codes'])+'。这些值是否代表缺失？回复“作为缺失码”或“保留数值”；未确认前不替换。'
        layout=draft.get('layouts',{}).get(p['id']) or p['info']['layout_proposal']
        if layout['kind']=='wide_sites' and not layout.get('confirmed'):
            draft.update(step='layout',pending_file=p['id'])
            unmapped=set(p['info']['trait_columns'])-set(layout['mapping'])
            extra=('\n\n未映射数值列：'+str(sorted(unmapped))+'；需要明确处理。如果确定不用，回复“确认地点映射并排除未映射列”。') if unmapped else ''
            return '检测到地点编码在列名中。请确认以下候选映射，回复“确认地点映射”，或“先不转换”：\n\n'+ '\n'.join('- '+k+' → 地点 '+v['site']+'，性状 '+v['trait'] for k,v in layout['mapping'].items())+'\n\n确认前不拆分、不覆盖原表。'+extra
        if layout['kind']=='site_missing' and p['id'] not in draft.get('sites',{}):
            origin=Path(p['origin']).parent.name
            draft.update(step='site',pending_file=p['id']);return '文件'+p['origin']+'没有明确地点列。它属于哪个地点？请给出实际编码，如PuC；目录名'+repr(origin)+'只能作线索，不自动当作地点事实。若地点在列名中，请先说明“列名前缀是地点”或“列名后缀是地点”。'
    if selected and not draft.get('normalized'):
        signature=__import__('hashlib').sha256(json.dumps({'genotype':g['sha256'],'phenotypes':[p['sha256'] for p in selected],'sites':draft.get('sites',{}),'layouts':draft.get('layouts',{}),'id_columns':draft.get('id_columns',{}),'source_batches':draft.get('source_batches',{}),'merge_mode':draft.get('merge_mode','rows'),'site_columns':draft.get('site_columns',{}),'missing_codes':draft.get('missing_codes',{})},sort_keys=True,ensure_ascii=False).encode()).hexdigest()[:24]
        folder=Path(base)/state['_session_id']/'normalized'/signature;target=folder/'phenotype.tsv'
        sources=[dict(path=p['path'],name=p['origin'],id_column=draft.get('id_columns',{}).get(p['id']),phenotype_batch=draft.get('source_batches',{}).get(p['id']),site=draft.get('sites',{}).get(p['id']),site_column=draft.get('site_columns',{}).get(p['id']),missing_codes=draft.get('missing_codes',{}).get(p['id'],[]),layout=draft.get('layouts',{}).get(p['id'])) for p in selected]
        try:info=normalize(sources,target,merge_mode=draft.get('merge_mode','rows'))
        except ValueError as error:
            if '重复batch/地点/样本' in str(error):
                draft['step']='merge_mode';return str(error)+'。这些文件是同一地点的不同性状列，还是重复测量？若确为分列文件，回复“按列合并”；若是重复测量，我不会自动平均，请提供重复编号或先确定汇总方法。'
            raise
        sha=__import__('hashlib').sha256(target.read_bytes()).hexdigest();key='normalized_'+sha[:24]
        state['files'][key]=dict(name='normalized_'+g['name']+'.tsv',relative=str(target.relative_to(base)),sha256=sha,derived=True,origin='对话确认后的表型副本')
        draft['normalized']=key;draft['normalized_info']={k:v for k,v in info.items() if k!='samples'}
    preview=describe_group(g,selected)
    if not draft.get('dataset_role'):
        hint=state.get('dataset_role_hints',{}).get(g['id'])
        if hint:draft['dataset_role']=hint
        else:
            draft['step']='role';return '已按原始样本ID找到唯一配对候选：'+preview+'\n\n这组用于训练、验证、测试，还是待预测？直接回复“这组是训练集”即可。可以先完成这一批，之后再上传其他批次。配对若不对，可说“重新选择表型”。'
    if not draft.get('display_batch'):draft['display_batch']=draft['dataset_role']+'_'+str(g['sample_count'])+'_'+str(len(rows(root,state['_session_id']))+1)
    if draft['dataset_role']!='train' and not draft.get('train_batches'):
        parents=[r for r in rows(root,state['_session_id']) if r['dataset_role']=='train']
        if len(parents)==1:draft['train_batches']=[parents[0]['batch']]
        else:
            draft['step']='parent';return '这批数据关联哪个训练批次？'+('\n\n'+'\n'.join(str(i+1)+'. '+r.get('display_batch',r['batch']) for i,r in enumerate(parents)) if parents else '当前没有训练标签，请先暂停标注，标注训练材料后继续。')
    if not draft.get('traits') and draft['dataset_role']!='train' and not selected and len(draft.get('train_batches',[]))==1:
        training=next((r for r in rows(root,state['_session_id']) if r['batch']==draft['train_batches'][0]),None)
        if training:draft['traits']=list(training['traits'])
    if not draft.get('traits'):
        draft['step']='traits';names=list(draft.get('normalized_info',{}).get('trait_columns',{}))
        return preview+'\n\n用途已记为 **'+draft['dataset_role']+'**，批次名 **'+draft['display_batch']+'**。目标性状是哪几列？直接回复列名，多列用逗号分隔。\n\n候选：'+', '.join(names)+'\n\n想先了解模型可直接提问，不会丢失标注进度。'
    es=entries(state,base)
    if draft.get('normalized'):
        key=draft['normalized'];v=state['files'][key];es.append(dict(id=key,name=v['name'],path=Path(base)/v['relative'],sha256=v['sha256']))
    folder=Path(base)/state['_session_id'];path=folder/'label_draft.csv';folder.mkdir(parents=True,exist_ok=True)
    prefix = 's' + state['_session_id'][:16] + '_'
    name = draft['display_batch']
    if name.startswith(prefix):
        raise ValueError('请用批次显示名标注新数据。已存在的内部批次编号可直接用于查询和分析。')
    physical = prefix + name
    with path.open('w',encoding='utf8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=['batch','dataset_role','genotype','phenotype','train_batches','traits']);writer.writeheader();writer.writerow(dict(batch=physical,dataset_role=draft['dataset_role'],genotype=g['id'],phenotype=draft.get('normalized',''),train_batches=';'.join(draft.get('train_batches',[])),traits=';'.join(draft['traits'])))
    compiled=compile_manifest(path,es);compiled[0].update(display_batch=draft['display_batch'],source_phenotypes=[p['id'] for p in selected])
    result=apply(root,compiled,state['_session_id'])
    from decision.dataset_identity import reuse_aliases
    reuse_aliases(state,result)
    state['dataset_plan']=summary(rows(root,state['_session_id']));state.pop('label_dialogue',None)
    reused='\n\n同一份数据已有标签，已复用 '+', '.join(r['display_batch'] for r in result.get('reused_batches',[]))+'，未增加重复批次。' if result.get('reused_batches') else ''
    return render(result)+reused+'\n\n标签已保存；原文件保留，尚未启动计算。还有其他文件可说“继续标注下一批”。'

def remember_roles(state,items,question):
    raw=[(int(m[1]),m[2]) for m in re.finditer(r'(\d+)\s*(?:个)?\s*(?:样本|材料)?[^，,。；;]{0,8}?(训练|验证|测试|待预测)',question)]
    raw += [(int(m[2]),m[1]) for m in re.finditer(r'(训练|验证|测试|待预测)[^，,。；;\d]{0,8}(\d+)\s*(?:个)?(?:样本|材料)?',question)]
    hints={}
    for count,word in raw:
        choices=[e for e in items if e['kind'] in ('vcf','hapmap') and e['sample_count']==count]
        if len(choices)==1:hints.setdefault(choices[0]['id'],set()).add(role(word))
    if any(len(v)>1 for v in hints.values()):raise ValueError('同一组样本被赋予多个用途，请澄清训练/验证/测试划分')
    for key,values in hints.items():state.setdefault('dataset_role_hints',{})[key]=next(iter(values))
    return bool(hints)

def converse(root,state,base,question,start=False):
    if start:state['label_dialogue']={};state.pop('label_dialogue_paused',None)
    draft=state.setdefault('label_dialogue',{});q=question.strip().rstrip('。.!！')
    if q in ('继续标注','恢复标注'):
        state.pop('label_dialogue_paused',None);return next_question(root,state,base)
    if q in ('取消标注','退出标注'):state.pop('label_dialogue',None);return '已退出标注；已保存标签保留，未完成草稿取消。'
    if q in ('暂停标注','先暂停标注'):state['label_dialogue_paused']=True;return '标注已暂停，进度保留；可正常提问，之后说“继续标注”恢复。'
    if q in ('重新选择表型','配对不对'):
        for key in ('phenotype','phenotypes','normalized','normalized_info','traits','layouts','sites'):draft.pop(key,None)
        draft['phenotypes']=[];draft['step']='phenotype'
        items=available(state,base);return '请回复表型文件完整名、短ID或序号；多个文件用逗号分隔：\n\n'+'\n'.join(str(i+1)+'. '+e['origin'] for i,e in enumerate([r for r in items if r['kind'] in ('phenotype','table')]))
    named=re.fullmatch(r'(?:批次叫|批次名是|批次名为|命名为)\s*[:：]?\s*([\w\u4e00-\u9fff-]{1,60})',q)
    if named:
        if len(named[1].encode())>100:raise ValueError('批次名称过长')
        draft['display_batch']=named[1];return next_question(root,state,base)
    items=available(state,base);remembered=remember_roles(state,items,q)
    draft['user_description']=draft.get('user_description','')+' '+q
    if re.search(r'(现在|本次|刚|新).*(?:提交|上传)|(?:提交|上传).*(?:这|预测)',q):
        latest=state.get('upload_groups',[])[-1:] 
        keys=set(latest[0].get('files',[])) if latest else set()
        fresh_genotypes=[e for e in items if e['id'] in keys and e['kind'] in ('vcf','hapmap')]
        if len(fresh_genotypes)==1:
            try:newrole=role(q)
            except ValueError:newrole=None
            if newrole:
                state.setdefault('dataset_role_hints',{})[fresh_genotypes[0]['id']]=newrole
                if draft.get('genotype')!=fresh_genotypes[0]['id'] and draft.get('step')=='role':
                    return '已记住新上传的 '+str(fresh_genotypes[0]['sample_count'])+' 个材料用于 '+newrole+'。前一批尚未确认用途，请回复“前一批是训练集”；保存这一批后可以说“继续标注下一批”。'
    if not start and draft.get('step'):
        step=draft['step']
        if step=='genotype':draft['genotype']=lookup(q,[e for e in items if e['kind'] in ('vcf','hapmap')])['id']
        elif step=='phenotype':
            if re.search(r'无表型|没有表型|只有基因型',q) or q=='无':draft['phenotypes']=[]
            else:
                choices=[e for e in items if e['kind'] in ('phenotype','table')];parts=re.split(r'[,，;；]+',q)
                draft['phenotypes']=[lookup(part,choices)['id'] for part in parts]
        elif step=='role':
            hint=state.get('dataset_role_hints',{}).get(draft.get('genotype'))
            if remembered and not hint:
                g=next(e for e in items if e['id']==draft.get('genotype'))
                raise ValueError('当前正在标注 '+str(g['sample_count'])+' 个样本，你给出的数量未匹配这一批。请回复“这组是训练集”，或按真实样本数说明用途')
            draft['dataset_role']=hint or role(q)
            if not draft['dataset_role']:draft['dataset_role']=role(q)
            if draft['dataset_role'] in ('train','validation') and not draft.get('phenotypes'):draft.pop('dataset_role',None);raise ValueError('训练/验证用途需要表型，当前没有表型；请上传并重新选择表型')
        elif step=='batch':draft['display_batch']=q
        elif step=='parent':draft['train_batches']=[lookup(q,[dict(id=r['batch'],name=r.get('display_batch',r['batch'])) for r in rows(root,state['_session_id']) if r['dataset_role']=='train'])['id']]
        elif step=='traits':
            value=re.sub(r'^(?:目标性状是|目标性状为|性状是|性状用|选择性状|预测性状是)\s*[:：]?\s*','',q);draft['traits']=[s for s in re.split(r'[,，;；、和\s]+',value) if s]
        elif step=='id_column':draft.setdefault('id_columns',{})[draft['pending_file']]=q
        elif step=='source_batch':draft.setdefault('source_batches',{})[draft['pending_file']]=q
        elif step=='layout':
            if q in ('先不转换','取消转换'):state['label_dialogue_paused']=True;return '已暂停转换与标注，原表不变。说明实际列名规则后可继续。'
            if q not in ('确认地点映射','确认','是','确认地点映射并排除未映射列'):raise ValueError('请确认候选地点映射，或先不转换；不能靠猜测重排表型')
            p=next(e for e in items if e['id']==draft['pending_file']);candidate=draft.get('layouts',{}).get(p['id']) or p['info']['layout_proposal']
            unmapped=set(p['info']['trait_columns'])-set(candidate['mapping'])
            if unmapped and q!='确认地点映射并排除未映射列':raise ValueError('仍有未映射数值列：'+str(sorted(unmapped))+'；请说明是否明确排除，不自动丢弃')
            draft.setdefault('layouts',{})[p['id']]={**candidate,'confirmed':True,'excluded_columns':sorted(unmapped)}
        elif step=='missing_codes':
            if q not in ('作为缺失码','保留数值'):raise ValueError('请明确是否将提示值作为缺失码，不会按经验猜测')
            p=next(e for e in items if e['id']==draft['pending_file']);draft.setdefault('missing_codes',{})[p['id']]=list(p['info']['possible_missing_codes']) if q=='作为缺失码' else []
        elif step=='site':
            named_column=re.fullmatch(r'(?:地点列是|地点列为|地点字段是)\s*[:：]?\s*(.+)',q)
            if named_column:
                draft.setdefault('site_columns',{})[draft['pending_file']]=named_column[1];return next_question(root,state,base)
            if q in ('列名前缀是地点','列名后缀是地点'):
                selected=next(e for e in items if e['id']==draft['pending_file']);mapping={}
                for name in selected['info']['trait_columns']:
                    parts=re.split(r'[_.]',name)
                    if len(parts)<2:raise ValueError('列'+name+'不能按此规则拆分，请给出具体列名与地点含义')
                    site,trait=(parts[0],'_'.join(parts[1:])) if q=='列名前缀是地点' else (parts[-1],'_'.join(parts[:-1]))
                    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',trait):raise ValueError('性状列名拆分后无效：'+trait)
                    mapping[name]={'site':site,'trait':trait}
                draft.setdefault('layouts',{})[selected['id']]={'kind':'wide_sites','mapping':mapping,'confirmed':False}
                return next_question(root,state,base)
            if not re.fullmatch(r'[A-Za-z0-9_-]+',q):raise ValueError('地点请给明确编码；如果地点在列名中，请提供列名规则，不能自动当成单地点')
            draft.setdefault('sites',{})[draft['pending_file']]=q
        elif step=='merge_mode':
            if q!='按列合并':raise ValueError('不自动处理重复测量；请先明确重复编号/汇总方法，或确认按列合并')
            draft['merge_mode']='columns'
    try:return next_question(root,state,base)
    except ValueError as error:
        if '指定性状' in str(error) or '性状' in str(error):draft.pop('traits',None);draft['step']='traits'
        return '尚未保存：'+str(error)+'。已有配对和用途保留；可纠正字段、重新选择表型，或暂停后继续提问。'

def resolve_alias(root,state,value):
    if not isinstance(value,str):return value
    tags = rows(root, state.get('_session_id'))
    exact = {row['batch'] for row in tags}
    aliases=state.get('batch_aliases',{});seen=set()
    while value not in exact and value in aliases and value not in seen:
        seen.add(value);value=aliases[value]
    if value in exact:
        return value
    choices=[r for r in tags if value == r.get('display_batch')]
    if len(choices)>1:raise ValueError('批次名称不唯一，请使用内部批次名')
    return choices[0]['batch'] if choices else value

def migrate_v6(root,state):
    """Import only v6 rows explicitly saved by this very conversation."""
    sid=state.get('_session_id')
    if not sid or state.get('_v7_labels_ready'):return
    if not rows(root,sid):
        batches={r['batch'] for r in state.get('dataset_plan',{}).get('datasets',[])}
        fingerprints={v.get('sha256') for v in state.get('files',{}).values()}
        if batches:
            with _locked(root,'dataset_registry') as path:old=_read(path)
            selected=[r for r in old if r['batch'] in batches and r['genotype_sha256'] in fingerprints]
            # Bring only prerequisites whose source files are also present in
            # this conversation. Never copy the whole former global registry.
            selected_names={r['batch'] for r in selected}
            while True:
                required={name for r in selected for name in r['train_batches']}-selected_names
                extra=[r for r in old if r['batch'] in required and r['genotype_sha256'] in fingerprints]
                if not extra:break
                selected+=extra;selected_names.update(r['batch'] for r in extra)
            if selected:
                try:apply(root,selected,sid)
                except ValueError:state['label_migration_notice']='旧清单关联不完整，请在本会话重新标注；未导入其他会话标签。'
    state['_v7_labels_ready']=True


def save_explicit(root,state,base,args):
    """LLM-provided tagging is validated identically; no arbitrary file paths."""
    es=entries(state,base)
    draft=dict(args)
    if not isinstance(draft.get('traits'),list) or not isinstance(draft.get('train_batches',[]),list):raise ValueError('性状与训练关联须为数组')
    g=lookup(draft.get('genotype',''),es);p=lookup(draft['phenotype'],es) if draft.get('phenotype') else None
    value=str(draft.get('batch','')).strip()
    if not re.fullmatch(r'[\w\u4e00-\u9fff-]{1,60}',value) or len(value.encode())>100:raise ValueError('请明确有效批次名')
    sid = state.get('_session_id')
    if sid and value.startswith('s' + sid[:16] + '_'):
        raise ValueError('内部批次编号用于读取已有批次，新标签请使用明确的显示名。')
    draft.update(genotype=g['id'],phenotypes=[p['id']] if p else [],display_batch=value,dataset_role=role(str(draft.get('dataset_role',''))))
    draft['train_batches']=[resolve_alias(root,state,x) for x in draft.get('train_batches',[])]
    # Missing fields are asked through the same wizard, rather than guessed.
    state['label_dialogue']=draft
    return next_question(root,state,base)


def interruption(question):
    q=question.strip()
    return bool(re.search(r'^(?:请|先|请先)?\s*(?:查看|列出|显示|解释|介绍|核对|检查|暂停|取消|退出|为什么|什么是|如何|怎么)|有哪些|有什么条件|适合.*模型|不要启动计算',q) or (q.endswith(('?','？')) and re.search(r'什么|哪些|如何|是否',q))) and q not in ('取消标注','退出标注','暂停标注','先暂停标注')

def method_explanation(state):
    report=state.get('data_preflight',{});groups=[str(f.get('unique_samples'))+'样本的'+f['name'] for f in report.get('files',[]) if f.get('kind') in ('vcf','hapmap')]
    return ('以下是方法说明，**本次没有启动分析**。'+('当前核对报告包含：'+ '、'.join(groups)+'。' if groups else '')+
      '\n\n- 仅有基因型和表型时，可先考虑已接入的 **G、RKHS、DOM**。G为加性遗传核，RKHS使用基因型距离核，DOM加入显性核；优劣须在训练数据的同一划分下比较。'+
      '\n- **GE / GXE** 还需要可用的环境特征、天气/时间地点信息与相应设计。多个地点有表型记录，不等于已提供环境特征，也不能直接声称做过留环境验证。'+
      '\n- **GP / FULL** 优先复用原工作台已配置的同版本SNP先验，不因缺天气单独禁用GP；GD/FULL还受密度辅助表型等条件约束，不能把350和320的样本数当成模型选择依据。'+
      '\n- 计算后端是R/BGLR或Python的kernel_ridge；后者不能称为BGLR或REML-GBLUP。'+
      '\n- 验证/测试用途及标签隔离必须明确。当前标签补丁没有增加独立测试标签解封评分，不能提前给出测试精度。'+
      '\n\n标注进度保留。可继续回答刚才的标注问题，或说“继续标注”。')
