"""Read-only run snapshots and independent monitor/result panes."""
import csv,datetime,json,time
from pathlib import Path
from decision.dashboard import STAGES,stage_states,read_json,tail
from decision.chat_files import resolve_run,file_index,read_result,render_browser
from decision.job_control import inspect_job,reconcile_interrupted
from decision.chat_names import task_label,file_name,download_content

def requested_stages(target):
    from decision.run_paths import launcher_directory
    owner=launcher_directory(target)
    job=read_json(owner/'ui_job.json');plan=read_json(owner/'reviewed_plan.json');identity=read_json(owner/'task_fingerprint.json')
    names=job.get('stages') or plan.get('resolved_stages') or identity.get('payload',{}).get('stages')
    if not names and job.get('from_stage') in STAGES and job.get('to_stage') in STAGES:
        keys=list(STAGES);names=keys[keys.index(job['from_stage']):keys.index(job['to_stage'])+1]
    return [n for n in names or [] if n in STAGES]

def snapshot(root,name):
    target=resolve_run(root,name);reconcile_interrupted(target);job=inspect_job(target);wanted=requested_stages(target)
    all_states={r['stage']:r for r in stage_states(target)};states=[{**all_states[n],'status':all_states[n].get('status','not_run')} for n in wanted]
    for row in states:
        if row['status']=='not_run':row['status']='pending' if job['active'] else 'unverified'
    complete=sum(r['status']=='completed' for r in states);failed=[r for r in states if r['status'] in ('failed','interrupted')];active=[r for r in states if r['status']=='running']
    if job['active']:status='finishing' if wanted and complete==len(wanted) else 'running'
    elif failed:status='failed' if any(r['status']=='failed' for r in failed) else 'interrupted'
    elif job['active']:status='finishing' if wanted and complete==len(wanted) else 'running'
    elif wanted and complete==len(wanted):status='completed'
    else:status='not_completed'
    logs=[]
    for row in active or failed:
        raw=row.get('log')
        if not raw:continue
        path=Path(raw);path=path if path.is_absolute() else target/path
        if path.is_file() and path.resolve().is_relative_to(target.resolve()):logs.append({'stage':row['stage'],'text':tail(path,12000)})
    if any(row['stage']=='07_gwas' for row in active or failed):
        batch_logs=[p for p in (target/'results/07_gwas/logs').glob('*.log')
                    if p.is_file() and p.resolve().is_relative_to(target.resolve())]
        if batch_logs:
            latest=max(batch_logs,key=lambda p:p.stat().st_mtime)
            logs.append({'stage':'GWAS · '+latest.name,'text':tail(latest,6000)})
    from decision.run_paths import launcher_directory
    owner=launcher_directory(target)
    terminal=read_json(owner/'job_exit.json')
    return {'run':name,'terminal':terminal,'status':status,'job':job,'requested':wanted,'stages':states,'completed':complete,'total':len(wanted),
            'current':active[0]['label'] if active else None,'launcher_log':tail(owner/'launcher.log',16000),'stage_logs':logs,
            'note':'完成比例按已完成阶段数计算，不是耗时百分比；未产生结果不等于失败，进程退出不等于成功。'}

def _remember_choice(st,widget,shared):
    st.session_state[shared]=st.session_state[widget]

import json

def run_label(folder, name):
    try:
        value=json.loads((folder/(name+'.json')).read_text(encoding='utf8'))['label']
        return value if isinstance(value,str) and value else name
    except (OSError, ValueError, KeyError, TypeError):
        return name

def _choose_view(st,root,state,widget,shared):
    from decision.run_context import select
    from decision.run_view import notice
    try:
        result=select(root,state,st.session_state[widget])
        st.session_state[shared]=result['selected_run']
    except (ValueError,OSError) as error:notice(state,str(error),success=False)


def select_session_run(st,root,state,ident,surface):
    """Discover real owned runs and persist the user's viewing choice independently."""
    state.setdefault('_session_id',ident)
    from decision.run_context import catalog
    from decision.run_view import read as view
    records=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    if not records:return None
    names=[r['name'] for r in records];labels={r['name']:r['display_name'] for r in records}
    selected=view(state).get('name')
    if selected not in names:
        current=state.get('run')
        selected=next((r['name'] for r in records if current in (r['name'],*r['aliases']) and r['ownership']=='owned'),None)
        selected=selected or next((r['name'] for r in records if r['ownership']=='owned'),names[0])
    shared='mg_selected_run_'+ident;widget='mg_'+surface+'_run_'+ident
    st.session_state[shared]=selected
    if st.session_state.get(widget)!=selected:st.session_state[widget]=selected
    chosen=st.selectbox('本会话任务',names,index=names.index(selected),format_func=labels.get,key=widget,
                        on_change=_choose_view,args=(st,root,state,widget,shared))
    import os
    from decision.chat_runtime import save_state
    folder=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'/ident/'run_names'
    if surface=='results' and chosen:
        with st.expander('命名这次分析'):
            st.caption(labels[chosen])
            with st.form('name_'+ident+'_'+chosen):
                label=st.text_input('分析名称',value=read_json(folder/(chosen+'.json')).get('label',next(r['title'] for r in records if r['name']==chosen))[:80],max_chars=80)
                if st.form_submit_button('保存名称'):
                    if not label.strip():st.warning('请输入名称。')
                    else:
                        save_state(folder/(chosen+'.json'),{'label':label.strip()});st.rerun()
        with st.expander('各次运行对照'):
            st.dataframe([{'次数':r['sequence'],'时间':r['created_display'],'配置模型':' / '.join(r['models']),
                '已产出模型':' / '.join(r['generated_models']) or '无预测结果','状态':r['run_status'],
                '归属':r['ownership_note'],'结果目录':r['directory']} for r in records],hide_index=True,use_container_width=True)
        st.caption('当前查看：'+labels[chosen])
    return chosen


def render_monitor(st,root,state,ident):
    import os
    base=Path(os.getenv('GS_CONVERSATION_DIR',str(root/'.maizegs_conversations')))/'chat_v2'
    requests,calculations,registration,code,environments=st.tabs(['智能体请求','科学计算','数据登记','自定义脚本','任务环境'])
    with environments:
        from decision.environment_outputs import render
        render(st,state,'environment_'+ident)
    with code:
        from decision.code_outputs import render_all
        render_all(st,state,'monitor_code_'+ident)
    with requests:
        from decision.request_monitor import render
        render(st,root,base,state,ident)
    with calculations:_render_analysis_monitor(st,root,state,ident)
    with registration:
        from decision.chat_submission import readiness
        result=readiness(root,state)
        if result.get('issue'):st.warning(result['issue'])
        rows=result.get('batches',[])
        if rows:st.dataframe([{'批次':r['name'],'用途':r['role'],'样本数':r['samples'],'登记状态':r['registration_state']} for r in rows],hide_index=True,use_container_width=True)
        else:st.caption('当前会话暂无批次标签。')

def _render_analysis_monitor(st,root,state,ident):
    from decision.chat_activity import render as render_activity, snapshot as activity_snapshot
    from decision.chat_diagnostics import read_request_failure
    import os
    base=Path(os.getenv('GS_CONVERSATION_DIR',str(root/'.maizegs_conversations')))/'chat_v2'
    st.caption('最近一次聊天请求')
    render_activity(st,base,ident)
    activity = activity_snapshot(base, ident)
    request_id = activity.get('request_id')
    last=state.get('submission_status')
    if not isinstance(last, dict):last={}
    reg=state.get('registration_status')
    if not isinstance(reg, dict):reg={}
    if reg.get('state')=='failed':
        d=reg.get('diagnostic')
        if not isinstance(d, dict):d={}
        st.error('数据登记未完成：'+d.get('message',reg.get('message','')))
        if d.get('next_step'):st.markdown('**下一步：** '+d['next_step'])
        if d.get('technical'):
            with st.expander('登记诊断详情'):st.code(d['technical'],language='text')
    elif reg.get('state') in ('checking','registering'):st.caption(reg.get('message','')+' · 这是最近记录，完成与否以登记清单为准。')
    elif reg.get('state')=='registered':st.caption('最近登记完成：'+str(reg.get('batch'))+'；登记完成不等于已启动训练。')
    if last.get('state') in ('blocked','waiting_information','failed_to_submit','error'):
        if last.get('request_id') == request_id:
            st.warning(last.get('message','提交未完成'))
        else:
            with st.expander('此前的提交诊断'):
                st.markdown(last.get('message','提交未完成'))
    if activity.get('state') in ('failed', 'interrupted', 'unverified'):
        failure = read_request_failure(base, ident, request_id)
        if failure:
            frames = failure.get('frames', [])
            with st.expander('本轮脚本诊断', expanded=True):
                st.caption('工具 ' + str(failure.get('stage', 'operation')))
                st.code('\n'.join(f"{f['file']}:{f['line']} · {f['function']}" for f in frames), language='text')
    name=select_session_run(st,root,state,ident,'monitor')
    if not name:
        st.info('尚未提交科学计算。请分别核对上方请求状态和下方数据登记状态。')
        from decision.chat_submission import readiness
        result=readiness(root,state);batches=result['batches'];st.caption('原始附件 '+str(result['uploaded_files'])+' 个 · 标签批次 '+str(len(batches))+' 个 · 已登记 '+str(sum(r['registered'] for r in batches))+' 个')
        if result['issue']:st.warning(result['issue'])
        if batches:st.dataframe([{'批次':r['name'],'用途':r['role'],'样本数':r['samples'],'登记状态':r['registration_state']} for r in batches],hide_index=True,use_container_width=True)
        st.caption('可在聊天中说“按现有标签登记全部数据，先不训练”或“查看登记状态”。');return
    try:result=snapshot(root,name)
    except (ValueError,OSError) as error:st.error('监控读取未完成：'+str(error));return
    labels={'running':'运行中','finishing':'阶段完成，正在收尾','completed':'已完成','failed':'失败','interrupted':'已中断','not_completed':'未检测到活动进程，缺少完成回执'}
    if result['job'].get('active'):
        st.markdown('<div class="mg-activity" role="status"><span class="mg-activity-spin">◔</span><div>后台科学计算正在运行，尚未完成</div></div>',unsafe_allow_html=True)
    st.markdown('**'+labels[result['status']]+'**'+(' · '+result['current'] if result['current'] else ''))
    st.caption('任务：'+task_label(resolve_run(root,name))+' · PID：'+str(result['job'].get('pid') or '未核实')+' · 日志更新距今：'+str(result['job'].get('log_age_seconds'))+'秒')
    if not result['job'].get('active') and result.get('terminal') and result['terminal'].get('exit_code'):
        st.warning(result['terminal'].get('reason','计算入口退出'))
    if result['status']=='not_completed':
        st.warning('启动器未通过 PID 或锁核验。现有阶段记录没有给出终止原因，请查看本任务的启动日志末尾。')
    for row in result['stages']:
        if row.get('status') in ('failed','interrupted'):
            st.warning(f"{row['label']} · 退出码 {row.get('exit_code')} · {row.get('reason') or '请查看阶段日志'}")
    if result['total']:st.progress(result['completed']/result['total'],text='已完成 '+str(result['completed'])+'/'+str(result['total'])+' 个请求阶段')
    else:st.caption('尚无可核对的请求阶段，不显示推测进度。')
    st.dataframe([{'阶段':r['label'],'状态':{'completed':'已完成','running':'运行中','pending':'等待前置阶段','unverified':'状态未确认','failed':'失败','interrupted':'已中断'}.get(r['status'],r['status']),'开始':r.get('started_at',''),'结束':r.get('ended_at',''),'退出码':r.get('exit_code','')} for r in result['stages']],hide_index=True,use_container_width=True)
    launch,stages,models=st.tabs(['启动日志','阶段日志','模型训练记录'])
    with launch:st.code(result['launcher_log'] or '启动日志尚未生成。',language='text')
    with stages:
        if not result['stage_logs']:st.caption('当前没有可读取的运行/失败阶段日志。')
        for log in result['stage_logs']:st.caption(log['stage']);st.code(log['text'],language='text')
    with models:
        path=resolve_run(root,name)/'results/08_prediction/models/training_status.tsv'
        if path.is_file():
            try:
                import pandas as pd
                st.dataframe(pd.read_csv(path,sep='\t').tail(100),hide_index=True,use_container_width=True)
            except (ValueError,OSError):st.caption('训练记录正在写入，下一次刷新后重试。')
        else:st.caption('模型训练记录尚未产生；不会虚构已训练模型数或迭代进度。')
    if result['status'] in ('interrupted','failed','not_completed') and st.button('继续此任务',key='resume_'+ident):
        from decision.run_recovery import resume
        try:
            receipt=resume(root,name)
            st.success('已提交续跑任务')
            st.rerun()
        except (ValueError,OSError,KeyError,RuntimeError) as error:st.error(str(error))
    if result['job'].get('pid') and st.button('停止所选任务',key='mg_panel_stop_'+ident):
        from decision.job_control import stop_job
        try:stop_job(resolve_run(root,name));st.rerun()
        except (ValueError,RuntimeError,OSError) as error:st.error(str(error))
    st.caption(result['note'])

def preview(st,target,relative):
    index=file_index(target)
    if relative not in index:st.warning('文件已变化，请刷新列表。');return
    path=index[relative]
    from decision.chat_names import export_names,readable_methods
    downloads=export_names(index)
    if path.suffix.lower() in ('.png','.jpg','.jpeg'):
        if path.stat().st_size<=15*1024*1024:st.image(str(path),use_container_width=True)
        else:st.caption('图片超过15MB，请下载查看。')
    elif path.suffix.lower() in ('.csv','.tsv'):
        try:
            import pandas as pd
            st.dataframe(pd.read_csv(path,sep='\t' if path.suffix.lower()=='.tsv' else ',',nrows=200),hide_index=True,use_container_width=True);st.caption('预览前200行；指标解释需核对样本数、后端与验证设计。')
        except (ValueError,OSError,UnicodeError):st.code(read_result(target,relative)['text'],language='text')
    elif path.suffix.lower() in ('.md','.txt','.json','.log'):st.markdown(readable_methods(target,read_result(target,relative)['text'])) if path.name=='chat_methods.md' else st.code(read_result(target,relative)['text'][:20000],language='text')
    else:st.caption('该格式请下载后查看。')
    if path.stat().st_size<=100*1024*1024:st.download_button('下载预览文件',download_content(target,path),file_name=downloads[relative],key='mg_preview_download_'+relative)
    else:st.caption('文件超过100MB，请使用服务器SFTP下载。')

def render_results(st,root,state,ident):
    selected=select_session_run(st,root,state,ident,'results')
    import os
    from decision.run_history import render as render_history
    render_history(st,root,state,Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2',ident,selected)
    state={**state,'run':selected}
    if selected:
        from decision.breeding_reports import render_controls
        try:render_controls(st,root,state,resolve_run(root,selected),ident)
        except (ValueError,OSError,KeyError) as error:st.caption('报告操作暂不可用：'+str(error))
        from decision.parent_validation_service import render_controls as parent_validation_controls
        try:parent_validation_controls(st,root,state,resolve_run(root,selected),ident)
        except (ValueError,OSError,KeyError) as error:st.caption('亲本验证暂不可用：'+str(error))
    overview,files,code=st.tabs(['结果预览','目录与下载','自定义产物'])
    with code:
        from decision.code_outputs import render_all
        render_all(st,state,'results_code_'+ident)
    with overview:
        if not state.get('run'):st.info('当前会话尚无关联计算任务；提交后结果会出现在这里。')
        else:
            try:
                target=resolve_run(root,state['run']);index=file_index(target)
                density=sorted(n for n in index if n.startswith('results/01_genotype_qc/common_filtered/cmplot_snp_density/') and Path(n).suffix.lower() in ('.png','.pdf'))
                if density:
                    with st.expander('原流水线 · 1 Mb SNP 密度图',expanded=True):
                        for rel in density:
                            figure=index[rel]
                            if figure.suffix.lower()=='.png':
                                st.image(str(figure),use_container_width=True)
                            st.download_button('下载 '+file_name(rel),figure.read_bytes(),file_name=file_name(rel),key='density_'+state['run']+rel)
                elif 'results/01_genotype_qc/figures/marker_qc_overview.svg' in index:
                    st.caption('已生成标记数量概览；本任务尚未找到 CMplot 密度图。请核对质控阶段、参考坐标和 FAI。')
                candidates=[n for n in index if Path(n).suffix.lower() in ('.png','.jpg','.jpeg','.csv','.tsv','.md','.json','.log')]
                if not candidates:st.caption('任务已关联，结果尚未生成。')
                else:
                    preferred=next((n for n in candidates if n.endswith('train_cv_metrics.tsv')),candidates[0])
                    shared='mg_preview_choice_'+ident+'_'+state['run'];widget='mg_preview_'+ident
                    selected=st.session_state.get(shared,preferred)
                    if selected not in candidates:selected=preferred
                    if st.session_state.get(widget)!=selected:st.session_state[widget]=selected
                    from decision.chat_names import export_names
                    labels=export_names(candidates)
                    choice=st.selectbox('选择结果预览',candidates,format_func=labels.get,key=widget,on_change=_remember_choice,args=(st,widget,shared));preview(st,target,choice)
                st.caption('运行中结果可能不完整；测试标签屏蔽时不应将内部验证指标称为独立测试精度。')
            except (ValueError,OSError) as error:st.warning(str(error))
    with files:
        # Keep the existing scoped directory browser and cross-directory basket.
        try:render_browser(st,root,state,ident)
        except (ValueError,OSError):st.info('结果文件正在变化或写入，下一次刷新后重试。')
