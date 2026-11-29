[CmdletBinding()]
param(
    [ValidateSet('start', 'serve', 'verify')][string]$Action = 'start',
    [string]$RunDirectory,
    [string]$ExportHar,
    [string]$Python
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).ProviderPath
if (-not $Python) {
    $Python = Join-Path $env:LOCALAPPDATA 'MetaBOM-AI-Transactions\venv\Scripts\python.exe'
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf)) {
    throw 'Python environment missing. Pass -Python with the path to the project interpreter.'
}
$Python = (Resolve-Path -LiteralPath $Python).ProviderPath

function Invoke-LabModule {
    param([string[]]$Arguments)
    & $Python -B -m @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Meta-BOM command failed with exit code $LASTEXITCODE" }
}

if (-not $RunDirectory) {
    if ($Action -ne 'start') { throw 'Pass -RunDirectory from the start output.' }
    $RunDirectory = Join-Path $env:LOCALAPPDATA ('MetaBOM-AI-Transactions\proby\' + [guid]::NewGuid().ToString('N'))
}
$RunDirectory = [IO.Path]::GetFullPath($RunDirectory)
if ($ExportHar) { $ExportHar = (Resolve-Path -LiteralPath $ExportHar).ProviderPath }
Push-Location -LiteralPath $repo
try {
    if ($Action -eq 'start') {
        if (Test-Path -LiteralPath $RunDirectory) { throw 'Choose a new RunDirectory for a fresh trial.' }
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($RunDirectory))
        Invoke-LabModule -Arguments @('transakcje.proba_operatora','prepare',$RunDirectory)
        Invoke-LabModule -Arguments @('transakcje.har_operatora','prepare',$RunDirectory)
    }
    if ($Action -in @('start', 'serve')) {
        if (-not (Test-Path -LiteralPath (Join-Path $RunDirectory 'wzorce.har') -PathType Leaf)) {
            throw 'Missing local fixture. Use start to generate a fresh run.'
        }
        Write-Host ('RunDirectory = ' + $RunDirectory)
        Write-Host ('Traffic > Import HAR: ' + (Join-Path $RunDirectory 'wzorce.har'))
        Write-Host 'Leave this window open while sending the four requests in their numbered order.'
        Invoke-LabModule -Arguments @('transakcje.proba_operatora','serve',$RunDirectory)
    } else {
        Invoke-LabModule -Arguments @('transakcje.proba_operatora','verify',$RunDirectory)
        if ($ExportHar) {
            Invoke-LabModule -Arguments @('transakcje.har_operatora','correlate',$RunDirectory,$ExportHar)
        }
    }
} finally {
    Pop-Location
}
