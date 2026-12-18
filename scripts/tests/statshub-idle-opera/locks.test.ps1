param([Parameter(Mandatory)][string]$Collector)
$ErrorActionPreference='Stop'
function Assert-True($ok,[string]$message){if(!$ok){throw $message}}
$parseErrors=$null;$tokens=$null
$ast=[System.Management.Automation.Language.Parser]::ParseFile((Join-Path $Collector 'Run-Capture.ps1'),[ref]$tokens,[ref]$parseErrors)
Assert-True ($parseErrors.Count -eq 0) 'Launcher parse failed'
$fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Invoke-IdleOperaClose'},$true)
Assert-True ($null -ne $fn) 'Missing idle-close function'
. ([scriptblock]::Create($fn.Extent.Text))
$root=Join-Path $Collector 'test-locks'
[void](New-Item -ItemType Directory -Path $root -Force)
$log=Join-Path $root 'launcher.log'
[IO.File]::WriteAllText($log,'fixture test')
foreach($name in 'fixture-capture.lock','capture.lock','opera-bootstrap.lock'){[IO.File]::WriteAllText((Join-Path $root $name),'')}
$script:calls=0
$script:allowed=$true
$script:notes=@()
function Test-LocalOperaPort { $true }
function Test-ScoringRunway { $script:allowed }
function Request-DedicatedOperaClose { $script:calls++; 'close_requested' }
function Write-Launcher([string]$message){$script:notes+=@($message)}
function Set-Quiet { (Get-Item -LiteralPath $log).LastWriteTimeUtc=[datetime]::UtcNow.AddMinutes(-9) }
$Smoke=$false
$Kind='fixtureprops'
Invoke-IdleOperaClose
Assert-True ($calls -eq 0) 'Default must be off'
[IO.File]::WriteAllText((Join-Path $root 'idle-opera-close.enabled'),'')
Set-Quiet
$Smoke=$true
Invoke-IdleOperaClose
Assert-True ($calls -eq 0) 'Smoke run must not close'
$Smoke=$false
(Get-Item -LiteralPath $log).LastWriteTimeUtc=[datetime]::UtcNow
Invoke-IdleOperaClose
Assert-True ($calls -eq 0) 'Recent activity must keep Opera open'
Set-Quiet
$script:allowed=$false
Invoke-IdleOperaClose
Assert-True ($calls -eq 0) 'Unsafe runway must keep Opera open'
$script:allowed=$true
foreach($name in 'fixture-capture.lock','capture.lock','opera-bootstrap.lock'){
 $held=[IO.File]::Open((Join-Path $root $name),'Open','ReadWrite','None')
 try{Invoke-IdleOperaClose;Assert-True ($calls -eq 0) "Must not close under $name"}finally{$held.Dispose()}
}
Invoke-IdleOperaClose
Assert-True ($calls -eq 1 -and $notes -contains 'OPERA_IDLE_CLOSE close_requested') 'Expected exactly one graceful request and receipt'
foreach($name in 'fixture-capture.lock','capture.lock','opera-bootstrap.lock'){
 $held=[IO.File]::Open((Join-Path $root $name),'Open','ReadWrite','None');$held.Dispose()
}
'PowerShell mocked idle-close tests passed'

# Mock only process inspection and time. Never open or close a real browser.
foreach($name in 'Wait-IdleOperaHandoff','Test-IdleOperaOwnerStillRunning'){
  $fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name},$true)
  Assert-True ($null -ne $fn) "Missing handoff function: $name"
  . ([scriptblock]::Create($fn.Extent.Text))
}
$launcher=$ast.Extent.Text
$bootstrapCheck=$launcher.IndexOf("throw 'Timed out waiting for dedicated Opera startup'")
$handoff=$launcher.IndexOf('Wait-IdleOperaHandoff 10000')
$listener=$launcher.IndexOf('$localListeners=@(')
Assert-True ($bootstrapCheck -ge 0 -and $bootstrapCheck -lt $handoff -and $handoff -lt $listener) 'Resolve idle shutdown under the bootstrap lock before looking up the debugger'
$marker=Join-Path $root 'idle-opera-closing.json'
[IO.File]::WriteAllText($marker,'{"pid":4321,"started":123}')
$script:poll=0
$script:lingering=$true
function Test-IdleOperaOwnerStillRunning($record){
  Assert-True ($record.pid -eq 4321 -and $record.started -eq 123) 'Check the exact identity recorded before close'
  $script:poll++
  return ($script:lingering -or $script:poll -lt 3)
}
function Start-Sleep { param($Milliseconds) }
Assert-True (!(Wait-IdleOperaHandoff 0) -and (Test-Path -LiteralPath $marker)) 'Lingering owner must block reuse and keep the marker for the next run'
$script:poll=0
$script:lingering=$false
Assert-True ((Wait-IdleOperaHandoff 500) -and $script:poll -eq 3 -and !(Test-Path -LiteralPath $marker)) 'Wait for the same owner to exit, then allow normal startup'
Assert-True (Wait-IdleOperaHandoff 0) 'No shutdown in progress must not add a wait'
[IO.File]::WriteAllText($marker,'{}')
try { $bad=Wait-IdleOperaHandoff 0 } catch { $bad=$false }
Assert-True (!$bad -and (Test-Path -LiteralPath $marker)) 'An unreadable shutdown identity must not allow reuse'
[IO.File]::Delete($marker)
'PowerShell mocked shutdown handoff tests passed'

$fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq 'Publish-IdleOperaMarker'},$true)
Assert-True ($null -ne $fn) 'Missing atomic marker publisher'
. ([scriptblock]::Create($fn.Extent.Text))
$temp=$marker+'.tmp'
[IO.File]::WriteAllText($temp,'{"pid":')
Assert-True (Wait-IdleOperaHandoff 0) 'An interrupted temp write must not hold startup'
$handle=[IO.File]::Open($temp,'Open','ReadWrite','None')
$failed=$false
try { Publish-IdleOperaMarker $marker '{"pid":4321,"started":123}' } catch { $failed=$true } finally { $handle.Dispose() }
Assert-True ($failed -and !(Test-Path -LiteralPath $marker)) 'A failed temp write must not publish a marker'
Publish-IdleOperaMarker $marker '{"pid":4321,"started":123}'
Assert-True (([IO.File]::ReadAllText($marker) | ConvertFrom-Json).pid -eq 4321 -and !(Test-Path -LiteralPath $temp)) 'Only a complete marker is published'
$failed=$false
try { Publish-IdleOperaMarker $marker '{"pid":1111,"started":456}' } catch { $failed=$true }
Assert-True ($failed -and ([IO.File]::ReadAllText($marker) | ConvertFrom-Json).pid -eq 4321) 'Never overwrite an existing shutdown hold'
[IO.File]::Delete($marker)
[IO.File]::Delete($temp)
'PowerShell interrupted marker publication tests passed'

# A close request may have been accepted but not taken effect. Keep the
# shutdown protection until the grace period and a fresh ownership check pass.
foreach($name in 'Get-Dedicated','Test-LingeringIdleOperaReusable'){
  $fn=$ast.Find({param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name},$true)
  Assert-True ($null -ne $fn) "Missing recovery function: $name"
  . ([scriptblock]::Create($fn.Extent.Text))
}
$pinnedOperaRoot=Join-Path $Collector 'browser-runtime'
$profile=Join-Path $Collector 'profile\opera'
$procRow=[pscustomobject]@{ProcessId=4321;ExecutablePath=(Join-Path $pinnedOperaRoot '130.0.5847.12\opera.exe');CommandLine=('--user-data-dir="'+$profile+'" --remote-debugging-port=9222')}
function Get-CimInstance {
  param($ClassName,$Filter)
  $procRow
  [pscustomobject]@{ProcessId=4322;ExecutablePath=(Join-Path $Collector 'Opera-Personal\opera.exe');CommandLine=$procRow.CommandLine}
  [pscustomobject]@{ProcessId=4323;ExecutablePath=(Join-Path $Collector 'browser-runtime-extra\130.0.5847.12\opera.exe');CommandLine=$procRow.CommandLine}
  [pscustomobject]@{ProcessId=4324;ExecutablePath=$procRow.ExecutablePath;CommandLine=($procRow.CommandLine+' --type=renderer')}
  [pscustomobject]@{ProcessId=4325;ExecutablePath=$procRow.ExecutablePath;CommandLine=('--user-data-dir="'+$profile+'-other" --remote-debugging-port=9222')}
}
Assert-True (@(Get-Dedicated).Count -eq 1 -and (Get-Dedicated).ProcessId -eq 4321) 'Get-Dedicated must reject personal Opera, a path lookalike, helpers and the wrong profile'
$script:ownerPid=4321
$script:binding='127.0.0.1'
$script:responding=$true
$script:processStart=[datetime]::new(123,[DateTimeKind]::Utc)
function Get-NetTCPConnection {
  param($LocalPort,$State,$ErrorAction)
  Assert-True ($LocalPort -eq 9222 -and $State -eq 'Listen') 'Check the actual debugging listener'
  [pscustomobject]@{OwningProcess=$script:ownerPid;LocalAddress=$script:binding}
}
function Get-Process {
  param($Id,$ErrorAction)
  Assert-True ($Id -eq 4321) 'Re-examine only the original browser'
  $mock=[pscustomobject]@{Responding=$script:responding;HasExited=$false;StartTime=$script:processStart}
  $mock | Add-Member -MemberType ScriptMethod -Name Dispose -Value {}
  $mock
}
$script:lingering=$true
[IO.File]::WriteAllText($marker,'{"pid":4321,"started":123}')
Assert-True (!(Wait-IdleOperaHandoff 0) -and (Test-Path -LiteralPath $marker)) 'An accepted close keeps its hold during the grace period'
(Get-Item -LiteralPath $marker).LastWriteTimeUtc=[datetime]::UtcNow.AddSeconds(-125)
$script:responding=$false
Assert-True (!(Wait-IdleOperaHandoff 0) -and (Test-Path -LiteralPath $marker)) 'An unresponsive owner must not be reused'
$script:responding=$true
$script:ownerPid=1111
Assert-True (!(Wait-IdleOperaHandoff 0) -and (Test-Path -LiteralPath $marker)) 'A different 9222 owner fails closed'
$script:ownerPid=4321
$script:binding='0.0.0.0'
Assert-True (!(Wait-IdleOperaHandoff 0) -and (Test-Path -LiteralPath $marker)) 'A non-loopback listener fails closed'
$script:binding='127.0.0.1'
$script:processStart=[datetime]::new(124,[DateTimeKind]::Utc)
Assert-True (!(Wait-IdleOperaHandoff 0) -and (Test-Path -LiteralPath $marker)) 'A reused PID cannot clear the marker'
$script:processStart=[datetime]::new(123,[DateTimeKind]::Utc)
Assert-True ((Wait-IdleOperaHandoff 0) -and !(Test-Path -LiteralPath $marker) -and $notes -contains 'OPERA_IDLE_CLOSE aborted') 'A responsive same-PID loopback owner after two minutes must resume normal reuse and log aborted'
'PowerShell mocked two-minute recovery and pinned ownership tests passed'
