"""A common public execution monitor for every conversation request."""
import datetime
import json
import os
from pathlib import Path
from decision import request_events as events
from decision.chat_requests import requests,read,session_folder,enqueue,RESUMABLE

STATES={'registered':'登记已核实完成','building':'安装依赖中','environment_ready':'环境已验证','ready':'已就绪','queued':'排队中','running':'处理中','finished':'本轮已结束','paused':'暂停，可继续','interrupted':'进程中断',
        'failed':'执行失败','waiting_information':'等待补充信息','cancelled':'已停止','planned':'已规划',
        'entered':'进入阶段','waiting':'等待处理','reused':'已复用','resumed':'已恢复','generated':'已生成','submitted':'已提交','pending':'等待前置阶段','unverified':'状态未确认'}


def collapsed(rows):
    out=[];indices={}
    for row in rows:
        key=row.get('call_id')
        if key and key in indices:
            old=out[indices[key]]
            out[indices[key]]={**old,**row,'started_at':old.get('started_at') or old.get('time')}
        else:
            if key:indices[key]=len(out)
            out.append(row)
    return out

STATES.update(partial='部分回答已保留，尚未完整',finished_with_warnings='回答已生成，部分检索受限')


def local_time(value):
    try:return datetime.datetime.fromisoformat(value).astimezone(datetime.timezone(datetime.timedelta(hours=8))).strftime('%m-%d %H:%M:%S')
    except (ValueError,TypeError):return str(value or '')


def view(base,ident,request_id):
    if not isinstance(request_id,str) or not __import__('re').fullmatch('[0-9a-f]{32}',request_id):return {}
    folder=session_folder(base,ident)/'requests'/request_id
    record=read(folder/'request.json');checkpoint=read(folder/'checkpoint.json')
    return {'record':record,'task':checkpoint.get('task') or {},'checkpoint':checkpoint,'events':collapsed(events.history(folder))}


def render_progress(st,base,ident,request_id,compact=False):
    result=view(base,ident,request_id)
    if not result:return
    record=result['record'];task=result['task']
    st.caption('本轮处理：'+STATES.get(record.get('state'),record.get('state','尚无记录')))
    goal=task.get('goal') or record.get('effective_question') or record.get('question')
    if goal:st.write('目标：'+str(goal)[:500])
    if record.get('resume_of'):st.caption('正在续接先前请求；复用通过校验的成功步骤。')
    steps=task.get('planned_steps') or []
    if steps:
        with st.expander('行动计划',expanded=not compact):
            for number,step in enumerate(steps,1):st.write(str(number)+'. '+str(step))
    rows=result['events'][-6:] if compact else result['events']
    if rows:
        data=[{'步骤':row['title'],'状态':STATES.get(row.get('state'),row.get('state','')),
               '时间':local_time(row.get('started_at') or row.get('time')),
               '耗时（秒）':row.get('elapsed_seconds'),
               '工具':row.get('tool',''),'入口脚本 / 函数':'；'.join(row.get('entrypoints') or [])} for row in rows]
        st.dataframe(data,hide_index=True,use_container_width=True)
        with st.expander('实际参数、观察和脚本',expanded=False):
            for row in rows:
                if row.get('arguments') or row.get('observation') or row.get('script'):
                    st.caption(row['title'])
                    if row.get('arguments'):st.json(row['arguments'])
                    if row.get('observation'):st.json(row['observation'])
                    if row.get('script'):st.code(row['script'],language='python')
    elif record.get('state') in ('queued','running'):st.caption('请求已保存，正在准备上下文。')
    if record.get('state') in RESUMABLE:
        failures=[r for r in result['events'] if r.get('state')=='failed' and r.get('observation')]
        if failures:
            actual=failures[-1];obs=actual['observation'];st.error(actual['title']+'：'+str(obs.get('error') or obs.get('message') or obs)[:2500])
    if record.get('state') in RESUMABLE:st.warning(record.get('message') or '请求未完成，可从检查点继续。')
    # Scoped, persisted audit/report artifacts are downloadable without exposing host directories.
    artifacts=[]
    for row in result['events']:
        value=row.get('observation') or {}
        if isinstance(value,dict) and value.get('artifact'):artifacts.append(value['artifact'])
    for relative in dict.fromkeys(artifacts):
        path=(Path(base)/relative).resolve()
        if path.is_relative_to((Path(base)/ident).resolve()) and path.is_file() and path.stat().st_size<=10*1024*1024:
            st.download_button('下载本轮核对报告',path.read_bytes(),file_name='亲本与样本核对报告.json',
                               key='audit_dl_'+request_id+str(relative)+str(compact))
    return result


def configuration(st):
    return st.session_state.get('mg_api_config') or {'base_url':os.getenv('GS_LLM_API_BASE',''),
            'model':os.getenv('GS_LLM_MODEL',''),'api_key':os.getenv('GS_LLM_API_KEY',''),'temperature':0,'language':'zh'}


def render(st,root,base,state,ident):
    from decision.chat_requests import snapshot
    snapshot(base,ident)
    from decision.request_budget import seconds,settings_path
    with st.expander('请求设置'):
        with st.form('request_budget_'+ident):
            from decision.model_transport_settings import settings as transport_settings
            limits=transport_settings()
            budget=st.number_input('每轮处理时间预算（秒）',min_value=30,max_value=3600,value=seconds(),step=30)
            model_timeout=st.number_input('单次模型接口等待上限（秒）',min_value=10,max_value=600,value=limits['model_timeout_seconds'],step=10)
            output_tokens=st.number_input('单次生成token上限（0为沿用服务商默认）',min_value=0,max_value=65536,value=limits['model_max_output_tokens'],step=512)
            st.caption('对下一轮请求生效。接口等待上限与整轮预算不同；实际接口上限不会超过剩余预算。token不是字数，过小会截断，服务商仍有自己的限制。连接测试单独使用20秒上限。科学计算单独运行。')
            if st.form_submit_button('保存请求设置'):
                current=read(settings_path());current['time_budget_seconds']=int(budget)
                current.update(model_timeout_seconds=int(model_timeout),model_max_output_tokens=int(output_tokens))
                events.write(settings_path(),current);st.success('已保存，下一轮请求使用新预算。')
    records=requests(base,ident)
    if not records:st.info('本会话尚无请求执行记录。核对、检索、问答和报告修订都会记录在这里。');return
    by_id={row['id']:row for row in records}
    def label(ident):
        row=by_id[ident]
        return local_time(row.get('created_at'))+' · '+STATES.get(row.get('state'),row.get('state',''))+' · '+str(row.get('effective_question') or row['question'])[:45]
    selected=st.selectbox('聊天请求记录',list(by_id),format_func=label,key='request_monitor_choice_'+ident)
    result=render_progress(st,base,ident,selected)
    record=by_id[selected]
    if record.get('state') in RESUMABLE and not record.get('continued_by'):
        if st.button('继续此请求',key='continue_request_'+ident):
            try:enqueue(root,base,ident,'继续',configuration(st),resume_request=selected);st.rerun()
            except (ValueError,OSError) as error:st.warning(str(error))
    if record.get('active') and st.button('停止本轮处理',key='cancel_request_'+ident):
        events.write(session_folder(base,ident)/'requests'/selected/'cancel-requested.json',{'requested_at':events.now()})
        st.info('已请求停止。当前工具或接口返回后结束本轮；已提交的科学计算单独管理。')
    st.caption('展示行动计划、实际工具、入口脚本、耗时和观察；不展示模型内部推理。请求状态与后台科学计算状态分开记录。')
