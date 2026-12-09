# Logging is observational: a reader's file lock must not fail a tennis step.
if (-not (Get-Variable TennisLogRetryAfter -Scope Script -ErrorAction SilentlyContinue)) {
    $script:TennisLogRetryAfter = @{}
}
function Write-TennisLogLine {
    param([Parameter(Mandatory=$true)][string]$Path,
          [Parameter(Mandatory=$true)][AllowEmptyString()][string]$Line)
    $bytes = (New-Object Text.UTF8Encoding($false)).GetBytes($Line + [Environment]::NewLine)
    $logKey = [IO.Path]::GetFullPath($Path)
    $coolingDown = $script:TennisLogRetryAfter.ContainsKey($logKey) -and [DateTime]::UtcNow -lt $script:TennisLogRetryAfter[$logKey]
    $attemptLimit = if ($coolingDown) { 1 } else { 4 }
    for ($attempt=0; $attempt -lt $attemptLimit; $attempt++) {
        $stream = $null
        try {
            $stream = [IO.File]::Open($Path, [IO.FileMode]::Append, [IO.FileAccess]::Write,
                ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
            $stream.Write($bytes, 0, $bytes.Length)
            $stream.Flush()
            $script:TennisLogRetryAfter.Remove($logKey)
            return $true
        } catch [IO.IOException] {
            if ($attempt -lt ($attemptLimit - 1)) { Start-Sleep -Milliseconds 100 }
        } catch {
            break
        } finally {
            if ($null -ne $stream) { try { $stream.Dispose() } catch {} }
        }
    }
    # The orchestrator already prints the line to its process output; runtime
    # step JSON remains the authoritative success/failure record.
    if (-not $coolingDown) {
        $script:TennisLogRetryAfter[$logKey] = [DateTime]::UtcNow.AddSeconds(30)
        Write-Warning 'Tennis log append unavailable; process output and runtime receipts remain available.' -WarningAction Continue
    }
    return $false
}
