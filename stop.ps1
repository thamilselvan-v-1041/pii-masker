# Stop the PII Masker app that runs from this folder (Windows).
#   powershell -ExecutionPolicy Bypass -File stop.ps1      Other PII Masker installs are left running.
$AppDir = (Resolve-Path $PSScriptRoot).Path.TrimEnd('\')
$venv = Join-Path $AppDir ".venv\"

# The app is "python -m pii_masker" started from this folder's .venv (the venv launcher may start a child
# python with the same command line, so match the folder in the path or the command line).
$procs = Get-CimInstance Win32_Process -Filter "Name LIKE 'python%'" | Where-Object {
    $_.CommandLine -match "-m\s+pii_masker" -and $_.CommandLine -notmatch "-m\s+pii_masker\s+plugin" -and
    (($_.ExecutablePath -and $_.ExecutablePath.StartsWith($venv, [StringComparison]::OrdinalIgnoreCase)) -or
     $_.CommandLine.IndexOf($AppDir, [StringComparison]::OrdinalIgnoreCase) -ge 0)
}
if (-not $procs) { Write-Output "PII Masker is not running from this folder."; exit 0 }

# Ask it to stop gracefully: it finishes requests and masking jobs in progress, then turns Claude masking off.
# The per-start stop key is in data\.stop_key (the Claude plugin never gets it).
$port = 8765
$portFile = Join-Path $AppDir "data\.port"   # the port in use (may not be 8765 when that was busy)
if (Test-Path $portFile) { $port = [int](Get-Content $portFile -Raw).Trim() }
$keyFile = Join-Path $AppDir "data\.stop_key"
if (Test-Path $keyFile) {
    try {
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$port/internal/shutdown" -Headers @{ "X-Stop-Key" = (Get-Content $keyFile -Raw).Trim() } -TimeoutSec 10 | Out-Null
    } catch { }
}
$ids = @($procs | ForEach-Object { $_.ProcessId })
for ($i = 1; $i -le 120; $i++) {
    Start-Sleep -Seconds 1
    $ids = @($ids | Where-Object { Get-Process -Id $_ -ErrorAction SilentlyContinue })
    if ($ids.Count -eq 0) { break }
    if ($i -eq 3) { Write-Output "Waiting for work in progress to finish..." }
}
if ($ids.Count -gt 0) {
    foreach ($id in $ids) { & taskkill.exe /PID $id /T /F *> $null }
    # A forced stop cannot switch masking off itself; do it here so the switch matches the stopped server.
    $vpy = Join-Path $AppDir ".venv\Scripts\python.exe"
    if (Test-Path $vpy) { Push-Location $AppDir; & $vpy -m pii_masker plugin off *> $null; Pop-Location }
    Write-Output "PII Masker stopped (forced after 2 minutes)."
} else {
    Write-Output "PII Masker stopped. Claude masking is off."
}
