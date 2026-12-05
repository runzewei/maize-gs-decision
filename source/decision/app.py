"""UI for the maize GS pipeline and its per-stage evidence."""
import io
import base64
import html
import json
import os
import shlex
import subprocess
import sys
import zipfile
import uuid
import datetime
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
import pandas as pd
import streamlit as st
from PIL import Image
from decision.agent import ask, test_llm_connection
from decision.dashboard import STAGES, TABLES, read_json, stage_states, tail, command, launch, key_files, stage_assets
from decision.knowledge import prepare_answer, index_status, cited_sources, hide_unverified_doi_links, finalize_answer
from decision.citation_ui import render_message as render_knowledge_message
from decision.library_ui import render_library_panel, source_label
from decision.llm_stream import stream_chat
from decision.media_preview import display_figure
from decision.plan_graph import start as start_plan_graph, resume as resume_plan_graph, inspect as inspect_plan_graph
from decision.planner import repair_saved_draft
from decision.language import tr, reply_language
from decision.biomart import read_delimited as read_biomart_table, read_crosswalk, enrich as enrich_biomart, packaged_crosswalk, PACKAGED_BIOMART, normalize_coordinates
from decision.uploads import register_cohort, phenotype_fields
from decision.pedigree import inspect_parents, ParentConflict, conflict_tsv
from pipeline.chip_policy import coordinate_reference
from decision.retention import delete_run, delete_upload, upload_blockers
from decision.job_control import inspect_job, stop_job, reconcile_interrupted
from decision.conversations import list_sessions, new_session, delete_session, save_session, get_session
from decision.enrichment_plot import plot_bytes, select_plot_terms
from decision.brand import ICON_PATH, mark as brand_mark
from pipeline.selection import inventory, validate, run_id
from pipeline.workflow import ANALYSES, resolve_analyses, resolve_stages
from pipeline.reference import VERSIONS, missing as missing_reference, available as available_references
from decision.traits import label as trait_label, describe as describe_trait, register_definition
from pipeline.hapmap import template as hapmap_template, HEADER as HAPMAP_HEADER

st.set_page_config(page_title='MaizeGS · 玉米耐密智能决策', page_icon=Image.open(ICON_PATH), layout='wide')
with st.sidebar:
    interface_language = st.selectbox('Language / 语言', ['中文', 'English'], key='interface_language')
lang = 'en' if interface_language == 'English' else 'zh'
def tx(zh: str, en: str) -> str:
    return tr(zh, en, lang)
STAGE_EN = {'01_genotype_qc':'Genotype QC', '02_genotype_statistics':'Genotype statistics',
            '03_population_pca':'Population structure', '04_phenotype_qc':'Phenotype QC',
            '05_environment_qc':'Environment QC', '06_heritability':'Heritability',
            '07_gwas':'GWAS', '08_prediction':'Genomic prediction', '09_decision_report':'Decision report'}
def stage_label(code):
    return code[:2] + ' · ' + (STAGE_EN.get(code, code) if lang == 'en' else STAGES[code])
bind_hosts = [os.getenv('GS_WEB_HOST'), st.config.get_option('server.address')]
public_bind = any(host and host not in ('127.0.0.1', 'localhost', '::1') for host in bind_hosts)
if public_bind and os.getenv('GS_WEB_AUTH_MODE') not in ('jupyterhub', 'local'):
    st.error(tr('当前 IP 直连入口没有登录与数据隔离，已关闭运行和上传功能，避免其他访问者查看您的数据。请使用带账号隔离的服务器入口；管理员参见部署文档。',
                'This direct IP endpoint has no account isolation. Runs and uploads are disabled to protect user data. Use the account-isolated server endpoint; administrators should consult the deployment guide.', lang))
    st.stop()
icon_url = 'data:image/png;base64,' + base64.b64encode(ICON_PATH.read_bytes()).decode('ascii')
st.markdown('<style>' + (ROOT/'decision/ui.css').read_text(encoding='utf-8').replace('__MAIZEGS_ICON__', icon_url) + '</style>', unsafe_allow_html=True)
def navigate_to(name):
    st.session_state['workspace_page'] = name
    if name == '任务监控' and st.session_state.get('submitted'):
        st.session_state['current_run'] = st.session_state['submitted']

with st.sidebar:
    st.markdown('<div class="brand-sidebar"><span class="brand-sidebar-badge">'+brand_mark()+'</span><span>MaizeGS</span></div>', unsafe_allow_html=True)
    st.caption(tx('耐密育种 · 科研决策工作台', 'Density-tolerant breeding · research workspace'))
    if st.button(tx('刷新运行列表', 'Refresh runs')): st.rerun()
    st.markdown(tx('### 🧭 工作空间', '### 🧭 Workspace'))
    pages = {'知识问答':tx('📚  知识问答','📚  Knowledge Q&A'), '运行设置':tx('⚙️  分析工作台','⚙️  Analysis workbench'),
             '任务监控':tx('📡  任务监控','📡  Task monitor'), '结果总览':tx('📊  结果总览','📊  Results'),
             '证据智能体':tx('🔎  证据智能体','🔎  Evidence agent')}
    page = st.radio(tx('工作空间','Workspace'), list(pages), format_func=pages.get,
                    label_visibility='collapsed', key='workspace_page')
    if os.getenv('GS_WEB_AUTH_MODE') == 'jupyterhub':
        st.markdown('<a href="/hub/home" target="_self">' + tx('返回账号中心', 'JupyterHub home') + '</a> · '
                    '<a href="/hub/logout" target="_self">' + tx('退出登录 / 切换账号', 'Log out / switch account') + '</a>',
                    unsafe_allow_html=True)
    runs = {'默认分析': ROOT}
    for folder in sorted((ROOT/'runs').glob('*')):
        if folder.is_dir() and ((folder/'selection.json').is_file() or (folder/'ui_job.json').is_file()): runs[folder.name] = folder
    if st.session_state.get('current_run') not in (None, *runs):
        st.session_state.pop('current_run')
    def run_label(name):
        if name == '默认分析': return tx('示例分析 · 默认结果','Example analysis · default results')
        folder = runs[name]
        job = read_json(folder/'ui_job.json')
        selection = read_json(folder/'selection.json')
        title = job.get('title') or f"{selection.get('train_batch', '')} → {', '.join(selection.get('prediction_batches', []))}"
        return f"{title or name} · {name[-10:]}"
    active_name = st.selectbox(tx('当前运行','Current run'), list(runs), format_func=run_label, key='current_run')
    active = runs[active_name]
    if active_name != '默认分析':
        reconcile_interrupted(active)
    conversation_scope = None
    if page == '运行设置':
        conversation_scope = 'planner'
    elif page == '知识问答':
        conversation_scope = 'knowledge'
    elif page == '证据智能体':
        conversation_scope = 'evidence_'+(active_name if active_name != '默认分析' else 'example')
    conversation_id = None
    with st.expander(tx('管理当前运行','Manage current run')):
        if active_name == '默认分析':
            st.caption(tx('默认示例结果不会自动清理，也不能在页面删除。','Default example results are retained and cannot be deleted here.'))
        else:
            job_status = inspect_job(active)
            if job_status['pid']:
                st.caption(tx(f"主进程 PID={job_status['pid']}。日志停更不等于进程退出。",
                              f"Main process PID={job_status['pid']}. A quiet log does not mean it exited."))
                if st.button(tx('停止当前任务','Stop this run'), key=f'stop_run_{active_name}'):
                    try:
                        stop_job(active)
                        st.info(tx('已发送终止信号。请刷新，待进程退出后再删除。','Termination signal sent. Refresh and delete after the process exits.'))
                    except (OSError, RuntimeError, ValueError) as error:
                        st.error(str(error))
                force_confirmed = st.checkbox(tx('确认强制停止仍未退出的任务','Confirm force stop if the run will not exit'),
                                              key=f'force_stop_confirm_{active_name}')
                if st.button(tx('强制停止当前任务','Force stop this run'), disabled=not force_confirmed,
                             key=f'force_stop_run_{active_name}'):
                    try:
                        stop_job(active, force=True)
                        st.info(tx('已发送强制停止信号。请刷新确认进程退出。','Force-stop signal sent. Refresh to confirm it exited.'))
                    except (OSError, RuntimeError, ValueError) as error:
                        st.error(str(error))
            elif job_status['unverified_lock']:
                st.warning(tx('锁仍由进程持有，但无法核实主进程身份。请管理员检查该账号的进程；系统不会误杀其他任务。',
                              'A process still holds the lock, but its identity cannot be verified. Ask an administrator to inspect it.'))
            st.caption(tx('只删除当前账号选中的运行结果；不会删除其他账号或原始上传批次。活跃任务不能删除。','Delete only the selected run for this account. Other accounts and uploaded batches are unaffected. Active runs cannot be deleted.'))
            confirmed = st.checkbox(tx('确认删除此运行及其结果','Confirm deletion of this run and its results'), key=f'delete_run_confirm_{active_name}')
            if st.button(tx('删除当前运行','Delete current run'), disabled=not confirmed):
                try:
                    if delete_run(ROOT, active_name):
                        st.rerun()
                    else:
                        st.warning(tx('任务仍在运行或状态未确认；请结束后再删除。','The task is still active or its status is unclear. Stop it before deleting.'))
                except (OSError, ValueError) as error:
                    st.error(tx('删除失败：','Deletion failed: ')+str(error))
    with st.expander(tx('大模型连接设置','Language model connection')):
        base = st.text_input('Base URL', value=os.getenv('GS_LLM_API_BASE', 'https://api.deepseek.com'))
        model = st.text_input('Model', value=os.getenv('GS_LLM_MODEL', ''), help=tx('填写账号实际支持的模型 ID','Enter a model ID supported by your account.'))
        key = st.text_input('API Key', type='password') or os.getenv('GS_LLM_API_KEY', '')
        temperature = st.slider(tx('Temperature · 回答随机性','Temperature · response variation'), 0., 2., .2, .05,
                                help=tx('较低值使相同证据下的回答更稳定；较高值增加措辞和思路变化，不提高分析模型的预测准确率。',
                                        'Lower values give steadier wording for the same evidence. Higher values vary wording; they do not improve prediction accuracy.'))
        config = dict(base_url=base.strip(), model=model.strip(), api_key=key, temperature=temperature, language=lang)
        ready = all(config[k] for k in ('base_url', 'model', 'api_key'))
        use_llm = st.checkbox(tx('启用大模型回答','Enable language-model answers'), value=ready, disabled=not ready)
        st.caption(tx('调用 API 会发送问题和检索证据；密钥不写入运行配置。','API calls send the question and retrieved evidence; the key is not saved in run settings.'))
        if st.button(tx('测试连接','Test connection'), disabled=not ready):
            try:
                with st.spinner(tx('连接中…','Connecting…')): test_llm_connection(config)
                st.success(tx('连接成功','Connection succeeded'))
            except Exception as error: st.error(tx('连接失败：','Connection failed: ')+type(error).__name__)
    st.caption(tx('玉米耐密基因组选择智能决策系统 v1.0','Maize Genomic Selection Decision System v1.0'))
if page in ('知识问答', '证据智能体', '运行设置'):
    header_title = {'知识问答':tx('知识问答','Knowledge assistant'),
                    '证据智能体':tx('证据智能体','Evidence assistant'),
                    '运行设置':tx('分析工作台','Analysis workspace')}[page]
    header_subtitle = {'知识问答':tx('从研究文献出发，清晰回答每一个问题。','Explore research evidence in a focused conversation.'),
                       '证据智能体':tx('围绕当前运行的真实结果继续追问。','Ask follow-up questions about this run’s results.'),
                       '运行设置':tx('描述目标、审核计划，再启动分析。','Describe your goal, review the plan, then start analysis.')}[page]
    st.markdown('<div class="workspace-header"><div><div class="title"><span class="workspace-brand-badge">'+brand_mark()+'</span>MaizeGS · '+html.escape(header_title)+
                '</div><div class="subtitle">'+html.escape(header_subtitle)+'</div></div><div class="run-badge">'+
                html.escape(tx('当前运行：','Current run: ')+active_name)+'</div></div>', unsafe_allow_html=True)
    selection_key = 'selected_conversation_'+conversation_scope
    conversation_list = list_sessions(ROOT, conversation_scope)
    conversation_ids = [item['id'] for item in conversation_list]
    if st.session_state.get(selection_key) not in conversation_ids:
        st.session_state[selection_key] = conversation_ids[0]
    section_name = {'知识问答':tx('知识问答','Knowledge Q&A'),
                    '运行设置':tx('运行计划','Run plans'),
                    '证据智能体':tx('当前运行的证据问答','Evidence for this run')}[page]
    current_title = next((item['title'] for item in conversation_list if item['id'] == st.session_state[selection_key]), '')
    with st.expander(tx('会话 · ','Conversation · ')+section_name+' · '+current_title[:28]):
        create_col, delete_col = st.columns([1, 1])
        if create_col.button(tx('＋ 新会话','＋ New conversation'), key='new_conversation_'+conversation_scope):
            st.session_state[selection_key] = new_session(ROOT, conversation_scope)
            st.rerun()
        if delete_col.button(tx('删除当前会话','Delete selected conversation'), key='delete_conversation_'+conversation_scope):
            st.session_state[selection_key] = delete_session(ROOT, conversation_scope, st.session_state[selection_key])
            st.rerun()
        conversation_id = st.selectbox(tx('选择历史会话','Select conversation'), conversation_ids,
                                       format_func=lambda ident: next((item['title'] for item in conversation_list if item['id'] == ident), ident),
                                       key=selection_key)
        st.caption(tx('这里只显示本工作区的会话；删除会话不会删除分析结果。',
                      'Only conversations for this workspace appear here. Deleting one does not delete analysis results.'))
else:
    st.markdown('<div class="hero"><div class="hero-copy"><div class="hero-eyebrow">MAIZEGS · GENOMIC DECISION</div><h1>'+tx('玉米耐密基因组选择智能决策系统','Maize Density-Tolerance Genomic Selection')+'</h1><p>'+tx('从运行设置到关键证据，让分析过程与育种决策清晰可见。','Explore run settings, evidence and breeding decisions in one place.')+'</p></div><div class="hero-emblem">'+brand_mark()+'</div></div>', unsafe_allow_html=True)
    st.caption(tx('当前运行：','Current run: ')+active_name)

def load_table(path, limit=100000):
    if not path.is_file(): return pd.DataFrame()
    try: return pd.read_csv(path, sep='\t', nrows=limit)
    except (OSError, ValueError, pd.errors.ParserError) as error:
        st.warning(tx(f'{path.name} 暂无法读取：{type(error).__name__}',f'{path.name} cannot be read: {type(error).__name__}'))
        return pd.DataFrame()

def filtered(frame, prefix):
    cols = [c for c in ('batch', 'trait', 'site', 'model') if c in frame]
    if cols:
        for box, col in zip(st.columns(len(cols)), cols):
            value = box.selectbox(col, ['全部', *sorted(frame[col].dropna().astype(str).unique())],
                                  format_func=lambda x: tx('全部','All') if x == '全部' else x, key=prefix+col)
            if value != '全部': frame = frame[frame[col].astype(str) == value]
    return frame

def show_plain_table(frame, limit=100):
    """Render essential results without Streamlit's separately loaded DataFrame CSS."""
    view = frame.head(limit).astype(object).fillna('')
    headings = ''.join(f'<th style="padding:8px;border-bottom:1px solid #dce7e1;text-align:left">{html.escape(str(c))}</th>' for c in view.columns)
    rows = ''.join('<tr>' + ''.join(f'<td style="padding:8px;border-bottom:1px solid #edf1ef">{html.escape(str(v))}</td>' for v in row)
                   + '</tr>' for row in view.itertuples(index=False, name=None))
    st.markdown('<div style="overflow:auto;max-height:650px"><table style="border-collapse:collapse;background:white;color:#252525;width:100%"><thead><tr>'
                + headings + '</tr></thead><tbody>' + rows + '</tbody></table></div>', unsafe_allow_html=True)

def conversation_welcome(title: str, description: str, examples: list[str], scope: str) -> str | None:
    st.markdown('<div class="assistant-welcome"><span class="brand-badge">'+brand_mark()+'</span><h2>'+html.escape(title)+
                '</h2><p>'+html.escape(description)+'</p></div>', unsafe_allow_html=True)
    prompt = None
    for index in range(0, len(examples), 2):
        columns = st.columns(2)
        for offset, example in enumerate(examples[index:index+2]):
            if columns[offset].button('✦  '+example, key=f'{scope}_suggestion_{index+offset}', width='stretch'):
                prompt = example
    return prompt

def monitor():
    states = stage_states(active)
    requested = read_json(active/'ui_job.json').get('stages') or list(STAGES)
    states = [row for row in states if row['stage'] in requested]
    if active_name != '默认分析':
        job = inspect_job(active)
        if job['pid']:
            st.caption(tx(f"主进程 PID={job['pid']}；最近日志更新时间距今约 {job['log_age_seconds']} 秒。长时间无输出时可检查进程后在左侧停止。",
                          f"Main PID={job['pid']}; last launcher log update about {job['log_age_seconds']} seconds ago. Inspect or stop it from the sidebar if needed."))
        elif job['unverified_lock']:
            st.warning(tx('运行锁仍被占用，但主进程无法核实；请管理员检查。','The run lock is held but the main process cannot be verified. Ask an administrator to inspect it.'))
    count = sum(x.get('status') == 'completed' for x in states)
    total = len(states) or 1
    st.progress(count/total, text=tx(f'已完成 {count}/{total} 个本次阶段（按阶段计数，非耗时估算）',
                                     f'{count}/{total} requested stages completed (stage count, not a time estimate)'))
    labels = {'completed': tx('✅ 已完成','✅ Completed'), 'running': tx('🔄 运行中','🔄 Running'), 'failed': tx('❌ 失败','❌ Failed'),
              'interrupted': tx('⏹️ 已中断','⏹️ Interrupted')}
    headers = tuple(tx(zh,en) for zh,en in [('阶段','Stage'),('分析','Analysis'),('状态','Status'),('开始时间','Started'),('结束时间','Ended')])
    rows = [(
        x['stage'], STAGE_EN.get(x['stage'], x['label']) if lang == 'en' else x['label'], labels.get(x.get('status'), tx('○ 未运行','○ Not run')),
        x.get('started_at', ''), x.get('ended_at', ''),
    ) for x in states]
    cells = ''.join(
        '<tr>' + ''.join(
            f'<td style="padding:8px;border-bottom:1px solid #edf1ef">{html.escape(str(value))}</td>'
            for value in row
        ) + '</tr>'
        for row in rows
    )
    st.markdown(
        '<div style="overflow-x:auto"><table style="width:100%;border-collapse:collapse;background:white;color:#252525">'
        '<thead><tr>' + ''.join(
            f'<th style="text-align:left;padding:8px;border-bottom:1px solid #dce7e1">{title}</th>'
            for title in headers
        ) + '</tr></thead><tbody>' + cells + '</tbody></table></div>',
        unsafe_allow_html=True,
    )
    st.caption(tx('运行状态来自 pipeline 状态文件；服务器中断后请结合日志核实。','Run status comes from pipeline state files; check logs if the server was interrupted.'))
    logs = sorted((active/'results/logs').glob('*.log'), key=lambda p:p.stat().st_mtime, reverse=True)
    if (active/'launcher.log').exists(): logs.insert(0, active/'launcher.log')
    if logs:
        path = st.selectbox(tx('日志','Log'), logs, format_func=lambda p:p.name)
        st.code(tail(path).replace('\r', '\n'), language='text')
        st.caption(tx('最新 24 KB 日志，包含训练子任务 tqdm 进度及失败原因。','Latest 24 KB of logs, including training progress and failure details.'))
    else: st.info(tx('还没有运行日志。','No run logs yet.'))

if page == '运行设置':
    expert_mode = st.toggle(tx('高级数据管理与专家设置', 'Advanced data management and expert settings'), value=False, key='expert_setup_mode')
    if not expert_mode:
        from decision.workspace_ui import render_workspace
        render_workspace(ROOT, st, tx, config if use_llm else None, conversation_id, lang, navigate_to)
        st.stop()
    st.subheader(tx('配置本次分析','Configure this analysis'))
    try: cohorts = inventory(ROOT)
    except (ValueError, OSError) as error:
        cohorts = {}; st.error(str(error))
    def batch_caption(name):
        row=cohorts[name]
        role=tx('训练','Training') if row.get('role')=='train' else tx('预测','Prediction') if row.get('role')=='predict' else tx('旧批次','Legacy')
        return f"{name} · {role} · {row.get('sample_year') or tx('年份未登记','Year unspecified')}"
    if st.session_state.pop('uploaded_batch_notice', None): st.success(st.session_state['last_uploaded_batch'])
    with st.expander(tx('登记自己的训练或预测批次','Register a training or prediction batch')):
        st.caption(tx('可用历史材料训练，对新年份材料预测。未知未来天气时可选纯基因型预测，或明确沿用历史天气作情景预测；材料年份与天气年份分开记录。若要推荐具体亲本，请提供可靠的亲本对应表。',
                      'Train on historical material and predict new-year candidates. Choose genotype-only prediction or an explicit historical-weather scenario; sample and weather years are recorded separately.'))
        complete_versions = available_references(ROOT)
        with st.expander(tx('参考资源与版本范围','Reference resources and supported assemblies')):
            for version in VERSIONS:
                absent = missing_reference(ROOT, version)
                st.write('B73 '+version+': '+(tx('资源齐全','Resources present') if not absent else tx('缺少：','Missing: ')+', '.join(path.name for path in absent)))
            st.caption(tx('仅开放配套资源齐全的版本。同版本 SNP 对齐不等于跨版本坐标转换，本版不自动转换坐标。', 'Only complete resource versions are offered. Same-assembly SNP alignment is not cross-assembly coordinate conversion.'))
        upload_role = st.radio(tx('数据用途','Data purpose'), ['训练批次', '预测批次'] if not cohorts else ['预测批次', '训练批次'],
                               format_func=lambda x: {'预测批次':'Prediction batch','训练批次':'Training batch'}.get(x,x) if lang == 'en' else x,
                               horizontal=True)
        upload_batch = st.text_input(tx('新批次名','New batch name'), placeholder='train / pred / 自定义批次')
        st.caption(tx('名称无需年份前缀，可使用train、pred等；训练/预测角色及年份单独保存。已有batch列会按新名称登记，原始表保留；一个导入表请只包含一个来源批次。',
                      'Names need no year prefix. Role and year are separate. A single source batch label is relabelled on import; the original table is preserved.'))
        train_options = [name for name in cohorts if cohorts[name].get('role') != 'predict']
        upload_train = st.selectbox(tx('用于 SNP 对齐的训练批次','Training batch for SNP alignment'), train_options,format_func=batch_caption) if upload_role == '预测批次' and train_options else None
        suggested_year=int(upload_batch[:4]) if len(upload_batch)>=4 and upload_batch[:4].isdigit() and 1900<=int(upload_batch[:4])<=2200 else min(2200,(cohorts[upload_train].get('sample_year') or datetime.date.today().year)+1) if upload_train else datetime.date.today().year
        upload_year=st.number_input(tx('材料/试验年份（与名称独立）','Sample/trial year (independent of name)'),min_value=1900,max_value=2200,value=suggested_year,step=1)
        weather_labels={'genotype_only':tx('不使用天气：纯基因型预测','No weather: genotype-only'),
                        'historical_scenario':tx('沿用训练批次天气：历史环境情景','Reuse training weather: historical scenario'),
                        'observed':tx('上传本批次天气','Upload this batch weather')}
        upload_weather_mode=st.selectbox(tx('天气使用方式','Weather usage'),['historical_scenario','genotype_only','observed'] if upload_role=='预测批次' else ['observed','genotype_only'],format_func=weather_labels.get)
        weather_ready=True
        if upload_weather_mode=='historical_scenario':
            st.warning(tx('结果表示所选历史环境下的条件预测，不代表已经预测明年的真实天气。沿用训练地点，不自动推测新地点天气。',
                          'Results are conditional on historical weather, not a forecast of next-year weather. No weather is inferred for new sites.'))
            if upload_train and cohorts[upload_train].get('weather_mode')=='genotype_only':
                weather_ready=False
                st.error(tx('所选训练批次没有天气，请选纯基因型预测或上传目标天气。','The training batch has no weather. Choose genotype-only or upload weather.'))
        elif upload_weather_mode=='genotype_only':
            st.info(tx('本次不使用天气，不生成环境SHAP。完整预测按G、RKHS、DOM模型运行；未上传样本信息时地点标记为UNSPECIFIED。',
                       'No weather or environmental SHAP is used. G/RKHS/DOM models are available; missing site metadata is labelled UNSPECIFIED.'))
        upload_mode = (cohorts[upload_train].get('analysis_mode','reference') if upload_train else
                       st.radio(tx('数据分析模式','Data analysis mode'), ['chip','reference'],
                                format_func=lambda value: tx('保留原编码（HapMap / VCF，不要求字母匹配FASTA）','Preserve literal coding (HapMap / VCF; no FASTA allele anchoring)') if value == 'chip'
                                else tx('按参考版本导入（VCF/HapMap默认兼容）','Assembly-based import (compatible VCF/HapMap by default)'), horizontal=True))
        marker_namespace = ''
        chip_confirmed = True
        upload_coordinate_version=None;upload_coordinate_evidence='';coordinate_ready=True
        if upload_mode == 'chip':
            upload_version = 'unverified'
            st.info(tx('HapMap和VCF均可直接上传；保留原始字母编码，自动统一为VCF，不要求把G/A改成FASTA的C。坐标未知时只开放不依赖参考位置的分析；有明确版本依据时可按来源声明坐标运行GWAS、LD及基因注释。GP/FULL按同版本先验及辅助表型条件运行，不按输入格式禁用。',
                       'Literal chip coding is retained. Unknown coordinates restrict reference analyses; a sourced assembly declaration enables coordinate-based GWAS/LD/annotation. GP/FULL depend on compatible priors and auxiliary phenotypes, not file format.'))
            if upload_train:
                upload_coordinate_version=cohorts[upload_train].get('coordinate_version')
                upload_coordinate_evidence=cohorts[upload_train].get('coordinate_evidence','')
                st.caption(tx('沿用训练批次坐标声明：','Training coordinate declaration: ')+str(upload_coordinate_version or 'unknown'))
            else:
                coordinate_choice=st.selectbox(tx('SNP坐标版本（独立于字母编码）','SNP coordinate assembly (separate from allele coding)'),['unknown',*complete_versions],
                    format_func=lambda value: tx('未确认','Unknown') if value=='unknown' else 'B73 '+value)
                upload_coordinate_version=None if coordinate_choice=='unknown' else coordinate_choice
                if upload_coordinate_version:
                    upload_coordinate_evidence=st.text_area(tx('坐标版本来源依据（必填）','Assembly declaration evidence (required)'),
                        placeholder='例如：同来源芯片2019/2020年已发表研究注明B73_RefGenV3，2023/2024年沿用相同位点定义。')
                    coordinate_ready=bool(upload_coordinate_evidence.strip())
            if upload_coordinate_version:
                st.warning(tx('坐标按来源声明使用，尚非逐位独立验证；不执行跨版本转换。保留芯片计数等位基因，不能称为参考正链ALT。',
                              'Coordinates are source-declared, not independently validated. No assembly conversion or genomic ALT anchoring is performed.'))
            marker_namespace = st.text_input(tx('标记来源标识（训练与预测一致）','Marker-source identifier (same for train/predict)'),
                value=cohorts[upload_train].get('marker_namespace','') if upload_train else '', disabled=bool(upload_train),
                placeholder='lab_chip_set_1', help='同一芯片位点定义和导出编码沿用同一标识；这是来源声明，不代表参考已经验证。未知来源之间不能仅靠相同坐标合并。')
            chip_confirmed = st.checkbox(tx('确认本批次采用上述来源的位点定义与一致的导出编码','Confirm this batch uses this source definition and consistent export coding'))
        else:
            upload_version = cohorts[upload_train]['reference_version'] if upload_train else st.selectbox(
                tx('输入基因型的 B73 参考版本','B73 reference assembly of the input genotypes'), complete_versions, format_func=lambda v: 'B73 '+v,
                help='须有实际坐标版本依据；资源齐全不代表输入已匹配参考。')
        origin_labels = {'unknown':tx('尚未记录','Not recorded'), 'measured':tx('实测基因型','Measured genotypes'), 'parent_derived':tx('根据亲本推导的杂交组合基因型','Hybrid genotypes inferred from parents')}
        genotype_origin = st.selectbox(tx('基因型来源','Genotype origin'), list(origin_labels), format_func=origin_labels.get)
        if upload_role == '预测批次' and upload_train and upload_mode != 'chip':
            st.caption(tx(f'预测 VCF/HapMap 须与训练批次处于 B73 {upload_version} 坐标；两种格式均按训练VCF对齐同版本SNP。',f'Prediction VCF/HapMap must use B73 {upload_version} coordinates like the training batch. Both formats align to the training VCF.'))
        st.caption(tx('登记批次只保存数据与性状字段，本次要分析的目标性状在登记后选择。支持自定义字段，例如 TKW、Flowering_days、ASI_7500；列名以英文字母开头，仅含字母、数字和下划线。中文全称与单位可在分析设置中登记。',
                      'Register data fields now and select analysis targets later. Custom fields such as TKW, Flowering_days and ASI_7500 are supported; use letters, digits and underscores, starting with a letter.'))
        upload_format = st.radio(tx('基因型文件格式','Genotype file format'), ['vcf', 'hapmap'],
                                 format_func=lambda value: 'HapMap (.hmp.txt / .hmp.txt.gz)' if value == 'hapmap' else 'VCF (.vcf / .vcf.gz)', horizontal=True)
        strict_genotype=False
        if upload_mode=='reference':
            st.caption(tx('VCF/HapMap默认兼容导入：保留原始碱基，HapMap自动转换为固定计数VCF；预测按训练VCF对齐。默认不强制匹配FASTA，不自动翻链。',
                          'Compatible VCF/HapMap import preserves literal bases, converts HapMap to fixed-count VCF, and aligns candidates to the training VCF without mandatory FASTA matching or automatic strand flips.'))
            strict_genotype=st.checkbox(tx('额外严格校验VCF/HapMap与FASTA一致（可选）','Also require strict VCF/HapMap FASTA anchoring (optional)'),value=False,key='upload_strict_genotype_reference')
        if upload_format == 'hapmap':
            st.download_button(tx('下载 HapMap 结构模板','Download HapMap structure template'), hapmap_template(),
                               file_name='hapmap_template.hmp.txt', mime='text/plain', on_click='ignore')
            st.caption(tx('模板仅示意格式。使用TAB分隔，支持双字母/IUPAC及缺失编码。默认保留字母并转换为VCF；仅主动勾选严格校验时，才按FASTA及strand进行参考锚定。',
                          'Use TAB separators; diploid/IUPAC and missing calls are accepted. Literal coding is converted to VCF by default; only the optional strict mode anchors against FASTA using strand declarations.'))
        upload_vcf = st.file_uploader(tx('子代基因型文件','Offspring genotype file'), type=['txt','gz'] if upload_format == 'hapmap' else ['vcf','gz'], key='upload_genotype_'+upload_format)
        if upload_vcf and upload_format == 'hapmap':
            reader = None
            compressed = False
            try:
                import gzip
                upload_vcf.seek(0)
                compressed = upload_vcf.read(2) == b'\x1f\x8b'
                upload_vcf.seek(0)
                reader = gzip.GzipFile(fileobj=upload_vcf) if compressed else upload_vcf
                header = reader.readline().decode('utf-8-sig').rstrip('\r\n').split('\t')
                if tuple(header[:11]) != HAPMAP_HEADER or len(header) < 12:
                    raise ValueError('HapMap 表头不符合11列元数据加样本列的标准格式')
                preview = []
                for _ in range(5):
                    line = reader.readline()
                    if not line: break
                    values = line.decode('utf-8').rstrip('\r\n').split('\t')
                    if len(values) != len(header): raise ValueError('预览行的列数与表头不一致')
                    preview.append(dict(zip(header[:11]+header[11:16], values[:11]+values[11:16])))
                st.caption(tx(f'预览前5个位点和前5个样本；样本总数 {len(header)-11}。', f'Preview first five markers/samples; total samples {len(header)-11}.'))
                show_plain_table(pd.DataFrame(preview), 5)
            except (OSError, ValueError, UnicodeError) as error:
                st.error(str(error))
            finally:
                if compressed and reader is not None:
                    reader.close()
                upload_vcf.seek(0)
        upload_pheno = st.file_uploader(tx('表型 / 样本信息 CSV 或 TSV（预测批次可不填）','Phenotype / sample metadata CSV or TSV (optional for prediction)'), type=['csv','tsv'], key='upload_pheno')
        parent_ready = True
        if upload_pheno:
            try:
                parent_report = inspect_parents(upload_pheno)
                if parent_report['conflict_materials']:
                    parent_ready = False
                    st.error(str(ParentConflict(parent_report)))
                    show_plain_table(pd.DataFrame(parent_report['conflict_rows']),200)
                    st.download_button(tx('下载跨地点亲本冲突清单','Download parent conflicts'),conflict_tsv(parent_report['conflict_rows']),
                                       file_name='parent_conflicts.tsv',mime='text/tab-separated-values',on_click='ignore')
                if parent_report['encoding_warnings']:
                    st.warning(tx('亲本名称含乱码替换符 �，请核对原始对应表并使用UTF-8导出；系统不自动猜测名称。',
                                  'Parent names contain replacement characters. Check the original cross map and export UTF-8; names are not guessed.'))
            except (OSError, ValueError, UnicodeError) as error:
                parent_ready = False
                st.error(str(error))
        traits_for_upload = []
        if upload_role == '训练批次' and upload_pheno:
            try:
                candidate_fields = phenotype_fields(upload_pheno)
                traits_for_upload = st.multiselect(tx('登记的实测性状字段（默认全部数值列，可排除编号等非性状列）',
                                                     'Measured fields to register (exclude numeric identifiers)'),
                                                   candidate_fields, default=candidate_fields)
                st.caption(tx('性状单元格中无法解析为有限数值的字符串（如#DIV/0!、未测、--）统一记为缺失NA；有效的0保留。原始表和转换明细随批次保存，全缺失列不能直接用于建模。',
                              'Unparseable/non-finite phenotype cells become NA; valid zeroes remain. Original input and conversion audit are saved. Entirely missing traits cannot be modeled.'))
                if not candidate_fields:
                    st.warning(tx('未发现可登记的数值性状，请检查列名和数据。','No numeric trait fields found. Check names and data.'))
            except (OSError, ValueError, UnicodeError) as error:
                st.error(str(error))
        elif upload_role == '预测批次':
            st.caption(tx('预测批次自动沿用所选训练批次的性状；未测表型保存为 NA，无需再次填写目标性状。',
                          'Prediction fields are inherited from training; unmeasured values are stored as NA.'))
        upload_parents = st.file_uploader(tx('子代—母本—父本对应 CSV 或 TSV（可选）','Offspring–female–male mapping CSV or TSV (optional)'), type=['csv','tsv'], key='upload_parents',
                                         help='三列：offspring_id、female_id、male_id。必须与 VCF 样本逐一对应；与表型 / 样本信息表二选一。') if upload_role == '预测批次' else None
        upload_weather = st.file_uploader(tx('逐日天气 CSV 或 TSV（每地点一份）','Daily weather CSV or TSV (one file per site)'), type=['csv','tsv'], accept_multiple_files=True, key='upload_weather') if upload_weather_mode=='observed' else []
        upload_ready = bool(parent_ready and weather_ready and coordinate_ready and upload_batch and upload_vcf and (upload_mode == 'chip' or upload_version in complete_versions) and
                            (upload_mode != 'chip' or marker_namespace and chip_confirmed) and
                            (upload_weather_mode!='observed' or upload_weather) and
                            (bool(upload_train) if upload_role=='预测批次' else bool(upload_pheno and traits_for_upload)))
        if st.button(tx('验证并登记批次','Validate and register batch'), disabled=not upload_ready):
            try:
                role = 'predict' if upload_role == '预测批次' else 'train'
                with st.spinner(tx('正在校验文件并对齐 SNP…','Validating files and aligning SNPs…')):
                    audit = register_cohort(ROOT, upload_batch.strip(), role, upload_vcf, upload_pheno,
                                            upload_weather, traits_for_upload, train_batch=upload_train,
                                            parent_file=upload_parents, reference_version=upload_version, genotype_format=upload_format,
                                            analysis_mode=upload_mode, marker_namespace=marker_namespace, genotype_origin=genotype_origin,
                                            sample_year=int(upload_year),weather_mode=upload_weather_mode,
                                            coordinate_version=upload_coordinate_version,coordinate_evidence=upload_coordinate_evidence,
                                            vcf_reference_policy='strict' if strict_genotype else 'compatible',
                                            hapmap_reference_policy='strict' if strict_genotype else 'compatible')
                st.session_state['last_uploaded_batch'] = f"已登记 {audit['batch']}；VCF 样本 {audit['samples']}，地点 {', '.join(audit['sites'])}。" + (f" SNP 覆盖率 {audit['coverage']:.1%}，REF/ALT 方向交换 {audit['flipped_alleles']} 个。" if role == 'predict' else '') + (' 未提供亲本表：结果仅推荐样本，不提供可核实的亲本组合。' if role == 'predict' and not audit.get('pedigree_known') else '')
                st.session_state['last_uploaded_batch'] += f" 材料年份：{audit.get('sample_year')}；天气模式：{audit.get('weather_mode')}；天气来源年份：{audit.get('weather_year')}。"
                imported = audit.get('phenotype_import',{})
                st.session_state['last_uploaded_batch'] += f" 表型缺失 {imported.get('missing_values',0)} 格，其中无法解析/非有限值转缺失 {imported.get('coerced_values',0)} 格；原表及明细已保存。"
                if role == 'train' and imported.get('all_missing_traits'):
                    st.session_state['last_uploaded_batch'] += ' 全缺失性状：'+', '.join(imported['all_missing_traits'])+'；分析时请排除。'
                st.session_state['uploaded_batch_notice'] = True
                st.rerun()
            except ParentConflict as error:
                st.error(str(error))
                show_plain_table(pd.DataFrame(error.report['conflict_rows']),200)
                st.download_button(tx('下载亲本冲突清单','Download parent conflicts'),conflict_tsv(error.report['conflict_rows']),
                                   file_name='parent_conflicts.tsv',mime='text/tab-separated-values',on_click='ignore')
            except (OSError, ValueError) as error: st.error(str(error))
    managed_uploads = []
    for name in cohorts:
        audit_path = ROOT/'00_input/phenotype'/name/'upload_audit.json'
        if audit_path.is_file() and read_json(audit_path).get('source') == 'user_upload':
            managed_uploads.append(name)
    legacy_cohorts = [name for name in cohorts if name not in managed_uploads and
                      not (ROOT/'00_input/phenotype'/name/'upload_audit.json').is_file()]
    with st.expander(tx('管理已上传批次','Manage uploaded batches')):
        st.caption(tx('列表来自当前账号工作区中仍存在的输入文件，不是浏览器缓存。旧版批次可能没有上传审计标记。',
                      'The list comes from input files still present in this account workspace, not browser cache. Older cohorts may lack upload audit records.'))
        if not managed_uploads:
            st.info(tx('没有新版已标记的上传批次。','No new-style tagged uploads remain.'))
        else:
            remove_name = st.selectbox(tx('选择批次','Select batch'), managed_uploads, key='remove_uploaded_batch')
            st.caption(tx(f'将删除当前账号中 {remove_name} 的基因型、表型/样本信息和天气文件。',
                          f'This will delete {remove_name} genotype, phenotype/sample metadata, and weather files in this account.'))
            try:
                blockers = upload_blockers(ROOT, remove_name)
            except (OSError, ValueError) as error:
                blockers = [str(error)]
            for reason in blockers:
                st.warning(reason)
            confirmed = st.checkbox(tx(f'确认删除批次 {remove_name}','Confirm deletion of batch '+remove_name),
                                    key=f'confirm_upload_delete_{remove_name}')
            if st.button(tx('删除所选批次','Delete selected batch'), disabled=bool(blockers) or not confirmed):
                try:
                    delete_upload(ROOT, remove_name)
                    st.success(tx(f'已删除批次 {remove_name}。','Deleted batch '+remove_name+'.'))
                    st.rerun()
                except (OSError, ValueError) as error:
                    st.error(str(error))
        if legacy_cohorts:
            st.markdown(tx('#### 旧版或预置批次（未标记）','#### Older or bundled cohorts (untagged)'))
            st.caption(tx('这些批次的基因型、表型和天气文件仍在当前账号工作区；若确认不再需要，可逐个删除。',
                          'These genotype, phenotype and weather files still exist in this account workspace. Delete an unneeded cohort individually.'))
            legacy_name = st.selectbox(tx('选择旧版批次','Select older cohort'), legacy_cohorts, key='remove_legacy_batch')
            try:
                legacy_blockers = upload_blockers(ROOT, legacy_name, allow_unmarked=True)
            except (OSError, ValueError) as error:
                legacy_blockers = [str(error)]
            for reason in legacy_blockers:
                st.warning(reason)
            legacy_confirm = st.checkbox(tx(f'确认永久删除旧版批次 {legacy_name} 的三类输入文件',
                                            f'Confirm permanent deletion of the three input folders for {legacy_name}'),
                                         key=f'confirm_legacy_delete_{legacy_name}')
            if st.button(tx('删除所选旧版批次','Delete selected older cohort'),
                         disabled=bool(legacy_blockers) or not legacy_confirm):
                try:
                    delete_upload(ROOT, legacy_name, allow_unmarked=True)
                    st.rerun()
                except (OSError, ValueError) as error:
                    st.error(str(error))
    if not cohorts:
        st.info(tx('尚无可选批次。请在上方登记训练数据；Docker部署的数据保存在 .env 中 GS_DATA_DIR 对应的 00_input 目录。大文件可放到 data/inbox 后通过容器内登记命令导入。',
                   'No cohorts yet. Register a training batch above. Docker inputs persist under GS_DATA_DIR/00_input; large files can be registered from the data/inbox mount.'))
        st.code('docker compose exec app python scripts/register_batch.py --help', language='bash')
    else:
        st.markdown('<div class="section-kicker">01 / '+tx('自然语言计划','CONVERSATIONAL PLANNING')+'</div>', unsafe_allow_html=True)
        st.subheader(tx('先告诉我你想分析什么','Tell me what you want to analyze'))
        st.caption(tx('描述训练批次、预测材料、目标性状和推荐数量。计划只是草案，审核后才可填入运行设置。',
                      'Describe the training batch, prediction material, target trait and ranking size. Review the draft before applying it.'))
        plan_session = get_session(ROOT, 'planner', conversation_id)
        plan_messages = list(plan_session.get('messages', []))
        prior_plan = plan_session.get('draft_plan')
        graph_thread = plan_session.get('graph_thread')
        if prior_plan and plan_messages and prior_plan.get('planner_rules_version') != 2:
            try:
                last_request = next(message['content'] for message in reversed(plan_messages) if message['role'] == 'user')
                prior_plan, repaired_issues = repair_saved_draft(
                    prior_plan, plan_session.get('draft_issues', []), last_request, cohorts, lang)
                save_session(ROOT, 'planner', conversation_id, plan_messages,
                             draft_plan=prior_plan, draft_issues=repaired_issues, graph_thread=graph_thread)
                plan_session['draft_issues'] = repaired_issues
            except (ValueError, StopIteration):
                pass
        if prior_plan and (prior_plan.get('train_batch') not in cohorts or
                           any(name not in cohorts for name in prior_plan.get('prediction_batches', []))):
            prior_plan = None
            save_session(ROOT, 'planner', conversation_id, plan_messages, draft_plan=None, draft_issues=[], graph_thread=None)
            st.warning(tx('历史计划引用了已移除的批次，现已取消该草案。历史对话仍保留供查阅。',
                          'The old plan referenced removed cohorts, so its draft was cleared. The conversation remains for reference.'))
        suggested_plan = None
        if not plan_messages:
            sample_train = next((name for name in cohorts if cohorts[name].get('role') != 'predict'), '')
            sample_predict = next((name for name in cohorts if name != sample_train and
                                   cohorts[name].get('aligned_train_batch') in (None, sample_train) and
                                   cohorts[name].get('reference_version') == cohorts.get(sample_train, {}).get('reference_version')), '')
            sample_trait = next((trait for trait in cohorts.get(sample_train, {}).get('traits', [])
                                 if trait in cohorts.get(sample_predict, {}).get('traits', [])), '')
            first_example = (f'用 {sample_train} 训练，预测 {sample_predict} 的 {sample_trait}，推荐前 20 名。'
                             if sample_train and sample_predict and sample_trait else
                             '请先列出当前可用批次、性状和参考基因组版本。')
            suggested_plan = conversation_welcome(
                tx('从一个研究目标开始','Start with a research goal'),
                tx('用自然语言描述你的数据和问题。我会先整理材料、方法与执行步骤，分析不会自动启动。',
                   'Describe your data and question. I will prepare a reviewable plan before any analysis starts.'),
                [tx(first_example,
                    f'Train on {sample_train} and rank the top 20 {sample_trait} candidates in {sample_predict}.' if sample_predict and sample_trait else 'List currently available batches, traits and reference versions.'),
                 tx('请先列出当前可用批次，再建议合适的训练与预测计划。',
                    'List available batches and suggest a suitable training and prediction plan.')],
                'planner_'+conversation_id)
        for message in plan_messages:
            with st.chat_message(message['role']): st.markdown(message['content'])
        plan_request = st.chat_input(tx('描述你的分析目标，按 Enter 发送…','Describe your analysis goal and press Enter…'),
                                     key='plan_request_'+conversation_id) or suggested_plan
        if plan_request:
            plan_messages.append({'role':'user','content':plan_request})
            try:
                with st.spinner(tx('正在调查第一步…','Investigating the first step…')):
                    graph_thread = start_plan_graph(ROOT, plan_request, cohorts, list(STAGES), prior_plan,
                                                    lang, config if use_llm else None)
                save_session(ROOT, 'planner', conversation_id, plan_messages,
                             draft_plan=None, draft_issues=[], graph_thread=graph_thread)
                st.rerun()
            except (ValueError, OSError, RuntimeError) as error:
                save_session(ROOT, 'planner', conversation_id, plan_messages,
                             draft_plan=prior_plan, draft_issues=plan_session.get('draft_issues', []),
                             graph_thread=plan_session.get('graph_thread'))
                st.error(tx('无法生成计划：','Could not create plan: ')+str(error))
        if graph_thread:
            try:
                graph_state = inspect_plan_graph(ROOT, graph_thread)
                st.markdown(tx('### 逐步调查与审查','### Step-by-step investigation and review'))
                for step in graph_state['steps']:
                    with st.expander(f"{step['number']}. {step['tool']}", expanded=step is graph_state['steps'][-1]):
                        if step['tool'] == 'cohort_inventory':
                            for batch, row in step['result'].items():
                                st.markdown(f"**{html.escape(batch)}** · {tx('性状','traits')} {len(row.get('traits') or [])} · "
                                            f"{tx('地点','sites')} {', '.join(row.get('sites') or [])} · "
                                            f"B73 {html.escape(str(row.get('reference_version') or '?'))}")
                        elif step['tool'] == 'input_compatibility':
                            for batch, pairs in step['result'].items():
                                st.markdown(f"**{html.escape(batch)}** → " +
                                            (', '.join(html.escape(str(pair['prediction_batch'])) for pair in pairs)
                                             if pairs else tx('无兼容预测批次','No compatible prediction batches')))
                        else:
                            st.json(step['result'])
                        with st.expander(tx('查看完整调查数据','View full investigation data')):
                            st.json(step['result'])
                if graph_state['awaiting_review']:
                    st.caption(tx('审查当前只读调查结果。批准后继续下一步；停止会保留记录。刷新页面后可恢复。',
                                  'Review this read-only result. Approve to continue, or stop and retain the trace. Refresh to resume.'))
                    review_yes, review_no = st.columns(2)
                    if review_yes.button(tx('批准并继续下一步','Approve and continue'), key='approve_step_'+graph_thread):
                        resume_plan_graph(ROOT, graph_thread, True, config if use_llm else None)
                        st.rerun()
                    if review_no.button(tx('停止本次调查','Stop this investigation'), key='stop_step_'+graph_thread):
                        resume_plan_graph(ROOT, graph_thread, False, None)
                        st.rerun()
                elif graph_state['cancelled']:
                    st.info(tx('调查已停止；记录保留。可发送新目标重新开始。',
                               'Investigation stopped; its trace remains. Send a new goal to start again.'))
                elif graph_state['finished'] and not prior_plan:
                    proposed = graph_state['plan']; issues = graph_state['issues']
                    plan_messages.append({'role':'assistant','content':proposed['explanation']})
                    save_session(ROOT, 'planner', conversation_id, plan_messages,
                                 draft_plan=proposed, draft_issues=issues, graph_thread=graph_thread)
                    st.rerun()
            except (ValueError, OSError, RuntimeError) as error:
                st.error(tx('无法恢复调查：','Could not restore investigation: ')+str(error))
        if prior_plan:
            proposed = prior_plan
            st.markdown(tx('### 待审核的分析计划','### Analysis plan for review'))
            st.markdown(proposed.get('explanation', ''))
            with st.expander(tx('查看结构化配置（供核对）','View structured settings for verification')):
                st.json({key: value for key, value in proposed.items() if key not in {'explanation', 'language'}})
            for issue in plan_session.get('draft_issues', []): st.warning(issue)
            if st.button(tx('采用此计划并填入下方设置','Apply this plan to the settings below')):
                try:
                    plan_analyses = proposed.get('analyses', [])
                    plan_stages = proposed.get('resolved_stages') or resolve_analyses(plan_analyses)
                    needs_prediction = '08_prediction' in plan_stages
                    needs_plan_traits = any(stage in plan_stages for stage in ('06_heritability', '07_gwas', '08_prediction'))
                    checked = validate(cohorts, proposed['train_batch'], proposed['prediction_batches'] if needs_prediction else [],
                                       proposed['traits'], require_prediction=needs_prediction,
                                       require_traits=needs_plan_traits)
                    if checked['traits'] and proposed['selection_trait'] not in checked['traits']:
                        raise ValueError('排序性状不在目标性状中')
                    for key, value in [('run_train', proposed['train_batch']), ('run_predictions', proposed['prediction_batches']),
                                       ('run_traits', proposed['traits']), ('run_choice', proposed['selection_trait']),
                                       ('run_analyses', plan_analyses),
                                       ('run_mode', proposed.get('stage_mode', 'analyses')),
                                       ('run_from_stage', proposed['from_stage']), ('run_to_stage', proposed['to_stage']),
                                       ('run_threads', proposed['threads']), ('run_top_n', proposed['top_n']),
                                       ('run_title', proposed['title'])]:
                        st.session_state[key] = value
                    st.success(tx('计划已填入运行设置。请核对并手动启动分析。','Plan applied to run settings. Review it and start analysis manually.'))
                except ValueError as error:
                    st.error(tx('计划尚不可执行：','Plan is not yet executable: ')+str(error))
        a, b = st.columns(2)
        training_cohorts = [name for name in cohorts if cohorts[name].get('role') != 'predict']
        if not training_cohorts:
            st.warning(tx('尚无可训练批次，请先登记含实测性状的训练数据。','No training batch is available. Register data with observed target traits first.'))
            st.stop()
        if st.session_state.get('run_train') not in (None, *training_cohorts):
            st.session_state.pop('run_train')
        train = a.selectbox(tx('训练批次','Training batch'), training_cohorts, format_func=batch_caption,key='run_train')
        chip_run = cohorts[train].get('analysis_mode') == 'chip'
        chip_unknown_coordinates=chip_run and not coordinate_reference(cohorts[train])
        allowed_analyses = list(ANALYSES)
        if chip_run:
            st.warning(tx('原始字母编码未锚定参考正链；坐标明确且先验版本一致时，GWAS/LD及GP/FULL按实际数据条件运行。坐标状态：','Literal coding is unanchored; documented coordinates and compatible priors enable position analyses and GP/FULL subject to data requirements. Coordinate status: ')+
                       (f"B73 {coordinate_reference(cohorts[train])}（来源声明）" if not chip_unknown_coordinates else tx('未知，按输入标记坐标检验','Unknown; positional analyses disabled')))
        analysis_labels = {
            'genotype_qc':tx('基因型质控','Genotype QC'),'phenotype_qc':tx('表型质控','Phenotype QC'),
            'environment_qc':tx('环境质控','Environment QC'),'decision_report':tx('决策报告','Decision report'),
            'genotype_statistics': tx('基因型统计','Genotype statistics'),
            'population_structure': tx('群体结构','Population structure'),
            'heritability': tx('遗传力分析','Heritability'),
            'gwas': 'GWAS', 'prediction': tx('基因组预测与决策报告','Genomic prediction and decision report'),
        }
        if 'run_analyses' in st.session_state:
            st.session_state['run_analyses'] = [x for x in st.session_state['run_analyses'] if x in allowed_analyses]
        run_mode = st.radio(tx('阶段选择方式','Stage selection mode'), ['complete','analyses', 'range'],
                            format_func=lambda item: tx('完整分析（按数据条件安排全部阶段）','Complete analysis (all supported stages)') if item=='complete' else tx('按分析功能自动选择','Choose by analysis') if item == 'analyses'
                            else tx('指定起始与结束阶段','Choose start and end stages'),
                            horizontal=True, key='run_mode')
        selected_analyses = (st.multiselect(tx('本次需要的分析','Analyses to run'), allowed_analyses,
                                            default=['prediction'] if chip_run else ['gwas','prediction'], format_func=analysis_labels.get,
                                            key='run_analyses') if run_mode == 'analyses' else [])
        if run_mode == 'complete':
            from pipeline.workflow import STAGE_ORDER
            stages=list(STAGE_ORDER)
            analyses=list(allowed_analyses)
        elif run_mode == 'range':
            stage_names = list(STAGES)
            stage_start_box, stage_end_box = st.columns(2)
            start_stage = stage_start_box.selectbox(tx('起始阶段','Start stage'), stage_names,
                                                     format_func=stage_label, key='run_from_stage')
            end_stage = stage_end_box.selectbox(tx('结束阶段','End stage'), stage_names,
                                                 format_func=stage_label, key='run_to_stage')
            stage_range_valid = stage_names.index(start_stage) <= stage_names.index(end_stage)
            requested_stages = (stage_names[stage_names.index(start_stage):stage_names.index(end_stage)+1]
                                if stage_range_valid else [])
            analyses = [analysis for analysis, targets in ANALYSES.items()
                        if any(target in requested_stages for target in targets)]
            stages = resolve_stages(requested_stages) if requested_stages else []
            if not stage_range_valid:
                st.error(tx('起始阶段不能晚于结束阶段。','Start stage cannot be after end stage.'))
            st.caption(tx('范围模式会运行区间内每个阶段，并自动加入缺少的上游依赖；请核对下方实际阶段清单。',
                          'Range mode runs every stage in the interval and adds missing upstream dependencies. Review the resolved stages below.'))
        else:
            analyses = selected_analyses
            stages = resolve_analyses(analyses) if analyses else []
            if stages:
                st.caption(tx('本次起止阶段：','Resolved start and end stages: ')+
                           stage_label(stages[0])+' → '+stage_label(stages[-1]))
        if not chip_run:
            st.caption(tx('完整分析包含群体结构与遗传力等全部可用阶段。可切换“按分析功能”自行选择；含GWAS时可检索显著标记和基因证据。',
                          'Complete analysis includes population structure, heritability and all supported stages. Choose individual analyses for a custom run; GWAS enables marker and gene evidence.'))
        st.caption(tx('自动执行的必要步骤：','Required stages added automatically: ')+
                   (', '.join(stage_label(stage) for stage in stages) if stages else tx('请至少选择一项分析。','Select at least one analysis.')))
        reference_version = cohorts[train]['reference_version']
        display_reference=coordinate_reference(cohorts[train]) or 'unverified'
        st.selectbox(tx('本次分析坐标参考','Coordinate assembly for this analysis'), [display_reference], index=0,
                     format_func=lambda v: tx('参考未验证（芯片字母编码）','Unverified (chip coding)') if v == 'unverified' else 'B73 '+v, disabled=True,
                     help='版本在训练批次登记时确定。若需换版本，请登记使用该版本坐标的训练 VCF。')
        missing_assets = [] if chip_unknown_coordinates else missing_reference(ROOT, display_reference)
        if 'prediction' not in analyses:
            missing_assets = [path for path in missing_assets if path.suffix == '.fa']
        if missing_assets:
            st.warning(tx(f'B73 {display_reference} 缺少 {len(missing_assets)} 个参考文件；检查输入与环境会列出完整路径。',
                          f'B73 {display_reference} is missing {len(missing_assets)} reference files. Check inputs and environment for paths.'))
        from decision.workspace import eligible_predictions
        eligible = eligible_predictions(cohorts,train)
        if 'run_predictions' in st.session_state:
            st.session_state['run_predictions'] = [name for name in st.session_state['run_predictions'] if name in eligible]
        predictions = b.multiselect(tx('预测批次（仅选择本次要分析的批次）','Prediction batches (select only those to analyze now)'), eligible, default=[],
                                    format_func=batch_caption,disabled='prediction' not in analyses, key='run_predictions')
        if 'prediction' not in analyses:
            predictions = []
        if any(cohorts[name].get('weather_mode')=='genotype_only' for name in [train,*predictions]):
            st.info(tx('所选批次存在不使用天气的数据，本次统一做纯基因型预测：G/RKHS/DOM，不读取天气、不解释环境效应。',
                       'At least one selected batch has no weather: this run uses G/RKHS/DOM without climate features or environmental interpretation.'))
        elif any(cohorts[name].get('weather_mode')=='historical_scenario' for name in predictions):
            st.warning(tx('本次包含历史天气情景：预测受所选历史环境条件约束，不是未来天气预报。',
                          'This run includes historical-weather scenarios, not future-weather forecasts.'))
        st.caption(tx('本次预测：','Prediction batches: ')+(', '.join(predictions) if predictions else tx('尚未选择；不会自动加入其他年份的批次。','None selected; batches from other years are not added automatically.')))
        common = sorted(set.intersection(*(set(cohorts[x]['traits']) for x in [train, *predictions])))
        if 'run_traits' in st.session_state:
            st.session_state['run_traits'] = [name for name in st.session_state['run_traits'] if name in common]
        preferred_traits = [x for x in ['YD_6500','PH_6500','EH_6500'] if x in common]
        traits = st.multiselect(tx('目标性状（输入列名可搜索）','Target traits (type to search column names)'), common, default=preferred_traits or common[:1], format_func=lambda code: trait_label(code, lang, ROOT), key='run_traits')
        st.caption(tx('可选择登记表中的任意性状；新增性状须在表型表中有对应实测列，单独输入名称不会生成数据。',
                      'Select any registered phenotype field. A new trait needs measured values in the phenotype table; entering a name does not create data.'))
        st.caption(tx('目标性状用于建模；第 04 步表型质控会同时分析其 5000 与 6500 密度列（如原始数据提供），用于配对比较。','Target traits are modeled. Stage 04 also compares 5000 and 6500 density observations when both are supplied.'))
        if traits and st.session_state.get('run_choice') not in (None, *traits):
            st.session_state['run_choice'] = traits[0]
        choice = st.selectbox(tx('组合排序性状','Trait for ranking'), traits, format_func=lambda code: trait_label(code, lang, ROOT), key='run_choice') if traits else None
        if traits:
            with st.expander(tx('性状全称、密度、单位与优化方向','Trait definitions, density, units and direction')):
                trait_rows = [describe_trait(code, ROOT) for code in traits]
                show_plain_table(pd.DataFrame(trait_rows))
                st.caption(tx('未登记单位或目标区间不会被自动猜测。可在下方登记，默认定义来自 config/traits.json；设置随新运行保存，不自动改变模型或计算多性状权重。',
                              'Units/target intervals are never inferred. Register them below; defaults come from config/traits.json. Metadata are saved per run without automatic model or multi-trait weighting changes.'))
                st.download_button(tx('下载性状说明','Download trait metadata'), json.dumps(trait_rows, ensure_ascii=False, indent=2), file_name='trait_dictionary.json', mime='application/json', on_click='ignore')
                edit_trait = st.selectbox(tx('登记或修订性状口径','Register or revise a trait definition'), traits, key='definition_trait')
                current_definition = describe_trait(edit_trait, ROOT)
                with st.form('trait_definition_form'):
                    definition_name_zh = st.text_input('性状中文全称', value=current_definition['name_zh'])
                    definition_name_en = st.text_input('Trait full name (English)', value=current_definition['name_en'])
                    definition_unit = st.text_input(tx('真实测量单位（必填）','Actual measurement unit (required)'), value='' if current_definition['unit'] == '未登记' else current_definition['unit'])
                    definition_method = st.text_input(tx('测定或换算方法','Measurement or conversion method'), value='' if current_definition['method'] == '未登记' else current_definition['method'])
                    directions = ['higher','lower','target_range','unspecified']
                    definition_direction = st.selectbox(tx('期望方向','Desired direction'), directions, index=directions.index(current_definition['direction']))
                    lower_bound = st.text_input(tx('目标下限（可留空）','Target lower bound (optional)'))
                    upper_bound = st.text_input(tx('目标上限（可留空）','Target upper bound (optional)'))
                    if st.form_submit_button(tx('保存性状说明','Save trait definition')):
                        try:
                            interval = [float(lower_bound),float(upper_bound)] if lower_bound or upper_bound else None
                            register_definition(ROOT, edit_trait, unit=definition_unit, method=definition_method,
                                                direction=definition_direction, target_range=interval,
                                                name_zh=definition_name_zh, name_en=definition_name_en)
                            st.success(tx('已保存到当前工作区；新运行会记录这份说明，旧运行不会被修改。', 'Saved for this workspace; new runs record it and old runs remain unchanged.'))
                        except (OSError, ValueError) as error:
                            st.error(str(error))
        threads = st.number_input(tx('工具线程数 THREADS','Tool threads THREADS'), min_value=1, max_value=256, value=8, key='run_threads')
        top_n = st.number_input(tx('结果页每组默认展示前 N 名','Default top N per group'), min_value=1, max_value=100, value=20, key='run_top_n')
        force = st.checkbox(tx('新建运行并重新计算','Recompute in a new run'), help=tx('保留旧结果，新建独立运行并记录原因；默认优先复用完整结果或断点续跑。','Preserve existing results and record a reason; otherwise reuse complete results or resume.'))
        recompute_reason = st.text_input(tx('重新计算原因','Reason for recomputation')) if force else ''
        task_title = st.text_input(tx('任务名称（仅用于运行列表显示）','Task name (shown in run list only)'), value=f'{train} '+tx('训练','training')+f' · {choice or tx("目标性状","target trait")} '+tx('预测','prediction'), key='run_title')
        st.caption(tx('系统自动运行所选功能需要的质控；已完成且输入未变化的阶段会跳过。THREADS 仅影响支持该变量的工具。',
                      'Required QC runs automatically. Completed stages with unchanged inputs are skipped. THREADS affects only supported tools.'))
        if 'prediction' in analyses:
            with st.expander(tx('查看预测参数','View prediction parameters')): st.json(read_json(ROOT/'pipeline/scripts/08_prediction/config/config.json'))
        from decision.controls_ui import render as render_controls
        from decision.submission import specification,problems
        controls,controls_error=render_controls(ROOT,st,tx,predictions,common,expert=True,cohorts=cohorts)
        run_issues=problems(stages,predictions,traits,controls,controls_error,force,recompute_reason)
        needs_traits = any(x in analyses for x in ('heritability', 'gwas', 'prediction'))
        if not run_issues:
            try:
                selection = validate(cohorts, train, predictions, traits, require_prediction='prediction' in analyses,
                                     require_traits=needs_traits)
                selection['selection_trait'] = choice or ''
                args,target=specification(ROOT,selection,stages,controls,force)
                st.code(f'THREADS={threads} '+shlex.join(args), language='bash')
                st.download_button(tx('下载本次设置','Download run settings'), json.dumps(dict(selection=selection, field_controls=controls, analyses=analyses, stages=stages, threads=threads, force=force), ensure_ascii=False, indent=2), file_name='run_settings.json', mime='application/json', on_click='ignore')
                a, b = st.columns(2)
                if a.button(tx('检查输入与环境','Check inputs and environment'), width='stretch'):
                    if sys.platform == 'win32': st.warning(tx('请在 Linux 服务器执行检查；冻结入口使用 Linux fcntl。','Run this check on Linux; the pipeline uses Linux fcntl.'))
                    else:
                        check = args.copy(); check[2] = 'check'; env = os.environ.copy(); env['THREADS'] = str(threads)
                        try:
                            with st.spinner(tx('检查输入、工具和 R 依赖…','Checking inputs, tools and R dependencies…')): result = subprocess.run(check, cwd=ROOT, env=env, capture_output=True, text=True, timeout=180)
                            st.code(result.stdout+result.stderr, language='json')
                            (st.success if result.returncode == 0 else st.error)('检查通过' if result.returncode == 0 else '检查未通过')
                        except subprocess.TimeoutExpired: st.error(tx('检查超过 180 秒，请在服务器终端执行检查命令。','Check exceeded 180 seconds. Run the check command on the server.'))
                if b.button(tx('启动分析 / 断点续跑','Start analysis / resume'), type='primary', width='stretch',key='expert_run_start'):
                    try:
                        with st.spinner(tx('核对输入内容、参考资源及重复任务；首次计算大文件指纹需要等待…', 'Checking input/resource content and duplicate tasks; initial hashes may take time…')):
                            pid = launch(ROOT, target, args, int(threads), title=task_title, top_n=int(top_n), recompute_reason=recompute_reason, controls=controls)
                        st.success(tx(f'任务已提交，PID={pid}。',f'Task submitted, PID={pid}.'))
                        st.session_state['submitted'] = target.name
                    except (OSError, RuntimeError, ValueError) as error:
                        from decision.task_identity import DuplicateTask
                        if isinstance(error, DuplicateTask):
                            st.warning(str(error))
                            st.session_state['duplicate_task'] = error.folder.name
                        else: st.error(str(error))
                if st.session_state.get('duplicate_task'):
                    st.info(tx('已有任务：','Existing run: ')+st.session_state['duplicate_task']+tx('。可在侧栏选择该运行查看结果或监控。','; select it in the sidebar to inspect results or progress.'))
                if st.session_state.get('submitted'):
                    st.info(tx('已提交：','Submitted: ')+st.session_state['submitted']+tx('。点击下方按钮可直接查看该运行的进度。','. Use the button below to view progress.'))
                    st.button(tx('📡 查看任务监控','📡 View task monitor'), on_click=navigate_to, args=('任务监控',))
            except ValueError as error: st.error(str(error))
        else:
            for issue in run_issues:st.warning(issue)
            st.button(tx('启动分析 / 断点续跑','Start analysis / resume'),type='primary',disabled=True,key='expert_run_start')
elif page == '任务监控':
    st.subheader(tx('任务进度与日志','Task progress and logs'))
    auto = st.toggle(tx('每 5 秒刷新','Refresh every 5 seconds'), value=False)
    @st.fragment(run_every=5 if auto else None)
    def monitor_fragment(): monitor()
    monitor_fragment()
    st.button(tx('📊 查看结果总览','📊 View results'), on_click=navigate_to, args=('结果总览',))
elif page in ('知识问答', '证据智能体'):
    knowledge = page == '知识问答'
    scope = 'knowledge' if knowledge else conversation_scope
    chat_session = get_session(ROOT, scope, conversation_id)
    chat_messages = list(chat_session.get('messages', []))
    if knowledge:
        cleaned_messages = [dict(item, content=hide_unverified_doi_links(item.get('content', '')))
                            if item.get('role') == 'assistant' else item for item in chat_messages]
        if cleaned_messages != chat_messages:
            chat_messages = cleaned_messages
            save_session(ROOT, scope, conversation_id, chat_messages)
    if knowledge:
        library_ids = render_library_panel(ROOT, st, tx)
        status = index_status(ROOT, library_ids)
        if not status['ready']:
            st.warning(status['message'])
        if status.get('available_documents', 0) > status.get('documents', 0):
            st.warning(tx('论文尚未全部索引。请在服务器完成不带 --limit 的建库，并检查失败记录；当前回答只依据已索引论文。',
                          'Some papers are not indexed. Finish indexing without --limit on the server and check failures; answers use indexed papers only.'))
        source_note = tx('文献检索已就绪 · 回答附带可核对的来源',
                         'Literature search ready · answers include traceable sources') if status['ready'] else tx('当前无本地文献证据；可联网检索，或由大模型回答并注明来源', 'No local paper evidence; online discovery or labeled model answers are available')
    else:
        source_note = tx('只使用当前运行的状态、评价与推荐证据',
                         'Uses status, evaluation and recommendations from this run')
    st.caption('● '+source_note)
    if st.button(tx('清空当前会话','Clear current conversation'), key='clear_'+scope):
        save_session(ROOT, scope, conversation_id, [])
        st.rerun()
    evidence_site = '杨凌'
    evidence_trait = '产量'
    if not knowledge:
        selection = read_json(active/'selection.json')
        available_traits = list(selection.get('traits') or [])
        available_sites = set()
        for relative in ('results/08_prediction/explanation/environment_shap_by_site.tsv',
                         'results/08_prediction/evaluation/metrics.tsv'):
            source = active/relative
            if source.is_file():
                frame = pd.read_csv(source, sep='\t', usecols=['site'], dtype=str)
                available_sites.update(frame['site'].dropna().unique())
        available_sites.discard('pooled')
        sites = sorted(available_sites) or ['YaL']
        traits = available_traits or ['YD_6500']
        c_site, c_trait = st.columns(2)
        with c_site:
            chosen_site = st.selectbox(tx('证据地点','Evidence site'), sites,
                                       index=sites.index('YaL') if 'YaL' in sites else 0,
                                       key='evidence_site_'+active_name)
        with c_trait:
            chosen_trait = st.selectbox(tx('证据性状','Evidence trait'), traits,
                                        index=traits.index('YD_6500') if 'YD_6500' in traits else 0,
                                        key='evidence_trait_'+active_name)
        evidence_site = '杨凌' if chosen_site == 'YaL' else chosen_site
        evidence_trait = chosen_trait
    suggestion = None
    if not chat_messages:
        suggestion = conversation_welcome(
            tx('你好，想了解什么？','What would you like to explore?') if knowledge else
            tx('一起查看这次分析','Explore this analysis together'),
            tx('提问后，我会结合已索引的研究文献回答，并给出可核对的引用。',
               'Ask about the research literature and review traceable citations.') if knowledge else
            tx('可以追问模型评价、候选基因、环境因素和材料推荐；回答会区分已有证据与推断。',
               'Ask about model evaluation, candidate genes, environments and recommendations.'),
            [tx('基因组选择与 GWAS 有什么区别？','How does genomic selection differ from GWAS?'),
             tx('如何避免基因组预测中的验证泄漏？','How can validation leakage be avoided?'),
             tx('耐密性研究常用哪些表型指标？','Which traits are commonly used to study density tolerance?'),
             tx('怎样解释基因型与环境互作？','How should genotype-by-environment interaction be interpreted?')] if knowledge else
            [tx('当前运行完成到哪一步？','What is the current run status?'),
             tx(f'{evidence_site}地区{evidence_trait}哪个模型表现最好？依据哪些评价指标？',f'Which model performs best for {evidence_trait} at {chosen_site}, and by which metrics?'),
             tx(f'{evidence_site}地区{evidence_trait}的最显著 GWAS 标记对应哪些候选基因？',f'Which genes are near significant GWAS markers for {evidence_trait} at {chosen_site}?'),
             tx(f'{evidence_site}地区{evidence_trait}的显著 GWAS 候选基因富集到哪些 GO 或 KEGG 通路？显著性如何？',f'Which GO or KEGG pathways are enriched for GWAS genes of {evidence_trait} at {chosen_site}?'),
             tx(f'{evidence_site}地区{evidence_trait}哪个气候因子对预测最敏感？',f'Which climate factors have the greatest model sensitivity for {evidence_trait} at {chosen_site}?'),
             tx(f'{evidence_site}地区{evidence_trait}的模型、候选基因和气候结果能共同提示什么机制？哪些只是推测？',f'What mechanisms might model, gene and climate results suggest for {evidence_trait} at {chosen_site}?'),
             tx(f'如何在{evidence_site}验证开花时间、温度与{evidence_trait}之间的关系？',f'How can flowering, temperature and {evidence_trait} be tested at {chosen_site}?'),
             tx(f'后续如何改进{evidence_site}地区{evidence_trait}的材料选择和田间试验？',f'How should selection and field trials for {evidence_trait} at {chosen_site} be improved?')],
            scope+'_'+conversation_id)
    for message_index,msg in enumerate(chat_messages):
        with st.chat_message(msg['role']):
            if knowledge and msg['role']=='assistant':render_knowledge_message(ROOT,st,msg,conversation_id+'-'+str(message_index))
            else:st.markdown(msg['content'])
    question = st.chat_input(tx('输入问题，按 Enter 发送…','Ask a question and press Enter…'), key='question_'+scope+'_'+conversation_id) or suggestion
    if question:
        history = chat_messages[-6:]
        chat_messages.append(dict(role='user', content=question))
        with st.chat_message('user'): st.markdown(question)
        response_message=None
        with st.chat_message('assistant'):
            try:
                if knowledge:
                    from decision.online_ui import options as online_options
                    online=bool(st.session_state.get('knowledge_online_enabled')) or bool(__import__('re').search(r'联网|网上|在线检索|搜索最新|最新.*(?:文献|论文|文章|研究)|search.*online|latest.*paper',question,__import__('re').I))
                    with st.spinner(tx('正在检索本地与所选联网文献源…','Searching local and selected online literature sources…')):
                        result=prepare_answer(question,ROOT,use_llm,config,history,library_ids=library_ids,online=online,online_options=online_options(st))
                    for notice in result.get('notices',[]):st.warning(notice)
                    if result.get('online_result'):
                        found=result['online_result']
                        st.caption(tx('联网检索时间：','Online search at: ')+found['searched_at']+' · '+tx('返回记录：','Records: ')+str(len(found['records'])))
                        from decision.online_literature import links as search_links
                        with st.expander(tx('联网检索结果与下载入口','Online search results and access links')):
                            for name,url in search_links(found['query']).items():st.link_button(name,url,key='answer-search-'+name)
                            for record_index,row in enumerate(found['records']):
                                st.write(row['title']+' · '+row.get('year',''))
                                if row.get('url'):st.link_button(tx('文献页面','Article page'),row['url'],key='answer-article-'+str(record_index))
                                if row.get('pdf_url'):st.link_button('PDF',row['pdf_url'],key='answer-pdf-'+str(record_index))
                    if result['mode']=='rag_llm':
                        try:
                            response_slot=st.empty()
                            answer=response_slot.write_stream(stream_chat(result['messages'],config))
                            response_slot.empty()
                            answer=finalize_answer(answer,result['evidence'],reply_language(question,lang))
                        except Exception as error:
                            answer=f'文献检索成功，但模型调用失败：{type(error).__name__}: {error}'
                    else:answer=str(result['answer'])
                    response_message=dict(role='assistant',content=answer,evidence=result.get('evidence',[]) if result['mode'].startswith('rag_') else [],citation_id=uuid.uuid4().hex)
                    render_knowledge_message(ROOT,st,response_message,response_message['citation_id'])
                else:
                    with st.spinner(tx('检索运行证据并整理回答…','Retrieving run evidence and preparing an answer…')):
                        result = ask(question, use_llm, active, config, history)
                    answer = str(result['answer'])
                    if result.get('sources'): answer += '\n\n'+tr('来源：','Sources: ',reply_language(question,lang))+', '.join('`'+x+'`' for x in result['sources'])
                    st.markdown(answer)
            except Exception as error:
                answer = f'问答暂不可用：{type(error).__name__}: {error}'
                st.error(answer)
        if knowledge:
            answer = hide_unverified_doi_links(answer)
        chat_messages.append(response_message or dict(role='assistant',content=answer))
        save_session(ROOT, scope, conversation_id, chat_messages)
else:
    from decision.parent_ui import render as render_parent_evidence
    with st.expander('亲本分析、田间对照与育种报告', expanded=True):
        render_parent_evidence(active, st)
    states = stage_states(active); strategy = load_table(active/TABLES['策略选择']); crosses = load_table(active/TABLES['推荐组合'])
    st.button(tx('🔎 用证据智能体追问当前运行','🔎 Ask the evidence agent about this run'), on_click=navigate_to, args=('证据智能体',))
    a, b, c, d = st.columns(4)
    requested = read_json(active/'ui_job.json').get('stages') or list(STAGES)
    relevant_states = [row for row in states if row['stage'] in requested]
    a.metric(tx('完成阶段','Completed stages'), f"{sum(x.get('status') == 'completed' for x in relevant_states)} / {len(relevant_states)}")
    b.metric(tx('模型策略记录','Model strategies'), len(strategy)); c.metric(tx('推荐材料记录','Recommended entries'), len(crosses))
    d.metric(tx('运行异常阶段','Failed stages'), sum(x.get('status') == 'failed' for x in states))
    st.subheader(tx('关键结果','Key results'))
    definition_rows = read_json(active/'trait_dictionary.json').get('traits', [])
    if definition_rows:
        with st.expander(tx('本次性状说明与图表字段对照','Trait definitions used by this run')):
            show_plain_table(pd.DataFrame(definition_rows))
            codes=[r.get('trait') for r in definition_rows if isinstance(r,dict) and r.get('trait')]
            if codes:
                st.caption(tx('当前字典补充释义（供旧运行对照；不改写运行时保存的单位与定义）：','Current dictionary reference for older runs; saved run metadata are unchanged:'))
                show_plain_table(pd.DataFrame([describe_trait(code,ROOT) for code in codes]))
            st.caption(tx('图中保留原始性状字段；全称、单位、密度与方向以本表为准。未登记的单位不能凭简称推断。',
                          'Plots retain original field identifiers. Use this run dictionary for names, units, density and direction; do not infer missing units.'))
    t1, t2, t3, t4, t5 = st.tabs([tx(a,b) for a,b in [('模型评价','Model evaluation'),('材料与组合推荐','Material and cross ranking'),('关键质控','Quality control'),('报告与导出','Reports and export'),('九阶段证据','Stage evidence')]])
    with t1:
        kind = st.radio(tx('评价来源','Evaluation source'), ['外部评价', '训练验证', '策略选择'],
                        format_func=lambda x: {'外部评价':'External evaluation','训练验证':'Training validation','策略选择':'Strategy selection'}.get(x,x) if lang == 'en' else x,
                        horizontal=True)
        frame = load_table(active/TABLES[kind])
        if not frame.empty:
            if 'evaluation_set' in frame: frame = frame[frame['evaluation_set'] == 'common']
            frame = filtered(frame, 'metrics_'+kind)
            st.caption(tx('内部验证用于选择策略，外部评价检验泛化。Top20 与 Bottom20 重合率分别衡量最好和最差尾部的识别；前 20% 以外不等于全部表现差。两组真实表型中位数仅在有实测值时可计算。仅比较相同评价集、批次、性状和地点。表格最多展示 100 行。',
                          'Internal validation selects the strategy; external evaluation checks generalization. Top20 and Bottom20 recall measure overlap in the best and worst tails. Samples outside the top 20% are not all poor. Observed medians require measured phenotypes. Compare only matching evaluation sets, batches, traits and sites. Up to 100 rows are shown.'))
            if not frame.empty and 'pearson' in frame and 'model' in frame:
                if len(frame) <= 30 and not frame['model'].duplicated().any(): st.bar_chart(frame.set_index('model')[['pearson']])
                else: st.caption(tx('筛选到单一批次、性状和地点后可查看模型对比图。','Filter to one batch, trait and site to see the model comparison chart.'))
            show_plain_table(frame)
        else: st.info(tx('尚未生成该评价表。','This evaluation table has not been generated.'))
        figures = sorted((active/'results/08_prediction/figures').glob('*.png'))
        if figures:
            path = st.selectbox(tx('关键评价图','Key evaluation figure'), figures, format_func=lambda p:p.name)
            st.image(str(path), width='stretch')
        status_file = active/'results/08_prediction/models/training_status.tsv'
        if status_file.is_file():
            with st.expander(tx('查看模型训练状态和跳过原因','View model training status and skip reasons')):
                training = load_table(status_file)
                if not training.empty:
                    show_plain_table(training, 200)
                    if {'status','model'} <= set(training):
                        skipped = training[(training.status == 'skipped') & training.model.isin(['GD','FULL'])]
                        if not skipped.empty:
                            st.caption(tx('GD/FULL 使用对应低密度实测性状。旧运行如显示“辅助低密度表型缺失”，更新后需重跑 08 阶段才会生成新的模型和图。','GD/FULL use observed low-density traits. Older runs with missing auxiliary phenotypes require a stage 08 rerun to create updated models and charts.'))
        coverage = load_table(active/'results/08_prediction/predictions/auxiliary_coverage.tsv')
        if not coverage.empty and 'excluded_missing_auxiliary' in coverage:
            missing_aux = pd.to_numeric(coverage.excluded_missing_auxiliary, errors='coerce').fillna(0)
            if missing_aux.gt(0).any():
                st.info(tx('部分 GD/FULL 预测因缺少对应低密度实测性状被排除。下表列出每个批次和模型的排除记录数；没有辅助表型的预测批次不会产生 GD/FULL 预测柱。','Some GD/FULL predictions were excluded because observed low-density traits are missing. The table gives exclusions by batch and model; prediction batches without auxiliary phenotypes will not have GD/FULL predictions.'))
                show_plain_table(coverage[missing_aux.gt(0)])
    with t2:
        coverage=load_table(active/'results/08_prediction/selection/trait_result_status.tsv')
        if not coverage.empty:show_plain_table(coverage)
        if not crosses.empty:
            selected_run = read_json(active/'selection.json')
            input_root = active/'00_input'
            unknown = [batch for batch in selected_run.get('prediction_batches', [])
                       if (audit := read_json(input_root/'phenotype'/batch/'upload_audit.json'))
                       and not audit.get('pedigree_known', not audit.get('metadata_generated', False))]
            if unknown:
                st.warning(tx(f"{', '.join(unknown)} 未提供可核实的雌雄亲本对应关系：以下为已测基因型样本排序，不能当作亲本组合推荐。",
                              f"{', '.join(unknown)} lacks verified female/male parentage. The following is a ranking of genotyped offspring, not a parent-cross recommendation."))
            recommendations = crosses
            if unknown:
                ranked = load_table(active/'results/08_prediction/selection/ranked_observed_crosses.tsv', limit=None)
                picked = load_table(active/TABLES['策略选择'])
                keys = ['batch', 'site', 'model', 'backend']
                if 'trait' in picked:keys.append('trait')
                if not ranked.empty and not picked.empty and set(keys) <= set(ranked) and set(keys) <= set(picked):
                    selected = ranked[ranked['batch'].astype(str).isin(unknown)].merge(
                        picked[keys + ['cv_mean_site_pearson']].drop_duplicates(keys), on=keys, how='inner')
                    selected = selected.rename(columns={'cv_mean_site_pearson': 'cv_score'})
                    recommendations = pd.concat(
                        [crosses[~crosses['batch'].astype(str).isin(unknown)], selected], ignore_index=True)
                else:
                    st.info(tx('完整样本排序文件尚未生成；当前只显示已有 Top N 结果。','The full sample ranking is unavailable; only existing top-N results are shown.'))
            default_top = int(read_json(active/'ui_job.json').get('top_n', 20))
            all_frame = filtered(recommendations, 'cross_'); top = st.slider(tx('每个批次 / 地点展示 Top N','Show top N per batch / site'), 1, 100, max(1, min(100, default_top)))
            frame = all_frame.copy()
            if 'rank' in frame: frame = frame.assign(rank=pd.to_numeric(frame['rank'], errors='coerce')).sort_values('rank')
            groups = [x for x in ('batch','site','trait') if x in frame]
            frame = frame.groupby(groups, dropna=False).head(top) if groups else frame.head(top)
            cols = [x for x in ['batch','site','trait','offspring_id','female_id','male_id','model','prediction','rank','cv_score'] if x in frame]
            unknown_in_view = any(batch in set(frame['batch'].astype(str)) for batch in unknown) if 'batch' in frame else bool(unknown)
            if unknown_in_view:
                cols = [x for x in cols if x not in ('female_id', 'male_id')]
            show_plain_table(frame[cols])
            st.download_button(tx('下载已测样本排序表','Download ranked genotyped samples') if unknown_in_view else tx('下载筛选组合表','Download selected crosses'),
                               all_frame[cols].to_csv(sep='\t', index=False).encode('utf-8-sig'),
                               file_name='ranked_genotyped_samples.tsv' if unknown_in_view else 'selected_crosses.tsv',
                               mime='text/tab-separated-values', on_click='ignore')
            if unknown_in_view:
                st.caption(tx('页面仅显示各组前 N 名；下载包含当前筛选条件下的完整已测样本排序。','The page shows only the top N per group; download includes the complete filtered ranking.'))
            st.caption(tx('仅排序已有子代基因型；有可靠亲本记录时才可解读为亲本组合。','Only genotyped offspring are ranked. Interpret them as crosses only when parent records are verified.'))
        else: st.info(tx('预测完成后显示推荐组合。','Recommendations appear after prediction finishes.'))
    with t3:
        qc = {'遗传力': TABLES['遗传力'], '基因型统计': 'results/02_genotype_statistics/tables/batch_metric_summary.tsv', '环境审计': 'results/05_environment_qc/tables/environment_file_audit.tsv'}
        kind = st.selectbox(tx('关键质控摘要','QC summary'), list(qc),
                            format_func=lambda x: {'遗传力':'Heritability','基因型统计':'Genotype statistics','环境审计':'Environment audit'}.get(x,x) if lang == 'en' else x); frame = load_table(active/qc[kind])
        if not frame.empty: show_plain_table(filtered(frame, 'qc_'+kind))
        else: st.info(tx('尚未生成该摘要。','This summary has not been generated.'))
    with t4:
        report = active/'results/09_decision_report/decision_report.md'
        if report.is_file():
            with st.expander(tx('阅读决策报告','Read decision report')):
                from decision.report_ui import render as render_report
                render_report(st,report)
            st.download_button(tx('下载报告','Download report'), report.read_bytes(), file_name='decision_report.md', mime='text/markdown', on_click='ignore')
        else: st.info(tx('09 阶段完成后生成报告。','The report is generated after stage 09.'))
        st.caption(tx('结果 ZIP 仅含关键表格、评价 PNG 和报告。','The results ZIP contains key tables, evaluation PNGs and the report.'))
        if st.button(tx('准备关键结果压缩包','Prepare key-results ZIP')):
            files = key_files(active)
            if files:
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as archive:
                    for path in files: archive.write(path, path.relative_to(active).as_posix())
                st.session_state['prepared_export'] = (active_name, buffer.getvalue())
            else: st.info(tx('目前没有可导出的关键结果。','No key results are available for export.'))
        prepared = st.session_state.get('prepared_export')
        if prepared and prepared[0] == active_name:
            st.download_button(tx('下载关键结果 ZIP','Download key-results ZIP'), prepared[1], file_name=active.name+'_key_results.zip',
                               mime='application/zip', on_click='ignore')
    with t5:
        st.caption(tx('按阶段直接浏览已生成的表格和图。未完成阶段会显示已有的部分结果；图表均来自该次运行目录。','Browse generated tables and figures by stage. Incomplete stages may show partial results; all files come from this run.'))
        stage = st.selectbox(tx('分析阶段','Analysis stage'), list(STAGES), format_func=stage_label)
        assets = stage_assets(active, stage)
        stage_state = next((x for x in states if x['stage'] == stage), {})
        st.caption(tx('状态：','Status: ')+stage_state.get('status', 'not_run'))
        if stage not in requested:
            st.info(tx('本次计划未选择此阶段；并非运行失败。要补算请在工作台选择完整分析或明确提出该项分析。','This stage was not requested. Choose full analysis or request it explicitly to run it.'))
        if stage == '01_genotype_qc':
            current_selection=read_json(active/'selection.json')
            from pipeline.chip_policy import coordinate_reference
            if not coordinate_reference(current_selection):
                st.info(tx('当前坐标未确认：可展示标记数量质控图，但不生成物理SNP密度图。标记密度不是基因覆盖率或测序深度。旧运行补图请使用修复包中的补图脚本。','Coordinates unverified: marker-count QC is available, but physical SNP density is disabled. Marker density is not gene coverage or sequencing depth.'))
        if stage == '06_heritability':
            st.caption(tx('此处为基于实测表型和基因组关系矩阵的SNP遗传力估计；仅在06阶段实际执行后产生。','SNP heritability uses observed phenotypes and a genomic relationship matrix; results require stage 06 execution.'))
        if stage == '08_prediction':
            st.info(tx('模型比较见上方“模型评价”；这里还可查看环境因子 SHAP 和 SNP 剂量效应。环境 SHAP 是模型解释，不代表因果作用；SNP 图展示标记效应，不等同于 GWAS 显著性。','Model comparisons are in Model evaluation. Environmental SHAP and SNP dosage effects are model explanations, not causal evidence or GWAS significance.'))
        if assets['figures']:
            figures = assets['figures']
            if stage == '08_prediction':
                category = st.radio(tx('图表类型','Figure type'), ['模型比较', '模型解释'],
                                    format_func=lambda x: {'模型比较':'Model comparison','模型解释':'Model explanation'}.get(x,x) if lang == 'en' else x,
                                    horizontal=True)
                figures = [p for p in figures if ('explanation' in p.parts) == (category == '模型解释')]
            if figures:
                figure = st.selectbox(tx('可视化结果','Figure'), figures, format_func=lambda p:p.relative_to(active/'results'/stage).as_posix())
                st.caption(figure.relative_to(active).as_posix())
                display_figure(figure, width='stretch')
                st.download_button(tx('下载当前图','Download figure'), figure.read_bytes(), file_name=figure.name, key='stage_figure_download', mime='image/png', on_click='ignore')
            else: st.info(tx('该类别的图尚未生成。','No figures have been generated in this category.'))
        elif stage != '09_decision_report': st.info(tx('该阶段尚无可预览图片或 PDF。','No previewable figure or PDF for this stage yet.'))
        if assets['tables']:
            table = st.selectbox(tx('关键表格 / 报告','Key table / report'), assets['tables'], format_func=lambda p:p.relative_to(active/'results'/stage).as_posix())
            if table.suffix == '.tsv':
                frame = load_table(table)
                if not frame.empty: show_plain_table(frame)
                else: st.info(tx('表格为空或暂无法读取。','The table is empty or cannot be read.'))
            elif table.suffix == '.json': st.json(read_json(table))
            else: st.markdown(table.read_text(encoding='utf-8'))
            st.download_button(tx('下载当前表格 / 报告','Download table / report'), table.read_bytes(), file_name=table.name, key='stage_table_download',
                               mime='text/tab-separated-values' if table.suffix == '.tsv' else 'text/plain', on_click='ignore')
        else: st.info(tx('该阶段尚无关键表格。','No key tables for this stage yet.'))
        if stage == '08_prediction':
            st.subheader(tx('性状预测的影响因素','Factors influencing trait prediction'))
            effects = load_table(active/'results/08_prediction/explanation/top_additive_snp_effects.tsv')
            if not effects.empty and {'trait','model','marker','dosage_effect'} <= set(effects):
                trait_choice = st.selectbox(tx('解释性状','Trait to explain'), sorted(effects.trait.unique()), key='effect_trait')
                model_choice = st.selectbox(tx('解释模型','Model to explain'), sorted(effects.loc[effects.trait == trait_choice,'model'].unique()), key='effect_model')
                view = effects[(effects.trait == trait_choice)&(effects.model == model_choice)].copy()
                view['abs_effect'] = pd.to_numeric(view.dosage_effect, errors='coerce').abs()
                view = view.nlargest(20, 'abs_effect')
                st.caption(tx('下图是该模型内的 SNP 剂量效应绝对值；不能据此直接推断位点因果性或比较不同模型的效应大小。','The chart shows absolute SNP dosage effects within this model; it does not establish causality or permit direct comparison of effect sizes across models.'))
                st.bar_chart(view.set_index('marker')['abs_effect'])
                show_plain_table(view[['component','marker','dosage_effect','abs_effect']])

            gene_dir = active/'results/08_prediction/explanation/gene_annotation'
            genes = load_table(gene_dir/'candidate_gene_summary.tsv')
            if not genes.empty and {'trait','model','component','gene_id','max_abs_effect'} <= set(genes):
                gene_ref_version = read_json(active/'selection.json').get('reference_version', 'v3')
                st.subheader(tx('SNP → 候选基因','SNP → candidate genes'))
                with st.expander(tx('导入 Ensembl Plants BioMart 基因参考信息','Import Ensembl Plants BioMart gene information')):
                    st.caption(tx(f'当前 SNP 注释使用 B73 {gene_ref_version}。从 BioMart 导出 Gene stable ID、Chromosome/scaffold name、Gene start/end (bp)、Gene name、Strand、Gene description、Gene type。v3/v4→v5 可使用随包提供的 MaizeGDB ID 表；一对多或多对一标为歧义，不会自动选取。',
                                  f'SNP annotation uses B73 {gene_ref_version}. Export gene ID, chromosome, start/end, name, strand, description and type from BioMart. Packaged MaizeGDB v3/v4→v5 mappings may be used; ambiguous mappings are not chosen automatically.'))
                    st.link_button('打开 Ensembl Plants BioMart', 'https://plants.ensembl.org/biomart/martview')
                    use_packaged_mart = st.checkbox(tx('使用内置 B73 NAM 5.0 BioMart 基因表','Use bundled B73 NAM 5.0 BioMart gene table'), value=True,
                                                   help=tx('内置表来源及版本见文档；如需使用其他导出，请取消勾选并上传。','See documentation for the bundled table provenance; uncheck to upload a different export.'))
                    mart_upload = st.file_uploader(tx('BioMart 导出 CSV/TSV/TXT','BioMart export CSV/TSV/TXT'), type=['csv','tsv','txt'], key='biomart_upload') if not use_packaged_mart else None
                    mapping_upload = st.file_uploader(tx('ID 对应 CSV/TSV/TXT（可选，官方表已内置）','ID mapping CSV/TSV/TXT (optional; official map is built in)'), type=['csv','tsv','txt'], key='biomart_crosswalk',
                                                      help=tx('可上传 MaizeGDB 原始两列 TSV 或带 source_gene_id、biomart_gene_id 表头的表。默认自动使用内置 v3/v4→v5 表；一对多和多对一仍标为歧义。',
                                                              'Accepts a raw two-column MaizeGDB TSV or a table headed source_gene_id, biomart_gene_id. Built-in v3/v4→v5 maps are used by default; ambiguous links remain flagged.'))
                    mart_assembly = st.text_input(tx('BioMart 导出的参考基因组版本','BioMart reference assembly'), value='Zm-B73-REFERENCE-NAM-5.0', key='biomart_assembly', disabled=use_packaged_mart)
                    if st.button(tx('核对 ID 并附加基因信息','Verify IDs and attach gene details'), disabled=not use_packaged_mart and mart_upload is None):
                        try:
                            crosswalk, ambiguous = read_crosswalk(mapping_upload) if mapping_upload else (None, set())
                            if crosswalk is None and gene_ref_version in {'v3', 'v4'} and 'NAM-5.0' in mart_assembly.upper():
                                crosswalk, ambiguous = packaged_crosswalk(gene_ref_version)
                            reference = enrich_biomart(genes,
                                                       load_table(gene_dir/'top_snp_gene_annotation.tsv', limit=None),
                                                       read_biomart_table(PACKAGED_BIOMART if use_packaged_mart else mart_upload), mart_assembly,
                                                       crosswalk, gene_ref_version, ambiguous)
                            gene_dir.mkdir(parents=True, exist_ok=True)
                            reference.to_csv(gene_dir/'candidate_gene_reference.tsv', sep='\t', index=False)
                            matched = reference['biomart_gene_id'].notna().sum()
                            st.success(tx(f'已匹配 {matched}/{len(reference)} 条候选记录；未匹配项不会获得推测注释。',
                                          f'Matched {matched}/{len(reference)} candidate records; unmatched entries receive no inferred annotation.'))
                        except (OSError, UnicodeError, ValueError) as error:
                            st.error(tx('BioMart 导入失败：','BioMart import failed: ')+str(error))
                reference_file = gene_dir/'candidate_gene_reference.tsv'
                if reference_file.is_file():
                    annotated_genes = load_table(reference_file)
                    if not annotated_genes.empty:
                        genes = normalize_coordinates(annotated_genes)
                        st.caption(tx(f'B73 {gene_ref_version} 与 BioMart 坐标分列显示；ID 关联不会转换 SNP 坐标。',f'B73 {gene_ref_version} and BioMart coordinates are shown separately; ID mapping does not convert SNP coordinates.'))
                        st.download_button(tx('下载附加参考信息的候选基因表','Download candidate genes with reference details'), reference_file.read_bytes(),
                                           file_name='candidate_gene_reference.tsv', mime='text/tab-separated-values', on_click='ignore')
                gtrait = st.selectbox(tx('候选基因性状','Candidate-gene trait'), sorted(genes.trait.dropna().astype(str).unique()), key='gene_trait')
                gmodels = sorted(genes.loc[genes.trait.astype(str) == gtrait, 'model'].dropna().astype(str).unique())
                gmodel = st.selectbox(tx('候选基因模型','Candidate-gene model'), gmodels, key='gene_model')
                components = sorted(genes.loc[(genes.trait.astype(str) == gtrait) & (genes.model.astype(str) == gmodel), 'component'].dropna().astype(str).unique())
                gcomponent = st.selectbox(tx('效应分量','Effect component'), components, key='gene_component')
                gv = genes[(genes.trait.astype(str) == gtrait) & (genes.model.astype(str) == gmodel) & (genes.component.astype(str) == gcomponent)].copy()
                for col in ['max_abs_effect','sum_abs_effect','min_distance_bp','top_snp_count','intragenic_snp_count']:
                    if col in gv: gv[col] = pd.to_numeric(gv[col], errors='coerce')
                gv = gv.sort_values(['max_abs_effect','top_snp_count'], ascending=[False,False]).head(40)
                if gcomponent == 'P':
                    st.warning(tx('P 分量来自 GP/FULL 的先验加权标记效应；这些候选基因会受到先验权重影响，不能作为独立于先验的再次验证。','The P component reflects prior-weighted GP/FULL marker effects; these candidates are influenced by prior weights and are not independent validation.'))
                else:
                    st.caption(tx(f'候选基因由模型高效应 SNP 按 B73 {gene_ref_version} GFF3 的 ±10 kb 窗口回贴；这是模型解释证据，不等同于 GWAS 因果基因。',
                                  f'Candidate genes are mapped from high-effect SNPs within ±10 kb of B73 {gene_ref_version} GFF3 features. This is model explanation, not proof of GWAS causality.'))
                show_cols = [c for c in ['gene_id','gene_name',f'refgen_{gene_ref_version}_chromosome',f'refgen_{gene_ref_version}_start_bp',f'refgen_{gene_ref_version}_end_bp',
                                          'best_marker','top_snp_count','max_abs_effect','min_distance_bp',
                                          'biomart_gene_id','biomart_gene_name','biomart_description','biomart_gene_type',
                                          'biomart_chromosome','biomart_start_bp','biomart_end_bp',
                                          'biomart_assembly','biomart_match_status'] if c in gv]
                show_plain_table(normalize_coordinates(gv[show_cols]))

                enrich_tabs = st.tabs([tx('GO 富集','GO enrichment'), tx('KEGG 富集','KEGG enrichment')])
                for tab, filename in zip(enrich_tabs, ['go_enrichment.tsv','kegg_enrichment.tsv']):
                    with tab:
                        enrich = load_table(gene_dir/filename)
                        if not enrich.empty and {'trait','model','component','fdr_bh'} <= set(enrich):
                            ev = enrich[(enrich.trait.astype(str) == gtrait) & (enrich.model.astype(str) == gmodel) & (enrich.component.astype(str) == gcomponent)].copy()
                            ev['fdr_bh'] = pd.to_numeric(ev['fdr_bh'], errors='coerce')
                            ev['p_value'] = pd.to_numeric(ev.get('p_value'), errors='coerce')
                            ev['fold_enrichment'] = pd.to_numeric(ev.get('fold_enrichment'), errors='coerce')
                            ev = ev.sort_values(['p_value','fdr_bh'])
                            if ev.empty:
                                st.info(tx('当前性状 / 模型 / 分量没有可用富集结果。','No enrichment result for this trait, model and component.'))
                            else:
                                n_sig = int(ev['fdr_bh'].le(.05).sum())
                                st.caption(tx(f'表格显示前 {min(len(ev), 30)} 个条目；全部 {len(ev)} 个条目中 BH-FDR ≤ 0.05 的数量：{n_sig}。背景集为该模型实际保留 SNP 可映射到的基因，而不是所有玉米基因。',
                                              f'Table shows the top {min(len(ev), 30)} of {len(ev)} terms; {n_sig} pass BH-FDR ≤ 0.05. The background is genes mapped from SNPs retained by this model, not all maize genes.'))
                                cols = [c for c in ['term_id','term_name','term_type','term','foreground_hits','foreground_annotated','background_hits','background_annotated','fold_enrichment','p_value','fdr_bh','genes'] if c in ev]
                                show_plain_table(ev[cols].head(30))
                                database = 'GO' if filename.startswith('go_') else 'KEGG'
                                selected = select_plot_terms(ev, database)
                                if not selected.empty:
                                    st.caption(tx(f'图示按原始 P 值选前 {len(selected)} 条；绿色为 BH-FDR ≤ 0.05，灰色为未达阈值。图示不改变完整统计表。',
                                                  f'The plot shows the top {len(selected)} terms by nominal P. Green passes BH-FDR ≤ 0.05; gray does not. Full statistics remain above.'))
                                    stem = f'{gtrait}__{gmodel}__{gcomponent}__{database}_enrichment'
                                    title = f'{gtrait} | {gmodel} | {gcomponent} | {database} enrichment'
                                    try:
                                        png = plot_bytes(ev, database, title, 'png')
                                        if png:
                                            st.image(png, width='stretch')
                                            st.download_button(tx('下载富集图 PNG','Download enrichment PNG'), png,
                                                               file_name=stem+'.png', key=f'enrichment_png_{database}',
                                                               mime='image/png', on_click='ignore')
                                        pdf = plot_bytes(ev, database, title, 'pdf')
                                        if pdf:
                                            st.download_button(tx('下载矢量 PDF','Download vector PDF'), pdf,
                                                               file_name=stem+'.pdf', key=f'enrichment_pdf_{database}',
                                                               mime='application/pdf', on_click='ignore')
                                    except Exception as error:
                                        st.warning(tx('富集图绘制失败：','Enrichment plot failed: ')+str(error))
                                else:
                                    st.info(tx('没有可绘制的 GO 条目或 KEGG 通路；KO 记录仍保留在完整统计表。',
                                               'No plottable GO terms or KEGG pathways; KO records remain in the full table.'))
                        else:
                            st.info(tx('尚未生成该富集结果；请完成 SNP→基因注释步骤并检查 GO/KEGG 映射文件。','No enrichment results yet. Complete SNP-to-gene annotation and check GO/KEGG mapping files.'))

            shap_files = sorted((active/'results/08_prediction/explanation').glob('*/*/*_environment_SHAP.tsv'))
            if shap_files:
                shap_file = st.selectbox(tx('环境因子 SHAP 来源','Environmental SHAP source'), shap_files, format_func=lambda p:p.relative_to(active/'results/08_prediction/explanation').as_posix())
                shap = load_table(shap_file)
                numeric = shap.drop(columns=['site','offspring_id'], errors='ignore').apply(pd.to_numeric, errors='coerce')
                if not numeric.empty:
                    importance = numeric.abs().mean().sort_values(ascending=False).head(20)
                    st.caption(tx('平均绝对环境 SHAP 衡量模型对该批次预测的环境敏感度；保留相应 SNP 与其他输入不变，并非环境因子的因果效应。','Mean absolute environmental SHAP describes model sensitivity for this batch, not the causal effect of changing an environmental factor.'))
                    st.bar_chart(importance)
                    importance_df = (
                        importance
                        .rename_axis('environment_factor')
                        .reset_index(name='mean_absolute_SHAP')
                    )
                    show_plain_table(importance_df)
