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
foreach ($p in $procs) { & taskkill.exe /PID $p.ProcessId /T /F *> $null }
Write-Output "PII Masker stopped."
