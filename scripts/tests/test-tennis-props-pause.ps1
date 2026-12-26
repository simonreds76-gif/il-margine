# Props files are paused only by a fresh off-season answer that is newer than the file. No messages are sent.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$root = Join-Path ([IO.Path]::GetTempPath()) ('test-props-pause-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force (Join-Path $root 'props') | Out-Null
$tokens = $null; $errors = $null
$ast = [Management.Automation.Language.Parser]::ParseFile((Join-Path $repo 'scripts/tennis-health-check.ps1'), [ref]$tokens, [ref]$errors)
if ($errors.Count) { throw ($errors | Out-String) }
foreach ($name in @('Read-JsonFile', 'Parse-DateTimeOffsetValue', 'Get-PropsPauseTime', 'Get-ArtifactHealth')) {
    $node = $ast.Find({ param($n) $n -is [Management.Automation.Language.FunctionDefinitionAst] -and $n.Name -eq $name }, $true)
    . ([scriptblock]::Create($node.Extent.Text))
}
foreach ($file in @('oncourt-am-refresh.ps1', 'oncourt-daily.ps1', '_lib/tennis_props_season.ps1')) {
    $null = [Management.Automation.Language.Parser]::ParseFile((Join-Path $repo ('scripts/' + $file)), [ref]$tokens, [ref]$errors)
    if ($errors.Count) { throw ($errors | Out-String) }
}
$PropsSeasonMaxHours = 36
$propsSeasonFile = Join-Path $root 'season-status.json'
$now = [DateTimeOffset]::Parse('2026-12-23T10:00:00+00:00')
'{"generated_at": "2026-12-08T10:22:32+00:00", "state": "CORE_RUN_FAILED", "structural_error": true}' | Set-Content (Join-Path $root 'props/health.json')
$config = @{ Name = 'props'; Path = 'props/health.json'; MaxAgeHours = 30; TimestampField = 'generated_at'; Props = $true }
function Assert-Status($expected, $case) {
    $got = (Get-ArtifactHealth $config $now).status
    if ($got -ne $expected) { throw "$case : expected $expected, got $got" }
}
function Set-Season($state, $at) { "{`"state`": `"$state`", `"generated_at`": `"$at`"}" | Set-Content $propsSeasonFile }
Assert-Status 'failed' 'no season answer'
Set-Season 'OFF_SEASON' '2026-12-23T09:00:00+00:00'; Assert-Status 'paused' 'fresh off-season answer'
Set-Season 'NO_FIXTURES' '2026-12-23T09:00:00+00:00'; Assert-Status 'paused' 'verified day without fixtures'
Set-Season 'IN_SEASON' '2026-12-23T09:00:00+00:00'; Assert-Status 'failed' 'season on'
Set-Season 'OFF_SEASON' '2026-12-21T21:00:00+00:00'; Assert-Status 'failed' 'old answer'
Set-Season 'OFF_SEASON' '2026-12-08T09:00:00+00:00'; Assert-Status 'failed' 'answer before the failure'
Set-Season 'OFF_SEASON' 'nonsense'; Assert-Status 'failed' 'unreadable answer'
Set-Season 'OFF_SEASON' '2026-12-23T09:00:00+00:00'
$config.Remove('Props'); Assert-Status 'failed' 'a file that is not props'
Remove-Item -Recurse -Force $root
Write-Host 'PASS: eight pause cases and four PowerShell syntax checks; no messages sent.'
