[CmdletBinding()]
param([ValidateSet('status','sample','stop','resume','watch')][string]$Action='status')
$ErrorActionPreference='Stop'
$lab=$PSScriptRoot
$python=Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $python=[IO.Path]::GetFullPath((Join-Path $lab '..\..\..\..\AppData\Local\Programs\Python\Python312\python.exe'))
}
$project=Join-Path $lab 'operacje\project'
$dataset=Join-Path $lab 'campaign-v2'
$watcher=Join-Path $lab 'Nadzor-Miliona.py'
Push-Location -LiteralPath $project
try {
    if ($Action -in 'resume','stop') {
        & $python -B $watcher $Action --lab $lab
    } elseif ($Action -eq 'watch') {
        & $python -B $watcher detach --lab $lab
    } else {
        & $python -B -m transakcje.million_passive $Action --out $dataset
    }
    if ($LASTEXITCODE -ne 0) {throw ('CLI exit '+$LASTEXITCODE)}
} finally {
    Pop-Location
}
