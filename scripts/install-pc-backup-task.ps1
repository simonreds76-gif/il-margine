param(
  [string]$RootPath = (Split-Path -Parent $PSScriptRoot),
  [string]$Python = 'C:\Python314\python.exe',
  [string]$At = '23:10'
)
# Registers the weekly hidden PC backup (Sundays, UK time). Runs late if the PC was off.
# Needs: restic + rclone on PATH, rclone remote 'mega-backup', and 'pc_backup.py init' done first.
$ErrorActionPreference = 'Stop'
$RootPath = (Resolve-Path -LiteralPath $RootPath).Path
foreach ($tool in @('restic', 'rclone')) {
  if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { throw "$tool is not on PATH" }
}
$blob = Join-Path $env:USERPROFILE '.ilmargine-backup\restic-password.dpapi'
if (-not (Test-Path -LiteralPath $blob)) { throw "Backup password not set up: run '$Python scripts\pc_backup.py init' first" }

$launcherDir = Join-Path $RootPath 'data/task-launchers'
New-Item -ItemType Directory -Force -Path $launcherDir | Out-Null
$launcher = Join-Path $launcherDir 'IlMargine-PCBackup.vbs'
$script = Join-Path $RootPath 'scripts/pc_backup.py'
$command = '"' + $Python + '" "' + $script + '" run'
$content = @"
Set shell = CreateObject("WScript.Shell")
shell.CurrentDirectory = "$($RootPath.Replace('"','""'))"
result = shell.Run("$($command.Replace('"','""'))", 0, True)
WScript.Quit result
"@
[System.IO.File]::WriteAllText($launcher, $content, (New-Object System.Text.UTF8Encoding($false)))

$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32/wscript.exe') -Argument ('//B //NoLogo "' + $launcher + '"') -WorkingDirectory $RootPath
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'IlMargine-PCBackup' -Action $action -Trigger $trigger -Settings $settings -Description 'Weekly encrypted backup of irreplaceable Il Margine files to MEGA (restic). Reports to ops Telegram.' -Force | Out-Null
$task = Get-ScheduledTask -TaskName 'IlMargine-PCBackup'
'{0} | {1} | next run {2:yyyy-MM-dd HH:mm}' -f $task.TaskName, $task.State, ($task | Get-ScheduledTaskInfo).NextRunTime
