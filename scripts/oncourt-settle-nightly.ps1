param(
    [switch]$CooperativeLock,
    [switch]$IncludeHistoricalClv
)

# Il Margine - Nightly Tennis Settlement (runs daily after matches)
# Settles strict + shadow lanes and refreshes performance summaries.

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
. (Join-Path $root "scripts\use-local-python.ps1") -RepoRoot $root
. (Join-Path $root "scripts\tennis-priority.ps1")

function Invoke-HistoryStep {
    if ($CooperativeLock) { Invoke-TennisHistoryPython @args }
    else { & python @args; $global:LASTEXITCODE = $LASTEXITCODE }
}

$dataDir = Join-Path $root "data"
New-Item -ItemType Directory -Force -Path $dataDir | Out-Null

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
$logFile = Join-Path $dataDir "oncourt-settle-nightly.log"

if ([string]::IsNullOrWhiteSpace($env:STRICT_POLICY_VOLUME_MODE)) { $env:STRICT_POLICY_VOLUME_MODE = "volume_200" }
$volumeMode = "$env:STRICT_POLICY_VOLUME_MODE".ToLower()
if ([string]::IsNullOrWhiteSpace($volumeMode)) { $volumeMode = "off" }

function Get-VolumeShadowConfig([string]$mode) {
    switch ($mode) {
        "volume_200" { return @{ Tag = "volume200"; Label = "ATP ML Research"; Profile = "volume_200" } }
        "volume_275" { return @{ Tag = "volume275"; Label = "Volume 275"; Profile = "volume_275" } }
        default { return $null }
    }
}

$volumeCfg = Get-VolumeShadowConfig $volumeMode

function Log($msg) {
    $line = "$(Get-Date -Format 'HH:mm:ss') $msg"
    Write-Host $line
    Add-Content -Path $logFile -Value $line
}

Log "============================================"
Log "  Nightly tennis settlement started at $timestamp"
Log "============================================"

Log "=== Step 1/13: Settle strict signals (production CSV) ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-signals settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 2/13: Settle strict signals (internal 5% CSV) ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-internal-5pct-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-signals-internal-5pct settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 3/13: Settle strict signals (overlay compare CSV) ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-overlay-compare.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-signals overlay-compare settlement failed (exit $LASTEXITCODE), continuing..."
}

if ($null -ne $volumeCfg) {
    Log "=== Step 4/13: Settle $($volumeCfg.Label) shadow CSV ==="
    Invoke-HistoryStep scripts\settle-strict-signals.py --csv "data\backtest\strict-signals-$($volumeCfg.Tag)-archive.csv" 2>&1 | ForEach-Object { Log $_ }
    if ($LASTEXITCODE -ne 0) {
        Log "WARNING: strict-signals-$($volumeCfg.Tag) settlement failed (exit $LASTEXITCODE), continuing..."
    }
} else {
    Log "=== Step 4/13: Volume settlement skipped (STRICT_POLICY_VOLUME_MODE=$volumeMode) ==="
}

Log "=== Step 5/13: Settle spread v1 shadow CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-spreadv1-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-signals-spreadv1 settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 6/13: Settle legacy spread shadow CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-spreadshadow-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-signals-spreadshadow settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 6b/13: Settle Grand Slam BO5 zero-stake evidence CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-slam-bo5-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: slam_bo5 evidence settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 7/13: Clay calibrated legacy settlement removed after failed ROI audit ==="

Log "=== Step 7b/13: Settle Challenger ML v2 prospective evidence CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-challenger-ml-v2-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: challenger_ml settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 7c/13: Settle clay-fav CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-clay-fav-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: clay-fav settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 7d/13: Settle clay bo3 CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-clay_bo3-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: clay_bo3 settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 7e/13: Settle grass bo3 CSV ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\strict-signals-grass_bo3-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: grass_bo3 settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 7f/13: Settle CPI speed shadow CSV ==="
$cpiSpeedArchivePath = "data\backtest\strict-signals-cpi_speed-archive.csv"
$cpiSpeedLegacyPath = "data\backtest\strict-signals-cpi_speed.csv"
if (-not (Test-Path $cpiSpeedArchivePath) -and (Test-Path $cpiSpeedLegacyPath)) {
    Copy-Item -Path $cpiSpeedLegacyPath -Destination $cpiSpeedArchivePath
    Log "Seeded CPI speed archive from legacy mirror for first settlement run."
}
Invoke-HistoryStep scripts\settle-strict-signals.py --csv $cpiSpeedArchivePath 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: cpi_speed_shadow settlement failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 8/13: Strict policy settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-archive.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance failed (exit $LASTEXITCODE), continuing..."
}

if ($null -ne $volumeCfg) {
    Log "=== Step 9/13: $($volumeCfg.Label) settled performance ==="
    Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals "data\backtest\strict-signals-$($volumeCfg.Tag)-archive.csv" --compare "data\backtest\strict-signals-$($volumeCfg.Tag)-compare.csv" --report-txt "data\backtest\strict-policy-performance-$($volumeCfg.Tag)-weekly.txt" --summary-csv "data\backtest\strict-policy-performance-$($volumeCfg.Tag)-weekly.csv" 2>&1 | ForEach-Object { Log $_ }
    if ($LASTEXITCODE -ne 0) {
        Log "WARNING: strict-policy-performance $($volumeCfg.Profile) failed (exit $LASTEXITCODE), continuing..."
    }
} else {
    Log "=== Step 9/13: Volume performance skipped (STRICT_POLICY_VOLUME_MODE=$volumeMode) ==="
}

Log "=== Step 10/13: Spread v1 shadow settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-spreadv1-archive.csv --compare data\backtest\strict-signals-spreadv1-compare.csv --report-txt data\backtest\strict-policy-performance-spreadv1-weekly.txt --summary-csv data\backtest\strict-policy-performance-spreadv1-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance spread_v1_shadow failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 11/13: Legacy spread shadow settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-spreadshadow-archive.csv --compare data\backtest\strict-signals-spreadshadow-compare.csv --report-txt data\backtest\strict-policy-performance-spreadshadow-weekly.txt --summary-csv data\backtest\strict-policy-performance-spreadshadow-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance spread_shadow failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 11b/13: Grand Slam BO5 zero-stake evidence performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-slam-bo5-archive.csv --report-txt data\backtest\strict-policy-performance-slam-bo5-weekly.txt --summary-csv data\backtest\strict-policy-performance-slam-bo5-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance slam_bo5 failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 12/13: Clay calibrated legacy performance removed after failed ROI audit ==="

Log "=== Step 12b/13: Challenger ML v2 prospective performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-challenger-ml-v2-archive.csv --report-txt data\backtest\strict-policy-performance-challenger-ml-v2-weekly.txt --summary-csv data\backtest\strict-policy-performance-challenger-ml-v2-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance challenger_ml_shadow failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 12c/13: Clay-fav settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-clay-fav-archive.csv --report-txt data\backtest\strict-policy-performance-clay-fav-weekly.txt --summary-csv data\backtest\strict-policy-performance-clay-fav-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance spread_v1_clay_fav failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 12d/13: Clay bo3 settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-clay_bo3-archive.csv --report-txt data\backtest\strict-policy-performance-clay_bo3-weekly.txt --summary-csv data\backtest\strict-policy-performance-clay_bo3-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance clay_bo3 failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 12e/13: Grass bo3 settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-grass_bo3-archive.csv --report-txt data\backtest\strict-policy-performance-grass_bo3-weekly.txt --summary-csv data\backtest\strict-policy-performance-grass_bo3-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance grass_bo3 failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Step 13/13: CPI speed shadow settled performance ==="
Invoke-HistoryStep scripts\strict-policy-performance.py --days 7 --signals data\backtest\strict-signals-cpi_speed-archive.csv --report-txt data\backtest\strict-policy-performance-cpi_speed-weekly.txt --summary-csv data\backtest\strict-policy-performance-cpi_speed-weekly.csv 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: strict-policy-performance cpi_speed_shadow failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Post-step: Settle saved props and paired model evidence ==="
Invoke-HistoryStep scripts\tennis-settle-model-evidence.py 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) { throw "Tennis evidence settlement failed; inspect the settlement log" }

Log "=== Post-step: Tennis shadow proof report ==="
Invoke-HistoryStep scripts\tennis-shadow-proof-report.py 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: tennis-shadow-proof-report failed (exit $LASTEXITCODE), continuing..."
}

Log "=== Post-step: Settle extreme model/market gap hypotheses ==="
Invoke-HistoryStep scripts\settle-strict-signals.py --csv data\backtest\tennis-model-market-gap-archive.csv --no-backup 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: extreme-gap hypothesis settlement failed (exit $LASTEXITCODE), continuing..."
}

# Full-history CLV scans run in the existing weekly job, not every night.
# Daily settlements and the last published CLV evidence remain available.
if ($IncludeHistoricalClv) {
    Log "=== Post-step: Extreme-gap ML closing-line audit ==="
    Invoke-HistoryStep scripts\audit-strict-clv.py --signals data\backtest\tennis-model-market-gap-archive.csv --bet-type match --detail-csv data\backtest\tennis-model-market-gap-clv-ml.csv --summary-txt data\backtest\tennis-model-market-gap-clv-ml.txt --unmatched-csv data\backtest\tennis-model-market-gap-clv-ml-unmatched.csv 2>&1 | ForEach-Object { Log $_ }
    if ($LASTEXITCODE -ne 0) {
        Log "WARNING: extreme-gap ML CLV audit failed (exit $LASTEXITCODE), continuing..."
    }

    Log "=== Post-step: Extreme-gap spread closing-line audit ==="
    Invoke-HistoryStep scripts\audit-strict-clv.py --signals data\backtest\tennis-model-market-gap-archive.csv --bet-type spread --detail-csv data\backtest\tennis-model-market-gap-clv-spread.csv --summary-txt data\backtest\tennis-model-market-gap-clv-spread.txt --unmatched-csv data\backtest\tennis-model-market-gap-clv-spread-unmatched.csv 2>&1 | ForEach-Object { Log $_ }
    if ($LASTEXITCODE -ne 0) {
        Log "WARNING: extreme-gap spread CLV audit failed (exit $LASTEXITCODE), continuing..."
    }
} else {
    Log "Historical closing-price audits deferred to existing weekly refresh; saved reports retained."
}

Log "=== Post-step: Extreme model/market gap report ==="
Invoke-HistoryStep scripts\tennis-model-market-gap-report.py 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) {
    Log "WARNING: extreme-gap report failed (exit $LASTEXITCODE), continuing..."
}

Log "============================================"
Log "=== Elo Rebuild: settle exact-fixture paper evidence ==="
Invoke-HistoryStep scripts\tennis_elo_shadow.py --settle-only 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) { Log "WARNING: Elo Rebuild settlement needs review; continuing existing pipeline" }

Invoke-HistoryStep scripts\tennis_breakpoint_results.py 2>&1 | ForEach-Object { Log $_ }
Invoke-HistoryStep scripts\tennis_breakpoint_forward.py --settle-only 2>&1 | ForEach-Object { Log $_ }
if ($LASTEXITCODE -ne 0) { Log "WARNING: break-point result evidence needs review; no signals changed" }

# Keep historical paper calculations out of the 120-second Monitor transport.
# Existing nightly work; yield the shared lock between reports for Admin refreshes.
foreach ($paperReport in @("indoor", "match-shape", "first-return")) {
    Log "=== Paper report settlement: $paperReport ==="
    Invoke-HistoryStep scripts\tennis-evidence-snapshot.py --refresh-report $paperReport 2>&1 | ForEach-Object { Log $_ }
    if ($LASTEXITCODE -ne 0) { Log "WARNING: $paperReport report refresh failed; saved evidence retained" }
}

Log "  Nightly tennis settlement finished at $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
Log "============================================"
