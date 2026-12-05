"""Read actual run outputs directly, with no model summarization or truncation."""
from pathlib import Path
import json
import re
from decision.chat_names import task_label

def markdown(frame):
    clean=lambda x:str(x).replace('|','\\|').replace('\n',' ')
    rows=[[clean(v) for v in frame.columns],['---']*len(frame.columns)]
    rows.extend([[clean(v) for v in row] for row in frame.itertuples(index=False,name=None)])
    return '\n'.join('| '+' | '.join(row)+' |' for row in rows)

def answer(target,question='',revision=None):
    import pandas as pd
    from decision.chat_files import file_index
    files=file_index(target)
    parts=[]
    strategy='results/08_prediction/selection/cv_selected_strategy.tsv'
    revised_strategy=str(Path(revision).parent/'cv_selected_strategy.tsv') if revision else ''
    if revised_strategy in files:strategy=revised_strategy
    if strategy in files:
        frame=pd.read_csv(files[strategy],sep='\t')
        parts+=['已选预测策略（指标为训练验证结果）',markdown(frame)]
    best=str(Path(revision).parent/'candidate_rankings.tsv') if revision else 'results/08_prediction/selection/best_crosses.tsv'
    if best in files:
        frame=pd.read_csv(files[best],sep='\t',dtype={'offspring_id':str,'batch':str,'female_id':str,'male_id':str})
        traits=re.findall(r'(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9]*_[0-9]+',question)
        if traits and 'trait' in frame:frame=frame[frame.trait.isin(traits)]
        if 'rank' in frame:frame=frame.sort_values('rank',kind='stable')
        keys=[k for k in ('batch','site','trait') if k in frame]
        if keys:frame=frame.groupby(keys,dropna=False,sort=False).head(20)
        else:frame=frame.head(20)
        parts+=['各性状按本报告育种目标生成的候选（旧报告请先生成新版以应用新规则）',markdown(frame)]
    report='results/09_decision_report/decision_report.md'
    if not parts and report in files:parts=[files[report].read_text(encoding='utf8')]
    return '\n\n'.join(parts) or '当前运行尚未生成预测策略和候选结果，请查看任务阶段状态。'

def render(st,root,state,ident,controls=True):
    from decision.chat_files import resolve_run,file_index
    from decision.job_control import inspect_job
    from decision.run_view import apply as apply_view
    apply_view(root,state)
    name=state.get('run')
    if not name:return
    try:
        target=resolve_run(root,name)
        active=inspect_job(target)['active']
        files=file_index(target)
    except (ValueError,OSError):return
    from decision.breeding_reports import render_controls
    if controls:render_controls(st,root,state,target,ident)
    from decision.parent_validation_service import render_report_view
    render_report_view(st,state,target,ident)
    original='results/09_decision_report/decision_report.md'
    from decision.breeding_reports import load_view
    load_view(state,target.name)
    revision=state.get('report_revision') or {}
    key=revision.get('report') if revision.get('run')==target.name and revision.get('report') in files else original
    if key not in files:
        st.caption('当前分析运行中，报告生成后将显示在这里。' if active else '当前运行尚无决策报告，请核对任务阶段。')
        return
    st.markdown('**新版育种决策报告**' if key!=original else '**本次分析报告**')
    st.caption(('运行中，以下为已生成内容。' if active else '任务进程已退出，请结合任务阶段状态核对完成情况。')+' '+task_label(target))
    st.download_button('下载完整分析报告',files[key].read_bytes(),file_name='育种决策报告_亲本核对修订.md' if key!=original else '育种决策报告.md',mime='text/markdown',key='chat_report_download_'+ident)
    with st.expander('直接查看完整报告',expanded=False):
        from decision.report_ui import render as render_document
        render_document(st,files[key])
    with st.expander('已选模型和候选材料',expanded=False):
        st.markdown(answer(target,revision=key if key!=original else None))
    if key!=original and original in files:
        st.download_button('下载保留的原始报告',files[original].read_bytes(),file_name='育种决策报告_原始版.md',key='chat_original_report_'+ident)
