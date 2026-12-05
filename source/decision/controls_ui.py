"""One pre-launch phenotype-only control panel shared by both workbenches."""
from decision.field_controls import read_table,store
from decision.traits import describe


def render(root,st,tx,predictions,traits,*,expert=False,cohorts=None):
    record=None;error=''
    with st.expander(tx('田间耐密对照：仅上传表型（可选）','Field controls: phenotypes only (optional)')):
        st.caption(tx('无需基因型。支持宽表或长表；随本次任务保存，自动生成比较图并写入报告。','No control genotypes required. Wide or long phenotypes are saved with this run and compared automatically in its report.'))
        upload=st.file_uploader(tx('对照实测表型 CSV/TSV','Observed control phenotypes CSV/TSV'),type=['csv','tsv'],key='shared_control_file')
        mode=st.radio(tx('对照比较方式','Control comparison'),['matched','historical'],
            format_func=lambda v:tx('同年田间对照（按年份匹配）','Same-year field controls') if v=='matched' else tx('历史基准（允许无年份/跨年，仅探索性参考）','Historical benchmark (exploratory, year optional)'),key='shared_control_mode')
        same=st.checkbox(tx('确认地点、密度及相同性状的单位和计算口径可比（不换算原值）','Confirm comparable sites, densities and identical trait scales (no conversion)'),key='shared_control_scale')
        if mode=='historical':st.caption(tx('不设年份匹配门槛；保留来源年份，报告标注历史参考，不作为同年试验验证。','Year matching is disabled. Source years are retained and results are marked exploratory.'))
        st.download_button(tx('下载对照表型模板 TSV','Download control phenotype template (TSV)'),
            'year\tsite\tcheck_name\toffspring_id\tYD_5000\tYD_6500\n',file_name='field_controls_template.tsv',mime='text/tab-separated-values',on_click='ignore')
        if not upload:return None,''
        try:
            upload.seek(0);frame=read_table(upload)
            st.caption(tx(f'已读取 {len(frame)} 行；识别列：'+', '.join(frame.columns[:6]),f'Read {len(frame)} rows; columns: '+', '.join(frame.columns[:6])))
            if expert:
                with st.expander(tx('对照预览与筛选','Preview and filter controls')):
                    name_column='check_name' if 'check_name' in frame else 'female_id' if 'female_id' in frame else None
                    if name_column:
                        names=sorted(frame[name_column].astype(str).unique())
                        if 'shared_control_names' in st.session_state:
                            st.session_state['shared_control_names']=[name for name in st.session_state['shared_control_names'] if name in names]
                        selected=st.multiselect(tx('本次使用的对照品种','Control cultivars for this run'),names,default=names,key='shared_control_names')
                        if not selected:raise ValueError('请至少选择一个对照品种')
                        frame=frame[frame[name_column].isin(selected)]
                    st.dataframe(frame.head(10),hide_index=True)
            if not predictions:raise ValueError('请先在上方选择预测批次，再将对照附加到这次预测')
            if not same:raise ValueError('请核实并确认对照与候选的试验条件和量纲可比')
            units={code:describe(code,root)['unit'] for code in traits}
            record=store(root,frame,predictions,same,units,mode)
            if mode=='matched' and cohorts and 'year' in frame:
                years=set(frame.year.astype(str))
                unmatched=[name for name in predictions if str(cohorts.get(name,{}).get('sample_year')) not in years]
                if unmatched:st.warning(tx('对照年份与这些预测材料的登记年份不匹配：'+', '.join(unmatched)+'。同年模式不会生成跨年比较；如需跨年参考，请选择“历史基准”。',
                    'Control years do not match these candidates: '+', '.join(unmatched)+'. Choose historical benchmarking for exploratory cross-year comparisons.'))
            st.success(tx('对照已接入本次任务；启动前保存快照，完成后自动返回图表和报告。','Controls attached: snapshot before launch; plots and report generated automatically.'))
        except (ValueError,OSError,UnicodeError) as exc:
            error='对照输入待核对：'+str(exc);st.error(error)
    return record,error
