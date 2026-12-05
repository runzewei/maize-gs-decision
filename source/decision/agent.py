#!/usr/bin/env python3
"""Self-contained evidence agent for this project's completed analyses."""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import re
import sys
import urllib.request
from urllib.parse import urlparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from pipeline.chip_policy import coordinate_reference
from decision.language import reply_language
EVIDENCE = {
    "metrics": "results/08_prediction/evaluation/metrics.tsv",
    "strategy": "results/08_prediction/selection/cv_selected_strategy.tsv",
    "crosses": "results/08_prediction/selection/best_crosses.tsv",
    "report": "results/09_decision_report/decision_report.md",
    "inputs": "results/.state/input_manifest.json",
    "genes": "results/08_prediction/explanation/gene_annotation/candidate_gene_summary.tsv",
    "go": "results/08_prediction/explanation/gene_annotation/go_enrichment.tsv",
    "kegg": "results/08_prediction/explanation/gene_annotation/kegg_enrichment.tsv",
    "gwas_genes": "results/08_prediction/explanation/gene_annotation/gwas_site_gene_summary.tsv",
    "gwas_go": "results/08_prediction/explanation/gene_annotation/gwas_site_go_enrichment.tsv",
    "gwas_kegg": "results/08_prediction/explanation/gene_annotation/gwas_site_kegg_enrichment.tsv",
    "environment_summary": "results/08_prediction/explanation/environment_shap_by_site.tsv",
}

SITE_ALIASES = {'杨凌': 'YaL', 'yangling': 'YaL'}
TRAIT_ALIASES = {'产量': 'YD', 'yield': 'YD', '株高': 'PH', 'plant height': 'PH',
                 '穗位高': 'EH', 'ear height': 'EH'}


def _requested_site(question: str) -> str | None:
    lower = question.lower()
    alias = next((code for alias, code in SITE_ALIASES.items() if alias in lower), None)
    if alias:
        return alias
    for code in ('PuC','XuY','YaL','YuL','AnY','XiX'):
        if re.search(r'(?<![A-Za-z0-9_])'+code+r'(?![A-Za-z0-9_])', question, re.I):
            return code
    return None


def _number(value: object, default: float = float('nan')) -> float:
    try:
        result = float(value)
        return result if math.isfinite(result) else default
    except (TypeError, ValueError):
        return default


def _environment_rows(root: Path) -> tuple[list[dict[str, str]], list[str]]:
    """Prefer the stage-08 site summary; stream legacy SHAP files when absent."""
    summary = EVIDENCE['environment_summary']
    if (root/summary).is_file():
        return _rows(summary, root), [summary]
    files = sorted((root/'results/08_prediction/explanation').glob('*/*/*_environment_SHAP.tsv'))
    rows: list[dict[str, str]] = []
    for path in files:
        totals: dict[tuple[str, str], list[float]] = {}
        with path.open(encoding='utf-8-sig', newline='') as handle:
            reader = csv.DictReader(handle, delimiter='\t')
            for record in reader:
                site = record.get('site', '')
                for feature, raw in record.items():
                    if feature in {'site', 'offspring_id'}:
                        continue
                    value = _number(raw)
                    if math.isfinite(value):
                        aggregate = totals.setdefault((site, feature), [0.0, 0.0, 0.0])
                        aggregate[0] += abs(value); aggregate[1] += value; aggregate[2] += 1
        for (site, feature), (absolute, signed, count) in totals.items():
            rows.append({'batch': path.name.removesuffix('_environment_SHAP.tsv'),
                         'site': site, 'trait': path.parent.parent.name,
                         'model': path.parent.name, 'feature': feature, 'n': str(int(count)),
                         'mean_absolute_shap': f'{absolute/count:.6g}',
                         'mean_signed_shap': f'{signed/count:.6g}',
                         'stage_basis': 'fraction_of_cumulative_GDD',
                         'source': str(path.relative_to(root))})
    return rows, [str(path.relative_to(root)) for path in files]


def _rows(relative: str, root: Path) -> list[dict[str, str]]:
    path = root / relative
    if not path.is_file():
        return []
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle, delimiter="\t"))


def _table(rows: list[dict[str, str]], columns: list[str], limit: int = 12) -> str:
    if not rows:
        return "暂无对应结果。"
    columns = [column for column in columns if column in rows[0]]
    if not columns:
        return "结果表缺少预期字段，请检查上游输出。"
    def cell(value: object) -> str:
        return str(value if value is not None else "").replace("|", "\\|").replace("\n", " ")
    lines = ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
    lines.extend("| " + " | ".join(cell(row.get(column, "")) for column in columns) + " |" for row in rows[:limit])
    if len(rows) > limit:
        lines.append(f"仅显示前 {limit} 行，共 {len(rows)} 行。")
    return "\n".join(lines)


def _status(root: Path) -> tuple[str, list[str]]:
    directory = root / "results/.state"
    rows = []
    for path in sorted(directory.glob("[0-9]*.json")) if directory.exists() else []:
        record = json.loads(path.read_text(encoding="utf-8"))
        rows.append({"stage": path.stem, "status": record.get("status", "UNKNOWN"), "ended_at": record.get("ended_at", "")})
    if not rows:
        return "尚无运行记录。先执行 `python run.py check`，再执行 `python run.py run`。", []
    return _table(rows, ["stage", "status", "ended_at"], 20), ["results/.state/"]


def _pick(rows: list[dict[str, str]], question: str) -> list[dict[str, str]]:
    requested_site = _requested_site(question)
    if requested_site:
        question += ' ' + requested_site
        if rows and 'site' in rows[0]:
            rows = [row for row in rows if row.get('site') == requested_site]
    lower = question.lower()
    requested_trait = next((prefix for alias, prefix in TRAIT_ALIASES.items() if alias in lower), None)
    if requested_trait:
        if rows and 'trait' in rows[0]:
            rows = [row for row in rows if str(row.get('trait','')).upper().startswith(requested_trait+'_')]
            if '5000' in question or '低密度' in question:
                rows = [row for row in rows if row.get('trait','').endswith('_5000')]
            elif '6500' in question or '高密度' in question:
                rows = [row for row in rows if row.get('trait','').endswith('_6500')]
    explicit_trait = re.search(r'(?<![A-Za-z0-9_])(YD|PH|EH)_(5000|6500)(?![A-Za-z0-9_])', question, re.I)
    if explicit_trait and rows and 'trait' in rows[0]:
        rows = [row for row in rows if row.get('trait','').upper() == explicit_trait.group(0).upper()]
    for batch in sorted({row.get("batch", "") for row in rows} - {""}, key=len, reverse=True):
        if batch in question:
            rows = [row for row in rows if row.get("batch") == batch]
            break
    for trait in sorted({row.get("trait", "") for row in rows} - {""}, key=len, reverse=True):
        if trait.lower() in question.lower():
            rows = [row for row in rows if row.get("trait") == trait]
            break
    for site in sorted({row.get("site", "") for row in rows} - {""}, key=len, reverse=True):
        if site.lower() in question.lower():
            rows = [row for row in rows if row.get("site") == site]
            break
    for model in sorted({row.get("model", "") for row in rows} - {""}, key=len, reverse=True):
        if re.search(r"(?<![A-Za-z0-9_])" + re.escape(model) + r"(?![A-Za-z0-9_])", question, flags=re.I):
            rows = [row for row in rows if row.get("model") == model]
            break
    return rows


def _evidence(question: str, root: Path, intent: str | None = None) -> tuple[str, list[str]]:
    lower = question.lower()
    if any(term in lower for term in ('对照','sd609','陕单','超产','check cultivar','field control')):
        relative='results/09_decision_report/field_control_summary.tsv'
        rows=_pick(_rows(relative,root),question)
        if rows:
            return ('候选为模型预测，对照为田间实测；差值仅供候选筛选，不是显著超产或已验证耐密的证明。\n\n'+
                    _table(rows,['batch','year','site','trait','offspring_id','check_name','prediction','check_mean','check_records','difference','difference_percent'],25)),[relative]
        return '本运行没有匹配的对照比较；请在启动前提交对照表型并核对年份、地点、密度与量纲。',[]
    if intent is None:
        topics = []
        gene_question = any(term in lower for term in ('关键基因','候选基因','基因注释','基因功能','snp到基因','snp→基因','标记','snp','candidate gene','gene annotation'))
        if gene_question:
            topics.append(('gwas_genes', '地点分层 GWAS 显著标记与候选基因') if any(term in lower for term in ('显著','gwas','significant')) else ('genes', '模型解释候选基因'))
        if any(term in lower for term in ('go', '富集', '通路', 'enrich', 'pathway')):
            topics.extend((('go','GO 富集'),('kegg','KEGG 富集')))
        if any(term in lower for term in ('环境','灌溉','施肥','天气','气候','温度','开花','environment','weather','shap','temperature','climate','flowering')):
            topics.append(('environment', '环境因子'))
        if any(term in lower for term in ('模型','策略','选择依据','哪个最好','model','strategy')):
            topics.append(('model', '预测模型与选择策略'))
        if any(term in lower for term in ('推荐','组合','亲本','cross','排序','材料选择','田间试验')):
            topics.append(('crosses', '已测材料排序'))
        if any(term in lower for term in ('准确','评价','性能','pearson','rmse','相关','外部','验证','metric')):
            topics.append(('metrics', '模型评价'))
        if any(term in lower for term in ('机制','说明了什么','如何解释','如何提升','如何验证','如何改进','mechanism','improve')):
            for item in [('model','预测模型与选择策略'),('environment','环境因子'),('go','GO 富集'),('kegg','KEGG 富集')]:
                if item not in topics:
                    topics.append(item)
        if len(topics) == 1:
            intent = topics[0][0]
        if len(topics) > 1:
            sections = []
            sources = []
            for topic, heading in topics:
                section, paths = _evidence(question, root, intent=topic)
                sections.append(f'### {heading}\n{section}')
                sources.extend(paths)
            return '\n\n'.join(sections), list(dict.fromkeys(sources))
    selection_file = root / "selection.json"
    settings = json.loads(selection_file.read_text()) if selection_file.is_file() else {"train_batch": "2023", "prediction_batches": ["2024_v1", "2024_v2"]}
    train_batch = settings["train_batch"]
    reference_version = settings.get('reference_version', 'v3')
    if settings.get('analysis_mode') == 'chip' and not coordinate_reference(settings) and (intent in ('gwas_genes','genes','go','kegg') or
            intent is None and any(term in lower for term in ('gwas','候选基因','富集','gene ontology','kegg','candidate gene'))):
        return ('本运行为芯片标记模式，参考坐标未验证。标记关联检验请查 results/07_gwas/tables/run_manifest_all.tsv 和 associations 目录。当前不能按未知版本坐标解释候选基因或富集。'
                '可查看已完成的标记效应、模型评价、材料排序和环境分析。'), ['selection.json']
    if intent is None and any(term in lower for term in ("状态", "进度", "status", "运行到", "完成到", "失败")):
        return _status(root)
    if intent == 'crosses' or (intent is None and any(term in lower for term in ("推荐", "组合", "亲本", "cross", "排序")) and not any(term in lower for term in ("环境", "灌溉", "施肥", "environment", "weather"))):
        relative = EVIDENCE["crosses"]
        rows = _pick(_rows(relative, root), question)
        if not rows:
            return "尚无匹配的推荐组合。请确认 08 预测阶段完成，并检查筛选批次或地点。", [relative] if (root / relative).exists() else []
        rows.sort(key=lambda row: (row.get("batch", ""), row.get("site", ""), float(row.get("rank") or 1e9)))
        answer = f"以下仅为已有子代基因型的排序；策略由 {train_batch} 训练批次验证选择。\n\n"
        answer += _table(rows, ["batch", "site", "trait", "offspring_id", "female_id", "male_id", "model", "prediction", "rank", "cv_score"])
        return answer, [relative, EVIDENCE["strategy"]]
    if intent == 'environment' or (intent is None and any(term in lower for term in ("环境", "灌溉", "施肥", "增加温", "增加水", "environment", "weather"))):
        all_rows, sources = _environment_rows(root)
        if not all_rows:
            return ("当前运行尚无环境因子解释结果，不能据此提出增施、灌溉或调温的定量建议。"
                    "待环境 SHAP 和独立田间试验结果齐备后，可先提出待验证的管理假设。"), []
        rows = _pick(all_rows, question)
        if _requested_site(question) and not rows:
            return '当前运行没有所问地点、性状对应的环境 SHAP 结果，不能借用其他地点或性状的排序。', sources
        if not rows:
            return '当前运行没有所问批次、性状或模型对应的环境 SHAP 结果。', sources
        if rows[0].get('source'):
            sources = list(dict.fromkeys(row['source'] for row in rows))
        strategy = _pick(_rows(EVIDENCE['strategy'], root), question)
        chosen = {(r.get('batch'), r.get('site'),r.get('trait',settings.get('selection_trait'))): r.get('model') for r in strategy}
        selection_trait = settings.get('selection_trait')
        for row in rows:
            if not any(key[2]==row.get('trait') for key in chosen):
                row['strategy_selected'] = 'not applicable to this trait'
            else:
                row['strategy_selected'] = 'yes' if chosen.get((row.get('batch'), row.get('site'),row.get('trait'))) == row.get('model') else 'no'
        selected_rows = [row for row in rows if row['strategy_selected'] == 'yes']
        note = ('以下按批次、地点、性状、模型分别列示平均绝对环境 SHAP；不同模型的值不能混合排序。'
                'strategy_selected 表示该批次与地点的交叉验证所选模型；若所选模型不含环境项，表内其他模型仅作探索。'
                'S1–S5 是累计生长度日（GDD）的五等分窗口，并非实测开花期。'
                'SHAP 只描述给定基因型的模型敏感度，不代表升温、灌溉的因果效应；'
                '管理建议须以地点实测生育期和独立田间干预检验。\n\n')
        ranked = sorted(selected_rows or rows, key=lambda row: (
            row.get('batch',''), row.get('site',''), row.get('trait',''), row.get('model',''),
            -_number(row.get('mean_absolute_shap'), 0)))
        groups: dict[tuple[str,str,str,str], int] = {}
        shown = []
        for row in ranked:
            key = tuple(row.get(k, '') for k in ('batch','site','trait','model'))
            groups[key] = groups.get(key, 0) + 1
            if groups[key] <= 5:
                shown.append(row)
        return note + _table(shown, ['batch','site','trait','model','strategy_selected','feature','n',
                                     'mean_absolute_shap','mean_signed_shap','stage_basis',
                                     'stage_gdd_start','stage_gdd_end'], 25), sources + ([EVIDENCE['strategy']] if strategy else [])
    if intent == 'model' or (intent is None and any(term in lower for term in ("模型", "策略", "选择依据", "哪个最好", "model", "strategy"))):
        relative = EVIDENCE["strategy"]
        rows = _pick(_rows(relative, root), question)
        if not rows:
            return "尚无策略选择结果。请确认 08 预测阶段已完成。", [relative] if (root / relative).exists() else []
        status_relative = 'results/08_prediction/models/training_status.tsv'
        trained = [row for row in _rows(status_relative, root) if row.get('job') == f'full_{train_batch}' and row.get('status') == 'trained']
        note = (f"策略仅根据 {train_batch} 训练批次、各目标性状分别计算 的共同评价集各地点 Pearson 平均值选择；"
                f"外部预测由 full_{train_batch} 保存的模型生成。各批次/地点最终使用的模型如下：\n\n")
        answer = note + _table(rows, ["batch", "site", "trait", "model", "backend", "cv_mean_site_pearson", "rule"])
        if trained:
            answer += '\n\n已训练的全量模型：\n\n' + _table(trained, ['job','trait','model','backend','status'], 20)
        return answer, [relative] + ([status_relative] if trained else [])
    if intent == 'metrics' or (intent is None and any(term in lower for term in ("准确", "评价", "性能", "pearson", "rmse", "相关", "外部", "验证", "metric"))):
        relative = EVIDENCE["metrics"]
        rows = _pick(_rows(relative, root), question)
        site = _requested_site(question) or 'pooled'
        rows = [row for row in rows if row.get("evaluation_set") == "common" and row.get("site") == site]
        if not rows:
            return "暂无可比较的评价结果。请检查 08 阶段输出及筛选条件。", [relative] if (root / relative).exists() else []
        grouped = {}
        for row in rows:
            key = tuple(row.get(name,'') for name in ('batch','site','trait','model','backend'))
            grouped.setdefault(key, []).append(row)
        summaries = []
        for key, items in grouped.items():
            item = dict(zip(('batch','site','trait','model','backend'),key))
            item['evaluation_type'] = 'training CV' if key[0] == train_batch else 'prediction batch observed subset'
            item['repeats'] = len(items)
            for metric in ('pearson','rmse','n','top20_recall','bottom20_recall'):
                values = [_number(r.get(metric)) for r in items]
                values = [v for v in values if math.isfinite(v)]
                item[metric] = f'{sum(values)/len(values):.4g}' if values else ''
            summaries.append(item)
        summaries.sort(key=lambda r: (r['batch'],r['trait'],-_number(r['pearson'],-1)))
        return ("共同评价集按批次、地点、性状、模型汇总；训练批次交叉验证与预测批次有实测值子集的评价分开解释。"
                "bottom20_recall 检验预测最差 20% 与真实最差 20% 的重合率；预测前 20% 以外的材料不等于全部表现差。\n\n"
                + _table(summaries, ['batch','site','trait','model','backend','evaluation_type','repeats','n','pearson','rmse','top20_recall','bottom20_recall'], 25)), [relative]
    if intent == 'gwas_genes':
        relative = EVIDENCE['gwas_genes']
        rows = _pick(_rows(relative, root), question)
        if not rows:
            return ('当前运行没有所问地点和性状的显著 GWAS SNP→基因结果。'
                    '请确认 07 GWAS 和 08 的 09_annotate_genes.py 已完成；未达 Bonferroni 阈值时不得把模型高效应 SNP 称为显著位点。'), [relative] if (root/relative).exists() else []
        rows.sort(key=lambda row: _number(row.get('min_p_value'), 1))
        return ('以下来自逐地点、逐性状的 GWAS 实测表型检验；阈值为 Bonferroni P ≤ 0.05/本次测试 SNP 数。'
                '±10 kb 映射只提供附近候选基因，不证明基因的因果作用。\n\n'
                + _table(rows, ['batch','site','trait','gwas_model','best_marker','min_p_value',
                                'bonferroni_p','gene_id','gene_name','significant_snp_count'], 15)), [relative]
    if intent == 'go' or (intent is None and any(term in lower for term in ("go富集", "go 富集", "gene ontology", "go enrichment"))):
        if _requested_site(question):
            relative = EVIDENCE['gwas_go']
            rows = _pick(_rows(relative, root), question)
            if not rows:
                return ('所问地点与性状没有可报告的 GWAS 基因 GO 富集条目。可能没有显著 SNP、可映射基因或达到最小命中数的条目；不能用全局模型富集替代。'), [relative] if (root/relative).exists() else []
            rows.sort(key=lambda row: _number(row.get('fdr_bh'), 1))
            return ('逐地点、逐性状的 GWAS 显著 SNP 邻近基因富集。背景为同一 GWAS 实际测试 SNP 可映射的基因；'
                    '仅 FDR ≤ 0.05 的条目称显著，其他条目为探索性结果。\n\n'
                    + _table(rows, ['batch','site','trait','gwas_model','term_id','term_name','foreground_hits',
                                    'fold_enrichment','p_value','fdr_bh','genes'], 15)), [relative]
        relative = EVIDENCE["go"]
        rows = _pick(_rows(relative, root), question)
        if not rows:
            return "尚无 GO 富集结果。请确认 08 解释后的 SNP→基因注释步骤完成，并检查 GENE2GO 文件。", [relative] if (root / relative).exists() else []
        def score(row):
            try: return float(row.get("fdr_bh") or 1)
            except ValueError: return 1.0
        rows.sort(key=score)
        note = "GO 富集使用对应模型实际保留 SNP 可映射到的基因作为背景。P 分量来自先验加权，不能作为独立于先验的验证。当前富集表没有地点分层，不能称为杨凌特有结果；仅 FDR 达阈值可称显著。\n\n"
        return note + _table(rows, ["trait","model","component","term","term_name","foreground_hits","fold_enrichment","p_value","fdr_bh","genes"], 15), [relative]
    if intent == 'kegg' or (intent is None and any(term in lower for term in ("kegg", "通路富集", "pathway enrichment"))):
        if _requested_site(question):
            relative = EVIDENCE['gwas_kegg']
            rows = _pick(_rows(relative, root), question)
            if not rows:
                return ('所问地点与性状没有可报告的 GWAS 基因 KEGG 富集条目。可能没有显著 SNP、可映射基因或达到最小命中数的条目；不能用全局模型富集替代。'), [relative] if (root/relative).exists() else []
            rows.sort(key=lambda row: _number(row.get('fdr_bh'), 1))
            return ('逐地点、逐性状的 GWAS 显著 SNP 邻近基因富集。背景为同一 GWAS 实际测试 SNP 可映射的基因；'
                    '仅 FDR ≤ 0.05 的条目称显著，其他条目为探索性结果。\n\n'
                    + _table(rows, ['batch','site','trait','gwas_model','term_id','term_name','foreground_hits',
                                    'fold_enrichment','p_value','fdr_bh','genes'], 15)), [relative]
        relative = EVIDENCE["kegg"]
        rows = _pick(_rows(relative, root), question)
        if not rows:
            return "尚无 KEGG 富集结果。请确认 08 解释后的 SNP→基因注释步骤完成，并检查 GENE2KEGG 文件。", [relative] if (root / relative).exists() else []
        def score(row):
            try: return float(row.get("fdr_bh") or 1)
            except ValueError: return 1.0
        rows.sort(key=score)
        note = "KEGG 富集使用对应模型实际保留 SNP 可映射到的基因作为背景。P 分量来自先验加权，不能作为独立于先验的验证。当前富集表没有地点分层，不能称为杨凌特有结果；仅 FDR 达阈值可称显著。\n\n"
        return note + _table(rows, ["trait","model","component","term","term_name","foreground_hits","fold_enrichment","p_value","fdr_bh","genes"], 15), [relative]
    if intent == 'genes' or (intent is None and any(term in lower for term in ("关键基因", "候选基因", "基因注释", "snp到基因", "snp→基因", "gene annotation", "candidate gene"))):
        enriched = "results/08_prediction/explanation/gene_annotation/candidate_gene_reference.tsv"
        relative = enriched if (root / enriched).is_file() else EVIDENCE["genes"]
        rows = _pick(_rows(relative, root), question)
        if not rows:
            return f"尚无模型解释 SNP 对应的候选基因。请确认 09_annotate_genes.py 已运行并配置 B73 {reference_version} GFF3。", [relative] if (root / relative).exists() else []
        def score(row):
            try: return -float(row.get("max_abs_effect") or 0)
            except ValueError: return 0.0
        rows.sort(key=lambda row: (score(row), -(int(float(row.get("top_snp_count") or 0)))))
        note = "这些基因由模型高效应 SNP 按 GFF3 ±10 kb 窗口回贴得到，是模型解释候选，不等同于显著 GWAS 位点或因果基因；当前表没有地点分层，不能称为杨凌特有候选。P 分量（GP/FULL）受先验权重影响。\n\n"
        return note + _table(rows, ["trait","model","component","gene_id","gene_name",
                                    f"refgen_{reference_version}_chromosome",f"refgen_{reference_version}_start_bp",f"refgen_{reference_version}_end_bp",
                                    "best_marker","max_abs_effect","biomart_gene_id","biomart_gene_name",
                                    "biomart_description","biomart_gene_type","biomart_assembly",
                                    "biomart_match_status"], 15), [relative]
    report = root / EVIDENCE["report"]
    if report.is_file():
        sections = re.split(r"(?=^## )", report.read_text(encoding="utf-8"), flags=re.M)
        words = [word.lower() for word in re.findall(r"[A-Za-z][A-Za-z0-9_]*|[\u4e00-\u9fff]{2,}", question)]
        scored = sorted(((sum(word in section.lower() for word in words), section) for section in sections), key=lambda item: item[0], reverse=True)
        if scored and scored[0][0]:
            return scored[0][1][:3500], [EVIDENCE["report"]]
    return ("可询问运行状态、训练批次验证或预测批次外部评价、模型策略、推荐组合。"
            "答案只使用本项目 `results/` 中已生成的证据；当前没有支持该问题的结果时会说明缺失。"), []


def _provider_request(messages: list[dict], config: dict | None = None, timeout: int = 120, *, tools=None, structured=False, tool_choice=None):
    config = config or {}
    base = str(config.get("base_url") or os.getenv("GS_LLM_API_BASE") or "").strip()
    key = str(config.get("api_key") or os.getenv("GS_LLM_API_KEY") or "").strip()
    model = str(config.get("model") or os.getenv("GS_LLM_MODEL") or "").strip()
    if not all((base, key, model)):
        return None
    parsed = urlparse(base)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError("Base URL 必须是完整的 http(s) 地址")
    temperature = float(config.get("temperature", 0))
    if not 0 <= temperature <= 2:
        raise ValueError("Temperature 必须在 0–2 之间")
    endpoint = base.rstrip("/")
    if not endpoint.endswith("/chat/completions"):
        endpoint += "/chat/completions"
    payload = {
        "model": model,
        "temperature": temperature,
        "messages": messages,
    }
    from decision.model_transport_settings import settings
    output_limit=settings(config)['model_max_output_tokens']
    if output_limit:payload['max_tokens']=output_limit
    if tools:
        payload.update(tools=tools,tool_choice=tool_choice or 'auto')
    request = urllib.request.Request(endpoint, data=json.dumps(payload, ensure_ascii=False).encode(), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.load(response)
    choice=result['choices'][0];message=choice['message']
    if structured:return {**message,'finish_reason':choice.get('finish_reason'),**({'_usage':result['usage']} if isinstance(result.get('usage'),dict) else {})}
    content=message.get('content')
    if content is None:return None
    if isinstance(content,list):return '\n'.join(c.get('text','') for c in content if isinstance(c,dict) and c.get('type')=='text')
    return str(content)


def _chat_request(messages: list[dict], config: dict | None = None, timeout: int | None = None, *, tools=None, structured=False, tool_choice=None):
    import time
    from decision.request_budget import timeout as bounded_timeout
    from decision.request_events import emit
    from decision.model_transport_settings import settings
    limits=settings(config)
    requested=limits['model_timeout_seconds'] if timeout is None else timeout
    limit=bounded_timeout(requested)
    started=time.monotonic();call_id=__import__('uuid').uuid4().hex
    emit('model','请求大模型',state='running',call_id=call_id,entrypoints=['decision/agent.py:_provider_request'],model=str((config or {}).get('model') or os.getenv('GS_LLM_MODEL','')),timeout_seconds=round(limit,2),configured_timeout_seconds=requested,output_token_limit=limits['model_max_output_tokens'] or 'provider_default')
    try:
        from decision.chat_diagnostics import temporary_dns
        attempt_timeout = limit
        for attempt in range(3):
            try:
                result = _provider_request(messages,config,attempt_timeout,tools=tools,structured=structured,tool_choice=tool_choice)
                break
            except OSError as error:
                delay = 0.25 * (2 ** attempt)
                if not temporary_dns(error) or attempt == 2 or time.monotonic()-started+delay+0.1 >= limit:
                    raise
                emit('model','域名解析暂时失败，重试当前接口请求',state='running',call_id=call_id,attempt=attempt+2)
                time.sleep(delay)
                left = limit - (time.monotonic() - started)
                if left <= 0.1:
                    raise
                attempt_timeout = bounded_timeout(left)
    except Exception as error:
        emit('model','模型接口请求结束',state='failed',call_id=call_id,elapsed_seconds=round(time.monotonic()-started,2),error_type=type(error).__name__,http_status=getattr(error,'code',None))
        raise
    emit('model','模型接口已返回',state='finished',call_id=call_id,elapsed_seconds=round(time.monotonic()-started,2),finish_reason=result.get('finish_reason') if isinstance(result,dict) else None)
    return result


def test_llm_connection(config: dict) -> str:
    if not all(config.get(name) for name in ("base_url", "api_key", "model")):
        raise ValueError("请填写 Base URL、Model 和 API Key")
    reply = _chat_request([{"role": "user", "content": "请只回复：连接成功"}], config, timeout=20)
    if not reply:
        raise ValueError("API 返回空内容")
    return reply[:120]


def _llm_synthesis(question: str, evidence: str, sources: list[str], config: dict | None = None, context: str = '') -> str | None:
    language = reply_language(question, (config or {}).get('language', 'zh'))
    return _chat_request([
            {"role": "system", "content": ("You are a maize genomic selection research assistant. Answer in English. " if language == 'en' else "你是玉米耐密基因组选择科研助手。用中文回答。") + "只根据给出的本地证据回答。缺少证据时说未提供该层级的结果，并说明已有层级；不要把批次、地点、性状、模型混合成同一个结论。不得将内部验证与外部评价混同，不得编造新的组合或性能数字。模型高效应 SNP 不是显著 GWAS 位点；GO/KEGG 富集只有达到报告中的 FDR 阈值才能称显著；环境 SHAP 不是因果效应。S1–S5 是累计 GDD 五等分窗口，不是实测开花期。地点未分层的候选基因和富集不能说成该地点特有。对机制和管理建议分别标明证据、假说、验证步骤。"},
            {"role": "user", "content": f"上一轮用户问题（仅用于理解追问，不作为证据）：{context}\n本轮问题：{question}\n\n本地证据：\n{evidence[:16000]}\n\n来源文件：{', '.join(sources)}"},
        ], config)


def ask(question: str, use_llm: bool = False, root: Path | None = None, llm_config: dict | None = None, history: list[dict] | None = None) -> dict[str, object]:
    previous = next((str(item.get('content', ''))[:500] for item in reversed(history or []) if item.get('role') == 'user'), '')
    follow_up = bool(previous and (len(question.strip()) < 24 or any(word in question.lower() for word in ('这个', '这些', '它', '上述', '那', 'why', 'what about'))))
    retrieval_question = f'{previous}\n{question}' if follow_up else question
    evidence, sources = _evidence(retrieval_question.strip(), root or ROOT)
    selection_file = (root or ROOT) / 'selection.json'
    if selection_file.is_file():
        settings = json.loads(selection_file.read_text(encoding='utf-8'))
        if settings.get('weather_mode')=='genotype_only':
            evidence='本次为纯基因型预测，不使用天气；不能给出环境SHAP、未来气候响应或地点特异的气候结论。\n\n'+evidence
            sources=list(dict.fromkeys(['selection.json',*sources]))
        elif any(row.get('weather_mode')=='historical_scenario' for row in settings.get('weather_metadata',{}).values()):
            evidence='本次含历史天气情景，结果是在历史环境假设下的条件预测，不是未来天气预报。\n'+json.dumps(settings['weather_metadata'],ensure_ascii=False)+'\n\n'+evidence
            sources=list(dict.fromkeys(['selection.json',*sources]))
        if settings.get('analysis_mode') == 'chip':
            coordinate=coordinate_reference(settings)
            coordinate_note=(f'按来源声明的B73 {coordinate} 坐标解释位置结果，尚未逐位独立验证；来源：'+settings.get('coordinate_evidence','')
                             if coordinate else '参考坐标未确认，未执行GWAS、候选基因或GO/KEGG富集。')
            evidence = ('本次保留原始标记编码，未声明参考正链锚定；GP/FULL是否训练以本运行training_status.tsv为准。'+coordinate_note+
                        '。标记效应不是因果证据。亲本推导基因型不是实测子代，材料划分验证不代表未见亲本验证。\n'
                        '基因型来源：'+json.dumps(settings.get('genotype_origins',{}), ensure_ascii=False)+'\n\n'+evidence)
            sources = list(dict.fromkeys(['selection.json', *sources]))
    dictionary = (root or ROOT) / 'trait_dictionary.json'
    if dictionary.is_file():
        definitions = json.loads(dictionary.read_text(encoding='utf-8')).get('traits', [])
        evidence += '\n\n本次性状定义（不得推断未登记的单位，株高/穗位高不默认越高或越低越好）：\n'+json.dumps(definitions, ensure_ascii=False)
        sources = list(dict.fromkeys([*sources, 'trait_dictionary.json']))
    language = reply_language(question, (llm_config or {}).get('language', 'zh'))
    answer = evidence
    llm_used = False
    if use_llm and sources:
        try:
            generated = _llm_synthesis(question, evidence, sources, llm_config, previous if follow_up else '')
            if generated:
                answer = generated
                llm_used = True
        except Exception as error:
            answer = evidence + (f"\n\nRemote model unavailable; showing local evidence: {type(error).__name__}." if language == 'en' else f"\n\n远程模型不可用，已返回本地证据：{type(error).__name__}。")
    if language == 'en' and answer == evidence or (language == 'en' and answer.startswith(evidence)):
        replacements = {
            '暂无对应结果。': 'No matching results yet.',
            '尚无运行记录。先执行 `python run.py check`，再执行 `python run.py run`。': 'No run records yet. First run `python run.py check`, then `python run.py run`.',
            '尚无匹配的推荐组合。请确认 08 预测阶段完成，并检查筛选批次或地点。': 'No matching recommendations. Check that prediction stage 08 completed and review the selected batch or site.',
            '以下仅为已有子代基因型的排序；策略由 ': 'These rankings cover genotyped offspring only; the strategy was chosen using validation in training batch ',
            ' 训练批次验证选择。': '.',
            '当前运行尚无环境因子解释结果，不能据此提出增施、灌溉或调温的定量建议。待环境 SHAP 和独立田间试验结果齐备后，可先提出待验证的管理假设。': 'No environmental explanation results are available. Quantitative fertilization, irrigation or temperature changes cannot be recommended without SHAP evidence and independent field trials.',
            '环境 SHAP 仅描述模型敏感度，无法确定增加某因子会提高产量或耐密性；实施建议需结合生育期、地点实测、可控因素和独立田间干预验证。': 'Environmental SHAP describes model sensitivity, not the causal effect of changing a factor. Management proposals need independent field validation.',
            '已有基因型材料排序：': 'Ranking of genotyped material:',
            '尚无策略选择结果。请确认 08 预测阶段已完成。': 'No selected strategy yet. Check that prediction stage 08 completed.',
            '策略仅根据 ': 'The strategy was selected using ',
            ' 训练批次共同评价集的各地点 Pearson 平均值选择：': ' training-batch mean Pearson correlation across sites in the common evaluation set:',
            '暂无可比较的评价结果。请检查 08 阶段输出及筛选条件。': 'No comparable evaluation results. Check stage 08 and filters.',
            '共同评价集、pooled 指标如下；训练批次内部验证与预测批次外部评价需分别解释。': 'The following metrics use the pooled common evaluation set. Interpret training validation separately from prediction-batch external evaluation.',
            'bottom20_recall 检验预测最差 20% 与真实最差 20% 的重合率；预测前 20% 以外的材料不等于全部表现差。': 'bottom20_recall measures overlap of the predicted and observed worst 20%; samples outside the top 20% are not all poor performers.',
            '尚无 GO 富集结果。请确认 08 解释后的 SNP→基因注释步骤完成，并检查 GENE2GO 文件。': 'No GO enrichment results. Check SNP-to-gene annotation and the GENE2GO file.',
            '尚无 KEGG 富集结果。请确认 08 解释后的 SNP→基因注释步骤完成，并检查 GENE2KEGG 文件。': 'No KEGG enrichment results. Check SNP-to-gene annotation and the GENE2KEGG file.',
            'GO 富集使用对应模型实际保留 SNP 可映射到的基因作为背景。P 分量来自先验加权，不能作为独立于先验的验证。': 'GO enrichment uses genes mapped from SNPs retained by the model as its background. The P component uses prior weights and is not independent validation.',
            'KEGG 富集使用对应模型实际保留 SNP 可映射到的基因作为背景。P 分量来自先验加权，不能作为独立于先验的验证。': 'KEGG enrichment uses genes mapped from SNPs retained by the model as its background. The P component uses prior weights and is not independent validation.',
            '这些基因由模型高效应 SNP 按 GFF3 ±10 kb 窗口回贴得到，是模型解释候选，不等同于 GWAS 因果基因。P 分量（GP/FULL）受先验权重影响。': 'These genes are model-interpretation candidates mapped from high-effect SNPs within a ±10 kb GFF3 window, not proven GWAS causal genes. The GP/FULL P component uses prior weights.',
            '当前富集表没有地点分层，不能称为杨凌特有结果；仅 FDR 达阈值可称显著。': 'The enrichment table is not site-stratified, so these are not Yangling-specific results; only terms passing the FDR threshold are significant.',
            '这些基因由模型高效应 SNP 按 GFF3 ±10 kb 窗口回贴得到，是模型解释候选，不等同于显著 GWAS 位点或因果基因；当前表没有地点分层，不能称为杨凌特有候选。': 'These are model-interpretation candidates mapped from high-effect SNPs within a ±10 kb GFF3 window, not significant GWAS loci or causal genes; the table is not site-stratified.',
            '可询问运行状态、训练批次验证或预测批次外部评价、模型策略、推荐组合。答案只使用本项目 `results/` 中已生成的证据；当前没有支持该问题的结果时会说明缺失。': 'Ask about run status, training validation, external evaluation, selected strategy or recommended genotyped offspring. Answers use generated evidence in `results/` only.',
        }
        for chinese, english in replacements.items():
            answer = answer.replace(chinese, english)
        answer = re.sub(r'仅显示前 (\d+) 行，共 (\d+) 行。', r'Showing first \1 of \2 rows.', answer)
    return {"answer": answer, "sources": sources, "mode": "llm_with_local_evidence" if llm_used else "local_evidence"}


def main() -> int:
    parser = argparse.ArgumentParser(description="玉米耐密基因组选择证据智能体")
    parser.add_argument("question", nargs="*", help="问题；不传则进入交互模式")
    parser.add_argument("--llm", action="store_true", help="显式调用环境变量配置的 OpenAI 兼容模型")
    parser.add_argument("--run-id", help="使用 runs/ 中指定的选择运行结果")
    args = parser.parse_args()
    root = ROOT / "runs" / args.run_id if args.run_id else ROOT
    if args.run_id and not (root / "selection.json").is_file():
        parser.error(f"运行不存在: {args.run_id}")
    if args.question:
        result = ask(" ".join(args.question), args.llm, root)
        print(result["answer"])
        if result["sources"]:
            print("\n来源：" + "，".join(result["sources"]))
        return 0
    print("玉米耐密基因组选择证据智能体。输入问题，输入 exit 退出。")
    for line in sys.stdin:
        question = line.strip()
        if question.lower() in {"exit", "quit", "退出"}:
            break
        if question:
            result = ask(question, args.llm, root)
            print(result["answer"])
            if result["sources"]:
                print("来源：" + "，".join(result["sources"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
