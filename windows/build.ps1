# Builds the PII Masker Windows tray app and its installer: releases\PII-Masker-Setup.exe
# Needs: .NET SDK 8+ and Inno Setup 6 (iscc.exe). Run on Windows: powershell -ExecutionPolicy Bypass -File windows\build.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path $PSScriptRoot -Parent
Set-Location $Root
$Version = (Get-Content claude-plugin\plugins\pii-masker\.claude-plugin\plugin.json -Raw | ConvertFrom-Json).version
$Stage = Join-Path $PSScriptRoot "build\stage"
Remove-Item -Recurse -Force (Join-Path $PSScriptRoot "build") -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force (Join-Path $Stage "app") | Out-Null

Write-Host "[1/3] Compiling the tray app (version $Version)"
dotnet build windows\PIIMasker.csproj -c Release -o (Join-Path $PSScriptRoot "build\bin") "-p:Version=$Version" -nologo -v q
if ($LASTEXITCODE -ne 0) { throw "Build failed." }
Copy-Item (Join-Path $PSScriptRoot "build\bin\PIIMasker.exe") $Stage

Write-Host "[2/3] Bundling PII Masker files"
# Only what the installed app needs on Windows: the Python package, the PowerShell scripts, start.bat,
# requirements.txt, README and LICENSE (no tests, samples, Mac or shell files).
$keep = '^(pii_masker/.*|install\.ps1|plugin\.ps1|stop\.ps1|uninstall\.ps1|start\.bat|requirements\.txt|README\.md|LICENSE)$'
git ls-files --cached --others --exclude-standard | Where-Object { $_ -match $keep -and (Test-Path $_ -PathType Leaf) } | ForEach-Object {
    $dest = Join-Path (Join-Path $Stage "app") $_
    New-Item -ItemType Directory -Force (Split-Path $dest) | Out-Null
    Copy-Item $_ $dest
}

Write-Host "[3/3] Making the installer"
$iscc = (Get-Command iscc.exe -ErrorAction SilentlyContinue).Source
if (-not $iscc) { $iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe" }
& $iscc /Q "/DAppVersion=$Version" (Join-Path $PSScriptRoot "installer.iss")
if ($LASTEXITCODE -ne 0) { throw "Installer build failed." }
$out = Join-Path $Root "releases\PII-Masker-Setup.exe"
Write-Host ("Built $out ({0:N1} MB)" -f ((Get-Item $out).Length / 1MB))
