"""Session-scoped previews and immutable, explicitly reviewed control reports."""
import contextlib
import datetime
import fcntl
import hashlib
import json
from pathlib import Path
import tempfile
import shutil
import pandas as pd
from decision import control_breeding as engine


def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def inputs(root,state,base,args):
    from decision.run_context import catalog,ensure
    from decision.chat_files import resolve_run
    from decision.job_control import inspect_job
    if not args.get('run'):
        chosen=ensure(root,state)
        if not chosen.get('run'):raise ValueError('请从本会话已有运行中选择一个完整预测版本')
        name=chosen['run']
    else:name=args['run']
    rows=catalog(root,state,{'train':'','predictions':[],'traits':[],'models':[]})['runs']
    matches=[r for r in rows if name in (r['name'],r['label'],r['display_name'],*r['aliases'])]
    if len(matches)!=1 or matches[0]['ownership']!='owned':raise ValueError('请选择归属本会话的运行，不读取其他会话结果')
    target=resolve_run(root,matches[0]['name'])
    if inspect_job(target)['active']:raise ValueError('运行还在写入，待预测结束后再生成新版报告')
    selection=target/'selection.json';predpath=target/'results/08_prediction/predictions/predictions_all.tsv'
    if not selection.is_file() or not predpath.is_file():raise ValueError('该运行尚无完整预测结果')
    settings=json.loads(selection.read_text());traits=settings['traits'];engine.family(traits)
    if any(Path(b).name!=b or b in ('.','..') for b in settings['prediction_batches']):raise ValueError('预测批次标识无效')
    p=engine.canonical_predictions(pd.read_csv(predpath,sep='\t',dtype={'offspring_id':str,'female_id':str,'male_id':str,'batch':str}),target,settings)
    policy=args.get('control_policy') or {k:args[k] for k in ('reference','check_names','units','same_scale_confirmed') if k in args}
    policy={'reference':'equal_mean','check_names':[],'yield_margin_percent':0,'top_n':20,'ranking':'yield_first',**policy}
    sources={str(selection):sha(selection),str(predpath):sha(predpath)}
    # Capture the year provenance as well as the prediction bytes.
    for b in settings['prediction_batches']:
        for name in ('phenotype_raw.tsv','upload_audit.json'):
            path=target/'00_input/phenotype'/b/name
            if path.is_file():sources[str(path)]=sha(path)
    if args.get('control_data_id'):
        from decision.data_assets import owned
        row,path=owned(state,base,args['control_data_id'])
        if path is None:raise ValueError('对照版本只有元数据，请选择实测数据表')
        if path.suffix.lower() not in ('.csv','.tsv','.txt'):raise ValueError('请先用run_code读取Excel并输出含year/site/check_name/replicate及三个性状的TSV，再attach_data保存；执行器会在已授权时自动补齐openpyxl')
        sources[str(path)]=sha(path)
        from decision.field_controls import read_table,normalize
        raw=read_table(path);parts=[]
        if 'mean' in raw and 'value' not in raw and 'trait' in raw:
            raw=raw.rename(columns={'mean':'value'})
            if 'record_type' not in raw:raw['record_type']='summary'
        if 'batch' not in raw:raw['batch']=''
        for batch,z in raw.groupby('batch',dropna=False):
            if batch and batch not in settings['prediction_batches']:raise ValueError('对照batch不属于本次预测批次；请明确关联，不按相似名称猜测')
            normalized=normalize(z,[batch] if batch else settings['prediction_batches'],policy.get('same_scale_confirmed') is True,policy.get('units',{}),'matched')
            if 'record_type' in z:
                if 'trait' not in z or 'value' not in z:raise ValueError('带record_type的对照请用trait/value长表，保留n和sd')
                join=['year','site','trait','check_name','offspring_id','block','replicate','source_batch']
                extra=z.copy();extra['source_batch']=extra['batch']
                for k in join:
                    if k not in extra:extra[k]=''
                    extra[k]=extra[k].astype(str)
                if extra.duplicated(join).any():raise ValueError('汇总或重复对照的键重复，请明确重复编号')
                columns=join+['record_type']+[k for k in ('n','sd') if k in extra]
                normalized=normalized.merge(extra[columns],on=join,how='left',validate='many_to_one')
            parts.append(normalized)
        controls=pd.concat(parts,ignore_index=True)
    else:
        path=target/'field_checks.tsv'
        if not path.is_file():raise ValueError('该运行尚未绑定田间对照；请先attach_data保存对照实测表，再传control_data_id，无需重新登记基因型')
        controls=pd.read_csv(path,sep='\t',dtype=str).fillna('');sources[str(path)]=sha(path)
        for name in ('field_checks_settings.json',):
            if (target/name).is_file():sources[str(target/name)]=sha(target/name)
    if 'source' in controls and not controls.source.eq('observed').all():raise ValueError('田间对照必须是实测表型')
    if 'comparison_mode' in controls and not controls.comparison_mode.eq('matched').all():raise ValueError('本联合推荐仅使用同年同地点同密度对照；历史基准请另作探索性报告')
    keys=engine.CELL+['trait','check_name','offspring_id','block','replicate']
    present=[k for k in keys if k in controls]
    if controls.duplicated(present).any():raise ValueError('对照同一材料与重复编号出现重复，请补充replicate/block，不按行号拼接')
    cells=p[engine.CELL].drop_duplicates().sort_values(engine.CELL)
    means,refs=engine.summarize(controls,cells,traits,policy)
    return target,settings,p,controls,means,refs,policy,sources


def preview(root,state,base,args):
    try:target,settings,p,controls,means,refs,policy,sources=inputs(root,state,base,args)
    except (ValueError,OSError,KeyError) as error:return {'needs_information':[str(error)],'executed':False,'analysis_started':False}
    f=engine.family(settings['traits']);draft=[]
    for _,cell in p[engine.CELL].drop_duplicates().iterrows():
        row={**dict(cell),f['PH']:None,f['EH']:None};draft.append(row)
    return {'run':target.name,'executed':False,'analysis_started':False,'control_summary':json.loads(refs.to_json(orient='records')),
            'cultivar_means':json.loads(means.to_json(orient='records')),
            'draft_policy':{**policy,'bounds':draft,'yield_margin_percent':0,'top_n':20},
            'needs_information':['请确认每个田间条件下PH、EH的农艺下限和上限。control_mean_min/max仅是对照均值分布，不能自动作为适宜区间。'],
            'message':'按每个品种先求均值，再对品种等权；同一组对照用于三个性状，不拼接各性状极值。先通过YD门槛与PH/EH区间，默认产量优先排序并标记Pareto前沿；也可显式选择前沿优先。生成前会展示完整规则供确认。'}


def generate(root,state,base,args):
    from decision.request_events import write
    from decision.breeding_reports import remember
    try:
        target,settings,p,controls,means,refs,policy,sources=inputs(root,state,base,args)
        engine.validate_policy(policy,p[engine.CELL].drop_duplicates(),settings['traits'])
    except (ValueError,OSError,KeyError) as error:return {'needs_information':[str(error)],'analysis_started':False,'report_generated':False}
    strategy_path=target/'results/08_prediction/selection/cv_selected_strategy.tsv'
    if strategy_path.is_file():
        strategies=pd.read_csv(strategy_path,sep='\t',dtype={'batch':str});sources[str(strategy_path)]=sha(strategy_path)
    else:
        from decision.ranking import rank_all
        metrics_path=target/'results/08_prediction/evaluation/metrics.tsv'
        if not metrics_path.is_file():return {'needs_information':['缺少冻结的训练CV已选策略及训练评价，不能用测试真值选择模型。']}
        metrics=pd.read_csv(metrics_path,sep='\t',dtype={'batch':str});sources[str(metrics_path)]=sha(metrics_path)
        _,_,strategies,_=rank_all(p,metrics,settings['train_batch'],settings['traits'])
    try:decisions,selected=engine.decide(p,strategies,refs,policy,settings['traits'])
    except ValueError as error:return {'needs_information':[str(error)],'report_generated':False}
    parents=engine.parent_summary(decisions)
    identity={'engine':engine.VERSION,'engine_sha256':sha(Path(engine.__file__)),'service_sha256':sha(Path(__file__)),
              'run':target.name,'policy':policy,'sources':sources,'title':args.get('title','田间对照联合筛选报告')}
    revision=hashlib.sha256(json.dumps(identity,ensure_ascii=False,sort_keys=True).encode()).hexdigest()[:24]
    reports=target/'results/followup/reports';reports.mkdir(parents=True,exist_ok=True);dest=reports/('control_'+revision)
    with (reports/'control-revision.lock').open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if (dest/'receipt.json').is_file():
            verify_artifacts(dest);result={**json.loads((dest/'receipt.json').read_text()),'reused':True}
        else:
            with tempfile.TemporaryDirectory(dir=reports) as temporary:
                out=Path(temporary)/'report';out.mkdir()
                for name,frame in [('control_cultivar_means',means),('control_references',refs),('joint_decisions',decisions),
                                   ('candidate_rankings',decisions[decisions.passed]),('parent_recommendations',parents),
                                   ('selected_predictions',selected),('cv_selected_strategy',strategies),('field_checks',controls)]:
                    frame.to_csv(out/(name+'.tsv'),sep='\t',index=False)
                counts=decisions.groupby(engine.CELL,dropna=False).agg(total=('offspring_id','nunique'),evaluable=('evaluable','sum'),passed=('passed','sum')).reset_index()
                counts['missing_or_invalid']=counts.total-counts.evaluable;counts.to_csv(out/'constraint_counts.tsv',sep='\t',index=False)
                write(out/'confirmed_rule.json',{'policy':policy,'reference_values':json.loads(refs.to_json(orient='records')),
                    'cv_strategy_sha256':sha(out/'cv_selected_strategy.tsv'),'reuse_instruction':'预测与真值验证必须复用此规则和参考值，不用真值重新拟合阈值或选择模型。'})
                write(out/'breeding_revision_sources.json',identity)
                figures=plots(out,settings,decisions,refs,policy)
                render(out,identity,settings,decisions,parents,counts,figures)
                for path,digest in sources.items():
                    if sha(path)!=digest:raise ValueError('生成期间源数据发生变化，已停止发布，原结果保留')
                result={'run':target.name,'revision_id':revision,'title':identity['title'],'report':str((dest/'decision_report.md').relative_to(target)),
                    'status':'generated','created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                    'message':'已按确认的田间对照与PH/EH区间生成独立联合推荐；原预测、原报告保留，未重新训练。',
                    'followup_questions':[],'rule':policy,'candidate_rows':int(decisions.passed.sum()),'unique_candidates':int(decisions[decisions.passed].offspring_id.nunique())}
                write(out/'receipt.json',result);seal(out);out.replace(dest)
    state['run']=target.name;state['report_revision']=result;remember(state,result,base)
    if not any(r.get('revision_id')==revision for r in state.setdefault('report_revisions',[])):state['report_revisions'].append(result)
    return {**result,'run_directory':str(target),'_artifact_path':str(target/result['report'])}


def plots(out,settings,decisions,refs,policy):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    files=[]
    for cell,z in decisions.groupby(engine.CELL):
        z=z[z.passed].head(policy.get('top_n',20))
        if z.empty:continue
        reference=refs.copy()
        for k,v in zip(engine.CELL,cell):reference=reference[reference[k].astype(str)==str(v)]
        fig,axes=plt.subplots(3,1,figsize=(max(8,len(z)*.45),9),sharex=True)
        try:
            for ax,t in zip(axes,settings['traits']):
                color='#246FAD' if t.startswith('YD_') else '#37A383'
                ax.bar(z.offspring_id,z[t],color=color)
                r=reference[reference.trait==t].iloc[0]
                ax.axhline(r.reference_value,color='#D94A4A',linestyle='--',label='Field-check reference')
                if t.startswith(('PH_','EH_')):
                    base=t.split('_')[0];ax.axhspan(float(z.iloc[0][base+'_low']),float(z.iloc[0][base+'_high']),color='#CAE9DC',alpha=.35,label='Reviewed feasible range')
                else:ax.axhline(float(z.iloc[0].yield_threshold),color='#A46A1B',linestyle=':',label='Yield threshold')
                ax.set_ylabel(t+' ('+policy['units'][t]+')');ax.set_ylim(bottom=0);ax.legend(fontsize=8)
            axes[-1].tick_params(axis='x',rotation=60)
            fig.suptitle(' | '.join(map(str,cell))+' | selected predictions vs observed checks')
            fig.tight_layout()
            stem='candidates_'+hashlib.sha256(str(cell).encode()).hexdigest()[:12]
            fig.savefig(out/(stem+'.png'),dpi=200);fig.savefig(out/(stem+'.pdf'));files.append(stem+'.png')
        finally:plt.close(fig)
    return files


def markdown(frame):
    if frame.empty:return '无符合条件的记录。'
    def safe(v):return str(v).replace('|','/').replace('\n',' ')
    return '| '+' | '.join(map(safe,frame.columns))+' |\n|'+'|'.join(['---']*len(frame.columns))+'|\n'+'\n'.join('| '+' | '.join(safe(v) for v in row)+' |' for row in frame.itertuples(index=False,name=None))


def render(out,identity,settings,decisions,parents,counts,figures=()):
    f=engine.family(settings['traits']);policy=identity['policy'];top=policy.get('top_n',20)
    rules=pd.DataFrame(policy['bounds'])
    text='# '+identity['title']+'\n\n'
    text+='数据来源：候选为模型预测，CK为同年同地点同密度田间实测。预测筛选不等同于实测验证，未做显著性检验。\n\n'
    text+='规则：YD达到同一组对照的产量均值×(1+增益门槛)；PH和EH必须同时在确认的闭区间内，区间内偏低优先。过低不合格。联合通过后标记Pareto前沿，按确认的排序方式排序（yield_first为产量优先，pareto_first为前沿优先），之后PH/EH低值与材料ID稳定排序。没有通过时保留零，不自动放宽。\n\n'
    text+='联合通过后排序：'+policy.get('ranking','yield_first')+'。\n\n'
    text+='对照基准：'+policy.get('reference','equal_mean')+'；品种：'+str(policy.get('check_names') or '每个条件全部可用对照')+'；产量增益门槛 '+str(policy.get('yield_margin_percent',0))+'%。equal_mean先按品种求均值，再品种等权，不按重复数加权。\n\n'
    text+='## 已确认的农艺边界\n\n'+markdown(rules)+'\n\n单位：'+str(policy['units'])+'。\n\n'
    text+='## 各地点覆盖与联合通过数\n\n'+markdown(counts)+'\n\n'
    for keys,z in decisions.groupby(engine.CELL):
        feasible=z[z.passed].head(top)
        text+='## '+str(keys)+' 候选\n\n'+markdown(feasible[['offspring_id','female_id','male_id',*settings['traits'],'EH_PH','pareto','candidate_rank']])+'\n\n'
    for file in figures:text+='![同条件联合入选候选与对照]('+file+')\n\n'
    text+='## 母本/父本后代支持\n\n'+markdown(parents)+'\n\n'
    text+='亲本表按每个地点可评价的唯一子代计算通过率，再按地点等权；重复地点不增加独立子代数。缺失地点单列覆盖，少于5个独立子代标记证据有限。这是后代组合的描述性支持，不是亲本自身实测表型，也不是配合力因果估计。\n\n'
    text+='已选策略来自原运行冻结的训练CV；不同性状可以使用原先各自的策略，具体模型见cv_selected_strategy.tsv，不根据测试实测值重新选择。\n\n'
    text+='文件：candidate_rankings.tsv、joint_decisions.tsv、parent_recommendations.tsv、control_cultivar_means.tsv、control_references.tsv、constraint_counts.tsv、confirmed_rule.json、breeding_revision_sources.json。后续比较实测推荐时必须保持confirmed_rule.json及参考值不变，不能改成纯描述统计或重新调阈值。\n'
    (out/'decision_report.md').write_text(text)


def render_controls(st,root,state,target,ident):
    """Concrete user review in the results panel; no model-created approval flag."""
    from decision.data_assets import catalog
    target=Path(target);settings=json.loads((target/'selection.json').read_text())
    try:engine.family(settings['traits'])
    except ValueError:return
    key='ck_'+ident+'_'+target.name+'_'
    with st.expander('田间对照联合筛选（YD提高，PH/EH区间内偏低）',expanded=False):
        st.caption('先读取对照。PH/EH的合理范围由你确认，之后保留固定规则生成新报告，不训练。')
        # The caller may have no session base; run-bound checks remain usable.
        # Resolve the same app-owned conversation base used by upload/data tools.
        base=Path(__import__('os').environ.get('GS_CONVERSATION_DIR','/workspace/home/conversations'))/'chat_v2'
        try:assets=[a for a in catalog(state,base)['assets'] if a.get('relative')]
        except (ValueError,OSError):assets=[]
        choices=['']+[a['data_id'] for a in assets]
        labels={'':'当前运行绑定的田间对照',**{a['data_id']:a['name']+' · '+a['data_id'][:8] for a in assets}}
        data_id=st.selectbox('对照数据版本',choices,format_func=lambda v:labels[v],key=key+'data')
        st.caption('若Excel尚未整理，请在聊天中让智能体读取并保存标准TSV，再选择该数据版本。')
        reference=st.selectbox('对照基准',['equal_mean','single'],format_func=lambda x:'对照品种均值等权' if x=='equal_mean' else '指定一个CK',key=key+'reference')
        ranking=st.selectbox('联合通过后排序方式',['yield_first','pareto_first'],format_func=lambda x:'产量优先，标记Pareto前沿' if x=='yield_first' else 'Pareto前沿优先，再按产量排序',key=key+'ranking')
        names_text=st.text_input('指定对照品种（多个用英文逗号分隔；等权模式留空表示全部）',key=key+'names')
        units={}
        for t in settings['traits']:units[t]=st.text_input(t+'原值单位（与预测值一致）',key=key+t+'unit')
        same=st.checkbox('已核实对照和预测的单位、计算口径及田间条件可比',key=key+'scale')
        args={'run':target.name,'control_data_id':data_id} if data_id else {'run':target.name}
        policy={'reference':reference,'ranking':ranking,'check_names':[n.strip() for n in names_text.split(',') if n.strip()],
                'units':units,'same_scale_confirmed':same}
        if not same:return
        proposal=preview(root,state,base,{**args,'control_policy':policy})
        if 'control_summary' not in proposal:
            st.info('；'.join(proposal.get('needs_information',[])));return
        st.dataframe(pd.DataFrame(proposal['control_summary']),hide_index=True)
        st.caption('control_mean_min/max只反映对照均值分布；初填值供审阅，不是已验证的适宜区间。可改成田间管理要求的上下限。')
        f=engine.family(settings['traits']);bounds=[]
        fingerprint=hashlib.sha256(json.dumps(proposal,sort_keys=True).encode()).hexdigest()[:12]
        with st.form(key+'review_'+fingerprint):
            for n,cell in enumerate(proposal['draft_policy']['bounds']):
                st.markdown('**'+str({k:cell[k] for k in engine.CELL})+'**')
                row={k:cell[k] for k in engine.CELL}
                for base_name in ('PH','EH'):
                    t=f[base_name];z=[r for r in proposal['control_summary'] if r['trait']==t and all(str(r[k])==str(cell[k]) for k in engine.CELL)][0]
                    lo=st.number_input(t+'合理下限',value=float(z['control_mean_min']),key=key+fingerprint+str(n)+t+'low')
                    hi=st.number_input(t+'合理上限',value=float(z['control_mean_max']),key=key+fingerprint+str(n)+t+'high')
                    row[t]=[lo,hi]
                bounds.append(row)
            margin=st.number_input('产量相对对照的最低增益（%）',min_value=0.,value=0.,key=key+'margin')
            reviewed=st.checkbox('确认以上CK选择、单位和PH/EH农艺区间；按这些固定规则生成新版',key=key+fingerprint+'reviewed')
            submitted=st.form_submit_button('确认规则并生成对照联合报告')
        if submitted:
            if not reviewed:st.info('请先审阅并确认具体规则。');return
            result=generate(root,state,base,{**args,'control_policy':{**policy,'bounds':bounds,'yield_margin_percent':margin,'top_n':20}})
            if result.get('report'):
                st.success(result['message'])
                st.download_button('下载田间对照联合报告',(target/result['report']).read_bytes(),file_name='田间对照联合筛选报告.md',key=key+'download')
            else:st.info('；'.join(result.get('needs_information',[])))


def seal(folder):
    from decision.request_events import write
    write(Path(folder)/'artifacts_sha256.json',{str(p.relative_to(folder)):sha(p) for p in sorted(Path(folder).rglob('*')) if p.is_file() and p.name!='artifacts_sha256.json'})


def verify_artifacts(folder):
    folder=Path(folder);manifest=folder/'artifacts_sha256.json'
    if not manifest.is_file():raise ValueError('报告缺少产物校验清单，请从原运行重新生成版本')
    for rel,expected in json.loads(manifest.read_text()).items():
        path=folder/rel
        if path.is_symlink() or not path.resolve().is_relative_to(folder.resolve()) or not path.is_file() or sha(path)!=expected:
            raise ValueError('报告产物校验失败，不能复用或据此做真值验证：'+rel)
