"""User-facing workbench: choose data, describe a goal, review once and launch."""
from __future__ import annotations
import json
import uuid
from decision.workspace import (eligible_predictions,context_hash,create_plan,plan_card,submit_plan,detect_format)
from decision.dashboard import read_json
from decision.conversations import get_session,save_session
from decision.traits import describe
from decision.uploads import register_cohort,phenotype_fields
from decision.pedigree import inspect_parents,ParentConflict,conflict_tsv
from pipeline.selection import inventory
from pipeline.reference import available as available_references


def trait_caption(root,code,lang):
    row=describe(code,root)
    name=row['name_en'] if lang=='en' else row['name_zh']
    return code+(' · '+name if name!=code else '')


def register_panel(root,st,tx,cohorts):
    with st.expander(tx('添加数据文件','Add data files'),expanded=not cohorts):
        st.caption(tx('登记数据后可反复用于分析；现在不需要指定本次目标性状。',
                      'Registered data can be reused. Select analysis targets after registration.'))
        role=st.radio(tx('这批材料用来做什么？','Purpose of this dataset'),['train','predict'],horizontal=True,
                      format_func=lambda value:tx('已有表型，用于训练/分析','Observed material for training/analysis') if value=='train' else tx('待预测的新材料','New candidates to predict'),key='simple_upload_role')
        left,right=st.columns(2)
        name=left.text_input(tx('给这批数据起个名字','Dataset name'),placeholder='train / pred / 自定义名称',key='simple_upload_name')
        year=right.number_input(tx('试验/材料年份','Trial/material year'),min_value=1900,max_value=2200,value=None,
                                placeholder='2023',key='simple_upload_year')
        trains=[n for n in cohorts if cohorts[n].get('role')!='predict']
        parent=None
        if role=='predict':
            parent=st.selectbox(tx('与哪批训练材料配套？','Matching training dataset'),[None,*trains],
                                 format_func=lambda value:value or tx('请选择','Choose a dataset'),key='simple_upload_train')
            if not parent:
                st.info(tx('请先登记或选择一批训练材料。','Register or select a training dataset first.'))
        profiles=[n for n in trains if cohorts[n].get('analysis_mode')=='chip']
        profile=None
        if role=='train':
            profile=st.selectbox(tx('数据来源','Data source'),[None,'new_chip','unverified_markers',*profiles,'vcf_export','sequencing'],
                                 format_func=lambda value:tx('请选择数据来源','Choose the data source') if value is None else
                                 tx('新来源的芯片数据','Chip data from a new source') if value=='new_chip' else
                                 tx('来源暂不清楚，先保留HapMap编码','Source unknown; retain HapMap coding') if value=='unverified_markers' else
                                 tx('VCF导出的HapMap（保留原编码，坐标另行登记）','VCF-exported HapMap (preserve coding; document coordinates separately)') if value=='vcf_export' else
                                 tx('按已知B73版本导入（VCF/HapMap默认兼容）','Import with a documented B73 assembly (compatible VCF/HapMap)') if value=='sequencing' else
                                 tx('沿用已登记芯片来源：','Reuse registered chip source: ')+value,key='simple_upload_profile')
        source=cohorts.get(parent or (profile if profile in cohorts else ''),{})
        mode=source.get('analysis_mode','reference' if profile=='sequencing' else 'chip')
        version=source.get('reference_version','unverified' if mode=='chip' else None)
        coordinate=source.get('coordinate_version')
        evidence=source.get('coordinate_evidence','')
        namespace=source.get('marker_namespace','')
        if mode=='chip' and not namespace:
            namespace=st.session_state.setdefault('simple_chip_namespace','chip_'+uuid.uuid4().hex[:12])
        origin=source.get('genotype_origin','unknown')
        source_ready=bool(profile) if role=='train' else bool(parent)
        if mode=='reference' and not source:
            version=st.selectbox(tx('数据说明中的参考基因组（必选）','Documented reference assembly (required)'),[None,*available_references(root)],
                                 format_func=lambda v:'B73 '+v if v else tx('请选择有依据的版本','Choose the documented assembly'),key='simple_reference')
            source_ready=source_ready and bool(version)
        with st.expander(tx('数据来源说明（可选，已登记来源会自动沿用）','Source details (registered sources are reused)')):
            st.caption(tx('芯片字母编码和坐标版本分开保存；无需选择内部“参考模式”。不知道坐标版本也可先做预测和群体分析。',
                          'Chip coding and assembly evidence are stored separately. Unknown coordinates still allow prediction and population analysis.'))
            if source:
                st.write(tx('沿用来源：','Reuse source: ')+(parent or profile))
                st.caption(tx('坐标依据：','Coordinate evidence: ')+(evidence or version or tx('未确认','Unknown')))
            elif mode=='chip':
                if profile=='vcf_export':
                    st.info(tx('保留原VCF/TASSEL字母编码，不按参考正链自动改写。若已有可靠v3/v4/v5坐标依据，请在下方登记；可执行九阶段，GP/FULL按同版本先验和辅助表型条件运行。','Preserve VCF/TASSEL allele coding. Document reliable coordinates below; position analyses are available, GP/FULL use compatible same-assembly priors and auxiliary phenotypes.'))
                choice=st.selectbox(tx('数据说明是否注明坐标版本？','Assembly stated in the source documentation?'),
                                    [None,*available_references(root)],format_func=lambda v:'B73 '+v if v else tx('不知道/暂未提供','Unknown / not provided'),key='simple_coordinate')
                coordinate=choice
                if choice:
                    evidence=st.text_area(tx('来源依据（例如交付说明或论文方法）','Evidence (delivery notes or publication methods)'),key='simple_coordinate_evidence')
                    source_ready=source_ready and bool(evidence.strip())
            origins={'unknown':tx('尚未说明','Not specified'),'measured':tx('实测基因型','Measured genotypes'),
                     'parent_derived':tx('根据亲本推导的杂交组合基因型','Hybrid genotypes inferred from parents')}
            origin=st.selectbox(tx('基因型如何获得？','How were genotypes obtained?'),list(origins),
                                index=list(origins).index(origin),format_func=origins.get,key='simple_genotype_origin')
        genotype=st.file_uploader(tx('基因型：HapMap或VCF，可gzip压缩','Genotypes: HapMap or VCF, gzip accepted'),
                                   type=['txt','vcf','gz'],key='simple_genotype_file')
        fmt=None
        if genotype:
            try:
                fmt=detect_format(genotype)
                st.caption(tx('识别到：','Detected: ')+('HapMap' if fmt=='hapmap' else 'VCF'))
                if mode=='reference':
                    st.caption(tx('VCF/HapMap默认兼容导入，保留原始碱基，HapMap自动转VCF，预测按训练VCF对齐；不把逐位匹配FASTA作为上传门槛。',
                                  'Compatible VCF/HapMap import preserves literal alleles, converts HapMap to VCF and aligns candidates to training without mandatory FASTA matching.'))
            except (ValueError,OSError,UnicodeError) as error:
                st.error(str(error))
        phenotype=st.file_uploader(tx('表型/样本信息（训练必填，预测可不填）','Phenotypes/sample metadata (required for training)'),
                                   type=['csv','tsv'],key='simple_phenotype_file')
        traits=[]
        parents_ok=True
        if phenotype:
            try:
                report=inspect_parents(phenotype)
                if report['conflict_materials']:
                    parents_ok=False
                    st.error(str(ParentConflict(report)))
                    st.download_button(tx('下载需要核对的亲本记录','Download conflicting parent records'),conflict_tsv(report['conflict_rows']),
                                       file_name='parent_conflicts.tsv',on_click='ignore')
                if report['encoding_warnings']:
                    st.warning(tx('亲本名称存在乱码，请检查原始表格及UTF-8编码。','Parent names contain encoding errors; check the original UTF-8 table.'))
                if role=='train':
                    candidates=phenotype_fields(phenotype)
                    with st.expander(tx(f'已识别 {len(candidates)} 个数值性状，点此排除编号等非性状列',
                                         f'{len(candidates)} numeric traits detected; review numeric identifiers')):
                        traits=st.multiselect(tx('登记的实测性状','Observed traits to register'),candidates,default=candidates,key='simple_registered_traits')
            except (OSError,ValueError,UnicodeError) as error:
                parents_ok=False
                st.error(str(error))
        parents=st.file_uploader(tx('亲本对应表（预测可选，未上传样本信息时使用）','Parent map (optional for prediction without sample metadata)'),
                                 type=['csv','tsv'],key='simple_parent_map') if role=='predict' and not phenotype else None
        weather_modes=['historical_scenario','genotype_only','observed'] if role=='predict' and source.get('weather_mode')!='genotype_only' else ['genotype_only','observed']
        if role=='train':
            weather_modes=['observed','genotype_only']
        labels={'observed':tx('提供本批次天气','Provide weather for this dataset'),
                'historical_scenario':tx('按训练材料的历史天气情景预测','Predict under the training historical-weather scenario'),
                'genotype_only':tx('不使用天气，仅用基因型','Use genotypes without weather')}
        weather_mode=st.selectbox(tx('天气资料','Weather information'),weather_modes,format_func=labels.get,key='simple_weather_mode')
        weather=st.file_uploader(tx('逐日天气（每地点一份，地点与表型site列一致）','Daily weather (one file per site, matching phenotype site)'),
                                 type=['csv','tsv'],accept_multiple_files=True,key='simple_weather_files') if weather_mode=='observed' else []
        if weather_mode=='historical_scenario':
            st.caption(tx('保留历史天气日期，报告会明确标记为假设环境，不代表未来天气预报。',
                          'Historical dates are preserved and reported as an assumed environment, not a weather forecast.'))
        ready=bool(name.strip() and genotype and fmt and source_ready and parents_ok and
                   (role=='predict' and parent or role=='train' and phenotype and traits) and (weather_mode!='observed' or weather))
        if st.button(tx('检查并保存这批数据','Check and save dataset'),disabled=not ready,key='simple_register_submit'):
            try:
                with st.spinner(tx('检查样本、亲本、性状及位点一致性…','Checking samples, parents, traits and marker compatibility…')):
                    audit=register_cohort(root,name.strip(),role,genotype,phenotype,weather,traits,train_batch=parent,parent_file=parents,
                                          reference_version=version or 'unverified',genotype_format=fmt,analysis_mode=mode,
                                          marker_namespace=namespace,genotype_origin=origin,sample_year=year,weather_mode=weather_mode,
                                          coordinate_version=coordinate,coordinate_evidence=evidence)
                st.session_state['workspace_upload_notice']=tx('已保存数据：','Dataset saved: ')+audit['batch']
                st.rerun()
            except (OSError,ValueError) as error:
                st.error(str(error))


def render_workspace(root,st,tx,config,conversation_id,lang,navigate_to):
    st.subheader(tx('选择数据，描述研究目标','Choose data and describe your research goal'))
    st.caption(tx('系统先检查数据并整理计划；确认后直接启动，不再重复填写运行表单。',
                  'The system checks data and prepares a plan. Confirm once to start, without another settings form.'))
    try:
        cohorts=inventory(root)
    except (OSError,ValueError) as error:
        st.error(str(error));return
    if st.session_state.get('workspace_upload_notice'):
        st.success(st.session_state.pop('workspace_upload_notice'))
    register_panel(root,st,tx,cohorts)
    if not cohorts:
        st.info(tx('先添加一批有实测表型的训练数据，再描述分析目标。','Add training data with observed phenotypes, then describe the analysis.'));return
    trains=[n for n in cohorts if cohorts[n].get('role')!='predict']
    if not trains:
        st.info(tx('当前只有预测材料，需要先添加训练数据。','Only candidates are registered; add training data first.'));return
    purpose=st.radio(tx('本次目标','Task'),['predict','analyze'],horizontal=True,
                     format_func=lambda value:tx('预测并推荐新材料','Predict and rank new material') if value=='predict' else tx('分析已有材料','Analyze observed material'),key='workspace_purpose')
    left,right=st.columns(2)
    if st.session_state.get('workspace_train') not in (None,*trains):
        st.session_state.pop('workspace_train')
    train=left.selectbox(tx('训练/分析数据','Training/observed dataset'),trains,key='workspace_train')
    eligible=eligible_predictions(cohorts,train)
    if 'workspace_predictions' in st.session_state:
        st.session_state['workspace_predictions']=[n for n in st.session_state['workspace_predictions'] if n in eligible]
    predictions=right.multiselect(tx('待预测材料','Candidates to predict'),eligible,key='workspace_predictions') if purpose=='predict' else []
    if purpose=='predict' and not eligible:
        st.info(tx('尚无与所选训练数据配套的预测批次。可在上方添加新材料，或切换为分析已有材料。',
                   'No compatible candidates yet. Add them above or choose analysis of observed material.'))
    common=set(cohorts[train]['traits'])
    for name in predictions:
        common &= set(cohorts[name]['traits'])
    if 'workspace_traits' in st.session_state:
        st.session_state['workspace_traits']=[t for t in st.session_state['workspace_traits'] if t in common]
    traits=st.multiselect(tx('关注的性状（可选，也可在目标中说明）','Traits of interest (optional; you may name them in the goal)'),
                          sorted(common),format_func=lambda code:trait_caption(root,code,lang),key='workspace_traits')
    if traits:
        with st.expander(tx('所选性状说明','Selected trait definitions')):
            import pandas as pd
            st.dataframe(pd.DataFrame([describe(code,root) for code in traits]),hide_index=True)
    workflow_scope=st.radio(tx('分析范围','Analysis scope'),['complete','fast'],horizontal=True,
        format_func=lambda x:tx('完整分析（含PCA和遗传力；坐标明确时九阶段）','Full analysis (PCA, heritability; nine stages with documented coordinates)') if x=='complete' else tx('快速预测（仅必要质控、预测和报告）','Fast prediction (required QC, prediction and report)'),key='workspace_scope')
    st.caption(tx('完整分析会增加计算时间。坐标未确认时不会生成物理密度/LD或GWAS；遗传力只使用实测表型，不使用填补值。','Full analysis takes longer. Unknown coordinates disable physical density/LD and GWAS; heritability uses observed phenotypes only.'))
    with st.expander(tx('调整计算与展示（可选）','Compute and display options (optional)')):
        threads=st.number_input(tx('计算线程上限','Maximum tool threads'),min_value=1,max_value=256,value=8,key='workspace_threads')
        top_n=st.number_input(tx('每组展示前几名','Results per group'),min_value=1,max_value=100,value=20,key='workspace_top_n')
        force=st.checkbox(tx('保留旧结果，新建一次重算','Preserve results and recompute in a new run'),key='workspace_force')
        reason=st.text_input(tx('重算原因','Reason for recomputation'),key='workspace_force_reason') if force else ''
    selected={'train':train,'predictions':predictions,'traits':traits,'purpose':purpose,'threads':int(threads),'top_n':int(top_n),'workflow_scope':workflow_scope}
    from decision.controls_ui import render as render_controls
    controls,controls_error=render_controls(root,st,tx,predictions,sorted(common),cohorts=cohorts)
    if controls:selected['field_controls']=controls
    if controls_error:selected['field_controls_error']=controls_error
    with st.expander(tx('查看所选数据概况','View selected data')):
        for name in [train,*predictions]:
            row=cohorts[name];audit=read_json(root/'00_input/phenotype'/name/'upload_audit.json')
            st.write(f"{name} · {row.get('sample_year') or tx('年份未登记','Year unspecified')} · "+
                     tx(f"{len(row['traits'])}个性状，{len(row['sites'])}个地点",f"{len(row['traits'])} traits, {len(row['sites'])} sites"))
            if audit.get('samples'):
                st.caption(tx('基因型样本数：','Genotyped samples: ')+str(audit['samples']))
    session=get_session(root,'planner',conversation_id)
    messages=list(session.get('messages',[]))
    plan=session.get('draft_plan')
    if plan and (plan.get('workspace_plan_version')!=1 or plan.get('workspace_context')!=context_hash(cohorts,selected)):
        plan=None
        st.caption(tx('数据选择已改变，请根据当前数据重新生成计划。','Data selection changed; generate a plan for the current data.'))
    if messages:
        with st.expander(tx('历史对话','Conversation history')):
            for message in messages:
                with st.chat_message(message['role']):st.markdown(message['content'])
    retry=None
    if not plan and messages:
        previous_request=next((m['content'] for m in reversed(messages) if m['role']=='user'),None)
        if previous_request and st.button(tx('按当前数据重新整理上次目标','Rebuild the previous goal with current data'),key='workspace_rebuild'):
            retry=previous_request
    goal=st.chat_input(tx('例如：预测6500密度的产量，推荐前20名，并解释适用条件','For example: predict yield at density 6500, rank the top 20 and explain the assumptions'),key='workspace_goal_'+conversation_id) or retry
    confirm_from_chat=False
    if goal:
        if goal.strip().lower().strip('。.!！') in ('开始','开始分析','确认执行','按这个计划执行','start','start analysis'):
            if plan:
                confirm_from_chat=True
            else:
                st.info(tx('请先描述目标并生成可审核的计划。','Describe the goal to generate a reviewable plan first.'))
        else:
            messages.append({'role':'user','content':goal})
            try:
                with st.spinner(tx('检查数据条件并整理分析计划…','Checking data and preparing the plan…')):
                    plan=create_plan(root,goal,cohorts,selected,lang,config,previous=plan)
                text='\n'.join(f'- {name}：{value}' for name,value in plan_card(cohorts,plan))
                messages.append({'role':'assistant','content':text})
                save_session(root,'planner',conversation_id,messages,draft_plan=plan,draft_issues=plan['workspace_blockers'],graph_thread=plan['graph_thread'])
                st.session_state.pop('workspace_started_'+conversation_id,None)
            except (ValueError,OSError,RuntimeError) as error:
                plan=None
                save_session(root,'planner',conversation_id,messages,draft_plan=None,draft_issues=[str(error)])
                st.error(str(error))
    if not plan:
        st.info(tx('选择数据后，在下方描述想预测或分析什么。只有确认计划后才开始计算。',
                   'Choose your data and describe the goal below. Computation starts only after plan confirmation.'))
        return
    st.markdown(tx('**请确认这次分析**','**Review this analysis**'))
    st.caption(plan['request'])
    for label,value in plan_card(cohorts,plan):
        st.write(f'{label}：{value}')
    blockers=plan.get('workspace_blockers',[])
    for issue in blockers:
        st.warning(issue)
    for issue in plan.get('workspace_warnings',[]):
        st.caption(issue)
    if any(describe(code,root)['unit']=='未登记' for code in plan.get('traits',[])):
        st.caption(tx('部分性状单位尚未登记，报告将保留原始数值口径；可通过高级入口补充，系统不会猜测单位。',
                      'Some units are unregistered. Reports retain original numerical scales; add units through expert settings.'))
    with st.expander(tx('查看检查依据与执行明细','Inspection evidence and execution details')):
        st.json({'checks':plan.get('investigation',[]),'stages':plan.get('resolved_stages',[]),'threads':plan.get('threads')})
    started=st.session_state.get('workspace_started_'+conversation_id)
    pressed=st.button(tx('确认计划并开始分析','Confirm plan and start analysis'),type='primary',disabled=bool(blockers or started),key='workspace_start')
    if (pressed or confirm_from_chat) and not blockers and not started:
        try:
            with st.spinner(tx('核对输入并提交任务…','Validating inputs and submitting the run…')):
                run,pid=submit_plan(root,plan,cohorts,selected,recompute=force,reason=reason)
            st.session_state['submitted']=run
            st.session_state['workspace_started_'+conversation_id]=run
            started=run
            st.success(tx(f'已启动分析，PID={pid}。',f'Analysis started, PID={pid}.'))
        except (OSError,RuntimeError,ValueError) as error:
            from decision.task_identity import DuplicateTask
            if isinstance(error,DuplicateTask):
                started=error.folder.name
                st.session_state['submitted']=started
                st.session_state['workspace_started_'+conversation_id]=started
                st.info(tx('已有相同任务，可直接查看：','Matching run already exists: ')+started)
            else:
                st.error(str(error))
    if started:
        st.info(tx('当前任务：','Current run: ')+started)
        st.button(tx('查看任务进度','View progress'),on_click=navigate_to,args=('任务监控',),key='workspace_progress')
