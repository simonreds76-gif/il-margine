# Offline test: extracts the two new functions from a patched collector and runs them with fakes.
param([Parameter(Mandatory)][string]$Collector)
$ErrorActionPreference='Stop'
$tokens=$null;$errors=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Collector 'Run-Capture.ps1'),[ref]$tokens,[ref]$errors)
if($errors.Count){throw ('Parse errors: '+($errors|ForEach-Object Message))}
$want=@('Write-OperaRestartAlert','Restart-WedgedOpera')
$defs=$ast.FindAll({param($n)$n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -in $want},$true)
if($defs.Count -ne 2){throw 'Patched functions not found'}
foreach($d in $defs){. ([scriptblock]::Create($d.Extent.Text))}
$text=[IO.File]::ReadAllText((Join-Path $Collector 'Run-Capture.ps1'))
if($text -notmatch "statshub-debug-probe\.cjs'\) \`$ws\.AbsoluteUri"){throw 'Probe call missing after the debugger check'}
if($text.IndexOf('statshub-debug-probe.cjs') -lt $text.IndexOf('$env:STATSHUB_LOCAL_DEBUG=$ws.AbsoluteUri')){throw 'Probe must run after the endpoint is verified'}

$script:root=Join-Path ([IO.Path]::GetTempPath()) ('wedged-'+[guid]::NewGuid())
New-Item -ItemType Directory -Path $script:root | Out-Null
$root=$script:root;$Kind='fixtureprops';$script:logLines=@()
function Write-Launcher([string]$m){$script:logLines+=$m}

# Alert line is valid JSON with the right code.
Write-OperaRestartAlert '{"action":"restart","failures":3}' 2>$null
$alert=Get-Content (Join-Path $root 'ops-alerts.jsonl') | ConvertFrom-Json
if($alert.code -ne 'OPERA_WEDGED_RESTART' -or $alert.component -ne 'statshub-opera'){throw 'Bad alert line'}

# Only dedicated PIDs are closed and then force-stopped when they do not exit.
$script:alive=@(111,222);$script:stopped=@()
function Get-Dedicated{@($script:alive|ForEach-Object{[pscustomobject]@{ProcessId=$_}})}
function Get-Process{param($Id,$ErrorAction)[pscustomobject]@{MainWindowHandle=[IntPtr]::Zero}}
function Start-Sleep{param($Milliseconds)}
function Stop-Process{param($Id,[switch]$Force,$ErrorAction)$script:stopped+=$Id;$script:alive=@($script:alive|Where-Object{$_ -ne $Id})}
Restart-WedgedOpera
if(($script:stopped -join ',') -ne '111,222'){throw ('Wrong processes stopped: '+($script:stopped -join ','))}
if($script:logLines[-1] -ne 'OPERA_CLOSED_FOR_RESTART'){throw 'Missing closed log line'}

# A process that will not die is reported, not hidden.
$script:alive=@(333);$script:logLines=@()
function Stop-Process{param($Id,[switch]$Force,$ErrorAction)}
Restart-WedgedOpera
if($script:logLines[-1] -ne 'OPERA_RESTART_INCOMPLETE'){throw 'Stuck process not reported'}
Remove-Item -Recurse -Force $root
'ok: 4 checks passed'
