# Remove the PII Masker install in this folder completely (Windows).
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1         asks before deleting anything
#   powershell -ExecutionPolicy Bypass -File uninstall.ps1 -Yes    no question
# Removes the running app, the Claude Code plugin, this install's keys in Windows Credential Manager,
# ~\.pii-masker and this whole folder including the vault (data\) and masked files (workspace\).
# Results masked with this install can never be unmasked afterwards.
param([switch]$Yes)
$AppDir = (Resolve-Path $PSScriptRoot).Path.TrimEnd('\')
$Name = Split-Path $AppDir -Leaf
$HomeDir = [Environment]::GetFolderPath("UserProfile").TrimEnd('\')
function Step($n, $m) { Write-Host "`n[$n] $m" -ForegroundColor White }
function Ok($m) { Write-Host "  OK $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  !  $m" -ForegroundColor Yellow }

# Safety: only ever delete a PII Masker install, never a home folder, a drive or a git working copy.
if (-not (Test-Path (Join-Path $AppDir "pii_masker")) -or -not (Test-Path (Join-Path $AppDir "install.ps1")) -or
    $AppDir -eq $HomeDir -or $AppDir.Length -le 3) {
    Write-Output "This does not look like a PII Masker folder. Nothing was removed."; exit 1
}
if (Test-Path (Join-Path $AppDir ".git")) { Write-Output "$Name is a git working copy, not an install. Nothing was removed."; exit 1 }

Write-Host "This removes PII Masker from this computer:" -ForegroundColor White
Write-Host "  - the app running from $AppDir"
Write-Host "  - the Claude Code plugin pii-masker"
Write-Host "  - this install's keys in Windows Credential Manager"
Write-Host "  - ~\.pii-masker and the folder $Name, with your vault and masked files"
Write-Host "Results masked with this install can never be unmasked afterwards." -ForegroundColor Red
if (-not $Yes) {
    if ((Read-Host 'Type "yes" to continue') -ne "yes") { Write-Output "Cancelled. Nothing was removed."; exit 1 }
}

Step "1/5" "Stop the app"
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $AppDir "stop.ps1") | ForEach-Object { "  $_" }

Step "2/5" "Claude Code plugin"
$msg = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $AppDir "plugin.ps1") remove
switch ($LASTEXITCODE) { 0 { Ok ($msg -join " ") } 3 { Ok "Claude Code not found; nothing to remove" } default { Warn ($msg -join " ") } }

Step "3/5" "Encryption keys"
# One key per project, named after the project's folder in data\projects.
$n = 0; $left = 0
$vpy = Join-Path $AppDir ".venv\Scripts\python.exe"
Get-ChildItem (Join-Path $AppDir "data\projects") -Directory -ErrorAction SilentlyContinue | ForEach-Object {
    $id = $_.Name; $done = $false
    if (Test-Path $vpy) {
        & $vpy -c "import sys, keyring; keyring.delete_password('pii-masker', sys.argv[1])" $id 2>$null
        $done = $LASTEXITCODE -eq 0
    }
    if (-not $done) {
        foreach ($t in @("$id@pii-masker", "pii-masker")) {
            & cmdkey.exe /delete:$t *> $null
            if ($LASTEXITCODE -eq 0) { $done = $true; break }
        }
    }
    if ($done) { $n++ } else { $left++ }
}
Ok "$n key(s) removed"
if ($left -gt 0) { Ok "$left project(s) had no stored key (their key files go with the folder)" }

Step "4/5" "Plugin connection"
Remove-Item -Recurse -Force (Join-Path $HomeDir ".pii-masker") -ErrorAction SilentlyContinue
Ok "~\.pii-masker removed"

Step "5/5" "App folder"
Set-Location (Split-Path $AppDir -Parent)
# This script lives in the folder: delete it from a separate process once this one has exited.
Start-Process -WindowStyle Hidden cmd.exe -ArgumentList "/c timeout /t 2 /nobreak >nul & rmdir /s /q `"$AppDir`""
Ok "$Name is being deleted"
Write-Host "`nPII Masker is uninstalled. Restart Claude Code so it drops the plugin." -ForegroundColor White
