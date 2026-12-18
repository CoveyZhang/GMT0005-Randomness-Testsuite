$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$CoreDir = Join-Path $Root "core"
$OutDll = Join-Path $Root "gmt0005\gmt0005.dll"

New-Item -ItemType Directory -Force -Path (Split-Path -Parent $OutDll) | Out-Null

Write-Host "Compiling GM/T 0005-2021 C11 core -> $OutDll ..."
& gcc -std=c11 -O3 -mpopcnt -Wall -Wextra -DGMT0005_BUILD_DLL -shared -static-libgcc `
    (Join-Path $CoreDir "gmt0005.c") `
    (Join-Path $CoreDir "fft.c") `
    -o $OutDll -lm

if ($LASTEXITCODE -ne 0) {
    throw "Compilation failed with exit code $LASTEXITCODE"
}
Write-Host "Build succeeded: $((Get-Item $OutDll).Length) bytes"
