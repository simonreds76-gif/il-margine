# Offline test: runs Get-LauncherErrorReason from a patched collector. Opens no browser.
param([Parameter(Mandatory)][string]$Collector)
$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
$file=Join-Path $Collector 'Run-Capture.ps1'
$ast=[System.Management.Automation.Language.Parser]::ParseFile($file,[ref]$tokens,[ref]$errors)
if($errors.Count){throw 'Parse errors'}
$def=$ast.Find({param($n)$n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Get-LauncherErrorReason'},$true)
if(!$def){throw 'Get-LauncherErrorReason missing'}
. ([scriptblock]::Create($def.Extent.Text))
if(([IO.File]::ReadAllText($file)) -notmatch "'VISIBLE_LAUNCHER_ERROR reason='\+\(Get-LauncherErrorReason \`$_\)"){throw 'Catch does not log the reason'}
function Reason([string]$m){try{throw $m}catch{Get-LauncherErrorReason $_}}
if((Reason 'No local debugger response') -notmatch '^No local debugger response line=\d+$'){throw 'Reason or line lost'}
if((Reason "a`r`nb") -notmatch '^a b line='){throw 'Must stay on one line'}
if((Reason 'x ws://127.0.0.1:9222/devtools/browser/secret-id y') -match 'secret-id'){throw 'Debugger address leaked'}
if((Reason ('z'*900)).Length -gt 230){throw 'Too long'}
'ok: 4 checks passed'
