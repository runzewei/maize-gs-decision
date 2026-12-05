"""Display evidence produced automatically by stage 09; no data intake here."""
import io
import zipfile
import pandas as pd


def render(root,st):
    dest=root/'results/09_decision_report'
    st.subheader('亲本分析与田间对照')
    professional=st.radio('使用模式',['普通用户','专业用户'],horizontal=True,key='parent_user_mode')=='专业用户'
    report=dest/'parent_report.md'
    if not report.is_file():
        st.info('第09阶段完成后自动展示亲本与对照结果。对照表型请在启动前通过分析工作台提交，无需基因型。')
        return
    summary=dest/'parent_summary.tsv'
    if summary.is_file() and summary.stat().st_size>1:
        parents=pd.read_csv(summary,sep='\t')
        if not parents.empty:
            role=st.selectbox('亲本角色',['any','female','male'],key='parent_role') if professional else 'any'
            view=parents[parents.role==role]
            traits=st.multiselect('性状筛选',sorted(view.trait.unique()),key='parent_traits')
            if traits:view=view[view.trait.isin(traits)]
            if professional:
                focus=st.text_input('仅筛选显示的亲本（不改变结果）',key='parent_focus')
                if focus:view=view[view.parent==focus]
            st.dataframe(view,use_container_width=True)
    comparison=dest/'field_control_summary.tsv'
    if comparison.is_file():
        st.caption('以下为模型预测候选与实测对照的描述性比较，不等于候选已通过田间验证。')
        f=pd.read_csv(comparison,sep='\t')
        if professional:st.dataframe(f,use_container_width=True)
        for figure in sorted((dest/'figures/field_controls').glob('*.png')):st.image(str(figure))
        st.download_button('下载候选与对照差值',comparison.read_bytes(),file_name='field_control_summary.tsv')
    else:st.info('没有匹配的对照比较。新任务请在启动前上传对照表型；已提交时检查年份、地点、密度及量纲。')
    st.download_button('下载亲本与对照报告',report.read_bytes(),file_name='parent_report.md')
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
        for p in sorted(dest.rglob('*')):
            if p.is_file() and p.suffix in ('.md','.tsv','.json','.png','.pdf'):archive.write(p,p.relative_to(dest))
    st.download_button('下载完整报告与图表',buffer.getvalue(),file_name='parent_evidence.zip',mime='application/zip')
