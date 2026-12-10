param([switch]$Publish)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$venv = Join-Path $PSScriptRoot '.venv'
$python = Join-Path $venv 'Scripts/python.exe'
if (!(Test-Path $python)) { py -3.14 -m venv $venv; if ($LASTEXITCODE) { throw 'Install CPython 3.14 x64 and retry.' } }
if (!$Publish) { return }
$cache = Join-Path $venv 'publish-cache'
New-Item -ItemType Directory -Force $cache | Out-Null
$runtime = Join-Path $cache 'python-3.14.6-embed-amd64.zip'
if (!(Test-Path $runtime)) {
    curl.exe -fsSL 'https://www.python.org/ftp/python/3.14.6/python-3.14.6-embed-amd64.zip' -o "$runtime.download"
    if ($LASTEXITCODE) { throw 'Failed to download portable Python.' }
    Move-Item -LiteralPath "$runtime.download" -Destination $runtime -Force
}
if ((Get-FileHash -LiteralPath $runtime -Algorithm SHA256).Hash -ne 'DF901E84A896FF1EE720AD03377E0C8D8C2244FDA79808AEEAFF6316DF1CB75C') {
    throw "Unexpected portable Python SHA-256: $runtime"
}
$portable = Join-Path $cache 'exact-runtime'
Expand-Archive -LiteralPath $runtime -DestinationPath $portable -Force
@('python314.zip','.', '..') | Set-Content -Encoding ascii (Join-Path $portable 'python314._pth')
& (Join-Path $portable 'python.exe') -c 'from fractions import Fraction; assert Fraction("0.1") * 3 == Fraction("0.3")'
if ($LASTEXITCODE) { throw 'Portable exact geometry runtime did not start.' }
foreach ($mode in 'fd','sc') {
    dotnet publish T3D-Builder/T3D-Builder.csproj -p:PublishProfile="release-$mode" -c Release
    if ($LASTEXITCODE) { throw "Publish failed: $mode" }
}
