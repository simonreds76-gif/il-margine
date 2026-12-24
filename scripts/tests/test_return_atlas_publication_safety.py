import importlib.util,json,tempfile,unittest,subprocess
from pathlib import Path
from unittest.mock import patch,Mock
S=Path(__file__).parents[1]
spec=importlib.util.spec_from_file_location('refresh_safety',S/'refresh-return-atlas.py')
M=importlib.util.module_from_spec(spec);spec.loader.exec_module(M)
from atlas_production_release import GoldenAdvanced

class AuthTests(unittest.TestCase):
 def test_token_stays_in_child_environment_and_curl_args_stay_intact(self):
  env={}
  args=['vercel.cmd','curl','/return-atlas','--','--fail','--silent']
  with patch.object(M,'prepare_environment',return_value={'VERCEL_TOKEN':'test-secret'}):
   actual=M.publication_auth_args(args,env)
  self.assertEqual(actual,args);self.assertEqual(env['VERCEL_TOKEN'],'test-secret')
  self.assertEqual(env['VERCEL_ORG_ID'],M.TEAM);self.assertEqual(env['VERCEL_PROJECT_ID'],M.PROJECT)
  self.assertNotIn('test-secret',str(actual));self.assertNotIn('--global-config',actual)
 def test_missing_auth_never_launches_vercel(self):
  with patch.object(M,'prepare_environment',side_effect=M.PublicationAuthRequired('missing')),patch.object(M.subprocess,'run') as run:
   with self.assertRaises(M.PublicationAuthRequired):M.run(['vercel.cmd','api','/test'])
  run.assert_not_called()
 def test_cli_errors_cannot_echo_the_child_token(self):
  with patch.object(M,'prepare_environment',return_value={'VERCEL_TOKEN':'test-secret'}),patch.object(M.subprocess,'run',return_value=Mock(returncode=1,stdout='',stderr='failed test-secret')):
   with self.assertRaises(RuntimeError) as error:M.run(['vercel.cmd','api','/test'])
  self.assertNotIn('test-secret',str(error.exception))

class ScopeTests(unittest.TestCase):
 def test_api_curl_and_promotion_share_explicit_team_without_global_mutation(self):
  for tail in [['api','/v9/projects/p?teamId='+M.TEAM,'--raw'],['promote','dpl_candidate','--yes']]:
   with self.subTest(command=tail[0]),patch.object(M,'prepare_environment',return_value={'VERCEL_TOKEN':'test-secret'}):
    command=M.publication_auth_args(['vercel.cmd',*tail],{})
   self.assertEqual(command,['vercel.cmd','--scope',M.TEAM,*tail])
   self.assertNotIn('--global-config',command)
 def test_curl_never_forwards_scope_and_overrides_wrong_link_environment(self):
  args=['vercel.cmd','curl','/return-atlas','--deployment','https://example.vercel.app','--','--fail','--silent']
  env={'VERCEL_ORG_ID':'wrong','VERCEL_PROJECT_ID':'wrong'}
  with patch.object(M,'prepare_environment',return_value={}):
   self.assertEqual(M.publication_auth_args(args,env),args)
  self.assertEqual(env['VERCEL_ORG_ID'],M.TEAM);self.assertEqual(env['VERCEL_PROJECT_ID'],M.PROJECT)
  with patch.object(M,'prepare_environment',return_value={}):
   with self.assertRaisesRegex(RuntimeError,'curl scope'):
    M.publication_auth_args(['vercel.cmd','curl','/return-atlas','--scope',M.TEAM],{})
 def test_existing_matching_scope_is_not_duplicated(self):
  for option in [['--scope',M.TEAM],['--scope='+M.TEAM],['-S',M.TEAM]]:
   args=['vercel.cmd',*option,'promote','dpl_candidate','--yes']
   with patch.object(M,'prepare_environment',return_value={}):self.assertEqual(M.publication_auth_args(args,{}),args)
 def test_conflicting_or_missing_scope_never_launches_cli(self):
  for option in [['--scope','team_other'],['--scope=team_other'],['-S','team_other'],['--scope']]:
   with self.subTest(option=option),patch.object(M,'prepare_environment',return_value={}),patch.object(M.subprocess,'run') as launch:
    with self.assertRaisesRegex(RuntimeError,'scope'):M.run(['vercel.cmd','promote','dpl_candidate',*option])
   launch.assert_not_called()
 def test_curl_passthrough_does_not_override_cli_scope(self):
  args=['vercel.cmd','curl','/return-atlas','--','--header','--scope=literal-header-value']
  with patch.object(M,'prepare_environment',return_value={}):
   self.assertEqual(M.publication_auth_args(args,{}),args)

class DeploymentIdentityTests(unittest.TestCase):
 def candidate(self):
  return {'id':'dpl_candidate','ownerId':M.TEAM,'team':{'id':M.TEAM},'projectId':M.PROJECT,'target':'production','meta':{'githubCommitSha':'a'*40,'githubCommitRef':M.GOLDEN}}
 def test_exact_candidate_is_accepted(self):
  M.validate_deployment_identity(self.candidate(),expected_sha='a'*40,expected_id='dpl_candidate')
 def test_other_project_team_preview_or_commit_are_rejected(self):
  for field,value in [('projectId','other'),('ownerId','team_other'),('team',{'id':'team_other'}),('target','preview'),('meta',{'githubCommitSha':'b'*40}),('id','dpl_other')]:
   data=self.candidate();data[field]=value
   with self.subTest(field=field),self.assertRaises(RuntimeError):M.validate_deployment_identity(data,expected_sha='a'*40,expected_id='dpl_candidate')
 def test_missing_owner_is_not_inferred_from_slug_or_url(self):
  data=self.candidate();data.pop('ownerId');data.pop('team')
  with self.assertRaisesRegex(RuntimeError,'project/team'):M.validate_deployment_identity(data)

class ProductionSafetyTests(unittest.TestCase):
 def test_ui_or_unrelated_content_cannot_enter_data_release(self):
  with patch.object(M,'run',return_value='src/app/page.tsx\n'):
   with self.assertRaisesRegex(RuntimeError,'unrelated'):M.validate_release_diff('a'*40,Path('.'),[Path('public/return-atlas/data/v')])
 def test_only_exact_version_data_and_pointer_allowed(self):
  allowed=[Path('src/data/return-atlas-release.json'),Path('public/return-atlas/data/20261107-aaaaaaaaaaaa')]
  with patch.object(M,'run',return_value='src/data/return-atlas-release.json\npublic/return-atlas/data/20261107-aaaaaaaaaaaa/index.json\n'):
   self.assertEqual(len(M.validate_release_diff('a'*40,Path('.'),allowed)),2)
  with patch.object(M,'run',return_value='public/return-atlas/data/20261107-aaaaaaaaaaaa-escape/index.json'):
   with self.assertRaises(RuntimeError):M.validate_release_diff('a'*40,Path('.'),allowed)
 def test_missing_production_sha_stops_before_git_or_copy(self):
  with patch.object(M,'run') as run:
   with self.assertRaises(RuntimeError):M.stage_on_production(Path('.'),'.',{'meta':{}})
  run.assert_not_called()
 def test_manifest_path_traversal_is_rejected(self):
  with patch.object(M,'read_json',return_value={'version':'20261107-aaaaaaaaaaaa','indexUrl':'/other/index.json'}):
   with self.assertRaises(RuntimeError):M.data_release_paths(Path('.'))

class DataReleaseIntegration(unittest.TestCase):
 def test_diverged_ui_is_preserved_and_retry_reuses_commit(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);remote=root/'remote.git';source=root/'source';source.mkdir()
   def git(*args,cwd=source):
    return subprocess.run(['git',*map(str,args)],cwd=cwd,check=True,capture_output=True,text=True).stdout.strip()
   git('init','--bare',remote);git('init');git('config','user.name','test');git('config','user.email','test@example.invalid')
   git('remote','add','origin',remote)
   def archive(version):
    for route,pointer in [('return-atlas','return-atlas-release.json'),('tennis-matchup','tennis-matchup-release.json')]:
     data=source/'public'/route/'data'/version;data.mkdir(parents=True,exist_ok=True);(data/'index.json').write_text('{}')
     release=source/'src/data'/pointer;release.parent.mkdir(parents=True,exist_ok=True)
     release.write_text(json.dumps({'version':version,'indexUrl':f'/{route}/data/{version}/index.json'}))
   for day in ['01','02','03','04','05','06']:
    archive(f'202611{day}-aaaaaaaaaaaa')
   (source/'homepage.txt').write_text('current live design')
   git('add','.');git('commit','-m','live');base=git('rev-parse','HEAD');git('push','origin','HEAD:live')
   golden_ref='refs/heads/golden-with-speed-insights'
   (source/'homepage.txt').write_text('new golden design')
   (source/'vercel.json').write_text('{"git":{"deploymentEnabled":{"golden-with-speed-insights":false}}}')
   git('add','.');git('commit','-m','golden UI');golden=git('rev-parse','HEAD')
   git('push','origin','HEAD:'+golden_ref)
   git('checkout','-b','capture',base)
   (source/'homepage.txt').write_text('outdated publisher design');archive('20261107-bbbbbbbbbbbb')
   portrait=source/M.CATALOGUE;portrait.parent.mkdir(parents=True,exist_ok=True);portrait.write_text('[{"name":"Known Player","src":"/portrait.jpg"}]')
   git('add','.');git('commit','-m','diverged data branch')
   deployment={'meta':{'githubCommitSha':base}}
   with patch.object(M,'validate_live_history') as validate,patch.object(M,'check_static_budget') as budget:
    dest,branch,prior,commit=M.stage_on_production(source,root/'state',deployment,worktree_root=root/'worktrees')
    for pointer in ('return-atlas-release.json', 'tennis-matchup-release.json'):
     published = json.loads(git('show', f'{commit}:src/data/{pointer}'))
     self.assertEqual(published['version'], '20261107-bbbbbbbbbbbb')
    again=M.stage_on_production(source,root/'state',deployment,worktree_root=root/'worktrees')
   self.assertEqual((dest/'homepage.txt').read_text(),'new golden design')
   self.assertEqual(prior,golden);self.assertEqual(again[-1],commit);self.assertEqual(validate.call_count,2)
   self.assertEqual(branch,'golden-with-speed-insights')
   self.assertEqual(git('ls-remote','origin',golden_ref).split()[0],commit)
   self.assertNotIn('codex/atlas-release-',git('ls-remote','--heads','origin'))
   self.assertEqual(budget.call_count,2)
   for route in ['return-atlas','tennis-matchup']:
    self.assertEqual(sorted(p.name for p in (dest/'public'/route/'data').iterdir()),
     ['20261105-aaaaaaaaaaaa','20261106-aaaaaaaaaaaa','20261107-bbbbbbbbbbbb'])
    # Release-only retention: source and original production Git records survive.
    self.assertTrue((source/'public'/route/'data/20261101-aaaaaaaaaaaa/index.json').exists())
    self.assertEqual(git('show',f'{base}:public/{route}/data/20261101-aaaaaaaaaaaa/index.json'),'{}')
   self.assertEqual(git('show',f'{commit}:homepage.txt'),'new golden design')
   self.assertEqual((dest/M.CATALOGUE).read_bytes(),portrait.read_bytes())
   portrait.write_text('[{"name":"Known Player","src":"/new.jpg"}]')
   with patch.object(M,'validate_live_history'),patch.object(M,'check_static_budget'):
    changed=M.stage_on_production(source,root/'state',deployment,worktree_root=root/'worktrees')
   self.assertEqual(changed[1],branch)
   self.assertNotEqual(changed[-1],commit)
   self.assertEqual((changed[0]/M.CATALOGUE).read_bytes(),portrait.read_bytes())
   self.assertTrue((dest/'public/return-atlas/data/20261106-aaaaaaaaaaaa/index.json').exists())
   self.assertIn('20261107-bbbbbbbbbbbb',(dest/'src/data/return-atlas-release.json').read_text())

   # A bot wins the push race after validation and the last remote-head check.
   next_ui = git('commit-tree', changed[-1] + '^{tree}', '-p', changed[-1], '-m', 'concurrent bot update')
   (source/'src/data/return-atlas-release.json').write_text(
       json.dumps({'version':'20261108-cccccccccccc','indexUrl':'/return-atlas/data/20261108-cccccccccccc/index.json'}))
   data = source/'public/return-atlas/data/20261108-cccccccccccc'; data.mkdir()
   (data/'index.json').write_text('{"new": true}')
   original_run = M.run
   push_attempts = []
   def concurrent_push(args, cwd=None, **kwargs):
    if list(args[:3]) == ['git','push','origin'] and str(args[3]).endswith(':'+golden_ref):
     push_attempts.append(args[3])
     if len(push_attempts) == 1:
      git('push','origin',next_ui+':'+golden_ref)
    return original_run(args,cwd,**kwargs)
   def stage(checkout, version, status, save):
    return M.stage_on_production(checkout,root/'state',deployment,worktree_root=root/'worktrees')
   with patch.object(M,'run',side_effect=concurrent_push),patch.object(M,'publish_once',stage), \
        patch.object(M,'validate_live_history') as history,patch.object(M,'check_static_budget') as budget, \
        patch.object(M,'request_publisher_ops_alert') as alert:
    final = M.publish(source,'20261108-cccccccccccc',{},Mock())
   self.assertEqual(final[2],next_ui)
   self.assertEqual(git('rev-parse',final[-1]+'^'),next_ui)
   self.assertEqual(git('ls-remote','origin',golden_ref).split()[0],final[-1])
   self.assertEqual((len(push_attempts),history.call_count,budget.call_count),(2,2,2))
   alert.assert_not_called()

class GoldenPublishRetryTests(unittest.TestCase):
 def test_three_failed_attempts_request_one_ops_alert_and_still_fail(self):
  status, save = {}, Mock()
  with patch.object(M,'publish_once',side_effect=GoldenAdvanced('Golden advanced during release')) as publish, \
       patch.object(M,'request_publisher_ops_alert') as alert:
   with self.assertRaisesRegex(GoldenAdvanced,'3 attempts'):
    M.publish(Path('.'),'version',status,save)
  self.assertEqual(publish.call_count,3)
  self.assertEqual(status['publicationAttempt'],3)
  alert.assert_called_once_with(M.run, Path('.'))

 def test_unrelated_error_fails_without_retries_or_contention_alert(self):
  with patch.object(M,'publish_once',side_effect=RuntimeError('candidate validation failed')) as publish, \
       patch.object(M,'request_publisher_ops_alert') as alert:
   with self.assertRaisesRegex(RuntimeError,'candidate validation failed'):
    M.publish(Path('.'),'version',{},Mock())
  publish.assert_called_once()
  alert.assert_not_called()

 def test_ops_alert_request_uses_existing_main_workflow(self):
  with patch.object(M,'run') as run:
   M.request_publisher_ops_alert(run, Path('.'))
  run.assert_called_once_with(
      ['gh','workflow','run','ops-alert-check.yml','--repo','simonreds76-gif/il-margine','--ref','main'],
      Path('.'), timeout=30)

class SavedForTheNightlyDeployTests(unittest.TestCase):
 """The 21:00 job publishes saved archives; this job no longer builds the site itself (24 Dec 2026)."""
 def test_checked_archives_are_saved_and_nothing_is_built(self):
  live={'id':'dpl_old','projectId':M.PROJECT,'ownerId':M.TEAM,'target':'production','meta':{'githubCommitSha':'c'*40}}
  calls=[]
  def run(args,*_,**__):
   calls.append(args)
   if '/v4/aliases/' in args[2]:return json.dumps({'deploymentId':'dpl_old'})
   if '/v13/deployments/dpl_old' in args[2]:return json.dumps(live)
   self.fail(f'Unexpected command: {args}')
  with tempfile.TemporaryDirectory() as tmp, patch.dict(M.os.environ), patch.object(M,'run',side_effect=run), \
       patch.object(M.shutil,'which',return_value='vercel'), \
       patch.object(M,'stage_on_production',return_value=(Path(tmp),M.GOLDEN,'b'*40,'a'*40)):
   M.os.environ.pop('PUBLISHER_DEPLOYS_NOW',None)
   status={'stateDirectory':tmp,'publishedVersion':'before'};save=Mock()
   M.publish(Path(tmp),'20261224-aaaaaaaaaaaa',status,save)
  self.assertEqual((status['status'],status['releaseSha'],status['savedVersion']),('saved','a'*40,'20261224-aaaaaaaaaaaa'))
  self.assertTrue(status['savedAt'])
  self.assertEqual(status['publishedVersion'],'before')  # what the site serves has not changed yet
  save.assert_called()
  self.assertFalse([c for c in calls if 'POST' in c or 'promote' in c])

 def test_a_saved_archive_is_never_receipted_as_seen_live(self):
  with tempfile.TemporaryDirectory() as tmp:
   for state,receipts in (('saved',0),('published',1)):
    with self.subTest(state):
     status={'status':state,'startedAt':'2026-12-24T10:05:00+00:00','challenger':{'version':'v','matches':3}}
     manifest={'version':'v','matches':3,'coverage':{'2026':{'archive_completed_main_draw_matches':5}}}
     with patch.object(M,'tournament_returns_version',return_value='r1'):
      M.record_live_receipts(status,Path(tmp),Path(tmp),manifest,[],[],'hash','print',Mock())
     self.assertEqual('challengerPublished' in status,bool(receipts))
     self.assertEqual('tournamentReturnsPublished' in status,bool(receipts))
     self.assertEqual(len(list(Path(tmp).glob('challenger-coverage/*.json'))),receipts)

class StaticBudgetTests(unittest.TestCase):
 def test_preflight_forces_read_only_when_parent_is_vercel(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/compress-matchup-output.mjs').write_text('// fixture')
   report='[matchup-storage] '+json.dumps({'publicBytes':90_000_000,'maxPublicBytes':150_000_000})
   with patch.dict(M.os.environ,{'VERCEL':'1'}),patch.object(M,'run',return_value=report) as run:
    M.check_static_budget(root)
   self.assertEqual(run.call_args.kwargs['env']['VERCEL'],'0')
 def test_preflight_failure_propagates_instead_of_allowing_cloud_build(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/compress-matchup-output.mjs').write_text('// fixture')
   with patch.object(M,'run',side_effect=RuntimeError('Static output exceeds budget')):
    with self.assertRaisesRegex(RuntimeError,'exceeds budget'):M.check_static_budget(root)
 def test_missing_current_archive_refuses_retention(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'public/return-atlas/data').mkdir(parents=True)
   (root/'src/data').mkdir(parents=True)
   (root/'src/data/return-atlas-release.json').write_text(json.dumps({'version':'20261109-aaaaaaaaaaaa'}))
   with patch.object(M,'run') as run:
    with self.assertRaisesRegex(RuntimeError,'archive missing'):
     M.trim_release_archives(root,{'return-atlas':'20261108-aaaaaaaaaaaa'})
   run.assert_not_called()
 def test_generated_assets_get_headroom_without_raising_final_limit(self):
  with tempfile.TemporaryDirectory() as temp:
   root=Path(temp);(root/'scripts').mkdir();(root/'scripts/compress-matchup-output.mjs').write_text('// fixture')
   report='[matchup-storage] '+json.dumps({'publicBytes':145_000_000,'maxPublicBytes':150_000_000})
   with patch.object(M,'run',return_value=report):
    with self.assertRaisesRegex(RuntimeError,'generated-asset reserve'):M.check_static_budget(root)

if __name__=='__main__':unittest.main()
