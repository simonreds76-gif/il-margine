# Off-season gate for the tennis props step (scripts/tennis_props_calendar.py).
# Fail-safe: any error or unexpected output means "run the props step as
# usual", so a broken gate can never hide a real props failure.
function Get-TennisPropsSeason([string]$Root, [string]$AsOf, [int]$DaysAhead = 3) {
    try {
        $output = & python (Join-Path $Root "scripts\tennis_props_calendar.py") --root $Root --as-of $AsOf --days-ahead $DaysAhead 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $output) { return $null }
        return (@($output)[-1] | ConvertFrom-Json)
    } catch {
        return $null
    }
}

function Test-TennisPropsOffSeason($Season) {
    return ($null -ne $Season -and $Season.state -eq "OFF_SEASON")
}
