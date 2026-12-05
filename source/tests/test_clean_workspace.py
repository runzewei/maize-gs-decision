"""No Docker daemon is required for migration, data isolation and initialization tests."""
from contextlib import redirect_stdout
from io import StringIO
import hashlib,json,os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from deployment.clean_workspace import manager as m
from deployment.clean_workspace.check_runtime import initialize as seed
from deployment.clean_workspace.archive_updates import archive

class CleanWorkspace(unittest.TestCase):
    def workspaces(self,root):
        old=root/'old';new=root/'new';new.mkdir();old.mkdir()
        for p in (old/'dev-data/00_input',old/'dev-data/runs/task',old/'dev-home/knowledge',old/'dev-home/conversations',old/'source',new/'source'):p.mkdir(parents=True,exist_ok=True)
        (old/'dev-data/00_input/sample.vcf').write_text('original genotype')
        (old/'dev-data/runs/task/result.tsv').write_text('old result')
        (old/'dev-home/conversations/knowledge.json').write_text('["conversation"]')
        (old/'dev-home/knowledge/private.pdf').write_text('paper')
        (old/'source/run.py').write_text('old source')
        (new/'source/run.py').write_text('new source')
        (old/'.env').write_text('GS_DEV_PORT=18507\nGS_LLM_API_KEY=PRIVATE\n');(old/'.env').chmod(0o600)
        (old/'compose.yaml').write_text('services: {}')
        return old,new
    def test_migration_preserves_all_data_and_uses_independent_files(self):
        with TemporaryDirectory() as t:
            old,new=self.workspaces(Path(t));r=m.migrate_data(old,new)
            self.assertEqual((new/'dev-home/conversations/knowledge.json').read_text(),'["conversation"]')
            self.assertEqual((new/'dev-home/knowledge/private.pdf').read_text(),'paper')
            source=old/'dev-data/00_input/sample.vcf';target=new/'dev-data/00_input/sample.vcf'
            self.assertNotEqual(source.stat().st_ino,target.stat().st_ino)
            target.write_text('new genotype');self.assertEqual(source.read_text(),'original genotype')
            self.assertEqual((new/r['old_code_saved']/'run.py').read_text(),'old source')
            self.assertEqual((new/'source/run.py').read_text(),'new source')
            self.assertNotIn('PRIVATE',json.dumps(r));self.assertIn('run.py',r['source_differences'])
    def test_old_absolute_host_links_become_container_mount_links(self):
        with TemporaryDirectory() as t:
            old,new=self.workspaces(Path(t));(old/'dev-data/runs/task/input.vcf').symlink_to(old/'dev-data/00_input/sample.vcf')
            (old/'dev-data/00_input/reference').symlink_to('/opt/bundle/reference')
            r=m.migrate_data(old,new)
            self.assertEqual(os.readlink(new/'dev-data/runs/task/input.vcf'),'/workspace/data/00_input/sample.vcf')
            self.assertEqual(os.readlink(new/'dev-data/00_input/reference'),'/opt/bundle/reference')
            self.assertEqual(len(r['rebased_links']),1)
    def test_external_host_links_block_migration_without_publishing(self):
        with TemporaryDirectory() as t:
            old,new=self.workspaces(Path(t));outside=Path(t)/'external';outside.write_text('external')
            (old/'dev-data/00_input/link').symlink_to(outside)
            with self.assertRaisesRegex(ValueError,'外部数据链接'):m.migrate_data(old,new)
            self.assertFalse((new/'dev-data').exists());self.assertFalse((new/'dev-home').exists())
            self.assertTrue((old/'dev-data/00_input/sample.vcf').exists())
            self.assertFalse(list(new.glob('.migration-*')))
    def test_never_overwrites_existing_data_or_nests_workspaces(self):
        with TemporaryDirectory() as t:
            old,new=self.workspaces(Path(t));(new/'dev-data').mkdir()
            with self.assertRaisesRegex(ValueError,'不覆盖'):m.migrate_data(old,new)
            with self.assertRaisesRegex(ValueError,'互不包含'):m.migrate_data(old,old/'nested')
    def test_copy_failure_does_not_publish_partial_data(self):
        with TemporaryDirectory() as t:
            old,new=self.workspaces(Path(t))
            def copy(src,dst):
                if src.name=='dev-home':raise OSError('out of space')
                shutil.copytree(src,dst,symlinks=True)
            with patch.object(m,'copy_tree',side_effect=copy):
                with self.assertRaises(OSError):m.migrate_data(old,new)
            self.assertFalse((new/'dev-data').exists());self.assertFalse(list(new.glob('.migration-*')))
    def test_manifest_rejects_modified_bundle(self):
        with TemporaryDirectory() as t:
            root=Path(t);p=root/'app.py';p.write_text('code')
            (root/'PACKAGE_SHA256.json').write_text(json.dumps({'app.py':m.digest(p)}))
            self.assertEqual(m.verify_package(root),1);p.write_text('modified')
            with self.assertRaisesRegex(ValueError,'校验不通过'):m.verify_package(root)
    def test_env_is_private_and_compose_preserves_literal_credentials(self):
        with TemporaryDirectory() as t:
            root=Path(t);value='dummy$literal\\path"quote'
            m.write_env(root,{'GS_UID':1000,'GS_GID':1000,'GS_LLM_API_KEY':value})
            self.assertEqual((root/'.env').stat().st_mode&0o777,0o600)
            compose=Path(__file__).resolve().parents[1]/'deployment/clean_workspace/compose.yaml'
            shutil.copy(compose,root/'compose.yaml')
            if shutil.which('docker'):
                p=subprocess.run(['docker','compose','config','--format','json'],cwd=root,capture_output=True,text=True)
                self.assertEqual(p.returncode,0,p.stderr)
                # Compose serializes literal dollars as $$ in its normalized config.
                self.assertEqual(json.loads(p.stdout)['services']['app']['environment']['GS_LLM_API_KEY'].replace('$$','$'),value)
                e=subprocess.run(['docker','compose','config','--environment'],cwd=root,capture_output=True,text=True)
                exported=dict(line.split('=',1) for line in e.stdout.splitlines() if '=' in line)
                self.assertEqual(exported['GS_LLM_API_KEY'],value)
    def test_initialize_refuses_live_old_containers_before_copy(self):
        with TemporaryDirectory() as t:
            old,new=self.workspaces(Path(t))
            config={'name':'old','services':{'app':{'image':'image','volumes':[{'type':'bind','target':target,'source':str(old/area)} for target,area in [('/workspace/data','dev-data'),('/workspace/home','dev-home'),('/opt/app','source')]]}}}
            with patch.object(m,'compose',return_value=json.dumps(config)),patch.object(m,'run',return_value='running-id'):
                with self.assertRaisesRegex(ValueError,'仍有运行中的容器'):m.old_environment(old)
            self.assertFalse((new/'dev-data').exists())
    def test_new_setup_and_second_setup_guard(self):
        with TemporaryDirectory() as t:
            root=Path(t);(root/'source').mkdir();(root/'PACKAGE_SHA256.json').write_text('{}')
            with patch.object(m,'run',return_value='installed'),redirect_stdout(StringIO()):m.initialize(root)
            self.assertTrue((root/'dev-data/00_input').is_dir())
            self.assertEqual(os.readlink(root/'source/models/bge-m3'),'/opt/bundle/bge-m3')
            self.assertEqual((root/'.env').stat().st_mode&0o777,0o600)
            with self.assertRaisesRegex(ValueError,'已初始化'):m.initialize(root)
    def test_seed_preserves_existing_custom_resources_and_index(self):
        with TemporaryDirectory() as t:
            root=Path(t);bundle=root/'bundle';home=root/'home';data=root/'data'
            for name in ('reference','prior'):(data/'00_input'/name).mkdir(parents=True)
            (home/'vector_db').mkdir(parents=True)
            for name in ('chroma.sqlite3','build_manifest.json'):(home/'vector_db'/name).write_text('existing')
            seed(bundle,home,data)
            self.assertEqual((home/'vector_db/chroma.sqlite3').read_text(),'existing')
            self.assertFalse((data/'00_input/reference').is_symlink())
    def test_seed_empty_index_from_image_only_once(self):
        with TemporaryDirectory() as t:
            root=Path(t);bundle=root/'bundle';home=root/'home';data=root/'data'
            for name in ('reference','prior','index'):(bundle/name).mkdir(parents=True)
            for name in ('chroma.sqlite3','build_manifest.json'):(bundle/'index'/name).write_text('seed')
            seed(bundle,home,data);(home/'vector_db/chroma.sqlite3').write_text('changed')
            seed(bundle,home,data);self.assertEqual((home/'vector_db/chroma.sqlite3').read_text(),'changed')
    def test_archive_is_dry_run_by_default_and_never_touches_live_data(self):
        with TemporaryDirectory() as t:
            old,_=self.workspaces(Path(t));(old/'maizegs-old.zip').write_text('zip');(old/'hapmap-upload-compat-fix').mkdir()
            with redirect_stdout(StringIO()):names=archive(old)
            self.assertTrue((old/'maizegs-old.zip').exists());self.assertEqual(len(names),2)
            with redirect_stdout(StringIO()),patch.object(m,'compose',return_value='{}'):archive(old,True)
            self.assertFalse((old/'maizegs-old.zip').exists());self.assertTrue((old/'dev-data/00_input/sample.vcf').is_file())
            self.assertTrue((old/'.env').exists());self.assertTrue(list((old/'archive').glob('*/maizegs-old.zip')))

    def test_archive_rejects_a_patch_directory_used_as_a_bind_mount(self):
        with TemporaryDirectory() as t:
            old,_=self.workspaces(Path(t));(old/'payload').mkdir();(old/'maizegs-old.zip').write_text('zip')
            cfg={'services':{'app':{'volumes':[{'type':'bind','source':str(old/'payload'),'target':'/custom'}]}}}
            with redirect_stdout(StringIO()),patch.object(m,'compose',return_value=json.dumps(cfg)):
                with self.assertRaisesRegex(ValueError,'被compose挂载'):archive(old,True)
            self.assertTrue((old/'maizegs-old.zip').exists());self.assertFalse((old/'archive').exists())

    def test_old_environment_retains_resolved_port_and_unescapes_config_values(self):
        with TemporaryDirectory() as t:
            old,_=self.workspaces(Path(t))
            config={'name':'old','services':{'app':{'image':'image','environment':{'GS_LLM_API_KEY':'dummy$$literal'},'ports':[{'target':8501,'published':'18505'}],
                'volumes':[{'type':'bind','target':target,'source':str(old/area)} for target,area in [('/workspace/data','dev-data'),('/workspace/home','dev-home'),('/opt/app','source')]]}}}
            with patch.object(m,'compose',return_value=json.dumps(config)),patch.object(m,'run',return_value=''):
                image,port,settings=m.old_environment(old)
                self.assertEqual(port,'18505');self.assertEqual(settings['GS_LLM_API_KEY'],'dummy$literal')
                (old/'source/models').mkdir();(old/'source/models/bge-m3').symlink_to('/custom/model')
                with self.assertRaisesRegex(ValueError,'自定义资源链接'):m.old_environment(old)

if __name__=='__main__':unittest.main()
