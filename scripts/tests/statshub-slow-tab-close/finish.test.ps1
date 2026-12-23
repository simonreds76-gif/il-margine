# Offline test: runs the finish tab check from a patched collector. Opens no browser.
param([Parameter(Mandatory)][string]$Collector)
$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
$file=Join-Path $Collector 'Run-Capture.ps1'
$ast=[System.Management.Automation.Language.Parser]::ParseFile($file,[ref]$tokens,[ref]$errors)
if($errors.Count){throw 'Parse errors'}
function Body([string]$name){
  $def=$ast.Find({param($n)$n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name},$true)
  if(!$def){throw ($name+' missing')}
  $def.Extent.Text
}
if(([IO.File]::ReadAllText($file)) -notmatch "if\(!\(Complete-TabGuard\) -and \`$rc -eq 0\)\{\`$rc=1\}"){throw 'Run does not use the second try'}
$script:alerts=0;$script:log=@();$script:slept=0
function Write-TabGuardAlert([string]$phase,[string]$reason,$remaining){$script:alerts++}
function Write-Launcher([string]$message){$script:log+=$message}
function Start-Sleep([int]$Seconds){$script:slept+=$Seconds}

# The real guard, pointed at an empty folder, always fails without touching a browser.
$root=Join-Path ([IO.Path]::GetTempPath()) ('tab-guard-'+[guid]::NewGuid()); [void](New-Item -ItemType Directory $root)
$Kind='props';$sweepFixtureLock=$true
try {
  . ([scriptblock]::Create((Body 'Invoke-TabGuard')))
  if((Invoke-TabGuard 'finish' -Quiet) -ne $false -or $script:alerts -ne 0){throw 'Quiet first try must fail without an alert'}
  if((Invoke-TabGuard 'finish') -ne $false -or $script:alerts -ne 1){throw 'Normal failure must alert once'}
} finally { Remove-Item -LiteralPath $root -Recurse -Force }

. ([scriptblock]::Create((Body 'Complete-TabGuard')))
function Try-Finish([bool[]]$answers){
  $script:answers=$answers;$script:calls=0;$script:slept=0;$script:log=@()
  function Invoke-TabGuard([string]$phase,[switch]$Quiet){$script:answers[$script:calls++]}
  Complete-TabGuard
}
if((Try-Finish @($true)) -ne $true -or $script:calls -ne 1 -or $script:slept -ne 0){throw 'Good first try must not wait'}
if((Try-Finish @($false,$true)) -ne $true -or $script:calls -ne 2 -or $script:slept -ne 15){throw 'Second try must rescue the run'}
if((Try-Finish @($false,$false)) -ne $false -or $script:calls -ne 2){throw 'Two failures must still fail the run'}
'ok: 6 checks passed'
