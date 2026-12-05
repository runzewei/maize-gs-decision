"""Live data/model observations for conversation and submission, not canned answers."""
import csv,gzip,json,math
from functools import lru_cache
from pathlib import Path

MODEL_COMPONENTS={'G':['A'],'GE':['A','E'],'GXE':['A','E','AE'],'RKHS':['R'],
                  'GD':['A','L'],'GP':['P'],'DOM':['A','D'],'FULL':['P','E','PE','L','D']}

def models(value):
    if value is None:return None
    if not isinstance(value,list) or not value or any(m not in MODEL_COMPONENTS for m in value):raise ValueError('models须为实际模型策略数组：'+str(list(MODEL_COMPONENTS)))
    return list(dict.fromkeys(value))

def load_config(root):
    path=Path(root)/'pipeline/scripts/08_prediction/config/config.json'
    return json.loads(path.read_text()) if path.is_file() else None

def _stamp(path):
    p=Path(path);s=p.stat();return (str(p),s.st_mtime_ns,s.st_size)

@lru_cache(maxsize=16)
def _markers(stamp):
    from pipeline.prior_policy import marker_key
    path=Path(stamp[0]);op=gzip.open if path.suffix=='.gz' else open;result=set()
    with op(path,'rt') as f:
        for line in f:
            if line.startswith('#'):continue
            row=line.rstrip().split('\t')
            if len(row)>=5 and ',' not in row[4]:result.add(marker_key(':'.join((row[0],row[1],row[3],row[4]))))
    return frozenset(result)

def prior_status(root,config,selection,cohorts):
    from pipeline.prior_policy import prior_permission,prior_resource,marker_key
    permitted,reason=prior_permission(config,selection);resource=prior_resource(config,root)
    result={**resource,'coordinate_compatible':permitted,'coordinate_reason':reason,'eligible':False,
            'configured_reference_version':config.get('prior_reference_version','v3'),
            'reference_version_explicit':bool(config.get('prior_reference_version')),
            'source':'原工作台配置的先验表','knowledge_note':'文献检索库不会自动变成SNP权重；这里读取实际已配置的先验表。'}
    if not permitted or not resource['available']:return result
    names=[selection['train_batch'],*selection.get('prediction_batches',[])]
    try:
        common=None
        for name in names:
            found=_markers(_stamp(Path(root)/cohorts[name]['genotype']))
            common=found if common is None else common&found
        path=Path(resource['file']);op=gzip.open if path.suffix=='.gz' else open;weights={}
        with op(path,'rt',encoding='utf-8-sig',newline='') as f:
            first=f.readline();f.seek(0);reader=csv.DictReader(f,delimiter='\t' if '\t' in first else ',')
            for row in reader:
                if resource['kind']=='prior_weights':marker=row['marker']
                else:
                    pos=float(row['POS'])
                    if not math.isfinite(pos) or not pos.is_integer():raise ValueError('先验POS必须为整数')
                    marker=':'.join((row['CHROM'],str(int(pos)),row['REF'],row['ALT']))
                key=marker_key(marker);weight=float(row['weight']) if resource['kind']=='prior_weights' else float(config.get('prior_variant_weight',2))
                if not math.isfinite(weight) or weight<=0:raise ValueError('先验权重须为有限正数')
                if key in weights and weights[key]!=weight:raise ValueError('同一先验位点有不同权重')
                weights[key]=weight
        common=common or set();matched=common&weights.keys();values={weights.get(k,1.) for k in common}
        if resource['kind']=='prior_weights' and weights.keys()-common:raise ValueError('显式权重表包含非共同SNP，请核对来源；上游窗口SNP表可自动取交集')
        eligible=bool(matched and len(values)>1)
        result.update(common_markers=len(common),matched_markers=len(matched),prior_markers=len(weights),eligible=eligible,
                      reason='先验命中共同位点且形成非均匀权重，可候选运行GP；最终以质控后审计为准' if eligible else '先验未命中共同位点或权重没有差异，不能产生区别于G的GP')
    except (ValueError,OSError,KeyError) as error:result.update(reason=str(error),eligible=False)
    return result

def snapshot(root,state,args=None):
    from decision.chat_registration import without_weather
    from decision.dataset_manifest import rows
    from decision.dataset_dialogue import resolve_alias
    from pipeline.selection import inventory,validate
    from pipeline.density import resolve_auxiliary,validate_mapping
    root=Path(root);args=args or {};tags=rows(root,state.get('_session_id'));allowed={r['batch'] for r in tags}
    cohorts={k:v for k,v in inventory(root).items() if k in allowed}
    trains=[k for k,v in cohorts.items() if v.get('role')=='train'];train=resolve_alias(root,state,args.get('train'))
    if not train and len(trains)==1:train=trains[0]
    if train not in cohorts:return {'registered_batches':list(cohorts),'training_choices':trains,'needs_selection':'请选择当前已登记的训练批次','models':[]}
    predictions=args.get('predictions')
    if predictions is None:predictions=[k for k,v in cohorts.items() if v.get('role')=='predict' and v.get('aligned_train_batch')==train]
    predictions=[resolve_alias(root,state,n) for n in predictions]
    traits=args.get('traits') or state.get('plan',{}).get('traits') or cohorts[train]['traits']
    selection=validate(cohorts,train,predictions,[],require_prediction=False,require_traits=False)
    config=load_config(root)
    if not config:return {'registered_batches':list(cohorts),'models':[],'configuration_error':'预测配置文件未找到'}
    mapping=validate_mapping(args.get('auxiliary_traits',config.get('auxiliary_traits')))
    policy=args.get('auxiliary_policy',config.get('auxiliary_policy','observed_or_imputed'))
    stats={};tables={}
    for name in [train,*predictions]:
        with (root/cohorts[name]['phenotype']).open(encoding='utf-8-sig',newline='') as f:
            reader=csv.DictReader(f,delimiter='\t');headers=reader.fieldnames or [];records=list(reader)
        tables[name]=records
        stats[name]={'samples':len({r['offspring_id'] for r in records}),'phenotype_rows':len(records),'columns':headers,'sites':cohorts[name]['sites'],
                     'weather_mode':cohorts[name].get('weather_mode'),'genotype_origin':cohorts[name].get('genotype_origin','unknown'),
                     'weather_receipts':cohorts[name].get('weather_receipts',{}),'auxiliary_inputs':cohorts[name].get('auxiliary_inputs',[])}
    def number(row,column):
        try:return float(row.get(column,''))
        except (TypeError,ValueError):return float('nan')
    training_issues = {}
    for trait in traits:
        values = [number(row, trait) for row in tables[train]]
        finite = [value for value in values if math.isfinite(value)]
        if trait not in stats[train]['columns']:
            training_issues[trait] = f'{train} 缺少训练目标列 {trait}'
        elif len(finite) < 5:
            training_issues[trait] = f'{train} 的 {trait} 有效训练观测不足 5 条'
        elif max(finite) - min(finite) < 1e-12:
            training_issues[trait] = f'{train} 的 {trait} 有效训练观测无变异'
    evaluation_gaps = {
        name: [trait for trait in traits
               if not any(math.isfinite(number(row, trait)) for row in tables[name])]
        for name in predictions
    }
    weather_gaps = {name: cohorts[name].get('weather_gaps') or cohorts[name]['sites']
                    for name in (train, *predictions) if cohorts[name].get('weather_mode') == 'genotype_only'}
    auxiliary={}
    for trait in traits:
        issue=None
        try:columns=resolve_auxiliary(trait,stats[train]['columns'],mapping)
        except ValueError as error:columns=[];issue=str(error)
        pairs={};observed={};variation={};prediction_coverage={}
        for col in columns:
            values=[number(r,col) for r in tables[train] if math.isfinite(number(r,col))]
            observed[col]=len(values);variation[col]=len(set(values))>1
            pairs[col]=sum(math.isfinite(number(r,col)) and math.isfinite(number(r,trait)) for r in tables[train])
        joint=sum(math.isfinite(number(r,trait)) and all(math.isfinite(number(r,c)) for c in columns) for r in tables[train]) if columns else 0
        for name in predictions:
            prediction_coverage[name]={c:{'observed':sum(math.isfinite(number(r,c)) for r in tables[name]),'total':len(tables[name])} for c in columns}
        imputer=bool(columns and all(observed[c]>=10 and variation[c] for c in columns))
        eligible=bool(columns and all(variation.values()) and (joint>=5 or (imputer and policy != 'observed_only')))
        usable={name:sum(all(math.isfinite(number(r,c)) for c in columns) for r in tables[name]) if columns else 0 for name in predictions}
        missing_prediction = [
            name for name, count in usable.items()
            if columns and (not count or policy == 'estimated') and not (imputer and policy != 'observed_only')
        ]
        if not issue and not columns:
            issue = f'{train} 缺少与 {trait} 同性状的较低密度辅助列'
        elif not issue and not eligible:
            issue = f'{train} 的辅助列 {", ".join(columns)} 缺少有效配对或数值变异'
        elif not issue and missing_prediction:
            issue = f'{", ".join(missing_prediction)} 缺少可用辅助观测 {", ".join(columns)}，当前策略无法填补'
        eligible = eligible and not missing_prediction
        auxiliary[trait]={'columns':columns,'mapping_issue':issue,'training_pairs':pairs,'training_joint_pairs':joint,'training_observed':observed,'variation':variation,
                          'training_imputer_available':imputer,'prediction_coverage':prediction_coverage,'eligible':eligible,
                          'prediction_observed_complete_rows':usable,
                          'policy':policy,'validation':'验证时按预测批次辅助缺失率遮蔽验证辅助值，填补器只拟合训练分区；不会将目标值作为填补输入'}
    weather_excluded = without_weather(args.get('request', ''))
    if weather_excluded:
        selection['weather_mode'] = 'genotype_only'
    environment=selection['weather_mode']!='genotype_only'
    weather_reason = ('用户选择本次不使用天气特征' if weather_excluded else
                      '缺少可用天气：' + '、'.join(name + '/' + ', '.join(sites) for name, sites in weather_gaps.items()))
    prior = prior_status(root,config,selection,cohorts)
    result=[]
    for model,components in MODEL_COMPONENTS.items():
        by_trait={}
        for trait in traits:
            missing=[training_issues[trait]] if trait in training_issues else []
            if any(c in components for c in ('E','AE','PE')) and not environment:
                missing.append(weather_reason)
            if 'P' in components and not prior['eligible']:
                missing.append(prior.get('coordinate_reason') if not prior.get('coordinate_compatible')
                               else prior.get('reason') or '当前配置缺少可用的 SNP 先验资源')
            if 'L' in components and not auxiliary[trait]['eligible']:missing.append(auxiliary[trait]['mapping_issue'] or '该目标没有有效较低密度配对或辅助列无变异；请核对逐列统计')
            by_trait[trait]={'eligible':not missing,'missing':missing}
        eligible=any(t['eligible'] for t in by_trait.values());all_eligible=all(t['eligible'] for t in by_trait.values())
        result.append({'model':model,'components':components,'eligible':eligible,'all_traits_eligible':all_eligible,'partial':eligible and not all_eligible,
                       'by_trait':by_trait,'missing':[] if eligible else sorted({str(v) for t in by_trait.values() for v in t['missing']}),'configured':model in config.get('models',[])})
    return {'registered_batches':stats,'train':train,'predictions':predictions,'traits':traits,'weather_mode':selection['weather_mode'],
            'models':result,'evaluation_gaps':evaluation_gaps,'weather_gaps':weather_gaps,'weather_excluded':weather_excluded,'auxiliary_by_trait':auxiliary,'prior':prior,'backend':config.get('backend'),
            'analysis_conditions':{'genotype_qc_statistics':True,'population_pca':bool(predictions),'phenotype_statistics':True,
                                   'heritability_and_training_gwas':'只使用训练集有效实测表型，依赖软件和样本数由运行前检查',
                                   'genomic_prediction':bool(predictions),'decision_report':bool(predictions)},
            'limits':['eligible为至少一个目标的数据初步满足；partial/by_trait显示不同目标的差异，不代表已经计算。',
                      '天气是逐地点播种至收获窗口，天数可以不同，不要求365天。',
                      '测试/验证高密度目标只用于评价；明确授权的较低密度辅助实测值可用于预测。',
                      '训练有天气、预测无天气时联合预测不使用环境核；可用supplement_batch追加天气或设置历史情景。']}
