#!/usr/bin/env python3
"""Create an evidence-linked decision summary from completed prediction outputs."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

if str(Path(__file__).resolve().parents[1]) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main(root: Path) -> int:
    selection_file = root / "selection.json"
    if selection_file.is_file():
        settings = json.loads(selection_file.read_text())
    else:
        settings = {"train_batch": "2023", "prediction_batches": ["2024_v1", "2024_v2"], "selection_trait": "YD_6500"}
    train_batch = settings["train_batch"]
    base = root / "results/08_prediction"
    metrics_path = base / "evaluation/metrics.tsv"
    selection_path = base / "selection/cv_selected_strategy.tsv"
    crosses_path = base / "selection/best_crosses.tsv"
    for path in (metrics_path, base/'predictions/predictions_all.tsv'):
        if not path.is_file():
            raise FileNotFoundError(f"缺少上游分析结果: {path}")
    from decision.ranking import save_rankings
    config_path=root/'config.json'
    count=settings.get('decision_top_n')
    if count is None:count=(json.loads(config_path.read_text()).get('selection_top_n',20) if config_path.is_file() else 20)
    save_rankings(root,top_n=count,preserve_strategy=settings.get('report_reuse_strategy',False))
    metrics = pd.read_csv(metrics_path, sep="\t", dtype={"batch": str})
    selected = pd.read_csv(selection_path, sep="\t")
    crosses = pd.read_csv(crosses_path, sep="\t",dtype={'offspring_id':str,'female_id':str,'male_id':str,'batch':str})
    dest = root / "results/09_decision_report"
    dest.mkdir(parents=True, exist_ok=True)
    report = ["# 玉米耐密基因组选择智能决策报告", "", "## 证据与决策规则", "",
              f"模型策略仅依据 {train_batch} 训练批次材料分组重复留出验证的共同评价集、各地点 Pearson 平均值选择。",
              f"预测批次 {', '.join(settings['prediction_batches'])} 用于候选组合排序；有实测目标时可计算外部评价，但不得据此选择模型。",
              f"目标性状分别评价：{', '.join(settings.get('traits') or [settings['selection_trait']])}；按登记育种方向排序，不进行未经确认的多性状加权。",
              "只排序已有子代基因型对应的亲本组合，不推断未经测定的新组合。",
              "", "## 已选策略", ""]
    weather_info=settings.get('weather_metadata',{})
    if settings.get('weather_mode')=='genotype_only':
        report[2:2]=['## 天气使用与预测适用范围','',
            '本次为纯基因型预测，使用G/RKHS/DOM等适用模型；不读取或伪造目标天气，不生成环境SHAP。',
            '预测表示训练数据背景下的基因型表现，不能解释为已知未来气候下的精确性状或地点特异响应。',
            '未提供样本地点时UNSPECIFIED仅为未登记标记，不是实际地点。',
            json.dumps(weather_info,ensure_ascii=False,indent=2),'']
    elif any(row.get('weather_mode')=='historical_scenario' for row in weather_info.values()):
        report[2:2]=['## 历史天气情景预测','',
            '本次复用历史天气作为环境情景，保留天气真实年份。结果是条件预测，不是未来天气或实际收获性状的保证。',
            '材料年份与天气来源年份分别记录；新地点不能未经对应就使用旧地点天气。',
            json.dumps(weather_info,ensure_ascii=False,indent=2),'']
    if settings.get('analysis_mode') == 'chip':
        report = [line.replace('只排序已有子代基因型对应的亲本组合，不推断未经测定的新组合。',
                               '只排序本批次已登记基因型对应的材料或组合；亲本推导数据不代表实测子代。') for line in report]
        coordinate=settings.get('coordinate_version') if settings.get('coordinate_evidence') else None
        coordinate_note=(f'位置分析按来源声明的B73 {coordinate} 坐标进行，尚非逐位独立验证。来源依据：'+settings.get('coordinate_evidence','')+
                         '。若生成候选基因或富集结果，均以该坐标声明成立为条件，不是因果证据。'
                         if coordinate else '参考坐标未确认，未执行参考密度/物理LD、GWAS、候选基因及GO/KEGG富集。')
        report[2:2] = ['## 数据来源与适用范围', '',
            '本运行保留原始标记编码。计数等位基因固定到训练字典，未锚定到参考正链，不能解释为参考基因组ALT。',
            coordinate_note,'GP/FULL按同版本SNP先验、有效权重及辅助表型条件运行；不因HapMap格式或未匹配FASTA REF而统一关闭。具体训练或跳过原因见training_status.tsv。',
            '芯片来源标识：'+settings.get('marker_namespace',''),
            '各批次基因型来源：'+json.dumps(settings.get('genotype_origins',{}),ensure_ascii=False),
            'parent_derived 表示亲本推导，不能当作实测子代。当前验证按材料划分，不代表对未见亲本组合的独立验证。', '']
    dictionary = root / 'trait_dictionary.json'
    if dictionary.is_file():
        definitions = json.loads(dictionary.read_text(encoding='utf-8')).get('traits', [])
        if definitions:
            report[2:2] = ['## 性状定义与计量口径', '',
                            pd.DataFrame(definitions).to_markdown(index=False), '',
                            '未登记的单位、测定方法和目标区间不自动推断；不同单位的数据须先核对。', '']
    from decision.breeding_objectives import policies
    objectives=policies(root,settings.get('traits') or [settings['selection_trait']],settings)
    report += ['## 育种目标与排序规则','',pd.DataFrame([dict(trait=t,**r) for t,r in objectives.items()]).to_markdown(index=False),'',
        '产量默认提高，穗位高默认降低；株高按明确适宜区间评价。区间内同等适宜，不把株高最小或最大当成最优。',
        '株高缺少区间或未知性状缺少方向时仅展示原预测值，不阻止产量及其他已明确目标的候选筛选。请补充区间和单位后再生成报告。',
        'EH/PH只使用同批次、地点、密度、材料和模型/后端的有效正高度；不同模型不混接。单位未核实、缺失或EH不低于PH时不计算。该比值是点预测的比值，不是倒伏概率。',
        '本报告不设通用株高阈值、经验穗位系数阈值或隐含权重；高密度高产不能单独证明耐密性。',
        '原评价指标top20_recall/bottom20_recall分别指实测数值的上尾/下尾召回率，不等于株高适宜性或综合耐密入选召回率。',
        '验证模型仅在共同有效地点/轮次上比较，地点等权；相关系数不等于预测校准或遗传效应。','']
    shape_path=base/'selection/architecture_predictions.tsv'
    shape=pd.read_csv(shape_path,sep='\t',dtype={'offspring_id':str,'batch':str})
    valid_shape=shape[shape.ratio_status=='ready'].sort_values(['EH_PH','offspring_id'],kind='stable')
    report += ['## 穗位系数辅助复核','',valid_shape.groupby(['batch','site','density','model','backend'],dropna=False).head(20).to_markdown(index=False) if not valid_shape.empty else '暂没有单位与同策略配对均通过核对的高度比值；具体原因见 architecture_predictions.tsv。','']
    if settings.get('report_reuse_strategy'):
        report += ['本修订复用原运行已保存的训练CV所选模型，未重新选择模型；新的共同验证单元规则用于新运行。','']
    if selected.empty:
        report.append("UNKNOWN：没有满足规则的策略。")
    else:
        report.append(selected.to_markdown(index=False))
    report.extend(["", "## 跨批次外部评价", ""])
    external = metrics[(metrics["batch"] != train_batch) & (metrics["evaluation_set"] == "common") & (metrics["site"] == "pooled")]
    cols = [x for x in ("batch", "trait", "density", "model", "backend", "n", "pearson", "rmse", "mae") if x in external.columns]
    report.append(external[cols].to_markdown(index=False) if not external.empty else "预测批次未提供可用于评价的实测目标性状，暂不能计算外部准确率；预测值和组合排序仍可查看。")
    input_root = root / '00_input'
    unlabeled = []
    for batch in settings['prediction_batches']:
        audit_path = input_root / 'phenotype' / batch / 'upload_audit.json'
        if audit_path.is_file():
            audit = json.loads(audit_path.read_text(encoding='utf-8'))
            if not audit.get('pedigree_known', not audit.get('metadata_generated', False)):
                unlabeled.append(batch)
    report.extend(["", "## 推荐已测材料" if unlabeled else "## 推荐组合", ""])
    if unlabeled:
        report.append(f"{', '.join(unlabeled)} 缺少经核实的雌雄亲本关系；本表依据预测值排序已测子代样本，不把 UNRECORDED 当作亲本推荐。")
    cols = [x for x in ("batch", "site", "trait", "offspring_id", "female_id", "male_id", "model", "prediction", "objective_direction", "objective_utility", "in_target_range", "objective_tie_rank", "rank", "cv_score") if x in crosses.columns]
    report.append(crosses[cols].groupby([col for col in ("batch", "site", "trait") if col in crosses], sort=True).head(20).to_markdown(index=False) if not crosses.empty else "UNKNOWN：无合格组合。")
    unranked=pd.read_csv(base/'selection/ranked_observed_crosses.tsv',sep='\t',dtype={'offspring_id':str,'batch':str})
    unranked=unranked[unranked.objective_status!='ready'] if 'objective_status' in unranked else unranked.head(0)
    if not unranked.empty:
        report += ['','## 尚未设定目标的性状：预测展示，非优选名单','',unranked.sort_values('offspring_id').groupby(['batch','site','trait','model','backend']).head(20).to_markdown(index=False),'完整预测与未排名状态见 ranked_observed_crosses.tsv。']
    yield_table=pd.read_csv(base/'selection/yield_candidates.tsv',sep='\t',dtype={'offspring_id':str,'batch':str})
    if not yield_table.empty:
        display=[c for c in ('batch','site','trait','offspring_id','model','prediction','rank','PH_prediction','EH_prediction','EH_PH','PH_in_target_range','PH_interval_distance','PH_target_status','ratio_status') if c in yield_table]
        report += ['','## 高产候选的株型联合复核','',yield_table.sort_values('rank',kind='stable').groupby(['batch','site','trait','density']).head(20)[display].to_markdown(index=False),
            '产量仍为主排序；株高适宜性、穗位高及穗位系数作为独立证据展示。没有隐含综合分数；单位、区间或同模型高度缺失时对应标记为空。']
        subset=pd.read_csv(base/'selection/height_interval_yield_candidates.tsv',sep='\t',dtype={'offspring_id':str,'batch':str})
        if not subset.empty:
            report += ['','### 已声明株高区间内的高产候选子集','',subset.sort_values('rank',kind='stable').groupby(['batch','site','trait','density']).head(20)[display].to_markdown(index=False),
                '该子集从完整候选群体筛选，不限于原产量Top20；用于按已声明株高区间复核，不能解释为已证实耐密或抗倒伏。']
    status_path=base/'selection/trait_result_status.tsv'
    if status_path.is_file():
        report.extend(['','## 各性状结果完整性','',pd.read_csv(status_path,sep='\t').to_markdown(index=False)])
    configuration = "config.json" if selection_file.is_file() else "pipeline/scripts/08_prediction/config/config.json"
    report.extend(["", "## 来源文件", "", f"- `{metrics_path.relative_to(root)}`", f"- `{selection_path.relative_to(root)}`", f"- `{crosses_path.relative_to(root)}`", f"- `{configuration}`", ""])
    from decision.parent_evidence import generate
    _, parent_text = generate(root)
    report = [parent_text, "", "---", "", *report]
    (dest / "decision_report.md").write_text("\n".join(report), encoding="utf-8")
    (dest / "source_manifest.json").write_text(json.dumps({"source_files": [str(p.relative_to(root)) for p in (metrics_path, selection_path, crosses_path)]}, ensure_ascii=False, indent=2))
    print(f"决策报告: {dest / 'decision_report.md'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1]).resolve()))
