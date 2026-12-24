import json, subprocess, tempfile, unittest
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from atlas_production_release import (
 GOLDEN, deployment_request, production_commit, football_paths, preserve_history,
 require_golden_head, stage_football, verify_golden_deployment,
)

import football_atlas_update as football

class MetadataTests(unittest.TestCase):
 def test_all_supported_exact_sources(self):
  for d in ({'meta':{'gitCommitSha':'a'*40}}, {'meta':{'githubCommitSha':'a'*40}}, {'gitSource':{'sha':'a'*40}}, {'meta':{'gitCommitSha':'a'*40,'githubCommitSha':'a'*40},'gitSource':{'sha':'a'*40}}):
   self.assertEqual(production_commit(d),'a'*40)
 def test_missing_invalid_conflicting_all_fail_closed(self):
  for d in ({},{'meta':{'gitCommitSha':'main'}},{'meta':{'gitCommitSha':'b'*40,'githubCommitSha':'a'*40}},{'meta':{'gitCommitSha':'a'*40},'gitSource':{'sha':'b'*40}}):
   with self.assertRaises(RuntimeError):production_commit(d)
 def test_only_the_exact_golden_deployment_can_be_promoted(self):
  sha = 'a' * 40
  request = deployment_request('project', sha)
  self.assertEqual(request['gitSource']['ref'], GOLDEN)
  self.assertEqual(request['gitSource']['sha'], sha)
  self.assertIs(request['autoAssignCustomDomains'], False)
  verify_golden_deployment({'meta': {'githubCommitSha': sha, 'githubCommitRef': GOLDEN}}, sha)
  for deployment in (
      {'meta': {'githubCommitSha': sha}},
      {'meta': {'githubCommitSha': sha, 'githubCommitRef': 'preview'}},
      {'meta': {'githubCommitSha': 'b' * 40, 'githubCommitRef': GOLDEN}},
  ):
   with self.subTest(deployment=deployment), self.assertRaises(RuntimeError):
    verify_golden_deployment(deployment, sha)

 def test_advanced_golden_rejects_a_previously_verified_commit(self):
  with self.assertRaisesRegex(RuntimeError, 'Golden advanced'):
   require_golden_head(lambda args, root: 'b' * 40 + '\trefs/heads/' + GOLDEN, '.', 'a' * 40)


def write(root,path,data):
 p=root/path;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(data),encoding='utf-8')

def fixture(root,version,rows):
 for route,key in [('football-atlas','fixtures'),('manager-atlas','rows')]:
  write(root,f'src/data/{route}-release.json',{'version':version,'indexUrl':f'/{route}/index-{version}.json'})
  write(root,f'public/{route}/index-{version}.json',{key:rows,'teams':['A','B']})
 write(root,'src/data/atlas-fixtures.json',{'version':version,'evidenceUrl':f'/football-atlas/fixtures/evidence-{version}.json'})
 write(root,f'public/football-atlas/fixtures/evidence-{version}.json',{'fixtures':[]})
 write(root,'src/data/covered-leagues-release.json',{'baseBoardVersion':version,'historyUrl':f'/football-atlas/covered/history-{version}.json','boardUrl':f'/football-atlas/covered/board-{version}.json'})
 write(root,f'public/football-atlas/covered/history-{version}.json',{'matches':[]})
 write(root,f'public/football-atlas/covered/board-{version}.json',{'evidenceUrl':f'/football-atlas/covered/evidence-{version}.json'})
 write(root,f'public/football-atlas/covered/evidence-{version}.json',{})

class HistoryTests(unittest.TestCase):
 def test_hold_metadata_is_staged_but_private_hold_ledger_is_not(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);fixture(root,'same',[[1,2]])
   manifest=root/'src/data/football-atlas-release.json'
   value=json.loads(manifest.read_text());value['historyHolds']={'held':1,'matches':[{'league':'serie-a','date':'2026-11-01','home':'A','away':'B','state':'held'}]}
   manifest.write_text(json.dumps(value))
   write(root,'state/club-history-holds.json',{'holds':[{'code':'private'}]})
   paths=football_paths(root)
   self.assertIn(Path('src/data/football-atlas-release.json'),paths)
   self.assertNotIn(Path('state/club-history-holds.json'),paths)
   self.assertEqual(json.loads(manifest.read_text())['historyHolds']['held'],1)
 def test_regression_or_reordered_identities_are_rejected(self):
  with tempfile.TemporaryDirectory() as td:
   a=Path(td)/'a'; b=Path(td)/'b';fixture(a,'old',[[1,2]]);fixture(b,'new',[[1,2],[3,4]])
   preserve_history(a,b)
   fixture(b,'new',[[1,9]])
   with self.assertRaises(RuntimeError):preserve_history(a,b)
   fixture(b,'new',[[1,2]])
   write(b,'public/football-atlas/index-new.json',{'fixtures':[[1,2]],'teams':['B','A']})
   with self.assertRaises(RuntimeError):preserve_history(a,b)
 def test_invalid_paths_and_mixed_board_are_rejected(self):
  with tempfile.TemporaryDirectory() as td:
   p=Path(td);fixture(p,'ok',[]);self.assertEqual(len(football_paths(p)),10)
   write(p,'src/data/covered-leagues-release.json',{'baseBoardVersion':'old'})
   with self.assertRaises(RuntimeError):football_paths(p)
   (p/'src/data/covered-leagues-release.json').unlink()
   write(p,'src/data/football-atlas-release.json',{'indexUrl':'/football-atlas/../../secret.json'})
   with self.assertRaises(RuntimeError):football_paths(p)

class ReleaseIntegration(unittest.TestCase):
 def test_cli_release_retains_newer_ui_tennis_and_retry_commit(self):
  with tempfile.TemporaryDirectory() as td:
   root=Path(td);source=root/'source';source.mkdir();remote=root/'remote.git'
   def run(args,cwd=None,**kw):
    return subprocess.run(list(map(str,args)),cwd=cwd or source,check=True,capture_output=True,text=True).stdout
   run(['git','init','--bare',remote]);run(['git','init']);run(['git','config','user.name','test']);run(['git','config','user.email','test@example.invalid']);run(['git','remote','add','origin',remote])
   retired_file = 'public/football-atlas/fixtures/evidence-111111111111.json'
   retained_file = 'public/football-atlas/fixtures/evidence-222222222222.json'
   write(source,retired_file,{'old':True});write(source,retained_file,{'prior':True})
   fixture(source,'old',[[1,2]]);write(source,'src/ui.json',{'design':'current'});write(source,'src/tennis.json',{'version':'latest'})
   run(['git','add','.']);run(['git','commit','-m','live']);base=run(['git','rev-parse','HEAD']).strip();run(['git','push','origin','HEAD:live'])
   golden_ref='refs/heads/golden-with-speed-insights'
   write(source,'src/ui.json',{'design':'golden changes'})
   write(source,'vercel.json',{'git':{'deploymentEnabled':{'golden-with-speed-insights':False}}})
   run(['git','add','.']);run(['git','commit','-m','golden UI']);golden=run(['git','rev-parse','HEAD']).strip()
   run(['git','push','origin','HEAD:'+golden_ref])
   run(['git','checkout','-b','capture',base])
   run(['git','rm','--',retired_file])
   fixture(source,'new',[[1,2],[3,4]]);write(source,'src/ui.json',{'design':'obsolete'});write(source,'src/tennis.json',{'version':'obsolete'})
   run(['git','add','.']);run(['git','commit','-m','publisher'])
   deployment={'meta':{'gitCommitSha':base}}
   other = run(['git','rev-parse','HEAD']).strip()
   with self.assertRaisesRegex(RuntimeError,'outside golden'):
    stage_football(source,root/'state',{'meta':{'gitCommitSha':other}},run,validate=lambda root: None)
   def fail_preflight(target):
    raise RuntimeError('static budget exceeded')
   with self.assertRaisesRegex(RuntimeError,'static budget exceeded'):
    stage_football(source,root/'state',deployment,run,validate=fail_preflight)
   self.assertEqual(run(['git','ls-remote','origin',golden_ref]).split()[0],golden)
   target,branch,prior,sha=stage_football(source,root/'state',deployment,run,validate=lambda root: None)
   self.assertFalse((target/retired_file).exists());self.assertTrue((target/retained_file).exists())
   self.assertTrue(run(['git','show',base+':'+retired_file],target))
   self.assertEqual(prior,golden);self.assertEqual(json.loads((target/'src/ui.json').read_text()),{'design':'golden changes'});self.assertEqual(json.loads((target/'src/tennis.json').read_text()),{'version':'latest'})
   self.assertEqual(branch,'golden-with-speed-insights')
   self.assertEqual(run(['git','ls-remote','origin',golden_ref]).split()[0],sha)
   self.assertEqual(stage_football(source,root/'state',deployment,run,validate=lambda root: None)[-1],sha)
   self.assertEqual(run(['git','rev-parse',sha+'^'],target).strip(),golden)
   refs = run(['git','ls-remote','--heads','origin'])
   self.assertNotIn('codex/football-atlas-release-',refs)
   self.assertTrue((source/'public/football-atlas/index-old.json').exists())

   fixture(source,'latest',[[1,2],[3,4],[5,6]])
   run(['git','add','.']);run(['git','commit','-m','next football archive'])
   bot = run(['git','commit-tree',sha+'^{tree}','-p',sha,'-m','concurrent bot']).strip()
   published = []
   validated = []
   push_attempts = []
   def concurrent_run(args, cwd=None, **kwargs):
    if args[:3] == ['git','push','origin'] and str(args[3]).endswith(':'+golden_ref):
     push_attempts.append(args[3])
     if len(push_attempts) == 1:
      run(['git','push','origin',bot+':'+golden_ref])
    return run(args,cwd,**kwargs)
   def publish_once(config, helper, version, path, status):
    published.append(stage_football(Path(config['checkout']),root/'race',deployment,helper.run,
                                    validate=lambda checkout: validated.append(checkout)))
   helper = SimpleNamespace(run=concurrent_run)
   status = {}
   with patch.object(football,'publish_once',publish_once), \
        patch.object(football,'request_publisher_ops_alert') as alert:
    football.publish({'checkout':source,'stateDirectory':root/'race'},helper,'latest',
                     Path('public/football-atlas/index-latest.json'),status)
   alert.assert_not_called()
   self.assertEqual((len(push_attempts),len(validated),status['publicationAttempt']),(2,2,2))
   target, _, restored_base, final = published[0]
   self.assertEqual(restored_base,bot)
   self.assertEqual(run(['git','rev-parse',final+'^'],target).strip(),bot)
   self.assertEqual(run(['git','ls-remote','origin',golden_ref]).split()[0],final)

 def test_football_exhaustion_persists_failure_and_requests_one_alert(self):
  with tempfile.TemporaryDirectory() as td:
   root = Path(td)
   status = {}
   with patch.object(football,'publish_once',side_effect=football.GoldenAdvanced('golden moved')) as attempt, \
        patch.object(football,'request_publisher_ops_alert') as alert:
    with self.assertRaisesRegex(football.GoldenAdvanced,'3 attempts'):
     football.publish({'checkout':root,'stateDirectory':root},
                      SimpleNamespace(run=Mock()),'new',Path('public/index.json'),status)
   self.assertEqual(attempt.call_count,3)
   self.assertEqual(json.loads((root/'publish-status.json').read_text())['publicationAttempt'],3)
   alert.assert_called_once()

class DeploySwitchTests(unittest.TestCase):
 def test_data_jobs_only_build_when_the_switch_is_exactly_one(self):
  import atlas_production_release as release
  for value, expected in ((None, False), ('', False), ('0', False), ('true', False), ('1', True)):
   with self.subTest(value), patch.dict('os.environ', {} if value is None else {'PUBLISHER_DEPLOYS_NOW': value}):
    if value is None:
     __import__('os').environ.pop('PUBLISHER_DEPLOYS_NOW', None)
    self.assertIs(release.deploys_now(), expected)


if __name__=='__main__':unittest.main()


class GoldenFetchRetryTests(unittest.TestCase):
 """18 Dec: one dropped connection during the golden fetch cost the day's Return Atlas publication."""
 RESET = 'git failed (128): error: RPC failed; curl 56 Recv failure: Connection was reset\nfatal: early EOF'

 def test_network_drop_is_retried_then_succeeds(self):
  from atlas_production_release import fetch_golden
  calls, waits = [], []
  def run(args, root):
   calls.append(args)
   if len(calls) < 3: raise RuntimeError(self.RESET)
   return ''
  fetch_golden(run, '.', wait=waits.append)
  self.assertEqual(len(calls), 3)
  self.assertEqual(waits, [15, 45])
  self.assertTrue(all(c[:2] == ['git', 'fetch'] for c in calls))

 def test_network_drop_on_every_attempt_still_fails_loudly(self):
  from atlas_production_release import fetch_golden
  calls = []
  def run(args, root):
   calls.append(args); raise RuntimeError(self.RESET)
  with self.assertRaisesRegex(RuntimeError, 'Connection was reset'):
   fetch_golden(run, '.', wait=lambda s: None)
  self.assertEqual(len(calls), 3)

 def test_other_git_errors_are_not_retried(self):
  from atlas_production_release import fetch_golden
  calls = []
  def run(args, root):
   calls.append(args); raise RuntimeError("git failed (128): fatal: couldn't find remote ref refs/heads/x")
  with self.assertRaisesRegex(RuntimeError, "couldn't find remote ref"):
   fetch_golden(run, '.', wait=lambda s: None)
  self.assertEqual(len(calls), 1)

 def test_golden_base_fetches_through_the_retry(self):
  import atlas_production_release as apr
  with patch.object(apr, 'fetch_golden') as fetch, patch.object(apr, 'require_golden_head'):
   def run(args, root):
    if args[:2] == ['git', 'rev-parse']: return 'a' * 40 + '\n'
    if args[:2] == ['git', 'show']: return json.dumps({'git': {'deploymentEnabled': False}})
    return ''
   self.assertEqual(apr.golden_base(run, '.', 'a' * 40), 'a' * 40)
  fetch.assert_called_once()
