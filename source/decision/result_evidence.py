"""Question-directed discovery and bounded observations of one verified run.

A file's existence, a readable table, a matching site and a significant finding
are separate facts. Model-wide explanations never become site-specific GWAS.
"""
import csv,io,json,re,math
from collections import Counter
from pathlib import Path

TABLES={
 'candidate_gene_reference.tsv':'model_genes','candidate_gene_summary.tsv':'model_genes',
 'top_snp_gene_annotation.tsv':'model_snp_genes','go_enrichment.tsv':'model_go','kegg_enrichment.tsv':'model_kegg',
 'gwas_site_gene_summary.tsv':'gwas_genes','gwas_site_snp_gene_annotation.tsv':'gwas_snp_genes',
 'gwas_site_go_enrichment.tsv':'gwas_go','gwas_site_kegg_enrichment.tsv':'gwas_kegg',
 'annotation_status.json':'annotation_status','top_additive_snp_effects.tsv':'model_effects',
 'environment_shap_by_site.tsv':'environment','cv_selected_strategy.tsv':'strategy',
 'location_supported_hits.tsv':'gwas_hits','metrics.tsv':'metrics'}
KINDS=('model_genes','model_snp_genes','model_go','model_kegg','gwas_genes','gwas_snp_genes','gwas_go','gwas_kegg','annotation_status')

def relevant(question):return bool(re.search(r'关键.{0,3}基因|候选基因|基因.{0,4}(?:注释|功能)|富集|通路|模型解释|SHAP|pathway|enrich|candidate gene',str(question),re.I))

def category(name):
    p=Path(name);stem=p.name.lower()
    if stem in TABLES:return TABLES[stem]
    if re.search(r'go[_ -]enrichment',stem):return 'model_go_plot' if p.suffix.lower() in ('.png','.pdf','.svg') else 'model_go'
    if re.search(r'kegg[_ -]enrichment',stem):return 'model_kegg_plot' if p.suffix.lower() in ('.png','.pdf','.svg') else 'model_kegg'
    if 'gene_annotation' in p.parts:return 'annotation_other'
    if 'explanation' in p.parts:return 'explanation_other'
    return 'other'

def filters(question):
    from decision.agent import _requested_site
    site=_requested_site(str(question));explicit=re.findall(r'(?<![A-Za-z0-9_])(?:YD|PH|EH)_\d+(?![A-Za-z0-9_])',str(question),re.I)
    traits=list(dict.fromkeys(t.upper() for t in explicit))
    if not traits:
        for alias,prefix in (('产量','YD'),('yield','YD'),('株高','PH'),('穗位','EH')):
            if alias in str(question).lower() and prefix not in traits:traits.append(prefix)
    return {'site':site,'traits':traits}

def inventory(target,*,query='',prefix='',offset=0,limit=100,kind=None,_index=None):
    from decision.chat_files import file_index
    index=file_index(target) if _index is None else _index;counts=Counter(category(n) for n in index)
    tokens=re.findall(r'[a-zA-Z][a-zA-Z0-9_]+',str(query).lower())
    focus=relevant(query)
    def score(n):
        c=category(n)
        return (150 if c in KINDS else 75 if c.endswith('_plot') else 40 if c in ('environment','strategy','gwas_hits') else 0)+sum(5 for t in tokens if t in n.lower())
    names=[n for n in index if n.startswith(prefix) and (not kind or category(n)==kind)]
    # Topic search is semantic; arbitrary filename searches remain literal.
    if query and not focus:names=[n for n in names if str(query).lower() in n.lower()]
    names.sort(key=lambda n:(-score(n),n))
    limit=min(1000,max(1,int(limit)));offset=max(0,int(offset))
    page=names[offset:offset+limit]
    return {'files':[{'path':n,'category':category(n),'bytes':index[n].stat().st_size,
             'readable_table':index[n].suffix.lower() in ('.csv','.tsv'),'plot_only':index[n].suffix.lower() in ('.pdf','.png','.svg')} for n in page],
            'total':len(names),'result_file_count':len(index),'category_counts':dict(counts),
            'next_offset':offset+len(page),'more':offset+len(page)<len(names),
            'note':'目录覆盖当前所选运行；存在图片不等于已读出图中数值。未读、空表、条件无匹配和上游跳过分别报告。'}

def observe_table(target,name,question,limit=12,_index=None):
    from decision.chat_files import file_index
    path=(file_index(target) if _index is None else _index)[name];wanted=filters(question);kind=category(name)
    with path.open(encoding='utf-8-sig',newline='') as handle:
        first=handle.readline();handle.seek(0);reader=csv.DictReader(handle,delimiter='\t' if '\t' in first else ',');columns=reader.fieldnames or []
    criteria={}
    if wanted['site'] and 'site' in columns:criteria['site']=wanted['site']
    # Only a single exact trait is delegated to the general query tool. Prefix
    # or multiple-trait selection is handled below against actual rows.
    # Gather a bounded per-group sample so one model cannot hide every other one.
    groups={};scanned=matched=significant=0;scan_truncated=False;groups_capped=False
    sort=next((c for c in ('fdr_bh','min_p_value','p_value','max_abs_effect','abs_effect') if c in columns),None)
    descending=sort in ('max_abs_effect','abs_effect')
    def key(row):
        try:v=float(row.get(sort,''))
        except (ValueError,TypeError):v=float('nan')
        return (-v if descending else v) if math.isfinite(v) else float('inf')
    with path.open(encoding='utf-8-sig',newline='') as handle:
        reader=csv.DictReader(handle,delimiter='\t' if '\t' in first else ',')
        for row in reader:
            scanned+=1
            if scanned>1000000:scan_truncated=True;break
            if any(str(row.get(k,'')).lower()!=str(v).lower() for k,v in criteria.items()):continue
            trait=str(row.get('trait','')).upper()
            if 'trait' in columns and wanted['traits'] and not any(trait==t or trait.startswith(t+'_') for t in wanted['traits']):continue
            matched+=1
            try:
                fdr=float(row.get('fdr_bh','nan'))
                if math.isfinite(fdr) and 0<=fdr<=.05:significant+=1
            except (TypeError,ValueError):pass
            group=tuple(row.get(c,'') for c in ('batch','site','trait','gwas_model','model','component') if c in columns)
            if group not in groups:
                if len(groups)>=160:groups_capped=True;continue
                groups[group]={'keys':dict(zip([c for c in ('batch','site','trait','gwas_model','model','component') if c in columns],group)),'matched_rows':0,'rows':[]}
            g=groups[group];g['matched_rows']+=1;g['rows'].append(row)
            g['rows'].sort(key=key);del g['rows'][max(1,min(30,limit)):]
    entries=list(groups.values());selected=[]
    # Round-robin ranked rows across every available model/component.
    for i in range(limit):
        for g in entries:
            if i<len(g['rows']) and len(selected)<limit:selected.append(g['rows'][i])
        if len(selected)>=limit:break
    return {'file':name,'category':kind,'columns':columns,'rows':selected,'filters':{**criteria,'traits':wanted['traits']},
        'matched_rows':matched,'scanned_rows':min(scanned,1000000),'scan_truncated':scan_truncated,
        'groups':[{'keys':g['keys'],'matched_rows':g['matched_rows']} for g in entries],
        'group_limit_reached':groups_capped,'significant_rows_fdr_0_05':significant if 'fdr_bh' in columns else None,'truncated':scan_truncated or matched>len(selected),
        'state':'scan_limit' if scan_truncated and not matched else 'empty_table' if scanned==0 else 'no_matching_rows' if matched==0 else 'available',
        'scope':'site_specific' if 'site' in columns else 'model_wide_not_site_specific' if kind.startswith('model_') else 'not_site_stratified',
        'significance':'仅具有有限且达到阈值的fdr_bh可称显著；空值/未调整P不能冒充FDR。模型效应候选不等于GWAS显著或因果基因；P分量受先验影响。'}

def inspect(target,question,*,rows_per_file=12,budget=26000):
    from decision.chat_files import file_index,read_result
    index=file_index(target);catalog=inventory(target,query=question,limit=1000,_index=index)
    selected=[{'path':n,'category':category(n)} for n in index if category(n) in (*KINDS,'environment','gwas_hits','strategy') and Path(n).suffix.lower() in ('.json','.tsv','.csv')]
    # Enriched references supersede duplicate bare summaries only for previews.
    if any(Path(r['path']).name=='candidate_gene_reference.tsv' for r in selected):selected=[r for r in selected if Path(r['path']).name!='candidate_gene_summary.tsv']
    if any(r['category']=='model_genes' for r in selected):selected=[r for r in selected if r['category']!='model_snp_genes']
    if any(r['category']=='gwas_genes' for r in selected):selected=[r for r in selected if r['category']!='gwas_snp_genes']
    selected.sort(key=lambda r:({'annotation_status':0,'gwas_genes':1,'model_genes':2,'gwas_go':3,'model_go':4,'gwas_kegg':5,'model_kegg':6,'strategy':7,'environment':8,'gwas_hits':9}.get(r['category'],10),r['path']))
    reads=[];pending=[];used=0
    for item in selected:
        name=item['path']
        if used>=budget or len(reads)>=16:pending.append(name);continue
        try:
            if Path(name).suffix.lower()=='.json':
                view=read_result(target,name,limit=6000);record={'file':name,'category':item['category'],'state':'read','text':view['text'],'truncated':view['truncated']}
            else:record=observe_table(target,name,question,limit=rows_per_file,_index=index)
            encoded=json.dumps(record,ensure_ascii=False)
            if len(encoded)>max(2000,budget-used) and 'rows' in record:
                while record['rows'] and len(json.dumps(record,ensure_ascii=False))>max(2000,budget-used):record['rows'].pop();record['truncated']=True
                if not record['rows'] and record['matched_rows']:record['state']='preview_budget';pending.append(name)
            reads.append(record);used+=len(json.dumps(record,ensure_ascii=False))
        except (OSError,ValueError,csv.Error,UnicodeError) as error:reads.append({'file':name,'category':item['category'],'state':'unreadable','error':str(error)[:600]})
    counts=catalog['category_counts'];plots=sum(v for k,v in counts.items() if k.endswith('_plot'))
    return {'question':question,'requested_scope':filters(question),'result_file_count':len(index),
        'category_counts':counts,'annotation_files_present':sum(v for k,v in counts.items() if k in KINDS),
        'enrichment_plot_files':plots,'read_files':reads,'pending_files':pending,
        'availability':'numeric_tables_found' if any(Path(r['path']).suffix.lower() in ('.csv','.tsv') for r in selected) else 'annotation_status_only' if selected else 'plots_only' if plots else 'not_found_in_selected_run',
        'scope_note':'只读已选运行。YaL无匹配的GWAS条目不表示全局模型注释/富集不存在；全局模型结果单独标注。未读取/预算不足不能说无结果。已有富集表与图片无需为解读重训、改SNP坐标或重新下载参考。'}

def render_local(result):
    """Deterministic fallback keeps evidence available if the model call fails."""
    parts=['已读取当前运行的基因与通路结果；以下区分地点GWAS与全局模型解释。']
    for item in result['read_files']:
        parts+=['\n**'+item['file']+'**']
        if item.get('rows'):
            columns=[k for k in ('site','trait','model','component','gwas_model','gene_id','gene_name','term_id','term','term_name','fdr_bh','min_p_value','max_abs_effect') if k in item.get('columns',[])]
            if not columns:columns=item['columns'][:8]
            parts+=['| '+' | '.join(columns)+' |','| '+' | '.join('---' for _ in columns)+' |']
            parts+=['| '+' | '.join(str(row.get(k,'')).replace('|','\\|').replace('\n',' ') for k in columns)+' |' for row in item['rows']]
            parts+=['范围：'+item['scope']+'；匹配 '+str(item['matched_rows'])+' 行'+('，展示部分。' if item['truncated'] else '。')]
        elif item.get('text'):parts.append(item['text'])
        else:parts.append('读取状态：'+item['state'])
    if result['enrichment_plot_files'] and not result['read_files']:parts.append('发现富集图文件，但尚无可读取数值表；不能从图片存在推断具体通路或FDR。')
    parts.append(result['scope_note']);return '\n'.join(parts)


def grounded_answer(answer,result):
    """Reject a demonstrably false global absence claim, not a site-specific null."""
    if not isinstance(result,dict) or not isinstance(answer,str):return answer
    available=bool(result.get('enrichment_plot_files') or any(r.get('matched_rows',0)>0 for r in result.get('read_files',[]) if r.get('category') in KINDS))
    if not available:return answer
    contradicted=re.search(r'(?:现成|本次|现有|当前|系统|流水线|流程)[^。；;\n]{0,28}(?:没有|尚未|未)(?:接入|做|产出|生成|包含|支持)[^。；;\n]{0,18}(?:基因注释|SNP.{0,5}基因|GO|KEGG|富集)|(?:产出|结果)[^。；;\n]{0,10}没有任何[^。；;\n]{0,12}(?:基因ID|GO|KEGG)',answer,re.I)
    if contradicted:
        # A qualified absence for a site, trait or subgroup can be true.
        clause=contradicted.group(0)
        if re.search(r'YaL|地点|该性状|所问性状|这组|此模型',clause,re.I):return answer
        return render_local(result)+'\n\n已按实际读取产物纠正“流程未接入/没有任何结果”的表述。具体地点无匹配与全局模型已有结果分别见上表。'
    return answer
