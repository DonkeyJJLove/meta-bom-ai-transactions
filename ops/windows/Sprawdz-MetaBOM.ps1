[CmdletBinding()]
param(
    [string]$Repository = (Join-Path $PSScriptRoot '..\..'),
    [ValidatePattern('^[0-9a-fA-F]{40}$')][string]$ExpectedCommit
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Repository).ProviderPath
$rev = (& git -C $root rev-parse HEAD)
if ($LASTEXITCODE -ne 0 -or -not $rev) { throw 'Cannot resolve repository revision' }
$rev = $rev.Trim()
if ($ExpectedCommit -and $rev -ne $ExpectedCommit) { throw 'Unexpected repository revision' }
# Git checkout is trusted at ExpectedCommit; hash manifests must also match the signed-off tree.
$manifests = [ordered]@{
    'transakcje/badanie/SHA256SUMS.txt' = 'transakcje/badanie'
    'transakcje/badanie/c/SHA256SUMS.txt' = '.'
    'walidacja/moon/SHA256SUMS.txt' = 'walidacja/moon'
}
$verified = [ordered]@{}
$unique = @{}
foreach ($manifest in $manifests.Keys) {
    $manifestPath = Join-Path $root $manifest
    $blob = (& git -C $root rev-parse ("${rev}:" + $manifest))
    if ($LASTEXITCODE -ne 0) { throw "Missing committed manifest: $manifest" }
    $disk = (& git -C $root hash-object --no-filters -- $manifest)
    if ($LASTEXITCODE -ne 0 -or $blob -ne $disk) { throw "Manifest differs from commit: $manifest" }
    $basedir = [IO.Path]::GetFullPath((Join-Path $root $manifests[$manifest])).TrimEnd([IO.Path]::DirectorySeparatorChar)
    $count = 0
    foreach ($line in [IO.File]::ReadLines($manifestPath)) {
        if (-not ($line -match '^([0-9a-fA-F]{64})  ([a-zA-Z0-9._/-]+)$')) { throw "Invalid manifest line: $manifest" }
        $want = $Matches[1]; $name = $Matches[2]
        if ([IO.Path]::IsPathRooted($name) -or ($name.Split('/') -contains '..')) { throw 'Unsafe manifest path' }
        $file = [IO.Path]::GetFullPath((Join-Path $basedir $name))
        if (-not $file.StartsWith($basedir + [IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)) {
            throw 'File outside manifest root'
        }
        if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $want) {
            throw "SHA256 mismatch: $name"
        }
        $count++
        $unique[$file] = 1
    }
    if ($count -eq 0) { throw "Empty manifest: $manifest" }
    $verified[$manifest] = $count
}
$scheme = [ordered]@{}
foreach ($name in 'transakcje','obserwator','kolektor') {
    $path = 'transakcje/openapi-' + $name + '.json'
    $full = Join-Path $root $path
    $blob = (& git -C $root rev-parse ("${rev}:" + $path))
    if ($LASTEXITCODE -ne 0) { throw "Missing committed document: $path" }
    $onDisk = (& git -C $root hash-object --no-filters -- $path)
    if ($LASTEXITCODE -ne 0 -or $blob -ne $onDisk) {throw "OpenAPI differs from commit: $path"}
    $api = Get-Content -LiteralPath $full -Raw -Encoding UTF8 | ConvertFrom-Json
    $scheme[$name] = [ordered]@{version=$api.openapi; paths=@($api.paths.PSObject.Properties.Name).Count}
}
[pscustomobject]@{
    mode = 'offline evidence verification'; revision = $rev
    manifests = $verified; unique_files_sha256 = $unique.Count; openapi = $scheme
    remote_http_requests = 0; ledger_writes = 0
} | ConvertTo-Json -Depth 4
