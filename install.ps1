# PII Masker - one-step install for Windows (PowerShell).
#
#   From a copy of the repo:   powershell -ExecutionPolicy Bypass -File install.ps1
#   Without a copy (installs into .\pii-masker under the current folder):
#                              irm https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.ps1 | iex
#
# Options (file form only):  -Start  -NoPlugin  -Small  -Large
#   default: medium name model (about 400 MB of memory); -Small about 150 MB; -Large about 750 MB
# Everything is installed on this computer only. No files of yours are uploaded.
param([switch]$Start, [switch]$NoPlugin, [switch]$Small, [switch]$Large)
$ErrorActionPreference = "Stop"

$RepoUrl = "https://github.com/thamilselvan-v-1041/pii-masker.git"
# Install into a "pii-masker" folder inside the folder this is run from (override with PII_MASKER_DIR).
$StartDir = (Get-Location).Path
$InstallDir = if ($env:PII_MASKER_DIR) { $env:PII_MASKER_DIR } else { "pii-masker" }
if (-not [System.IO.Path]::IsPathRooted($InstallDir)) { $InstallDir = Join-Path $StartDir $InstallDir }
$Model = if ($Small) { "en_core_web_sm" } elseif ($Large) { "en_core_web_lg" } else { "en_core_web_md" }

function Say($m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Fail($m) { Write-Host "`nError: $m" -ForegroundColor Red; exit 1 }

# 1. Find the app folder: the folder this script is in, or clone it.
if ($PSScriptRoot -and (Test-Path (Join-Path $PSScriptRoot "pii_masker"))) {
    $AppDir = $PSScriptRoot
} elseif (Test-Path (Join-Path $InstallDir "pii_masker")) {
    $AppDir = $InstallDir
    Say "Updating the app in $AppDir"
    git -C $AppDir pull --ff-only
    if ($LASTEXITCODE -ne 0) { Write-Host "Could not update (local changes?). Using the copy as it is." }
} else {
    if (-not (Get-Command git -ErrorAction SilentlyContinue)) { Fail "git is needed. Install it from https://git-scm.com and run this again." }
    Say "Downloading PII Masker to $InstallDir"
    git clone --depth 1 $RepoUrl $InstallDir
    if ($LASTEXITCODE -ne 0) { Fail "Download failed." }
    $AppDir = $InstallDir
}
Set-Location $AppDir

# 2. Find Python 3.10 or newer.
$Py = $null; $PyArgs = @()
$Check = "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
$Candidates = @(
    @{ Exe = "py"; Args = @("-3") },
    @{ Exe = "python"; Args = @() },
    @{ Exe = "python3"; Args = @() }
)
foreach ($c in $Candidates) {
    if (Get-Command $c.Exe -ErrorAction SilentlyContinue) {
        $a = $c.Args + @("-c", $Check)
        & $c.Exe @a 2>$null
        if ($LASTEXITCODE -eq 0) { $Py = $c.Exe; $PyArgs = $c.Args; break }
    }
}
if (-not $Py) { Fail "Python 3.10 or newer is needed. Get it from https://www.python.org/downloads/ (tick 'Add python.exe to PATH') and run this again." }

# 3. Private Python environment with the app's packages.
$VPy = Join-Path $AppDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VPy)) {
    Say "Creating the app's Python environment (.venv)"
    $a = $PyArgs + @("-m", "venv", ".venv")
    & $Py @a
    if ($LASTEXITCODE -ne 0) { Fail "Could not create .venv." }
}
Say "Installing packages (the first time takes a few minutes)"
& $VPy -m pip install --quiet --upgrade pip
& $VPy -m pip install --quiet -r requirements.txt
if ($LASTEXITCODE -ne 0) { Fail "Package install failed." }

# 4. Name-detection model (only downloaded once).
& $VPy -c "import $Model" 2>$null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Name model $Model is already installed."
} else {
    Say "Downloading the name-detection model $Model"
    & $VPy -m spacy download $Model
    if ($LASTEXITCODE -ne 0) { Fail "Model download failed." }
}
# Remember the chosen model for start.bat (replaces any earlier choice).
$envLines = @()
if (Test-Path .env) { $envLines = @(Get-Content .env | Where-Object { $_ -notmatch "^PII_MASKER_NER_MODEL=" }) }
$envLines += "PII_MASKER_NER_MODEL=$Model"
Set-Content -Path .env -Value $envLines
Write-Host "Name model in use: $Model"

# 5. Claude Code plugin (optional).
if (-not $NoPlugin) {
    if (Get-Command claude -ErrorAction SilentlyContinue) {
        $list = (claude plugin list 2>$null) -join "`n"
        if ($list -match "pii-masker@") {
            Write-Host "Claude Code plugin pii-masker is already installed."
        } else {
            Say "Adding the Claude Code plugin"
            $mk = (claude plugin marketplace list 2>$null) -join "`n"
            if ($mk -match "(?m)^\s*\S?\s*pii-masker\s*$") {
                Write-Host "Marketplace pii-masker is already added."
            } else {
                claude plugin marketplace add thamilselvan-v-1041/pii-masker
            }
            claude plugin install pii-masker@pii-masker
            if ($LASTEXITCODE -ne 0) { Write-Host "Plugin not installed. In Claude Code run: /plugin install pii-masker@pii-masker" }
        }
    } else {
        Write-Host "Claude Code was not found, so the plugin was skipped. After installing Claude Code, run in it:"
        Write-Host "  /plugin marketplace add thamilselvan-v-1041/pii-masker"
        Write-Host "  /plugin install pii-masker@pii-masker"
    }
}

$Rel = if ($AppDir -eq $StartDir) { "." } elseif ($AppDir.StartsWith($StartDir + [System.IO.Path]::DirectorySeparatorChar)) { "." + $AppDir.Substring($StartDir.Length) } else { $AppDir }
Say "PII Masker is installed in $Rel"
Write-Host "Start it any time by double-clicking start.bat in that folder."
Write-Host "It opens at http://127.0.0.1:8765 and runs only on this computer."

if ($Start) { & (Join-Path $AppDir "start.bat") }
