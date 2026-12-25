# Scarica il motore mpv usato dalla 3.0.0.
# Build del 28 settembre 2026, variante x86_64 (senza AVX2):
# il Celeron del portatile non esegue i binari x86_64-v3.
# Gli hash sono quelli del motore ascoltato in prova.
# La release originale su GitHub non e piu disponibile: i tre file
# restano allegati alla release runtime-mpv-20260928 di questo repository.

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Dest = Join-Path $Root "mpv"
New-Item -ItemType Directory -Force -Path $Dest | Out-Null

$Expected = @{
    "mpv.exe"            = "1156426aa36a2046bfdb2d772020f8dc2f50debc638b7cd0fe8fc977fe079b86"
    "d3dcompiler_43.dll" = "4b074a3976399dc735484f5d43d04b519b7bdee8ac719d9ab8ed6bd4e6be0345"
    "vulkan-1.dll"       = "8644669401d2c080ea10cfea2ba8a7c63d76e10a4e7ae8246837df1dfd157ea8"
}

$RuntimeBase = "https://github.com/strazzeracommerciale/karaokapp/releases/download/runtime-mpv-20260928"

function Test-MpvReady {
    foreach ($name in $Expected.Keys) {
        $path = Join-Path $Dest $name
        if (-not (Test-Path -LiteralPath $path)) {
            return $false
        }
        $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLower()
        if ($hash -ne $Expected[$name]) {
            return $false
        }
    }
    return $true
}

if (Test-MpvReady) {
    Write-Host "mpv gia presente, hash verificati."
    exit 0
}

$work = Join-Path $env:TEMP "karokapp-mpv-fetch"
if (Test-Path $work) {
    Remove-Item -Recurse -Force $work
}
New-Item -ItemType Directory -Force -Path $work | Out-Null

foreach ($name in $Expected.Keys) {
    $target = Join-Path $work $name
    $url = "$RuntimeBase/$name"
    Write-Host "Scarico $name..."
    curl.exe -L --fail --retry 3 -o $target $url
    if ($LASTEXITCODE -ne 0) {
        throw "Download mpv fallito: $name"
    }
    Copy-Item -Force $target (Join-Path $Dest $name)
}

if (-not (Test-MpvReady)) {
    throw "Gli hash di mpv non coincidono con il motore provato."
}
Write-Host "mpv pronto in $Dest"
