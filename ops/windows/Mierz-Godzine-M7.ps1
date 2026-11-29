param(
    [Parameter(Mandatory)][string]$Root,
    [Parameter(Mandatory)][string]$Python,
    [Parameter(Mandatory)][ValidatePattern('^run-m7-[a-z0-9-]+$')][string]$RunName,
    [Parameter(Mandatory)][ValidateSet('pooled','reference')][string]$Station,
    [Parameter(Mandatory)][int]$Workers,
    [Parameter(Mandatory)][int]$Batch,
    [Parameter(Mandatory)][long]$Offset,
    [Parameter(Mandatory)][long]$Limit,
    [Parameter(Mandatory)][string]$InputDirectory
)
$ErrorActionPreference='Stop'
$src=Join-Path $Root 'src'
$dst=Join-Path $Root $RunName
$clock=Join-Path $Root 'okno.json'
$window=Get-Content -Raw -LiteralPath $clock | ConvertFrom-Json
if ([DateTimeOffset]::UtcNow -ge [DateTimeOffset]::Parse($window.end_utc)) { throw 'Window ended' }
if (Test-Path -LiteralPath $dst) { throw 'Existing campaign evidence' }
if (Test-Path -LiteralPath (Join-Path $Root 'DEADLINE')) { throw 'Window has been closed' }
if ($Offset -lt 0 -or $Limit -lt 1 -or ($Offset + $Limit) -gt 2000000000) { throw 'Outside fixed input corpus' }
$env:TMP=Join-Path $Root 'tmp'
$env:TEMP=$env:TMP
$env:PYTHONDONTWRITEBYTECODE='1'
$env:PYTHONWARNINGS='ignore'
Set-Location -LiteralPath $src
& $Python -B -m transakcje.kampania_godzinna run $dst --clock $clock --input-dir $InputDirectory --station $Station --workers $Workers --batch-size $Batch --offset $Offset --limit $Limit
exit $LASTEXITCODE
