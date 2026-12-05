"""MaizeGS conversation UI: compact attachments and a scoped result browser."""
import os,sys,json,uuid,runpy,inspect,html,base64
from pathlib import Path
from decision.chat_activity import set_submission_status
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import streamlit as st
from PIL import Image
from decision.brand import ICON_PATH
if st.session_state.get('chat_legacy'):
    st.set_page_config(page_title='MaizeGS · 高级工作台',page_icon=Image.open(ICON_PATH),layout='wide')
    if st.sidebar.button('← 返回对话首页'):
        st.session_state['chat_legacy']=False;st.rerun()
    original_config=st.set_page_config;st.set_page_config=lambda **kwargs:None
    try:runpy.run_path(str(ROOT/'decision/app.py'),run_name='__main__')
    finally:st.set_page_config=original_config
    st.stop()
from decision.chat_runtime import save_state,turn
from decision.chat_libraries import response_message,render_answer
from decision.chat_connection import ready,complete,signature,PRESETS,render as render_connection
from decision.chat_files import store_upload,render_browser,resolve_run
from decision.dataset_dialogue import fresh_session
from decision.conversations import list_sessions,new_session,get_session,save_session,rename_session
from decision.chat_navigation import activate,render_picker,queue_prompt,take_prompt,is_current,history_revision
from decision.chat_sessions import archived_sessions,archive_session,restore_session,purge_session
from decision.dashboard import stage_states,read_json,tail
from decision.job_control import inspect_job,stop_job,reconcile_interrupted
st.set_page_config(page_title='MaizeGS · 育种科研助手',page_icon=Image.open(ICON_PATH),layout='wide')
if os.getenv('GS_WEB_AUTH_MODE') not in ('local','jupyterhub'):
    st.error('请通过既有本地/SSH入口运行，未配置访问模式。');st.stop()
from decision.chat_theme import WORKBENCH_CSS
st.markdown(WORKBENCH_CSS,unsafe_allow_html=True)
BASE=Path(os.getenv('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2';BASE.mkdir(parents=True,exist_ok=True)
config=st.session_state.get('mg_api_config') or dict(base_url=os.getenv('GS_LLM_API_BASE','https://api.deepseek.com'),model=os.getenv('GS_LLM_MODEL',''),api_key=os.getenv('GS_LLM_API_KEY',''),temperature=0,language='zh')
if st.session_state.get('mg_api_pending_provider'):
    provider=st.session_state.pop('mg_api_pending_provider')
    address=PRESETS[provider]
    st.session_state['mg_api_base']=address
    # Clear stale credentials only when switching to a different provider origin.
    old=st.session_state.get('mg_api_config',config)
    if old.get('base_url','').rstrip('/')!=address.rstrip('/'):
        st.session_state['mg_api_model']='';st.session_state['mg_api_key']=''
        st.session_state.pop('mg_api_verified',None)
connected=ready(config,st.session_state.get('mg_api_verified'))
icon_uri='data:image/png;base64,'+base64.b64encode(ICON_PATH.read_bytes()).decode('ascii')
def ingest_upload(upload,ident,state):
    try:
        if upload.name.lower().endswith('.zip'):
            from decision.archive_upload import expand_zip
            return expand_zip(upload,BASE,ident,state)
        return [store_upload(upload,BASE,ident,state)]
    except (ValueError,OSError,UnicodeError,__import__('zipfile').BadZipFile) as error:
        state.setdefault('upload_notices',[]).append('附件 '+upload.name+' 未完整导入：'+str(error)+'；已导入的其他文件保留。')
        return []

def manage_conversation(action,session_id):
    try:
        if action=='purge':
            purge_session(ROOT,'chat_v2',session_id,confirmation=session_id)
            st.session_state['mg_session_notice']='所选会话及会话附件已彻底删除，不能从回收站恢复。已登记数据、结果和知识库保留。'
            st.session_state.pop('mg_trash_selected',None)
            st.session_state.pop('mg_purge_confirm_'+session_id,None)
            return
        selected=(archive_session if action=='archive' else restore_session)(ROOT,'chat_v2',session_id)
        st.session_state.pop('mg_purge_confirm_'+session_id,None)
        activate(st.session_state,selected)
        st.session_state['mg_session_notice']='会话已移至回收站，可恢复。' if action=='archive' else '会话已恢复。'
    except (ValueError,OSError):
        st.session_state['mg_session_notice']='会话操作未完成，请刷新后重试；若彻底删除遇到磁盘错误，部分会话文件可能已清除。'

with st.sidebar:
    st.markdown('<div class="mg-brand"><img class="mg-logo" src="'+icon_uri+'" alt="MaizeGS"><div><strong>MaizeGS</strong><small>玉米育种科研助手</small></div></div>',unsafe_allow_html=True)
    st.markdown('**让育种研究，从一句话开始。**')
    st.caption('连接文献、数据与分析，为玉米遗传研究和育种决策提供可核查的依据。')
    st.markdown('<div class="mg-connection">'+('● API 已验证 · '+html.escape(config.get('model','')) if connected else '○ 请先配置并验证大模型 API')+'</div>',unsafe_allow_html=True)
    if st.button('大模型 API 设置',use_container_width=True,type='primary' if not connected else 'secondary'):
        st.session_state['mg_view']='api';st.rerun()
    if st.button('＋ 开启新对话',use_container_width=True):
        st.session_state.pop('mg_prompt',None)
        activate(st.session_state,fresh_session(ROOT));st.rerun()
    history_path=BASE.parent/'chat_v2.json'
    visible_history_revision=history_revision(history_path)
    sessions=list_sessions(ROOT,'chat_v2')
    ident=render_picker(st,st.session_state,sessions,query=st.query_params,viewing_chat=connected and st.session_state.get('mg_view')!='api')
    current_title=next(s['title'] for s in sessions if s['id']==ident)
    st.caption('当前会话：'+current_title+' · '+ident[:8])
    from decision.chat_authorization import enabled as routine_enabled, set_enabled as set_routine
    authorized = routine_enabled(BASE, ident)
    with st.expander('会话授权', expanded=authorized):
        st.caption('只作用于本会话。授权后，明确请求的登记、标注、追加数据、提交科学分析与修订报告可以免逐次确认。')
        st.caption('通用数据、自由标签和追加列也属于常用操作。可单独授权下面的执行范围，明确禁止的操作仍会保留。')
        from decision.chat_authorization import scopes, set_scope
        execution_scopes=scopes(BASE,ident)
        for scope_key,scope_label in [('code','允许本会话执行自定义脚本和独立评价'),('environment','允许本会话准备分析依赖环境'),('download','允许本会话下载公开数据')]:
            selected_scope=st.checkbox(scope_label,value=execution_scopes.get(scope_key,False),key='scope_'+scope_key+'_'+ident)
            if selected_scope!=execution_scopes.get(scope_key,False):
                set_scope(BASE,ident,scope_key,selected_scope)
        label = '关闭常用操作授权' if authorized else '授权本会话常用操作'
        if st.button(label, key='routine_auth_'+ident, use_container_width=True):
            set_routine(BASE, ident, not authorized)
            st.rerun()
    with st.expander('管理会话'):
        with st.form('rename_conversation_'+ident):
            title=st.text_input('会话名称',value=current_title,max_chars=80,key='session_title_'+ident+'_'+__import__('hashlib').sha256(current_title.encode()).hexdigest()[:8])
            if st.form_submit_button('保存会话名称'):
                try:rename_session(ROOT,'chat_v2',ident,title)
                except ValueError as error:st.info(str(error))
                else:st.rerun()
        st.caption('删除后移至回收站；可恢复原会话、附件和关联记录。不会停止计算或删除结果、知识库。')
        st.button('删除当前会话',key='mg_archive_session',use_container_width=True,on_click=manage_conversation,args=('archive',ident))
    trash=archived_sessions(ROOT,'chat_v2')
    if trash:
        with st.expander('回收站 · '+str(len(trash))):
            trash_id=st.selectbox('选择会话',[row['id'] for row in trash],format_func=lambda i:next(row['title'] for row in trash if row['id']==i),key='mg_trash_selected')
            st.button('恢复会话',key='mg_restore_session',use_container_width=True,on_click=manage_conversation,args=('restore',trash_id))
            st.caption('彻底删除将清除聊天、引用记录和本会话附件；已登记数据、分析结果和知识库保留。不能撤销。')
            confirmed=st.checkbox('我确认永久删除所选会话及其会话附件',key='mg_purge_confirm_'+trash_id)
            st.button('彻底删除所选会话',key='mg_purge_session',use_container_width=True,type='primary',disabled=not confirmed,on_click=manage_conversation,args=('purge',trash_id))
    if st.session_state.get('mg_session_notice'):st.caption(st.session_state.pop('mg_session_notice'))
    st.divider()
    with st.expander('快速开始'):
        st.markdown('**01** 点击输入框回形针添加附件。\n\n**02** 告诉我你想研究什么。\n\n**03** 查看分析过程与证据。\n\n**04** 点击右侧“结果”，按目录选择下载。')
    with st.expander('能力与使用边界'):
        st.markdown('基因型质控：PLINK2 · 统计：Python / PopLDdecay · 群体结构：PLINK2 PCA · 遗传力：GCTA · GWAS：GAPIT · GS：BGLR 或 kernel_ridge。\n\n另含表型、环境分析、文献检索与育种推荐。目标明确自动执行；缺少关键条件才追问。')
        if st.button('查看完整工具与软件包清单',use_container_width=True):queue_prompt(st.session_state,ident,'你有哪些功能，可以做哪些分析，用什么工具和软件包？');st.session_state['mg_view']='chat'
    with st.expander('高级功能'):
        st.caption('原工作台全部保留，用于专家参数、对照和文献库管理。')
        if st.button('打开原工作台'):st.session_state['chat_legacy']=True;st.rerun()
    st.markdown('<p class="mg-note">MaizeGS · 科研工作台 38.22<br>真实计算 · 可追溯结果</p>',unsafe_allow_html=True)
state_path=BASE/ident/'state.json';state=read_json(state_path)
if not isinstance(state,dict):
    st.error('会话 state.json 顶层结构异常，原文件保留。请检查服务器脚本诊断；不需要重传数据。');st.stop()
state=state or {'files':{}};state['_session_id']=ident
def persist(data):save_state(state_path,data)
from decision.dataset_identity import reconcile_idle
reconcile_idle(ROOT,BASE,state)
session=get_session(ROOT,'chat_v2',ident);messages=list(session.get('messages',[]))
def render_chat_surface():
    global progress_host, response_host
    with st.container(border=False,key='mg_chat_header'):
        st.markdown('<div class="mg-pane-title"><span><b>科研对话</b><small>描述目标 · 自动调度工具</small></span><em>CHAT</em></div>',unsafe_allow_html=True)
        progress_host=st.empty()
        from decision.chat_activity import render as render_activity
        with progress_host.container():
            from decision.chat_requests import snapshot as request_snapshot
            watched_session=ident
            @st.fragment(run_every='2s')
            def request_watch():
                if not is_current(st.session_state,watched_session):return
                # A different session can finish while this one is being read.
                # Refresh its unread badge/list without changing the active ID.
                if history_revision(history_path)!=visible_history_revision:st.rerun()
                record=request_snapshot(BASE,watched_session)
                if record:
                    render_activity(st,BASE,watched_session)
                    if record.get('state')=='queued':st.caption('问题正在排队')
                    if record.get('state')=='interrupted':st.warning(record.get('message'))
                    seen='mg_request_seen_'+watched_session
                    if not record.get('active') and st.session_state.get(seen)!=record['id']:
                        st.session_state[seen]=record['id']
                        if is_current(st.session_state,watched_session):st.rerun()
            request_watch()
    with st.container(height=500,border=False,key='mg_transcript',**({'autoscroll':True} if 'autoscroll' in inspect.signature(st.container).parameters else {})):
        if not messages:
            st.markdown('<div class="mg-hero"><img class="mg-hero-logo" src="'+icon_uri+'" alt="MaizeGS"><div class="mg-eyebrow">MAIZE GENOMICS · RESEARCH COMPANION</div><h1>让育种研究，从一句话开始。</h1><p>查阅文献、核对数据、开展分析。<br>告诉我你的研究目标，我们从这里继续。</p><div class="mg-workflow"><span>01 添加数据</span><i>→</i><span>02 说明目标</span><i>→</i><span>03 查看结果</span></div></div>',unsafe_allow_html=True)
            with st.container(key='mg_starter_cards',border=False):
                cols=st.columns(3)
                examples=[('📖 **读懂文献**\n检索GS与耐密研究，核对原文证据','基因组选择与GWAS有什么区别？'),('🧬 **分析数据**\n上传基因型与表型，先核对样本','请核对本会话附件中的基因型与表型样本，列出匹配情况，暂不分析。'),('🌱 **育种决策**\n比较真实预测结果，制定选择方案','进行耐密育种推荐需要哪些数据与评价依据？')]
                for col,(label,text) in zip(cols,examples):
                    if col.button(label,use_container_width=True):queue_prompt(st.session_state,ident,text)
            st.markdown('<div class="mg-welcome-note">无需填写操作清单，直接描述需求；缺少关键信息时，我会在对话中询问。</div>',unsafe_allow_html=True)
        from decision.chat_run_report import render as render_run_report
        if hasattr(st,'fragment'):
            @st.fragment(run_every='5s')
            def current_run_report():
                render_run_report(st,ROOT,read_json(state_path) or state,ident,controls=False)
            current_run_report()
        else:
            render_run_report(st,ROOT,read_json(state_path) or state,ident,controls=False)
        for i,message in enumerate(messages):
            old_trace=BASE/ident/('message_'+str(i)+'.json')
            if message['role']=='assistant' and not message.get('evidence') and old_trace.is_file():
                try:
                    records=json.loads(old_trace.read_text())
                    matching=[r for r in records if r.get('tool')=='knowledge' and r.get('result',{}).get('answer') and message['content'].startswith(r['result']['answer'])]
                    if matching:
                        message=response_message(message['content'],matching)
                        message['citation_id']=ident+'-restored-'+str(i);messages[i]=message
                except (ValueError,OSError):pass
            with st.chat_message(message['role'],avatar=str(ICON_PATH) if message['role']=='assistant' else None):
                if message['role']=='assistant':render_answer(ROOT,st,message,ident+'-'+str(i))
                else:
                    st.markdown(message['content'])
                    if i==len(messages)-1:
                        from decision.chat_requests import snapshot as request_snapshot
                        if request_snapshot(BASE,ident).get('active'):
                            st.markdown('<div class="mg-activity" role="status"><span class="mg-activity-spin">◔</span><div>智能体正在处理，请稍候…</div></div>',unsafe_allow_html=True)
            trace_path=BASE/ident/('message_'+str(i)+'.json')
            if message['role']=='assistant' and trace_path.exists():
                with st.expander('查看工具执行记录'):
                    for record in json.loads(trace_path.read_text()):
                        labels={'audit_pedigree':'核对子代与亲本关系','revise_decision_report':'生成新版决策报告','diagnose_request':'核对请求与计算任务的实际诊断','resume_analysis':'核对原配置并继续任务','plan_task':'正在规划本轮目标与步骤','load_skill':'正在读取领域流程规范','task_result':'核实本轮实际执行回执','completion_check':'核对完成条件并继续执行','model':'正在理解问题并调用大模型','analysis_readiness':'正在核查当前数据和模型条件','supplement_batch':'正在核对并追加批次输入','read_input':'正在读取实际输入文件','query_result':'正在筛选实际结果数据','label_dataset':'本会话数据标签与逐项提问','inspect_data':'核对样本ID与附件配对','dataset_catalog':'查看批次与用途','apply_dataset_manifest':'校验并保存批次清单','capabilities':'读取分析工具与软件包清单','library_catalog':'查询文献库清单与统计','inventory':'检查数据与附件','register':'登记并转换数据','analyze':'校验计划与提交计算','knowledge':'检索文献证据','evidence':'读取分析证据','reply':'组织回答','list_results':'浏览结果目录','read_result':'读取结果文件','status':'查询任务状态','select_run':'关联分析运行'}
                        st.caption(labels.get(record['tool'],record['tool']))
                        st.json(record['result'])
        from decision.chat_requests import snapshot as request_snapshot
        current_request=request_snapshot(BASE,ident)
        if current_request:
            @st.fragment(run_every='2s')
            def execution_progress():
                latest=request_snapshot(BASE,ident)
                if not latest:return
                with st.expander('本轮执行进度与工具',expanded=latest.get('active') or latest.get('state') in ('paused','interrupted','failed','partial')):
                    from decision.request_monitor import render_progress
                    render_progress(st,BASE,ident,latest['id'],compact=True)
                    if latest.get('state') in ('paused','interrupted','failed','cancelled','partial') and not latest.get('continued_by'):
                        if st.button('继续此请求',key='chat_continue_'+ident):
                            from decision.chat_requests import enqueue
                            try:enqueue(ROOT,BASE,ident,'继续',config,resume_request=latest['id']);st.rerun()
                            except (ValueError,OSError) as error:st.warning(str(error))
            execution_progress()
        model_state = read_json(state_path) or state
        model_offer = model_state.get('pending_model_selection') or {}
        if not (current_request or {}).get('active'):
            from decision.analysis_options import CONFIRM, SUPPLEMENT, RECHECK
            from decision.chat_followup import KEY as FOLLOWUP, APPROVE, DECLINE
            followup = model_state.get(FOLLOWUP) or {}
            pending_id = followup.get('id')
            if pending_id:
                if followup.get('operation'):
                    for column, label in zip(st.columns(2), (APPROVE, DECLINE)):
                        if column.button(label, key='followup_' + pending_id + label):
                            queue_prompt(st.session_state,ident,label+' '+pending_id)
                else:
                    with st.form('followup_' + pending_id):
                        detail = st.text_input('补充信息', key='detail_' + pending_id,
                                               placeholder='用一句话回答上面的问题')
                        if st.form_submit_button('提交并继续') and detail.strip():
                            queue_prompt(st.session_state,ident,'补充信息：'+pending_id+'：'+detail.strip())
            elif model_state.get('pending_execution_scope'):
                from decision.execution_scope_review import CHOICES
                pending_scope=model_state['pending_execution_scope']
                st.info(pending_scope['reason'])
                for column,label in zip(st.columns(len(CHOICES)),CHOICES):
                    if column.button(label,key='scope_offer_'+pending_scope['id']+label):
                        queue_prompt(st.session_state,ident,label+' '+pending_scope['id'])
            elif model_offer.get('id'):
                buttons = ((CONFIRM, SUPPLEMENT) if model_offer['offer']['scope']['models']
                           else (SUPPLEMENT,))
                for column, label in zip(st.columns(len(buttons)), buttons):
                    if column.button(label, key='model_offer_' + model_offer['id'] + label):
                        queue_prompt(st.session_state,ident,label+' '+model_offer['id'])
            elif model_state.get('model_supplement_request') and st.button(RECHECK, key='recheck_' + ident):
                queue_prompt(st.session_state,ident,RECHECK)
        response_host=st.empty()
    with st.container(border=False,key='mg_composer'):
        # Prefer the native inline attachment control; old runtimes get a single popover button.
        native='accept_file' in inspect.signature(st.chat_input).parameters
        pending=[]
        if not native:
            if hasattr(st,'popover'):
                with st.popover('📎',help='添加附件'):
                    pending=st.file_uploader('添加任意数据、代码或说明附件',accept_multiple_files=True,key='upload_'+ident) or []
            else:
                if st.button('📎',help='添加附件'):st.session_state['attach_open']=not st.session_state.get('attach_open',False)
                if st.session_state.get('attach_open'):pending=st.file_uploader('添加附件',accept_multiple_files=True,key='upload_'+ident) or []
            for upload in pending:
                cache='saved_'+ident+'_'+str(getattr(upload,'file_id',upload.name+str(upload.size)))
                if not st.session_state.get(cache):ingest_upload(upload,ident,state);persist(state);st.session_state[cache]=True
        from decision.chat_requests import snapshot as request_snapshot
        kwargs=dict(key='chat_input_'+ident,disabled=bool(request_snapshot(BASE,ident).get('active')))
        if native:kwargs.update(accept_file='multiple')
        prompt=st.chat_input('向 MaizeGS 提问，或添加数据开始分析…',**kwargs)
    return prompt,native

from decision.chat_panels import render_monitor,render_results
from decision.chat_workspace import render_workspace
if st.session_state.get('mg_view')=='files':st.session_state['mg_view']='chat'
st.markdown('<div class="mg-topbar"><div><b>MaizeGS · 科研工作台</b><small>文献 / 数据 / 分析 / 决策</small></div><span class="mg-version">WORKBENCH 38.22</span></div>',unsafe_allow_html=True)
def toggle_panel(name):
    st.session_state['mg_right_panel']=None if st.session_state.get('mg_right_panel')==name else name

panel=st.session_state.get('mg_right_panel')
if panel not in ('monitor','results','workspace'):panel=None
prompt=None;native=False;progress_host=None;response_host=None
with st.container(height=700,border=False,key='mg_workspace'):
    if panel:
        chat_column,drawer_column,rail_column=st.columns([65,30,5],gap='small')
    else:
        chat_column,rail_column=st.columns([95,5],gap='small');drawer_column=None
    with chat_column:
        if st.session_state.get('mg_view')=='api' or not connected:
            with st.container(height=600,border=False,key='mg_api_pane'):
                if connected and st.button('← 返回对话'):
                    st.session_state['mg_view']='chat';st.rerun()
                render_connection(st,config)
                if st.session_state.get('mg_api_pending_provider'):st.rerun()
                st.caption('右侧“工作区”查看文件与批次，“任务”查看进度，“结果”查看输出。')
        else:
            with st.container(height=600,border=False,key='mg_chat_pane'):
                prompt,native=render_chat_surface()
    if drawer_column is not None:
        with drawer_column:
            with st.container(height=600,border=False,key='mg_drawer'):
                with st.container(key='mg_drawer_header',border=False):
                    heading,close=st.columns([3,1])
                    with heading:
                        label={'monitor':'任务监控','results':'结果展示与下载','workspace':'工作区'}[panel]
                        subtitle={'monitor':'请求、工具与计算 · 3s 刷新','results':'预览与选择下载 · 5s 刷新','workspace':'会话文件 · 批次 · 核对报告'}[panel]
                        st.markdown('<div class="mg-drawer-heading"><b>'+label+'</b><small>'+subtitle+'</small></div>',unsafe_allow_html=True)
                    with close:
                        st.button('收起 ›',key='mg_close_panel',help='收起工具面板，聊天区自动扩展',use_container_width=True,on_click=toggle_panel,args=(panel,))
                with st.container(height=500,key='mg_drawer_body',border=False):
                    drawer_session,drawer_state_path,drawer_state=ident,state_path,state
                    def drawer_view():
                        if not is_current(st.session_state,drawer_session):return
                        current=read_json(drawer_state_path) or drawer_state
                        current['_session_id']=drawer_session
                        if panel=='monitor':render_monitor(st,ROOT,current,drawer_session)
                        elif panel=='results':
                            if st.button('刷新运行列表与结果',key='refresh_results_'+drawer_session):st.rerun()
                            render_results(st,ROOT,current,drawer_session)
                        else:render_workspace(st,ROOT,BASE,current,drawer_session)
                    if hasattr(st,'fragment') and panel=='monitor' and not prompt and not st.session_state.get('mg_prompt'):st.fragment(run_every='3s' if panel=='monitor' else '5s')(drawer_view)()
                    else:drawer_view()
    with rail_column:
        with st.container(height=600,border=False,key='mg_rail'):
            st.markdown('<div class="mg-rail-label">工具</div>',unsafe_allow_html=True)
            st.button('工作区',key='mg_toggle_workspace',icon=':material/table_view:',help='展开 / 收起会话文件、批次与核对报告',use_container_width=True,type='primary' if panel=='workspace' else 'secondary',on_click=toggle_panel,args=('workspace',))
            st.button('任务',key='mg_toggle_monitor',icon=':material/monitoring:',help='展开 / 收起任务监控',use_container_width=True,type='primary' if panel=='monitor' else 'secondary',on_click=toggle_panel,args=('monitor',))
            st.button('结果',key='mg_toggle_results',icon=':material/folder_open:',help='展开 / 收起结果预览和下载',use_container_width=True,type='primary' if panel=='results' else 'secondary',on_click=toggle_panel,args=('results',))
            st.markdown('<div class="mg-rail-note">点击<br>展开</div>',unsafe_allow_html=True)
question=take_prompt(st.session_state,ident) if connected and st.session_state.get('mg_view')!='api' else None
if prompt:
    if native:
        if prompt.files:st.session_state['mg_right_panel']='workspace'
        question=prompt.text
        uploaded=[]
        for upload in prompt.files:uploaded.extend(ingest_upload(upload,ident,state))
        if uploaded:state.setdefault('upload_groups',[]).append({'id':uuid.uuid4().hex,'files':uploaded})
        persist(state)
        if not question and prompt.files:
            if state.get('pending_followup'):
                st.info('附件已保存。请回答对话中的待补充问题，我会使用当前附件继续。')
            elif state.get('model_supplement_request'):
                st.info('附件已保存。请在对话框说明文件对应的原批次、地点及用途，以便补充登记。')
            else:
                question='我上传了这些附件。请先核对保存情况和文件类型；没有明确分析要求时仅保存，不自动登记或启动分析。'
    else:question=prompt
if question:
    from decision.chat_requests import enqueue
    try:
        enqueue(ROOT,BASE,ident,question,config)
    except Exception as error:
        st.error(str(error))
    else:
        st.rerun()
