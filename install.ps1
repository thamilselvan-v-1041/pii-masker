# PII Masker installer for Windows (PowerShell). Everything stays on this computer.
#
#   From a copy of the repo:   powershell -ExecutionPolicy Bypass -File install.ps1
#   Without a copy (creates .\pii-masker under the current folder):
#                              irm https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.ps1 | iex
#
# Options (file form only):
#   -Start          start the app when the install is done
#   -NoPlugin       skip the Claude Code plugin
#   -InstallClaude  install Claude Code too if it is missing
#   -Small | -Large name model: small (about 150 MB memory) or large (about 750 MB); default medium (about 400 MB)
#   -Step NAME      run one step only: files, python, packages, model, claude, plugin
#                   (exit code 0 done, 1 failed, 3 Claude Code missing)
# Run it again at any time to update; finished steps are skipped.
param([switch]$Start, [switch]$NoPlugin, [switch]$InstallClaude, [switch]$Small, [switch]$Large, [string]$Step = "")
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
# Download without keeping copies in pip's or uv's shared cache, so nothing is left behind outside this folder.
$env:PIP_NO_CACHE_DIR = "1"; $env:UV_NO_CACHE = "1"; $env:PYTHONUTF8 = "1"
$env:Path = "$env:Path;$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Programs\claude"

$RepoUrl = "https://github.com/thamilselvan-v-1041/pii-masker.git"
$StartDir = (Get-Location).Path
$InstallDir = if ($env:PII_MASKER_DIR) { $env:PII_MASKER_DIR } else { "pii-masker" }
if (-not [System.IO.Path]::IsPathRooted($InstallDir)) { $InstallDir = Join-Path $StartDir $InstallDir }
$Model = if ($Small) { "en_core_web_sm" } elseif ($Large) { "en_core_web_lg" } else { "" }
$Quiet = $Step -ne ""

function Say($m)  { if (-not $Quiet) { Write-Host "`n==> $m" -ForegroundColor Cyan } }
function Ok($m)   { Write-Host "  OK $m" -ForegroundColor Green }
function Warn($m) { Write-Host "  !  $m" -ForegroundColor Yellow }
function Fail($m) { Write-Host "Error: $m" -ForegroundColor Red; exit 1 }

# 1. App files: this folder, or update/clone .\pii-masker.
function Do-Files {
    if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "pii_masker"))) {
        $script:AppDir = $PSScriptRoot
    } elseif (Test-Path (Join-Path $InstallDir "pii_masker")) {
        $script:AppDir = $InstallDir
        Say "Updating the app in $InstallDir"
        if (Test-Path (Join-Path $InstallDir ".git")) {
            git -C $InstallDir pull --ff-only
            if ($LASTEXITCODE -ne 0) { Warn "Could not update (local changes?). Using the copy as it is." }
        }
    } else {
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail "git is needed. Install it from https://git-scm.com and run this again." }
        Say "Downloading PII Masker to $InstallDir"
        git clone --depth 1 $RepoUrl $InstallDir
        if ($LASTEXITCODE -ne 0) { Fail "Download failed." }
        $script:AppDir = $InstallDir
    }
    Set-Location $script:AppDir
    Ok "App files in $script:AppDir"
}

# 2. Python 3.10+: on this computer, or a private copy in .tools (no admin rights needed).
function Find-Python {
    $saved = Join-Path $script:AppDir ".tools\python-path.txt"
    if ((Test-Path $saved) -and (Test-Path (Get-Content $saved))) { return @{ Exe = (Get-Content $saved); Args = @() } }
    if ($env:PII_MASKER_PRIVATE_PYTHON -eq "1") { return $null }
    $check = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
    foreach ($c in @(@{ Exe = "py"; Args = @("-3") }, @{ Exe = "python"; Args = @() }, @{ Exe = "python3"; Args = @() })) {
        $cmd = Get-Command $c.Exe -ErrorAction SilentlyContinue
        # Skip the Microsoft Store placeholder, which opens the Store instead of running Python.
        if (-not $cmd -or $cmd.Source -like "*WindowsApps*") { continue }
        $a = $c.Args + @("-c", $check)
        & $c.Exe @a 2>$null
        if ($LASTEXITCODE -eq 0) { return $c }
    }
    return $null
}
function Do-Python {
    $py = Find-Python
    if (-not $py) {
        Say "Python 3.10+ not found; installing a private copy into .tools"
        $tools = Join-Path $script:AppDir ".tools"
        New-Item -ItemType Directory -Force $tools | Out-Null
        $uv = Join-Path $tools "uv.exe"
        if (-not (Test-Path $uv)) {
            $zip = Join-Path $tools "uv.zip"
            Invoke-WebRequest "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip
            Expand-Archive $zip -DestinationPath $tools -Force; Remove-Item $zip
        }
        $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
        & $uv python install -q 3.12
        if ($LASTEXITCODE -ne 0) { Fail "Could not install Python." }
        $exe = (& $uv python find 3.12).Trim()
        Set-Content (Join-Path $tools "python-path.txt") $exe
        $py = @{ Exe = $exe; Args = @() }
    }
    $a = $py.Args + @("-c", "import platform; print(platform.python_version())")
    Ok ("Python " + (& $py.Exe @a))
    $script:Py = $py
}

# 3. Private environment (.venv) with the app's packages.
function Do-Packages {
    if (-not $script:Py) { Do-Python | Out-Null }
    $vpy = Join-Path $script:AppDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $vpy)) {
        Say "Creating the app's Python environment (.venv)"
        $a = $script:Py.Args + @("-m", "venv", ".venv")
        & $script:Py.Exe @a
        if ($LASTEXITCODE -ne 0) { Fail "Could not create .venv." }
    }
    Say "Installing packages (the first time takes a few minutes)"
    & $vpy -m pip install -q --disable-pip-version-check --upgrade pip
    & $vpy -m pip install -q --disable-pip-version-check -r requirements.txt
    if ($LASTEXITCODE -ne 0) { Fail "Package install failed." }
    Ok "Installed in .venv"
}

# 4. Name-detection model (downloaded once; the choice is kept in .env).
function Do-Model {
    $vpy = Join-Path $script:AppDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $vpy)) { Fail "Packages are not installed yet." }
    $saved = ""
    if (Test-Path .env) { $saved = (Get-Content .env | Where-Object { $_ -match "^PII_MASKER_NER_MODEL=" } | Select-Object -Last 1) -replace "^PII_MASKER_NER_MODEL=", "" }
    $m = if ($Model) { $Model } elseif ($saved) { $saved } else { "en_core_web_md" }
    & $vpy -c "import $m" 2>$null
    if ($LASTEXITCODE -ne 0) {
        Say "Downloading the name-detection model $m"
        & $vpy -m spacy download $m | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail "Could not download the name model $m." }
    }
    $lines = @()
    if (Test-Path .env) { $lines = @(Get-Content .env | Where-Object { $_ -notmatch "^PII_MASKER_NER_MODEL=" }) }
    $lines += "PII_MASKER_NER_MODEL=$m"
    Set-Content -Path .env -Value $lines
    Ok $m
}

# 5. Claude Code: returns 3 when missing (installed only with -InstallClaude or -Step claude).
function Do-Claude {
    if (Get-Command claude -ErrorAction SilentlyContinue) { Ok "Claude Code found"; return 0 }
    if (-not ($InstallClaude -or $Step -eq "claude")) { Warn "Claude Code is not installed."; return 3 }
    Say "Installing Claude Code"
    Invoke-RestMethod https://claude.ai/install.ps1 | Invoke-Expression
    $env:Path = "$env:Path;$env:USERPROFILE\.local\bin"
    if (Get-Command claude -ErrorAction SilentlyContinue) { Ok "Claude Code installed"; return 0 }
    Write-Host "Error: Claude Code could not be installed." -ForegroundColor Red
    return 1
}

# 6. Claude Code plugin, through plugin.ps1 (exit 3 = Claude Code missing).
function Do-Plugin {
    $out = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $script:AppDir "plugin.ps1") add
    $rc = $LASTEXITCODE
    if ($rc -eq 0) { Ok ($out -join " ") } elseif ($rc -eq 3) { Warn "Claude Code is not installed; plugin skipped." } else { Write-Host ("Error: " + ($out -join " ")) -ForegroundColor Red }
    return $rc
}

if ($Quiet) {
    $script:AppDir = if ($PSScriptRoot) { $PSScriptRoot } else { $StartDir }
    Set-Location $script:AppDir
    switch ($Step) {
        "files"    { Do-Files; exit 0 }
        "python"   { Do-Python; exit 0 }
        "packages" { Do-Packages; exit 0 }
        "model"    { Do-Model; exit 0 }
        "claude"   { exit (Do-Claude) }
        "plugin"   { exit (Do-Plugin) }
        default    { Write-Host "Unknown step: $Step (files, python, packages, model, claude, plugin)"; exit 2 }
    }
}

Say "1/6 App files";   Do-Files
Say "2/6 Python";      Do-Python
Say "3/6 Packages";    Do-Packages
Say "4/6 Name model";  Do-Model
Say "5/6 Claude Code"; $null = Do-Claude
if (-not $NoPlugin) { Say "6/6 Claude plugin"; $null = Do-Plugin }

Say "PII Masker is installed in $script:AppDir"
Write-Host "  Start:     start.bat (or the PII Masker tray icon)"
Write-Host "  Stop:      stop.ps1"
Write-Host "  Plugin:    plugin.ps1 add | remove | status"
Write-Host "  Uninstall: uninstall.ps1"
if ($Start) { & (Join-Path $script:AppDir "start.bat") }
