"""Batch input receipts and explicit weather supplements for registered cohorts."""
import csv
import datetime
import fcntl
import json
import re
import tempfile
from pathlib import Path

from decision.chat_workspace import attachment_index
from decision.uploads import WEATHER_COLUMNS, table_delimiter


def receipt(root, batch, cohort):
    pheno = Path(root)/cohort['phenotype']
    from pipeline.input_audit import read as read_audit
    audit = read_audit(pheno.parent/'upload_audit.json')
    env = Path(root)/'00_input/environment/daily'/batch
    return {
        '基因型计算文件': cohort['genotype'],
        '表型计算文件': cohort['phenotype'],
        '表型来源': '按候选材料生成的元数据' if audit.get('metadata_generated') else '登记的表型或测试集掩码表',
        '天气登记模式': cohort['weather_mode'],
        '天气文件': sorted(p.name for p in env.glob('weather*.csv')),
        '天气原附件': audit.get('weather_source_names', {}),
        '地点': cohort['sites'],
        '已上传独立亲本表': bool(audit.get('parent_map_uploaded')),
        '登记时亲本信息完整': bool(audit.get('pedigree_known')),
        '各地点生育期天气':audit.get('weather_receipts',{}),
        '辅助表型追加记录':audit.get('auxiliary_inputs',[]),
        '输入修订次数':len(audit.get('input_supplements',[])),
    }


def weather(root, batch, cohort, attachments, year):
    from decision.chat_runtime import save_state
    pheno = Path(root)/cohort['phenotype']
    audit_path = pheno.parent/'upload_audit.json'
    env = Path(root)/'00_input/environment/daily'/batch
    with (pheno.parent/'weather-update.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        audit = json.loads(audit_path.read_text())
        if audit.get('sample_year') and str(audit['sample_year']) != year:
            raise ValueError('年份与登记批次不同')
        if audit.get('weather_mode') != 'genotype_only':
            return '该批次已登记天气。请在工作区核对实际文件；本次没有替换。'
        sources = {}
        with tempfile.TemporaryDirectory(dir=env) as directory:
            staged = []
            for site in cohort['sites']:
                matches = [f for f in attachments if re.fullmatch(
                    'weather[_-]'+year+'[_-]'+re.escape(site)+r'\.(csv|tsv)', f['name'], re.I)]
                if len(matches) != 1:
                    raise ValueError(f'{site} 匹配到 {len(matches)} 个文件，需要唯一的 weather_{year}_{site}.csv 或 .tsv')
                item = matches[0]
                path = item['path']
                dest = Path(directory)/f'weather_{batch}_{site}.csv'
                with path.open(encoding='utf-8-sig',newline='') as inp, dest.open('w',newline='') as out:
                    reader = csv.DictReader(inp,delimiter=table_delimiter(path))
                    header = reader.fieldnames or []
                    missing = WEATHER_COLUMNS-set(header)
                    if missing:
                        raise ValueError(f'{site} 缺少天气列 {sorted(missing)}')
                    writer = csv.DictWriter(out,fieldnames=header)
                    writer.writeheader()
                    days=set()
                    for row in reader:
                        day=datetime.datetime.strptime(row['YYYYMMDD'].strip(),'%Y%m%d').date()
                        if day in days:
                            raise ValueError(f'{site} 日期重复 {day}')
                        days.add(day)
                        writer.writerow(row)
                    if not any(str(day.year)==year for day in days):
                        raise ValueError(f'{site} 没有 {year} 年观测')
                sources[site]=item['name']
                staged.append(dest)
            for path in staged:
                target=env/path.name
                if target.exists() and target.read_bytes()!=path.read_bytes():
                    raise ValueError('已有不同的天气文件：'+target.name)
            for path in staged:
                path.replace(env/path.name)
            audit.update(weather_mode='observed',sample_year=int(year),weather_year=int(year),weather_source_names=sources)
            save_state(audit_path,audit)
        return '已补登记实测天气：'+ '、'.join(sources.values())+'。新运行会读取更新后的批次登记。'


def command(root,state,base,q):
    if q in ('确认同量纲','确认同量纲同口径','对照同量纲'):
        pending=state.get('pending_comparison_reference')
        if not pending:raise ValueError('请先指定对照附件')
        q='设置田间对照 '+pending+' 同量纲'
    reference=re.fullmatch(r'设置田间对照\s+(\S+)(?:\s+(同量纲))?',q)
    if reference:
        matches=[(k,v) for k,v in state.get('files',{}).items() if not v.get('derived') and reference[1] in (k,v['name'])]
        if len(matches)!=1:
            choices='；'.join(v['name']+' 附件ID '+k for k,v in matches)
            raise ValueError('同名文件有多份，请复制正确文件的完整附件ID：'+choices if matches else '当前会话找不到此文件，请在工作区核对文件名')
        from decision.field_controls import read_table,normalize
        from decision.chat_runtime import safe_file
        ident,item=matches[0]
        frame=read_table(safe_file(base,item['relative']))
        try:normalize(frame,['reference'],same_scale=bool(reference[2]))
        except ValueError as error:
            if '单位未登记' in str(error):
                state['pending_comparison_reference']=ident
                return '对照文件已读到，部分性状没有单位说明。若确认对照与候选对应性状的单位、计算口径一致，请回复“确认同量纲”；也可在表中补充单位后重新上传。空白性状跳过，有效实测值保留。'
            raise
        state.pop('pending_comparison_reference',None)
        state['comparison_reference']={'file':ident,'same_scale':bool(reference[2])}
        return '已设置本会话田间对照 '+item['name']+' · '+ident[:8]+'，共读取 '+str(len(frame))+' 行；空白性状跳过，报告比较时使用有效实测值。'
    match=re.fullmatch(r'(补登记天气|绑定亲本表|登记田间对照)\s+(\S+)\s+(.+)',q)
    if not match:
        return None
    from decision.dataset_manifest import rows
    from decision.dataset_dialogue import resolve_alias
    from pipeline.selection import inventory
    kind,alias,value=match.groups()
    batch=resolve_alias(root,state,alias)
    tags={r['batch']:r for r in rows(root,state['_session_id'])}
    if batch not in tags:
        raise ValueError('请指定当前会话的批次名')
    files=[r for r in attachment_index(base,state['_session_id'],state) if not r['derived'] and r['available']]
    cohort=inventory(root).get(batch)
    if kind=='补登记天气':
        if not cohort or not re.fullmatch(r'\d{4}',value):
            raise ValueError('格式：补登记天气 已登记批次名 四位年份')
        entries=[]
        for item in files:
            found=re.fullmatch(r'weather[_-]'+value+r'[_-]([A-Za-z0-9_-]+)\.(?:csv|tsv)',item['name'],re.I)
            if found:entries.append({'file':item['id'],'site':found[1],'year':int(value)})
        from decision.batch_supplements import supplement
        result=supplement(root,state,base,{'batch':batch,'kind':'weather','weather':entries})
        return result['message']+'\n'+json.dumps(result,ensure_ascii=False,indent=2)
    layout=None
    if kind=='绑定亲本表':
        parts=value.rsplit(' ',1)
        if len(parts)==2 and parts[1] in ('母父','父母','子母父'):
            value,layout=parts
    matches=[r for r in files if value in (r['id'],r['name'])]
    if len(matches)!=1:
        raise ValueError('请提供唯一文件名或工作区显示的完整附件ID')
    item=matches[0]
    if kind=='登记田间对照':
        from decision.field_controls import read_table,store
        if tags[batch]['dataset_role']=='train':
            raise ValueError('请指定需要与实测对照比较的预测或测试批次')
        record=store(root,read_table(item['path']),[batch])
        state.setdefault('batch_controls',{})[batch]={'id':record['id'],'name':item['name']}
        return '已登记实测对照 '+item['name']+'，供该预测批次的新决策报告比较。'
    if tags[batch]['dataset_role']=='train':
        raise ValueError('此入口用于候选材料的子代与亲本对应表')
    from decision.uploads import read_parent_map,sample_ids
    if layout:
        from decision.pedigree_layout import records,candidates
        from decision.data_preflight import genotype
        import hashlib
        tag=tags[batch]
        geno=next((r for r in files if state['files'][r['id']].get('sha256')==tag['genotype_sha256']),None)
        if not geno:raise ValueError('缺少对应的基因型附件')
        ids=set(genotype(geno['path'])['samples'])
        raw=records(item['path'])
        if layout=='子母父':
            if raw and (raw[0][0].lower() in ('offspring_id','sample_id','id','子代','子代名称','子代id') or
                        len(raw)==len(ids)+1 and raw[0][0] not in ids and set(r[0] for r in raw[1:])==ids and raw[0][1].lower() in ('female','female_id','母本','母本名称')):
                raw=raw[1:]
            if any(len(r)!=3 for r in raw):raise ValueError('请确认文件三列依次为子代、母本、父本')
            children=[r[0] for r in raw]
            if len(children)!=len(ids) or set(children)!=ids:raise ValueError(f'亲本表有{len(children)}行，匹配{len(set(children)&ids)}/{len(ids)}个子代，请核对重复和差异ID')
            mapped=raw
        else:
            if not raw or any(len(r)!=2 for r in raw):raise ValueError('两列亲本格式要求每行恰有两列')
            possibilities={tuple(v) for k,v in candidates(raw).items() if k.startswith('两列') and len(v)==len(ids) and set(v)==ids}
            if len(possibilities)!=1:raise ValueError('无法唯一还原子代ID，请提供三列亲本表')
            mapped=[[child,*(pair if layout=='母父' else reversed(pair))] for child,pair in zip(possibilities.pop(),raw)]
        import io
        output=io.StringIO()
        writer=csv.writer(output,delimiter='\t')
        writer.writerow(['offspring_id','female_id','male_id'])
        writer.writerows(mapped)
        content=output.getvalue().encode()
        digest=hashlib.sha256(content).hexdigest()
        dest=Path(item['path']).parent/(digest+'.pedigree.tsv')
        dest.write_bytes(content)
        derived='pedigree_'+digest
        state['files'][derived]={**state['files'][item['id']],'relative':str(dest.relative_to(base)),'derived':True,'name':'pedigree.tsv','sha256':digest}
        item={**item,'path':dest,'id':derived}
    if cohort:
        mapping=read_parent_map(item['path'],sample_ids(Path(root)/cohort['genotype']))
        with (Path(root)/cohort['phenotype']).open(encoding='utf-8-sig') as stream:
            for row in csv.DictReader(stream,delimiter='\t'):
                if mapping.get(row['offspring_id'])!=(row.get('female_id'),row.get('male_id')):
                    raise ValueError('与已登记表型中的亲本不同或缺失。请用新批次登记更正后的系谱。')
    elif tags[batch].get('phenotype_sha256'):
        raise ValueError('有表型时请在表型中提供 female_id、male_id；独立亲本表用于只有基因型的候选批次。')
    state.setdefault('batch_parents',{})[batch]=item['id']
    return '已核实亲本表与现有登记一致。' if cohort else '已绑定亲本表，登记批次时将逐一核对所有子代 ID。'
