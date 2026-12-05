"""Resolve requested analyses to their required, ordered pipeline stages."""
from __future__ import annotations

STAGE_ORDER = (
    '01_genotype_qc', '02_genotype_statistics', '03_population_pca',
    '04_phenotype_qc', '05_environment_qc', '06_heritability',
    '07_gwas', '08_prediction', '09_decision_report',
)
ANALYSES = {
    'genotype_qc': ('01_genotype_qc',),
    'genotype_statistics': ('02_genotype_statistics',),
    'population_structure': ('03_population_pca',),
    'phenotype_qc': ('04_phenotype_qc',),
    'environment_qc': ('05_environment_qc',),
    'heritability': ('06_heritability',),
    'gwas': ('07_gwas',),
    'prediction': ('08_prediction', '09_decision_report'),
    'decision_report': ('09_decision_report',),
}
REQUIRES = {
    '02_genotype_statistics': ('01_genotype_qc',),
    '03_population_pca': ('01_genotype_qc',),
    '06_heritability': ('01_genotype_qc', '04_phenotype_qc'),
    '07_gwas': ('01_genotype_qc', '04_phenotype_qc'),
    '08_prediction': ('01_genotype_qc', '04_phenotype_qc', '05_environment_qc'),
    '09_decision_report': ('08_prediction',),
}


def resolve_analyses(analyses: list[str]) -> list[str]:
    if not analyses or len(set(analyses)) != len(analyses):
        raise ValueError('请选择至少一项不重复的分析')
    unknown = set(analyses) - set(ANALYSES)
    if unknown:
        raise ValueError(f'未知分析功能: {sorted(unknown)}')
    return resolve_stages(list(dict.fromkeys(stage for analysis in analyses for stage in ANALYSES[analysis])))


def resolve_stages(stages: list[str]) -> list[str]:
    if not stages or len(set(stages)) != len(stages) or set(stages) - set(STAGE_ORDER):
        raise ValueError('阶段列表为空、重复或包含未知阶段')
    required = set()

    def include(stage: str) -> None:
        if stage in required:
            return
        required.add(stage)
        for parent in REQUIRES.get(stage, ()):
            include(parent)

    for stage in stages:
        include(stage)
    return [stage for stage in STAGE_ORDER if stage in required]
