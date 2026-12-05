"""Evidence-only agent tool: never nests another remote model request."""
import contextvars
import copy
from pathlib import Path
import re

_CACHE=contextvars.ContextVar('knowledge_request_cache',default=None)


def install():return _CACHE.set({})
def reset(token):_CACHE.reset(token)


def retrieve(question,root,history=(),*,online=False):
    from decision.knowledge import prepare_answer
    from decision.chat_libraries import SCOPE
    key=(str(Path(root).resolve()),re.sub(r'\s+',' ',str(question)).strip(),bool(online))
    cache=_CACHE.get()
    if cache is not None and key in cache:return {**copy.deepcopy(cache[key]),'retrieval_reused':True}
    result=prepare_answer(question,Path(root),False,None,list(history),library_ids=SCOPE,online=bool(online))
    evidence=result.get('evidence',[]);notices=result.get('notices',[]);statuses=result.get('library_status',[])
    failures=[row for row in statuses if row.get('state')=='unavailable']
    status='partial_retrieval' if evidence and (failures or notices) else 'retrieved' if evidence else 'unavailable' if failures or notices or result.get('index_ready') is False else 'no_hits'
    output={'answer':'已检索到下列实际证据，请由当前智能体统一作答并引用对应编号。' if evidence else result.get('answer','未检索到可引用证据。'),
            'retrieval_only':True,'knowledge_status':status,'evidence':evidence,'library_scope':list(SCOPE),
            'query':result.get('query',question),'notices':notices,'library_status':statuses,'online_result':result.get('online_result'),
            'instruction':'这是检索证据，不是已生成的领域回答。只引用确实支持论断的片段；部分库不可用不否定成功来源。无命中时明确说明，不虚构题录或结论。一般知识补充须与检索证据区分。'}
    if cache is not None:cache[key]=copy.deepcopy(output)
    return output


def partial_answer(records,reason):
    rows=[]
    for record in records:
        result=record.get('result') or {}
        if record.get('tool')!='knowledge' or not result.get('evidence'):continue
        offset=result.get('citation_offset',len(rows))
        for i,row in enumerate(result['evidence']):rows.append((offset+i+1,row))
    if not rows:return None
    lines=['已保留文献检索结果，但模型汇总尚未完成。'+reason,
           '以下为实际检索片段，不是针对原问题的完整综合结论；可继续此请求完成回答。','']
    for i,row in rows[:8]:
        lines.append('**'+str(row.get('title') or row.get('source') or '文献片段')+'** [P'+str(i)+']\n\n'+str(row.get('text',''))[:600])
    return '\n\n'.join(lines)
