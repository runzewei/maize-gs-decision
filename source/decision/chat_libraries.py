"""Published knowledge inventory and citation-aware message metadata."""
import re,uuid
SCOPE=['gs','density','workspace']
DESCRIPTIONS={'gs':'GS方法基础与已登记的方法文献','density':'玉米耐密专题文献（以实际入库内容为准）','workspace':'当前工作区补充文献'}
def snapshot(root):
    from decision.libraries import catalog,library_totals,recent_jobs
    rows=catalog(root)
    return {'libraries':[{**row,'description':DESCRIPTIONS.get(row['id'],''),'retrievable':row['chunks']>0} for row in rows],
            'totals':library_totals(root),'jobs':[{k:row.get(k) for k in ('id','library','status','message','added')} for row in recent_jobs(root,5)],
            'note':'文献数以已成功发布的版本为准；配置了库不等于该库已有文献。跨库重复不应直接相加。'}
def catalog_question(question):
    q=str(question).lower()
    library=bool(re.search(r'知识库|文献库|基础库|专题库|knowledge\s*(?:base|librar)|librar',q))
    request=bool(re.search(r'有哪些|哪些|几个|多少|数量|清单|列出|介绍|范围|是否|有没有|what|list|count|available',q))
    scientific=bool(re.search(r'qtl|gwas|基因|机制|结论|试验',q))
    statistics=bool(re.search(r'多少|数量|清单|几个|count',q))
    return library and request and (not scientific or statistics)

def catalog_answer(result):
    lines=['当前工作区已配置以下文献库：','', '| 知识库 | 已入库文献 | 片段数 | 可检索状态 | 用途 |','|---|---:|---:|---|---|']
    for row in result['libraries']:
        lines.append('| '+row['name']+' | '+str(row['documents'])+' | '+str(row['chunks'])+' | '+('可检索' if row['retrievable'] else '尚无已发布片段')+' | '+row['description']+' |')
    lines+=['','按文件身份去重的文献总数：'+str(result['totals']['documents'])+'。同一PDF可属于多个库，各行文献数不能直接相加。',
            '已发布的耐密文献会保存在本工作区，并自动参与后续问答检索；不需要每位用户重新上传。',
            '专题库名称表示预设用途，具体覆盖内容以实际文献为准。']
    for job in result.get('jobs',[]):
        if job['status'] in ('queued','running','failed','interrupted'):lines.append('入库任务：'+str(job['library'])+' · '+str(job['status'])+' · '+str(job.get('message','')))
    return '\n'.join(lines)

def response_message(answer,trace):
    message={'role':'assistant','content':answer}
    for record in reversed(trace):
        if record.get('tool')=='task_result':
            message['task_status']={k:v for k,v in record['result'].items() if k in ('id','mode','state','goal','receipt','steps','delivery_requirement')}
            break
    jobs=[];scripts=[];new_jobs=set()
    for record in trace:
        result=record.get('result',{})
        ident=result.get('job_id')
        if ident and record.get('tool') in ('run_code','evaluate_predictions','code_status') and ident not in jobs:jobs.append(ident)
        if ident and record.get('tool') in ('run_code','evaluate_predictions'):new_jobs.add(ident)
        if record.get('tool')=='read_code_script' and isinstance(result.get('script_source'),dict):
            if not any(s.get('job_id')==ident for s in scripts):scripts.append(result['script_source'])
        # Inventory is context, not a request to replay every old figure.
        if record.get('tool')=='task_result' and result.get('mode')=='code' and isinstance(result.get('code_jobs'),dict):
            for value in result['code_jobs']:
                if value not in jobs:jobs.append(value)
    if message.get('task_status',{}).get('delivery_requirement')=='script_source':jobs=[]
    elif scripts:jobs=[ident for ident in jobs if ident in new_jobs or ident not in {s['job_id'] for s in scripts}]
    if scripts:message['script_sources']=scripts
    if jobs:message['code_jobs']=jobs
    indexed=[r['result'] for r in trace if 'citation_offset' in r.get('result',{}) and r['result'].get('evidence')]
    if indexed:
        message.update(evidence=[e for result in sorted(indexed,key=lambda r:r['citation_offset']) for e in result['evidence']],citation_id=uuid.uuid4().hex)
    for record in reversed(trace):
        if not indexed and record.get('tool') in ('knowledge','evidence') and record.get('result',{}).get('evidence'):
            message.update(evidence=record['result']['evidence'],citation_id=uuid.uuid4().hex)
            break
    for record in reversed(trace):
        result=record.get('result',{})
        if result.get('result_sources'):
            message['result_sources']=result['result_sources']
            message['source_run']=result.get('source_run')
            message['read_scope']=result.get('read_scope',[])
            break
    return message

class CitationSurface:
    def __init__(self,st):self.st=st
    def __getattr__(self,name):return getattr(self.st,name)
    def link_button(self,label,url,**kwargs):
        import inspect
        if 'key' not in inspect.signature(self.st.link_button).parameters:kwargs.pop('key',None)
        return self.st.link_button(label,url,**kwargs)

def render_answer(root,st,message,ident):
    from decision.citation_ui import render_message
    from decision.knowledge import cited_sources
    st=CitationSurface(st)
    from decision.chat_names import answer_text
    message={**message,'content':answer_text(root,str(message.get('content','')))}
    task=message.get('task_status')
    if task:
        modes={'analyze':'执行分析','register':'登记数据','inspect':'核对数据','results':'解读结果','conversation':'交流问题','report':'修订报告','code':'编程分析与绘图','data':'管理数据与标签'}
        phases={'submitted':'已提交后台计算，尚未确认完成','associated':'已关联已有运行','finished':'本轮目标已完成',
                'waiting_information':'尚未提交，等待处理实际阻断','not_submitted':'尚未提交分析任务','failed':'执行未完成，请看本轮诊断','paused':'本轮暂停，可继续','generated':'新版报告已生成'}
        phases['delivered']='所需原脚本文件已提供'
        phases.update(partial='部分回答已保留，尚未完整',finished_with_warnings='回答已生成，部分检索受限')
        if task.get('delivery_requirement')=='script_source':
            modes['results']='原脚本文件交付';phases.update(not_submitted='尚未取得原脚本下载回执',waiting_information='等待定位原脚本')
        if task.get('mode')=='code':phases.update(not_submitted='脚本任务尚未完成',waiting_information='等待处理实际阻断')
        if task.get('mode')=='code':phases.update(generated='图表与统计产物已生成',not_submitted='尚未取得脚本产物回执',waiting_information='等待处理具体阻断')
        if task.get('mode')=='data':phases.update(finished='数据版本已保存，尚未分析',not_submitted='数据保存尚未完成',waiting_information='数据关联需要补充信息')
        if task.get('mode')=='register':phases.update(registered='登记已核实完成',not_submitted='登记目标尚未完成',waiting_information='登记存在待处理事项')
        label=modes.get(task.get('mode'),task.get('mode',''))+' · '+phases.get(task.get('state'),task.get('state',''))
        if task.get('mode')=='register' and task.get('state')=='registered':st.success(label)
        elif task.get('state') in ('waiting_information','not_submitted','failed','paused','partial','finished_with_warnings'):st.warning(label)
        else:st.caption(label)
        if (task.get('receipt') or {}).get('run'):
            from decision.chat_names import task_label
            st.caption('任务：'+task_label(root/'runs'/str(task['receipt']['run'])))
    if message.get('code_jobs') or message.get('script_sources'):
        from decision.code_outputs import render_message as render_code
        render_code(st,message,ident)
    evidence=message.get('evidence') or []
    if message.get('result_sources'):
        with st.expander('本轮实际读取的计算证据'):
            for row in message.get('read_scope',[]):
                st.write(row['file']+('（片段，未读全文）' if row['truncated'] else ''))

    render_message(root,st,message,ident)
    if evidence and not cited_sources(message['content'],evidence)[0]:
        with st.expander('本次检索候选片段（未被回答引用，不作为结论依据）'):
            render_message(root,st,{'content':'检索候选：'+' '.join('[P'+str(i+1)+']' for i in range(len(evidence))),
                                   'evidence':evidence,'citation_id':(message.get('citation_id') or ident)+'-candidates'},ident+'-candidates')
