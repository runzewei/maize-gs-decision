"""Evidence discovery, local reference access and correct read/write scope."""
import csv,gzip,hashlib,json,os,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
SOURCE=Path(__file__).resolve().parents[1]/'source'
sys.path.insert(0,str(SOURCE))
from decision.result_evidence import inspect,inventory,observe_table,grounded_answer
from decision import reference_assets as refs
from decision import chat_runtime as runtime
from decision.execution_intent import policy
from decision.action_permissions import decision
from decision.agent_tools import validate
QUESTION='总结一下，如果我想要明年再YaL地区进行种植，如何能够提高产量，关键的基因有哪些，这些基因富集到的通路是什么呢'
PREFIX='results/08_prediction/explanation/gene_annotation/'

class Fixture(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.target=self.root/'runs/run1';self.target.mkdir(parents=True)
  self.base=self.root/'conversations/chat_v2';self.sid='a'*32;self.state={'_session_id':self.sid,'files':{},'run':'run1','runs':['run1']}
  self.env=patch.dict(os.environ,{'GS_CONVERSATION_DIR':str(self.base.parent),'GS_CODE_QUEUE':str(self.root/'queue'),'GS_KNOWLEDGE_DIR':str(self.root/'knowledge')});self.env.start();self.addCleanup(self.env.stop)
  for k in ('GS_GFF3','GS_GENE2GO','GS_GENE2KEGG','GS_KEGG_NAMES'):os.environ.pop(k,None)
  self.write('selection.json',json.dumps({'train_batch':'T','prediction_batches':['P'],'traits':['YD_6500'],'coordinate_version':'v3'}))
 def write(self,name,text):
  path=self.target/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text);return path
 def table(self,name,rows,columns=None):
  path=self.target/name;path.parent.mkdir(parents=True,exist_ok=True)
  with path.open('w',newline='') as f:
   w=csv.DictWriter(f,fieldnames=columns or list(rows[0]),delimiter='\t');w.writeheader();w.writerows(rows)
  return path
 def results(self):
  self.table(PREFIX+'candidate_gene_summary.tsv',[dict(trait=t,model=m,component=c,gene_id=g,gene_name=g,max_abs_effect=v,prior_informed_component=c=='P') for t,m,c,g,v in [('YD_6500','FULL','P','prior_gene',9),('YD_6500','G','A','global_gene',3),('PH_6500','G','A','height_gene',50)]])
  for db in ('go','kegg'):
   self.table(PREFIX+db+'_enrichment.tsv',[dict(trait='YD_6500',model='G',component='A',term='GO:0001' if db=='go' else 'zma00010',term_name='real term',fdr_bh=fdr,genes='global_gene') for fdr in ('.01','.2','NaN','')])
   self.table(PREFIX+'gwas_site_'+db+'_enrichment.tsv',[dict(site='XuY',trait='YD_6500',gwas_model='MLM',term_id='other_site_term',fdr_bh='.001',genes='other_site_gene')])
  self.table(PREFIX+'gwas_site_gene_summary.tsv',[dict(site=site,trait='YD_6500',gwas_model='MLM',gene_id=gene,min_p_value='1e-10') for site,gene in [('YaL','local_gene'),('XuY','other_site_gene')]])
  self.write(PREFIX+'annotation_status.json',json.dumps({'status':'completed','coordinate_version':'v3','window_bp':10000,'candidate_genes':3}))
  self.write(PREFIX+'YD_6500__FULL__P__GO_enrichment.png','plot fixture')
 def reference(self,version='v3',kind='gff3',text='##gff-version 3\n1\tx\tgene\t1\t20\t.\t+\t.\tID=gene1\n'):
  from pipeline.reference import paths
  path=paths(self.root,version)[kind];path.parent.mkdir(parents=True,exist_ok=True)
  if path.suffix=='.gz':
   with gzip.open(path,'wt') as f:f.write(text)
  else:path.write_text(text)
  return path

class Discovery(Fixture):
 def test_exact_user_question_recognizes_existing_global_and_site_evidence(self):
  self.results();r=inspect(self.target,QUESTION);by={x['category']:x for x in r['read_files']}
  self.assertEqual(by['gwas_genes']['rows'][0]['gene_id'],'local_gene')
  self.assertEqual(by['model_genes']['scope'],'model_wide_not_site_specific')
  self.assertEqual({x['gene_id'] for x in by['model_genes']['rows']},{'global_gene','prior_gene'})
  self.assertEqual(by['gwas_go']['state'],'no_matching_rows');self.assertEqual(by['model_go']['matched_rows'],4)
  self.assertEqual(by['model_go']['significant_rows_fdr_0_05'],1)
  self.assertEqual(r['availability'],'numeric_tables_found')
 def test_plot_only_is_not_reported_as_no_analysis_or_fake_numeric_evidence(self):
  self.write(PREFIX+'YD_6500__DOM__A__GO_enrichment.pdf','PDF fixture');r=inspect(self.target,QUESTION)
  self.assertEqual(r['availability'],'plots_only');self.assertEqual(r['enrichment_plot_files'],1);self.assertEqual(r['read_files'],[])
 def test_empty_table_and_no_matching_site_are_different_states(self):
  p=PREFIX+'gwas_site_go_enrichment.tsv';self.table(p,[],['site','trait','fdr_bh']);self.assertEqual(observe_table(self.target,p,QUESTION)['state'],'empty_table')
  self.table(p,[dict(site='XuY',trait='YD_6500',fdr_bh='.1')]);self.assertEqual(observe_table(self.target,p,QUESTION)['state'],'no_matching_rows')
 def test_missing_files_not_confused_with_empty_or_status_only(self):
  self.assertEqual(inspect(self.target,QUESTION)['availability'],'not_found_in_selected_run')
  self.write(PREFIX+'annotation_status.json','{"status":"skipped","reason":"unverified coordinates"}')
  r=inspect(self.target,QUESTION);self.assertEqual(r['availability'],'annotation_status_only');self.assertIn('unverified',r['read_files'][0]['text'])
 def test_many_other_outputs_do_not_hide_annotation_after_1200th_file(self):
  for i in range(1210):self.write(f'results/01_misc/{i:04}.txt','other')
  self.results();r=inspect(self.target,QUESTION);self.assertTrue(any(x['category']=='model_go' for x in r['read_files']))
  result=inventory(self.target,query='基因通路',limit=3);self.assertEqual(result['files'][0]['category'] in ('other','explanation_other'),False)
  self.assertGreater(result['result_file_count'],1200);self.assertTrue(result['more'])
 def test_catalog_keyword_category_and_pagination(self):
  self.results();r=inventory(self.target,kind='model_go');self.assertEqual(len(r['files']),1)
  r=inventory(self.target,query='candidate_gene_summary');self.assertEqual(len(r['files']),1)
  a=inventory(self.target,limit=2);b=inventory(self.target,offset=a['next_offset'],limit=2);self.assertFalse({x['path'] for x in a['files']}&{x['path'] for x in b['files']})
 def test_symlink_escape_is_not_indexed(self):
  out=self.root/'private.tsv';out.write_text('secret');path=self.target/'results/private.tsv';path.parent.mkdir(parents=True);path.symlink_to(out)
  self.assertNotIn('results/private.tsv',[x['path'] for x in inventory(self.target)['files']])
 def test_group_sampling_does_not_let_first_model_hide_other_models(self):
  self.results();r=observe_table(self.target,PREFIX+'candidate_gene_summary.tsv',QUESTION,limit=10)
  self.assertEqual({g['keys']['model'] for g in r['groups']},{'G','FULL'})
  self.assertEqual({g['component'] for g in r['rows']},{'A','P'})
 def test_preview_budget_is_reported_and_does_not_claim_no_matching_rows(self):
  self.results();r=inspect(self.target,QUESTION,budget=1)
  self.assertTrue(r['pending_files']);self.assertGreater(r['annotation_files_present'],0)
 def test_fallback_corrects_global_absence_but_keeps_valid_local_null(self):
  self.results();r=inspect(self.target,QUESTION)
  answer=grounded_answer('现成的流程没有接入基因注释与富集分析。',r);self.assertIn('global_gene',answer);self.assertIn('纠正',answer)
  null='当前运行YaL没有生成所问性状的GO富集条目。';self.assertEqual(grounded_answer(null,r),null)
 def test_integrated_context_reads_tables_and_fallback_remains_grounded(self):
  self.results();from decision.integrated_evidence import collect,interpret
  ctx=collect(self.target,QUESTION);self.assertIsNotNone(ctx['structured_evidence']);self.assertTrue(any('go_enrichment.tsv' in r['file'] for r in ctx['structured_evidence']['read_files']))
  with patch('decision.knowledge.prepare_answer',return_value={'evidence':[]}),patch('decision.breeding_reports.load_view'),patch('decision.parent_validation_service.load_view',return_value={}):
   r=interpret(self.root,self.state,self.base,QUESTION,{},[],Mock(side_effect=TimeoutError('mock')))
  self.assertIn('global_gene',r['answer']);self.assertIn('local_gene',r['answer']);self.assertIn('TimeoutError',r['answer'])

class Resources(Fixture):
 def test_v3_gff_and_functional_tables_available_independently_of_fasta(self):
  self.reference();self.reference(kind='gene2go',text='gene\tgo\ngene1\tGO:1\n')
  r=refs.catalog(self.root,version='v3');rows={x['kind']:x for x in r['resources']}
  self.assertTrue(rows['gff3']['available']);self.assertTrue(rows['gene2go']['available']);self.assertFalse(rows['fasta']['available'])
 def test_resource_id_preview_does_not_modify_original(self):
  p=self.reference();before=p.read_bytes();r=refs.preview(self.root,'v3:gff3',limit=1)
  self.assertEqual(p.read_bytes(),before);self.assertTrue(r['more']);self.assertEqual(r['next_offset'],1)
 def test_oversized_reference_line_has_bounded_preview(self):
  self.reference(text='x'*1000000)
  r=refs.preview(self.root,'v3:gff3',limit=2);self.assertLessEqual(len(r['text']),16000);self.assertTrue(r['text_truncated']);self.assertTrue(r['more'])
 def test_gzip_reference_preview(self):
  self.reference('v4');self.assertIn('gene1',refs.preview(self.root,'v4:gff3')['text'])
 def test_invalid_resource_id_and_arbitrary_paths_rejected(self):
  self.reference()
  for value in ('/etc/passwd','../private','v6:gff3'):
   with self.assertRaises(ValueError):refs.resolve(self.root,value)
 def test_symlink_reference_rejected(self):
  p=self.reference();p.unlink();outside=self.root/'outside.gff';outside.write_text('secret');p.symlink_to(outside)
  with self.assertRaises(ValueError):refs.resolve(self.root,'v3:gff3')
 def test_configured_local_gff_does_not_need_download_or_overwrite_default(self):
  p=self.root/'00_input/reference/custom_v3.gff';p.parent.mkdir(parents=True);p.write_text('local')
  self.write('results/08_prediction/features/config_used.json',json.dumps({'coordinate_version':'v3','annotation':{'gff3':str(p)}}))
  r=refs.catalog(self.root,self.target);entry=next(x for x in r['resources'] if x['resource_id']=='v3:gff3:configured');self.assertTrue(entry['available'])
  self.assertEqual(refs.resolve(self.root,entry['resource_id'],self.target)[0],p)
 def test_configured_external_gff_is_diagnosed_not_exposed(self):
  self.write('results/08_prediction/features/config_used.json',json.dumps({'coordinate_version':'v3','annotation':{'gff3':'/etc/passwd'}}))
  r=refs.catalog(self.root,self.target);self.assertTrue(r['notices']);self.assertFalse(any(x['path']=='/etc/passwd' for x in r['resources']))
 def test_script_reference_source_resolves_used_run_resource(self):
  p=self.root/'00_input/reference/used.gff3';p.parent.mkdir(parents=True);p.write_text('original gene')
  self.write(PREFIX+'annotation_status.json',json.dumps({'coordinate_version':'v3','gff3':str(p),'status':'completed'}))
  from decision.code_jobs import source
  path,origin=source(self.root,self.state,self.base,{'source':'reference','file':'v3:gff3:used'})
  self.assertEqual(path,p);self.assertEqual(origin['version'],'v3');self.assertEqual(p.read_text(),'original gene')
 def test_reference_source_cannot_supply_foreign_run(self):
  self.reference();from decision.code_jobs import source
  with self.assertRaisesRegex(ValueError,'关联'):source(self.root,self.state,self.base,{'source':'reference','file':'v3:gff3','run':'foreign'})
 def test_reference_schema_uses_existing_ids_and_has_no_host_path_input(self):
  r=validate('run_code',{'title':'x','language':'python','code':'pass','inputs':[{'name':'ref.gff3','source':'reference','file':'v3:gff3'}],'expected_outputs':['x.tsv']})
  self.assertEqual(r['inputs'][0]['source'],'reference')

class RuntimeScope(Fixture):
 def test_coordinate_question_does_not_trigger_unrelated_gene_prefetch(self):
  from decision.result_evidence import relevant
  self.assertFalse(relevant('请声明两批SNP的坐标版本为v3'));self.assertTrue(relevant(QUESTION))
 def test_question_is_readonly_but_existing_result_tools_are_allowed(self):
  permission=policy(QUESTION);self.assertTrue(permission['read_only']);self.assertFalse(permission['analysis_requested'])
  for name in ('inspect_results','reference_catalog','list_results','query_result'):
   self.assertEqual(decision(self.base,self.state,QUESTION,name,{},read_only=True)['decision'],'allow')
 def test_explicit_new_gene_report_is_code_without_retraining(self):
  q='请根据已有结果生成YaL关键基因与通路解读报告，另存新文件，不重训。';r=policy(q)
  self.assertTrue(r['code_requested']);self.assertFalse(r['read_only']);self.assertIn('analyze',r['denied_tools'])
 def test_explicit_no_execute_stays_denied(self):
  q='请根据已有结果生成基因通路解读报告，但不要执行代码。';r=policy(q)
  self.assertFalse(r['code_requested']);self.assertIn('run_code',r['denied_tools'])
 def test_capabilities_reports_actual_annotation_entry(self):
  from decision.chat_capabilities import snapshot
  r=snapshot(SOURCE);entry=next(x for x in r['capabilities'] if 'GO/KEGG' in x['name']);self.assertTrue(entry['source_present']);self.assertIn('09_annotate_genes.py',entry['script'])
 def test_runtime_inspect_and_reference_work_without_mutating_inputs(self):
  self.results();p=self.reference();before=p.read_bytes()
  with patch('decision.run_context.ensure',return_value={'run':'run1'}):r=runtime.execute(self.root,self.state,self.base,'inspect_results',{'question':QUESTION},{},[])
  self.assertTrue(r['annotation_files_present']);r=runtime.execute(self.root,self.state,self.base,'reference_catalog',{'version':'v3'},{},[])
  self.assertTrue(any(x['available'] for x in r['resources']));self.assertEqual(p.read_bytes(),before)
 def test_exact_question_preloads_evidence_before_first_model_response(self):
  self.results();self.reference();captured=[]
  def model(messages,*args,**kwargs):
   captured.extend(messages)
   return {'role':'assistant','content':'现成流程没有接入基因注释与富集。','finish_reason':'stop'}
  with patch('decision.run_context.ensure',return_value={'run':'run1'}),patch('decision.chat_runtime._chat_request',side_effect=model),patch('decision.chat_libraries.snapshot',return_value={}):
   answer,trace=runtime.turn(self.root,self.state,self.base,QUESTION,{},[],lambda s:None)
  context=''.join(str(m.get('content','')) for m in captured)
  self.assertIn('global_gene',context);self.assertIn('local_gene',context);self.assertIn('09_annotate_genes.py',context)
  self.assertIn('global_gene',answer);self.assertIn('纠正',answer)
 def test_script_submission_copies_reference_snapshot_and_never_edits_original(self):
  self.reference();from decision import code_jobs
  args={'title':'new derived report','language':'python','code':'print("derived")','inputs':[{'source':'reference','file':'v3:gff3','name':'ref.gff3'}],'expected_outputs':['report.md']}
  original=refs.resolve(self.root,'v3:gff3')[0];before=original.read_bytes()
  with patch.object(code_jobs,'environment',return_value={'available':True}),patch.object(code_jobs,'status',side_effect=lambda root,state,base,args:{'job_id':args['job_id'],'state':'queued'}):r=code_jobs.submit(self.root,self.state,self.base,args)
  snapshot=code_jobs.queue()/r['job_id']/'inputs/ref.gff3'
  self.assertEqual(snapshot.read_bytes(),before);snapshot.write_text('isolated copy changed');self.assertEqual(original.read_bytes(),before)
 def test_runtime_ambiguous_run_requests_choice_without_guessing(self):
  with patch('decision.run_context.ensure',return_value={'run':None,'run_state':'selection_needed','needs_information':['请选择运行']}):
   for name,args in [('inspect_results',{'question':QUESTION}),('evidence',{'question':QUESTION})]:
    r=runtime.execute(self.root,self.state,self.base,name,args,{},[]);self.assertEqual(r['run_state'],'selection_needed')

if __name__=='__main__':unittest.main()
