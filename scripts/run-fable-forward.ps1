param(
    [Parameter(Mandatory=$true)][string] $ArchiveRepo,
    [Parameter(Mandatory=$true)][string] $AliasInputs,
    [Parameter(Mandatory=$true)][string] $Python,
    [string] $Root = 'D:\IlMargine',
    [datetime] $Last = (Get-Date).Date,
    [datetime] $First = $Last.AddDays(-14),
    [string] $Output = (Join-Path $Root 'benchmark\fable-shots\forward')
)
$ErrorActionPreference = 'Stop'
$base = Join-Path $Root 'tmp\fable-forward-run'
New-Item -ItemType Directory -Path $base -Force | Out-Null
$base = (Resolve-Path -LiteralPath $base).Path
$stage = Join-Path $base ([guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $stage | Out-Null
$stage = (Resolve-Path -LiteralPath $stage).Path
if ([IO.Path]::GetDirectoryName($stage) -ne $base) {
    throw 'Forward scratch directory is outside its workspace.'
}
$env:TEMP = $stage
$env:TMP = $stage
$env:SQLITE_TMPDIR = $stage
$env:GIT_TERMINAL_PROMPT = '0'
$env:GCM_INTERACTIVE = 'never'
$logs = Join-Path $Root 'benchmark\fable-shots\forward-runtime\logs'
New-Item -ItemType Directory -Path $logs -Force | Out-Null
$log = Join-Path $logs ((Get-Date -Format 'yyyyMMdd-HHmmss') + '.log')
Start-Transcript -LiteralPath $log | Out-Null
try {
    git -C $ArchiveRepo fetch --filter=blob:none origin main
    if ($LASTEXITCODE -ne 0) { throw 'The private identity archive could not be fetched.' }

    $archiveCommit = git -C $ArchiveRepo rev-parse FETCH_HEAD
    if ($LASTEXITCODE -ne 0 -or $archiveCommit -notmatch '^[0-9a-f]{40}$') { throw 'The private identity commit is invalid.' }

    $tar = Join-Path $stage 'identity.tar'
    $paths = @('identity/clubs.json','identity/players.json','identity/leagues.json','identity/review.json',
               'identity/club-observations','registry/state.json')
    $movi = 'prices/moviodds-bet365-props'
    $moviDays = git -C $ArchiveRepo ls-tree -d -r --name-only $archiveCommit -- $movi
    if ($LASTEXITCODE -ne 0) { throw 'The MoviOdds archive dates could not be listed.' }
    # Include capture days before the fixture window because a match can be priced several days early.
    $firstCapture = $First.AddDays(-14).ToString('yyyy-MM-dd')
    $lastCapture = $Last.ToString('yyyy-MM-dd')
    $paths += @($moviDays | Where-Object {
        $_ -match '^prices/moviodds-bet365-props/(\d{4}-\d{2}-\d{2})$' -and
            $Matches[1] -ge $firstCapture -and $Matches[1] -le $lastCapture
    })
    git -C $ArchiveRepo archive -o $tar $archiveCommit @paths
    if ($LASTEXITCODE -ne 0) { throw 'The private identity and MoviOdds files could not be staged.' }

    tar.exe -xf $tar -C $stage
    if ($LASTEXITCODE -ne 0) { throw 'The private identity extract did not unpack.' }
    Set-Content -LiteralPath (Join-Path $stage 'revision.txt') -Value $archiveCommit -Encoding Ascii
    $forward = @((Join-Path $PSScriptRoot 'fable_forward.py'), '--archive', $stage, '--golden', $AliasInputs,
                 '--first', $First.ToString('yyyy-MM-dd'), '--last', $lastCapture,
                 '--props', (Join-Path $Root 'benchmark\statshub-props'),
                 '--value', (Join-Path $Root 'benchmark\statshub'),
                 '--warehouse', (Join-Path $Root 'private-archive\football-warehouse\football.sqlite3'),
                 '--out', $Output)
    & $Python -E -s -B @forward
    if ($LASTEXITCODE -ne 0) { throw "Forward join exited with code $LASTEXITCODE." }
}
finally {
    Stop-Transcript | Out-Null
    if ((Test-Path -LiteralPath $stage) -and [IO.Path]::GetDirectoryName($stage) -eq $base) {
        Remove-Item -LiteralPath $stage -Recurse -Force
    }
}
