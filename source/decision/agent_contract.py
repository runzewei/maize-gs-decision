"""Typed request scope and receipt coverage, independent of model prose."""
import re

MODELS=('G','GE','GXE','RKHS','GD','GP','DOM','FULL')
FIELDS=('train','predictions','traits','models','workflow_scope','batches','updates','requested_stages','excluded_stages','resolved_stages','deliverables','data_names')

def aliases(catalog):
    result={}
    for row in catalog:
        if isinstance(row,dict) and isinstance(row.get('batch'),str):
            result[row['batch']]=row['batch']
            result[row.get('display_batch',row['batch'])]=row['batch']
            for name in row.get('aliases',[]):result[name]=row['batch']
    # A display name or obsolete alias cannot shadow an exact internal ID.
    result.update({row['batch']: row['batch'] for row in catalog if isinstance(row, dict) and isinstance(row.get('batch'), str)})
    return result

def canonical(value,catalog):
    names=aliases(catalog);out={k:v for k,v in value.items() if k in FIELDS}
    if 'train' in out:out['train']=names.get(out['train'],out['train'])
    for key in ('predictions','batches'):
        if key in out:out[key]=list(dict.fromkeys(names.get(n,n) for n in out[key]))
    for key in ('traits','models'):
        if key in out:out[key]=list(dict.fromkeys(out[key]))
    if 'updates' in out:out['updates']=[{**r,'batch':names.get(r['batch'],r['batch'])} for r in out['updates']]
    return out

def infer(question,catalog=()):
    """Coverage guard, not a router; leave ambiguous auxiliary clauses to LLM."""
    from decision.task_scope import infer as stage_scope, complete_requested
    out=stage_scope(question);parts=re.split(r'[。；;\n]',question)
    target_parts=[p for p in parts if not re.search(r'辅助|低密度|auxiliary',p,re.I)]
    codes=list(dict.fromkeys(re.findall(r'(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*_[0-9]+(?![A-Za-z0-9_])',' '.join(target_parts))))
    excluded=[]
    code=r'[A-Za-z][A-Za-z0-9]*_[0-9]+'
    for part in re.split(r'[，,。；;\n]',question):
        # Explicit local exclusions only; "不重新训练" does not remove targets.
        if re.search(r'(?:'+code+r')\s*(?:不用|不要|不做|不用于|不参与|无需)',part,re.I) or re.search(r'(?:不用|不要|不使用|排除|不预测)\s*(?:'+code+r')',part,re.I):
            excluded.extend(re.findall(code,part))
    batch_names = {name.casefold() for name in aliases(catalog)}
    codes=[c for c in codes if c not in excluded and c.casefold() not in batch_names
           and not re.fullmatch(r'(?:train|training|pred|predict|prediction|test|validation)_\d+', c, re.I)]
    if codes:out['traits']=codes
    formats=re.findall(r'(?<![A-Za-z])(PNG|PDF|SVG|CSV|TSV)(?![A-Za-z])',question,re.I)
    if formats:out['deliverables']=list(dict.fromkeys(f.lower() for f in formats))
    if complete_requested(question):out['workflow_scope']='complete'
    model_text=' '.join(p for p in re.split(r'[，,。；;\n]',question) if not re.search(r'不要|不用|不使用|排除',p))
    model_text=re.sub(r'G\s*[×xX*]\s*E','GXE',model_text)
    model_text=re.sub(r'(?:G|A)\s*\+\s*E','GE',model_text)
    model_text=re.sub(r'G\s*\+\s*P|(?<![A-Za-z0-9_])G\s+P(?![A-Za-z0-9_])','GP',model_text)
    model_text=re.sub(r'G\s*\+\s*D','DOM',model_text)
    found=re.findall(r'(?<![A-Za-z0-9_])(?:GXE|RKHS|FULL|DOM|GE|GD|GP|G)(?![A-Za-z0-9_])',model_text,re.I)
    if found:out['models']=list(dict.fromkeys(m.upper() for m in found))
    mentioned=[]
    for name,ident in aliases(catalog).items():
        if re.search(r'(?<![A-Za-z0-9_])'+re.escape(name)+r'(?![A-Za-z0-9_])',question):mentioned.append(ident)
    mentioned=list(dict.fromkeys(mentioned))
    if mentioned:
        out['batches']=mentioned
        train=[r['batch'] for r in catalog if r.get('batch') in mentioned and r.get('dataset_role')=='train']
        pred=[r['batch'] for r in catalog if r.get('batch') in mentioned and r.get('dataset_role') in ('test','predict','validation')]
        if len(train)==1:out['train']=train[0]
        if pred:out['predictions']=pred
    elif re.search(r'登记|register',question,re.I):
        named=re.findall(r'(?<![A-Za-z0-9_])(?:train_[A-Za-z0-9_]+|test_[A-Za-z0-9_]+|predict_[A-Za-z0-9_]+|pred_[A-Za-z0-9_]+|[TP])(?![A-Za-z0-9_])',question)
        if named:out['batches']=list(dict.fromkeys(named))
    return out

def merge(required,declared,catalog=()):
    """A semantic plan may expand, but cannot silently drop explicit targets."""
    declared=canonical(declared,catalog);out=dict(required)
    for key,value in declared.items():
        if key in ('train','workflow_scope') and key in out and out[key]!=value:raise ValueError('任务计划改变了用户明确指定的 '+key+'：'+str(out[key]))
        if key=='updates':out[key]=[*out.get(key,[]),*value]
        elif isinstance(value,list):out[key]=list(dict.fromkeys([*out.get(key,[]),*value]))
        else:out[key]=value
    return out

def missing(required,actual,*,execution=False):
    problems=[]
    for key in ('train','workflow_scope'):
        if required.get(key) and actual.get(key)!=required[key]:problems.append(key+' 应为 '+str(required[key]))
    for key in ('predictions','traits','models','requested_stages','excluded_stages'):
        absent=set(required.get(key,[]))-set(actual.get(key) or [])
        if absent:problems.append(key+' 尚缺 '+', '.join(sorted(absent)))
    if required.get('requested_stages') and (execution or 'resolved_stages' in actual):
        from decision.task_scope import resolve
        expected=set(resolve(required['requested_stages'],required.get('excluded_stages',[])))
        if set(actual.get('resolved_stages',[]))!=expected:problems.append('实际执行阶段未与目标及依赖一致')
    unwanted=set(actual.get('resolved_stages',[]))&set(required.get('excluded_stages',[]))
    if unwanted:problems.append('执行包含已排除阶段：'+', '.join(sorted(unwanted)))
    return problems

def batch_names(value):
    if isinstance(value,str):return [value]
    if isinstance(value,list):return [n for v in value for n in batch_names(v)]
    if isinstance(value,dict):return batch_names(value.get('batch') or value.get('registered_batch'))
    return []

def receipt_scope(selected):
    return {k:selected[k] for k in ('train','predictions','traits','models','workflow_scope','requested_stages','excluded_stages','resolved_stages') if k in selected and selected[k] is not None}
