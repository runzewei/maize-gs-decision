"""Display verified generated artifacts; never render script HTML or SVG as active content."""
from pathlib import Path
import json,re
from decision.code_common import read,digest,relative
from decision.code_jobs import queue,owned

LABELS={'waiting_environment':'正在自动补齐依赖','queued':'排队中','running':'正在执行脚本','completed':'产物已生成','failed':'执行失败','timed_out':'脚本超时','cancelled':'已停止','interrupted':'执行中断'}

def records(state):
    items=[]
    for file in queue().glob('*/request.json'):
        request=read(file)
        if request.get('session_id')==state.get('_session_id'):items.append({**request,**read(file.with_name('status.json'))})
    return sorted(items,key=lambda row:row.get('created_epoch',0),reverse=True)

def render_script(st,state,source,key):
    from decision.code_jobs import verified_script
    request,path,data,name=verified_script(state,source['job_id'])
    if request['script_sha256']!=source.get('sha256'):raise ValueError('脚本来源校验不一致，已暂停下载')
    st.markdown('**实际运行脚本：'+name+'**')
    st.caption(request['language'].upper()+' · '+str(len(data))+' 字节 · 原文件只读交付')
    st.download_button('下载原始脚本 '+name,data,file_name=name,mime='text/plain',key=key+'_source_download')
    with st.expander('查看原脚本与来源'):
        st.code(data.decode('utf8',errors='replace'),language=request['language'])
        st.json({'任务':request['title'],'脚本校验值':request['script_sha256'],'执行状态':source.get('execution_state'),'退出码':source.get('exit_code')})

def render_job(st,state,ident,key):
    path,request=owned(state,ident);record=read(path/'status.json');status=record.get('state','queued')
    st.markdown('**'+request.get('title','自定义分析产物')+'**')
    st.caption(LABELS.get(status,status)+' · '+request['language'].upper()+' · '+str(record.get('elapsed_seconds','—'))+' 秒')
    script_data=None
    try:
        from decision.code_jobs import verified_script
        _,_,script_data,script_name=verified_script(state,ident)
        st.download_button('下载本次脚本',script_data,file_name=script_name,mime='text/plain',key=key+'_code')
    except (ValueError,OSError) as error:st.warning('原脚本暂不可下载：'+str(error))
    recovery=record.get('dependency_recovery',{})
    if recovery.get('state')=='recovered':
        st.success('缺少的 '+recovery['missing_module']+' 已安装验证，原脚本已重试成功。首次错误已归档。')
    if recovery.get('archive'):
        with st.expander('查看依赖修复记录（首次错误已保留）'):
            st.json(recovery)
            archived=path/'attempts/01_missing_dependency/stderr.txt'
            if archived.is_file():st.text(archived.read_text(errors='replace')[-6000:])
    if record.get('error'):
        phase={'launch':'启动','execute':'脚本执行','export':'产物导出','validate':'产物校验'}.get(record.get('failure_phase'),record.get('failure_phase',''))
        st.warning(('失败阶段：'+phase+'。' if phase else '')+record['error'])
    if status=='completed':
        for number,artifact in enumerate(record.get('artifacts',[])):
            file=(path/'output'/relative(artifact['path'])).resolve()
            if not file.is_relative_to((path/'output').resolve()) or file.is_symlink() or not file.is_file() or digest(file)!=artifact['sha256']:
                st.warning('产物变化，已暂停展示：'+artifact['path']);continue
            if file.suffix.lower() in ('.png','.jpg','.jpeg','.webp'):
                st.image(str(file),caption=file.name,use_container_width=True)
            st.download_button('下载 '+file.name,file.read_bytes(),file_name=file.name,key=key+'_artifact_'+str(number))
        with st.expander('复核脚本、日志与输入来源'):
            if script_data is not None:st.code(script_data.decode('utf8',errors='replace'),language=request['language'])
            for name in ('stdout.txt','stderr.txt'):
                if (path/name).is_file():st.text((path/name).read_text(errors='replace')[-6000:])
            st.json({'inputs':request['inputs'],'expected_outputs':request['expected_outputs'],'exit_code':record.get('exit_code')})
    elif status in ('queued','running','waiting_environment'):
        st.info('正在安装并验证缺少的依赖，完成后自动重试原脚本。' if status=='waiting_environment' else '脚本在独立容器中执行。界面刷新不会重新提交；完成后可查看产物。')
        if st.button('停止此脚本任务',key=key+'_stop'):
            from decision.code_jobs import cancel
            cancel(state,{'job_id':ident});st.info('停止请求已保存')
    else:
        with st.expander('本次实际错误'):
            file=path/'stderr.txt'
            st.code(file.read_text(errors='replace')[-6000:] if file.is_file() else record.get('error','未记录底层错误'))

def render_message(st,message,ident):
    session=ident[:32]
    if not re.fullmatch('[0-9a-f]{32}',session):return
    for number,source in enumerate(message.get('script_sources',[])):
        try:render_script(st,{'_session_id':session},source,ident+'_source_'+str(number))
        except (ValueError,OSError,KeyError) as error:st.warning(str(error))
    for n,job in enumerate(message.get('code_jobs',[])):
        try:render_job(st,{'_session_id':session},job,ident+'_generated_'+str(n))
        except (ValueError,OSError) as error:st.warning(str(error))

def render_all(st,state,key):
    rows=records(state)
    if not rows:st.info('自定义绘图、统计和数据处理的脚本产物将在这里显示。');return
    by_id={row['id']:row for row in rows}
    ident=st.selectbox('自定义分析任务',list(by_id),format_func=lambda value:by_id[value]['title']+' · '+LABELS.get(by_id[value].get('state'),by_id[value].get('state','')),key=key+'_choice')
    render_job(st,state,ident,key+'_'+ident)
