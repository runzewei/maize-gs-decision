"""Capabilities for explicitly unverified chip batches; never infer genomic identity."""
import re


def is_chip(selection):
    return bool(selection and selection.get('analysis_mode') == 'chip')


def coordinate_reference(selection):
    if not selection:return 'v3'
    if not is_chip(selection):return selection.get('reference_version','v3')
    version=selection.get('coordinate_version')
    return version if version in ('v3','v4','v5') and str(selection.get('coordinate_evidence','')).strip() else None


def validate_namespace(value):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,79}', value):
        raise ValueError('芯片来源标识须为1–80位字母、数字、下划线、点或连字符，例如 lab_chip_set_1')


def guard_stages(selection, stages):
    """Marker statistics and GAPIT use input marker coordinates."""
    if is_chip(selection) and not coordinate_reference(selection):
        dependent = set(stages) & {'gene_annotation', 'go_enrichment', 'kegg_enrichment'}
        if dependent:
            raise ValueError('按坐标解释基因需要匹配的参考版本与注释')


def configure_prediction(config, selection, root=None):
    from pipeline.density import configure_density
    configure_density(config,selection)
    if selection and selection.get('model_variants'):
        chosen=selection['model_variants']
        allowed={'G','GE','GXE','RKHS','GD','GP','DOM','FULL'}
        if not isinstance(chosen,list) or not chosen or any(m not in allowed for m in chosen):raise ValueError('请求的预测模型不在已接入策略中')
        if selection.get('weather_mode')=='genotype_only' and set(chosen)&{'GE','GXE','FULL'}:raise ValueError('请求的环境模型需要完整目标天气，不能静默换成无天气模型')
        config['models']=list(dict.fromkeys(chosen))
    if selection and 'models_by_trait' in selection:
        from pipeline.selection import validate_model_matrix
        config['models_by_trait'] = validate_model_matrix(selection, selection['models_by_trait'])
    from pipeline.batch_metadata import configure_weather
    configure_weather(config,selection)
    if is_chip(selection):
        config.update(analysis_mode='chip', reference_status='unverified',
                      marker_namespace=selection['marker_namespace'],
                      coordinate_version=coordinate_reference(selection),coordinate_evidence=selection.get('coordinate_evidence',''),
                      coordinate_status='source_declared' if coordinate_reference(selection) else 'unknown',
                      )
        if not coordinate_reference(selection):config['annotation']={}
    from pipeline.prior_policy import configure_priors
    return configure_priors(config,selection,root=root)
