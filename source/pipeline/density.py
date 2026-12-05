"""Explicit target/auxiliary trait roles, independent of particular densities."""
from pipeline.trait_schema import split_trait, valid_trait

POLICIES = ('observed_or_imputed', 'observed_only', 'estimated')

def validate_mapping(mapping):
    if mapping is None:return {}
    if not isinstance(mapping,dict):raise ValueError('auxiliary_traits须为目标列名到辅助列名数组的对象')
    result={}
    for target,columns in mapping.items():
        if not valid_trait(target) or not isinstance(columns,list) or not columns or any(not isinstance(c,str) or not valid_trait(c) for c in columns):
            raise ValueError('辅助映射须为有效性状列名与非空数组')
        base,density=split_trait(target)
        for column in columns:
            other,level=split_trait(column)
            if column==target or base!=other or density is None or level is None or level>=density:
                raise ValueError('密度辅助列须为同一性状的较低密度，不能包含预测目标自身：'+target+' <- '+str(columns))
        result[target]=list(dict.fromkeys(columns))
    return result

def resolve_auxiliary(target,columns,mapping=None):
    mapping=validate_mapping(mapping)
    if target in mapping:return mapping[target]
    base,density=split_trait(target)
    if density is None:return []
    candidates=sorted((c for c in columns if split_trait(c)[0]==base and split_trait(c)[1] is not None and split_trait(c)[1]<density),key=lambda c:split_trait(c)[1])
    if len(candidates)>1:
        raise ValueError(target+'有多个较低密度候选'+str(candidates)+'；请指定使用其中一个或多个辅助列')
    return candidates

def configure_density(config,selection):
    selection=selection or {}
    config['auxiliary_traits']=validate_mapping(selection.get('auxiliary_traits',config.get('auxiliary_traits',{})))
    policy=selection.get('auxiliary_policy',config.get('auxiliary_policy','observed_or_imputed'))
    if policy not in POLICIES:raise ValueError('auxiliary_policy允许 '+str(POLICIES))
    config['auxiliary_policy']=policy
    return config
