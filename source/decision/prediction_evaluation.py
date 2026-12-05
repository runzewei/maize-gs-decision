"""Bind truth versions to existing predictions and use the isolated code runner."""
import json
from pathlib import Path
from decision import data_assets


def submit(root, state, base, args):
    from decision.code_jobs import source, submit as run
    from pipeline.selection import inventory
    row, truth = data_assets.owned(state, base, args['data_id'])
    if row['usage'] != 'evaluation' or truth is None or not row.get('batch'):
        raise ValueError('请选择关联到预测批次、用途为evaluation的真实值版本')
    cohort = inventory(root).get(row['batch'])
    if not cohort or cohort.get('role') != 'predict':
        raise ValueError('评估数据需要关联已有预测批次；不会创建新的基因型批次')
    result_input = {'name':'prediction.tsv','source':'result','run':args['run'],'path':args['path']}
    prediction, _ = source(root, state, base, result_input)
    from decision.code_common import digest
    from decision.dataset_manifest import rows
    tag=next((entry for entry in rows(root,state.get('_session_id')) if entry['batch']==row['batch']),{})
    config = {'batch':row['batch'],'display_batch':tag.get('display_batch',row['batch']),
              'prediction_file':'prediction.tsv','truth_file':'truth'+truth.suffix,
              'sample_year':cohort.get('sample_year'), 'truth_columns':args['truth_columns'],
              'keys':args.get('keys',{'offspring_id':'offspring_id','site':'site'}),
              'prediction_column':args.get('prediction_column','prediction'),
              'trait_column':args.get('trait_column','trait'),'model_column':args.get('model_column','model'),
              'provenance':{'data_id':row['data_id'],'truth_sha256':row['sha256'],
                            'prediction_sha256':digest(prediction),'run':args['run'],'path':args['path']}}
    code = 'CONFIG = '+repr(config)+'\n'+Path(__file__).with_name('evaluation_script.py').read_text(encoding='utf-8')
    result = run(root,state,base,{'title':args.get('title','独立预测效果评价'),'language':'python','code':code,
                  'inputs':[result_input,{'name':config['truth_file'],'source':'dataset','data_id':row['data_id']}],
                  'expected_outputs':['evaluation_metrics.tsv','evaluation_pairs.tsv','evaluation_scatter.png',
                                      'evaluation_scatter.pdf','evaluation_audit.json'],
                  'timeout_seconds':600, **({'environment_id':args['environment_id']} if args.get('environment_id') else {})})
    result['evaluation_only'] = True
    result['data_id'] = row['data_id']
    return result
