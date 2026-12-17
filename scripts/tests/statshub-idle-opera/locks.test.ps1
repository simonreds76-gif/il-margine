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
