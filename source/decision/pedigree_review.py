"""Deterministic scoped pedigree audit and versioned report-only revisions."""
import csv
from collections import Counter,defaultdict
import contextlib
import datetime
import fcntl
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile

UNKNOWN={'','NA','N/A','NAN','NONE','NULL','UNKNOWN','UNRECORDED','.'}


def digest(path):
    value=hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):value.update(block)
    return value.hexdigest()


def known(value):return str(value).strip().upper() not in UNKNOWN


def table(path):
    from decision.phenotype_io import table_reader
    with table_reader(path) as (headers,records,info):
        if len(headers)!=len(set(headers)):raise ValueError('亲本表存在重复列名')
        rows=[]
        for number,row in enumerate(records,1):
            if number>200000:raise ValueError('亲本核对单表上限20万行，请明确批次范围')
            if None in row:raise ValueError('表格记录列数与表头不同')
            rows.append({k:'' if v is None else str(v) for k,v in row.items()})
    return list(headers),rows


def attachment(state,base,reference):
    from decision.chat_runtime import safe_file
    matches=[(k,v) for k,v in state.get('files',{}).items() if not v.get('derived') and reference in (k,v.get('name'))]
    if len(matches)!=1:raise ValueError('亲本附件引用有歧义，请使用当前会话唯一附件ID')
    key,item=matches[0];path=safe_file(base,item['relative'])
    if item.get('sha256') and digest(path)!=item['sha256']:raise ValueError('附件内容与上传记录不同，请重新核对文件来源')
    return key,path


def cohort(root,state,name):
    from decision.dataset_dialogue import resolve_alias
    from decision.dataset_manifest import rows
    from pipeline.selection import inventory
    batch=resolve_alias(root,state,name)
    if batch not in {row['batch'] for row in rows(root,state.get('_session_id'))}:raise ValueError('批次不属于当前会话')
    selected=inventory(root).get(batch)
    if not selected:raise ValueError('批次尚未登记')
    return batch,selected


def audit(root,state,base,args):
    from decision.data_preflight import genotype
    from decision.request_events import write
    root=Path(root);base=Path(base)
    key,path=attachment(state,base,args['file'])
    batch,selected=cohort(root,state,args['batch'])
    selected_run=args.get('run') or state.get('run')
    if selected_run:
        from decision.chat_files import resolve_run
        run_folder=resolve_run(root,selected_run)
        run_settings=json.loads((run_folder/'selection.json').read_text())
        if batch not in run_settings.get('prediction_batches',[]):raise ValueError('亲本批次不属于指定运行的预测材料')
        selected_run=run_folder.name
        if args.get('run'):state['run']=selected_run
    genotype_path=root/selected['genotype']
    info=genotype(genotype_path)
    headers,records=table(path)
    if not {'offspring_id','female_id','male_id'}<=set(headers):raise ValueError('亲本表需要offspring_id、female_id、male_id列，不猜测列用途')
    pairs=defaultdict(set);counts=Counter();blank=[];whitespace=[];missing_parents=[]
    for number,row in enumerate(records,2):
        child=row.get('offspring_id','');female=row.get('female_id','');male=row.get('male_id','')
        if not known(child):blank.append(number);continue
        if any(value!=value.strip() for value in (child,female,male)):whitespace.append(number)
        counts[child]+=1;pairs[child].add((female,male))
        if not known(female) or not known(male):missing_parents.append(child)
    left=set(info['samples']);right=set(pairs)
    conflicts={child:[list(pair) for pair in sorted(values)] for child,values in pairs.items() if len(values)>1}
    mapping={child:list(next(iter(values))) for child,values in pairs.items() if len(values)==1}
    identity={'run':selected_run,'batch':batch,'attachment_id':key,'file_sha256':digest(path),'genotype_sha256':digest(genotype_path)}
    audit_id=hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()[:24]
    report={'schema':1,'audit_id':audit_id,**identity,'created_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'genotype_samples':len(left),'pedigree_rows':len(records),'pedigree_samples':len(right),'matched':len(left&right),
            'missing_from_pedigree':sorted(left-right),'extra_in_pedigree':sorted(right-left),
            'missing_from_pedigree_count':len(left-right),'extra_in_pedigree_count':len(right-left),
            'conflicting_offspring':conflicts,'conflicting_offspring_count':len(conflicts),
            'identical_duplicate_rows':sum(count-1 for child,count in counts.items() if len(pairs[child])==1),
            'blank_child_rows':blank,'whitespace_rows':whitespace,'blank_parent_count':len(set(missing_parents)),
            'genotype_duplicate_ids':info.get('duplicate_ids',{}),'mapping':mapping,
            'matching_rule':'原始ID精确匹配；相同子代和亲本组合的重复行只作为同一关系，不重复统计。'}
    report['audit_passed']=left==right and not any((conflicts,blank,whitespace,missing_parents,info.get('duplicate_ids'),info.get('blank_ids'),info.get('whitespace_ids')))
    target=base/state['_session_id']/'audits'/('pedigree_'+audit_id+'.json')
    if not target.resolve().is_relative_to((base/state['_session_id']).resolve()):raise ValueError('核对报告输出路径越界')
    write(target,report)
    receipt={k:v for k,v in report.items() if k not in ('mapping','conflicting_offspring','missing_from_pedigree','extra_in_pedigree')}
    receipt.update(artifact=str(target.relative_to(base)),_artifact_path=str(target),message='亲本与基因型ID核对通过，可据此修订报告。' if report['audit_passed'] else '亲本核对存在实际差异；原始数据和报告保留，详见核对文件。')
    if not report['audit_passed']:receipt['needs_information']=['请核对亲本表差异：缺失子代 '+str(len(left-right))+'，多余子代 '+str(len(right-left))+'，亲本冲突 '+str(len(conflicts))+'，空亲本 '+str(len(set(missing_parents)))+'；完整ID在核对报告中。']
    state.setdefault('pedigree_audits',{})[audit_id]=receipt
    return receipt


def overlay_table(source,destination,batch,mapping,require_batch=True):
    """Preserve every value/row, adding only a verified identity annotation."""
    headers,rows=table(source)
    if 'offspring_id' not in headers:raise ValueError('待补充身份的结果表缺少offspring_id')
    if require_batch and 'batch' not in headers:raise ValueError('预测结果缺少批次列，不能猜测所属材料')
    for column in ('female_id','male_id'):
        if column not in headers:headers.append(column)
    touched=set();conflicts=[]
    for row in rows:
        if require_batch and row.get('batch')!=batch:continue
        child=row['offspring_id']
        if child not in mapping:raise ValueError('结果中有亲本表未覆盖的子代：'+child)
        pair=mapping[child]
        for column,value in zip(('female_id','male_id'),pair):
            if known(row.get(column,'')) and row[column]!=value:conflicts.append({'offspring_id':child,'column':column,'existing':row[column],'proposed':value})
            row[column]=value
        touched.add(child)
    if conflicts:raise ValueError('发现已有亲本与附件冲突，未覆盖；请明确核实更正。示例：'+json.dumps(conflicts[:5],ensure_ascii=False))
    destination.parent.mkdir(parents=True,exist_ok=True)
    with destination.open('w',encoding='utf8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=headers,delimiter='\t');writer.writeheader();writer.writerows(rows)
    return len(touched)


def revise(root,state,base,args):
    from decision.request_events import write,emit
    from decision.chat_files import resolve_run
    from decision.job_control import inspect_job
    from decision.chat_names import safe_name
    root=Path(root);base=Path(base);audit_id=args['audit_id']
    if not re.fullmatch('[0-9a-f]{24}',audit_id):raise ValueError('亲本核对编号无效')
    receipt=state.get('pedigree_audits',{}).get(audit_id)
    if not isinstance(receipt,dict):raise ValueError('缺少本会话的亲本核对回执，请先调用audit_pedigree')
    source=(base/receipt['artifact']).resolve()
    if not source.is_relative_to((base/state['_session_id']).resolve()):raise ValueError('核对回执路径越界')
    report=json.loads(source.read_text())
    if not report.get('audit_passed'):return {'needs_information':['亲本核对尚未通过，未生成或替换任何决策报告。']}
    batch,selected=cohort(root,state,report['batch'])
    _,pedigree=attachment(state,base,report['attachment_id'])
    if digest(pedigree)!=report['file_sha256'] or digest(root/selected['genotype'])!=report['genotype_sha256']:
        raise ValueError('核对后的输入已经变化，请重新核对亲本关系')
    target=resolve_run(root,report.get('run') or state.get('run',''))
    state['run']=target.name
    if inspect_job(target)['active']:return {'needs_information':['原分析仍在运行，请等其完成后修订报告，避免读取尚未写完的结果。']}
    settings=json.loads((target/'selection.json').read_text())
    if batch not in settings['prediction_batches']:raise ValueError('亲本核对批次不是当前运行的预测批次')
    frozen=target/'00_input/genotype/offspring_common'/batch/'genotype.vcf.gz'
    if not frozen.is_file() or digest(frozen)!=report['genotype_sha256']:raise ValueError('当前登记与原运行的基因型快照不同，不能将亲本关系直接套入旧结果')
    required=['results/08_prediction/predictions/predictions_all.tsv','results/08_prediction/evaluation/metrics.tsv',
              'results/08_prediction/selection/cv_selected_strategy.tsv','results/08_prediction/selection/best_crosses.tsv']
    for relative in required:
        if not (target/relative).is_file():raise ValueError('缺少原预测结果：'+relative)
    signatures={relative:digest(target/relative) for relative in required}
    title=safe_name(args.get('title') or '育种决策报告_亲本核对修订')
    signature=hashlib.sha256(json.dumps([audit_id,signatures,title,'report-review-v3814', {f:digest(Path(__file__).parent/f) for f in ('breeding_objectives.py','ranking.py','report.py','parent_evidence.py')}],sort_keys=True).encode()).hexdigest()
    revision_id=signature[:24]
    reports=target/'results/followup/reports'
    destination=reports/revision_id
    if not destination.resolve().is_relative_to(target.resolve()):raise ValueError('报告版本输出路径越界')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with (destination.parent/'report-revision.lock').open('a+') as guard:
        fcntl.flock(guard,fcntl.LOCK_EX)
        existing=[p for p in reports.iterdir() if p.is_dir() and not p.is_symlink() and (p/'receipt.json').is_file() and json.loads((p/'receipt.json').read_text()).get('revision_id')==revision_id]
        if existing:destination=existing[0]
        else:
            stamp=datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d_%H-%M-%S')
            destination=reports/(title+'_'+stamp)
            count=2
            while destination.exists():
                destination=reports/(title+'_'+stamp+'_第'+str(count)+'版');count+=1
        if (destination/'receipt.json').is_file():
            result=json.loads((destination/'receipt.json').read_text())
            state['report_revision']=result
            return {**result,'reused':True,'_artifact_path':str(target/result['report'])}
        with tempfile.TemporaryDirectory(dir=destination.parent) as temporary:
            work=Path(temporary)/'work';work.mkdir()
            for name in ('selection.json','config.json','trait_dictionary.json','field_checks.tsv','field_checks_settings.json'):
                if (target/name).is_file():shutil.copy2(target/name,work/name)
            for relative in required:
                path=work/relative;path.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target/relative,path)
            status='results/08_prediction/selection/trait_result_status.tsv'
            if (target/status).is_file():shutil.copy2(target/status,work/status)
            for material in settings['prediction_batches']:
                original=target/'00_input/phenotype'/material
                staged=work/'00_input/phenotype'/material;staged.mkdir(parents=True,exist_ok=True)
                for name in ('phenotype_raw.tsv','upload_audit.json'):
                    if (original/name).is_file():shutil.copy2(original/name,staged/name)
            mapping=report['mapping']
            for relative in (required[0],required[3]):overlay_table(target/relative,work/relative,batch,mapping)
            raw=work/'00_input/phenotype'/batch/'phenotype_raw.tsv'
            if raw.is_file():overlay_table(raw,raw,batch,mapping,require_batch=False)
            audit_path=raw.with_name('upload_audit.json')
            metadata=json.loads(audit_path.read_text()) if audit_path.is_file() else {}
            metadata.update(pedigree_known=True,report_annotation_only=True,pedigree_audit_id=audit_id)
            write(audit_path,metadata)
            write(work/'selection.json',{**settings,'report_reuse_strategy':True})
            # Invoke the existing report code only; no pipeline training stage is dispatched.
            from decision.report import main as generate_report
            emit('script','执行原报告生成脚本',state='running',call_id='report-'+revision_id,entrypoints=['decision/report.py:main','decision/parent_evidence.py:generate'])
            with contextlib.redirect_stdout(__import__('io').StringIO()):generate_report(work)
            produced=work/'results/09_decision_report'
            text=(produced/'decision_report.md').read_text()
            prefix='# '+title+'\n\n本版本根据核实的亲本关系补充身份与描述性统计，复用原预测值和已选模型。\n\n'
            prefix+='- 预测批次：'+batch+'\n- 基因型唯一样本：'+str(report['genotype_samples'])+'\n- 亲本表唯一子代：'+str(report['pedigree_samples'])+'\n- 匹配子代：'+str(report['matched'])+'\n- 原始报告与模型输出均保留。\n\n---\n\n'
            (produced/'decision_report.md').write_text(prefix+text)
            shutil.copy2(source,produced/'pedigree_audit.json')
            shutil.copy2(work/required[3],produced/'candidate_rankings.tsv')
            write(produced/'source_manifest.json',{'source_run':target.name,'source_files':required,'annotation_file':'pedigree_audit.json','annotated_rankings':'candidate_rankings.tsv'})
            write(produced/'revision_sources.json',{'source_run':target.name,'audit':report,'source_files':signatures,
                  'generation_scripts':['decision/report.py','decision/parent_evidence.py'],'annotation_only':True})
            # A concurrent source edit invalidates this revision before publication.
            if any(digest(target/relative)!=sha for relative,sha in signatures.items()):raise ValueError('生成期间原预测结果发生变化，请重新读取后再生成报告')
            relative=str((destination/'decision_report.md').relative_to(target))
            result={'run':target.name,'revision_id':revision_id,'report':relative,'title':title,
                    'audit_id':audit_id,'matched':report['matched'],'status':'generated','message':'亲本核对修订报告已生成，原报告和预测数值保留；未重新训练模型。'}
            write(produced/'receipt.json',result)
            produced.replace(destination)
            emit('script','原报告脚本执行完成',state='finished',call_id='report-'+revision_id,entrypoints=['decision/report.py:main','decision/parent_evidence.py:generate'],artifact=relative)
    state['report_revision']=result
    state.setdefault('report_revisions',[]).append(result)
    return {**result,'_artifact_path':str(target/relative)}
