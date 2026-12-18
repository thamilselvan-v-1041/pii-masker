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
# Downloads are kept in .tools\cache inside the app folder, so updates are quick and uninstalling leaves nothing behind.
$env:PIP_NO_CACHE_DIR = "1"; $env:PYTHONUTF8 = "1"
$SpacyModelsVersion = "3.8.0"  # matches spacy>=3.8,<3.9 in requirements.txt
# All packages for Windows in one file on GitHub (built by .github/workflows/packages.yml for Python 3.12):
# much faster than ~60 downloads from PyPI on networks where PyPI is slow.
$BundleUrl = "https://github.com/thamilselvan-v-1041/pii-masker/releases/download/packages/packages-windows-x64.zip"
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
# uv downloads packages in parallel (several times faster than pip on slow networks): one on PATH, else a private copy.
function Get-Uv {
    $tools = Join-Path $script:AppDir ".tools"
    $uv = Join-Path $tools "uv.exe"
    if (Test-Path $uv) { return $uv }
    $cmd = Get-Command uv -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    try {
        New-Item -ItemType Directory -Force $tools | Out-Null
        $zip = Join-Path $tools "uv.zip"
        Invoke-WebRequest "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile $zip
        Expand-Archive $zip -DestinationPath $tools -Force; Remove-Item $zip
    } catch { return $null }
    if (Test-Path $uv) { return $uv }
    return $null
}
function Get-ModelChoice {
    $saved = ""
    if (Test-Path .env) { $saved = (Get-Content .env | Where-Object { $_ -match "^PII_MASKER_NER_MODEL=" } | Select-Object -Last 1) -replace "^PII_MASKER_NER_MODEL=", "" }
    if ($Model) { return $Model } elseif ($saved) { return $saved } else { return "en_core_web_md" }
}
function Do-Python {
    $py = Find-Python
    if (-not $py) {
        Say "Python 3.10+ not found; installing a private copy into .tools"
        $tools = Join-Path $script:AppDir ".tools"
        New-Item -ItemType Directory -Force $tools | Out-Null
        $uv = Get-Uv
        if (-not $uv) { Fail "Could not download Python. Install Python 3.10+ from https://www.python.org/downloads/ and run this again." }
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
# Progress for the PII Masker app (it reads these lines when running one step).
function Progress($fraction, $text) {
    if ($Quiet) { Write-Host ("@progress {0} {1}" -f ([string]::Format([System.Globalization.CultureInfo]::InvariantCulture, "{0:0.000}", $fraction)), $text) }
    else { Write-Host -NoNewline ("`r  $text          ") }
}

# Download a file in 8 parallel pieces (much faster than one connection on slow networks), with progress.
# Progress goes from $p0 to $p0+$span of the step. Returns $true when the whole file arrived.
function Get-Parallel($url, $out, $label, $p0 = 0.0, $span = 1.0) {
    Add-Type -AssemblyName System.Net.Http
    $client = New-Object System.Net.Http.HttpClient
    $client.Timeout = [TimeSpan]::FromMinutes(30)
    $parts = @(); $tasks = @(); $streams = @()
    try {
        $head = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Head, $url)
        $r = $client.SendAsync($head).GetAwaiter().GetResult()
        $size = $r.Content.Headers.ContentLength
        $final = $r.RequestMessage.RequestUri  # after redirects
        if (-not $r.IsSuccessStatusCode -or -not $size -or $size -lt 4000000) {
            Invoke-WebRequest $url -OutFile $out -UseBasicParsing; return (Test-Path $out)
        }
        $n = 8
        for ($i = 0; $i -lt $n; $i++) {
            $from = [long][math]::Floor($i * $size / $n); $to = [long][math]::Floor(($i + 1) * $size / $n) - 1
            $req = New-Object System.Net.Http.HttpRequestMessage([System.Net.Http.HttpMethod]::Get, $final)
            $req.Headers.Range = New-Object System.Net.Http.Headers.RangeHeaderValue($from, $to)
            $part = "$out.part$i"; $parts += $part
            $fs = [System.IO.File]::Create($part); $streams += $fs
            $resp = $client.SendAsync($req, [System.Net.Http.HttpCompletionOption]::ResponseHeadersRead).GetAwaiter().GetResult()
            if ([int]$resp.StatusCode -ne 206) { throw "no range support" }
            $tasks += $resp.Content.CopyToAsync($fs)
        }
        $total = [math]::Floor($size / 1MB)
        while (($tasks | Where-Object { -not $_.IsCompleted }).Count -gt 0) {
            $have = ($streams | Measure-Object -Property Position -Sum).Sum
            Progress ($p0 + $span * $have / $size) ("$label ({0} of {1} MB)" -f [math]::Floor($have / 1MB), $total)
            Start-Sleep -Milliseconds 700
        }
        if ($tasks | Where-Object { $_.IsFaulted -or $_.IsCanceled }) { throw "download failed" }
        foreach ($fs in $streams) { $fs.Dispose() }; $streams = @()
        $o = [System.IO.File]::Create($out)
        try { foreach ($part in $parts) { $in = [System.IO.File]::OpenRead($part); $in.CopyTo($o); $in.Dispose() } } finally { $o.Dispose() }
        if ((Get-Item $out).Length -ne $size) { throw "incomplete download" }
        if (-not $Quiet) { Write-Host "" }
        return $true
    } catch {
        if (Test-Path $out) { Remove-Item -Force $out -ErrorAction SilentlyContinue }
        return $false
    } finally {
        foreach ($fs in $streams) { $fs.Dispose() }
        foreach ($part in $parts) { if (Test-Path $part) { Remove-Item -Force $part -ErrorAction SilentlyContinue } }
        $client.Dispose()
    }
}

function Get-ReqHash {
    $text = [System.IO.File]::ReadAllText((Join-Path $script:AppDir "requirements.txt")) -replace "`r", ""
    $sha = [System.Security.Cryptography.SHA256]::Create()
    return (($sha.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($text)) | ForEach-Object { $_.ToString("x2") }) -join "")
}

# Fast path: Python 3.12 and every package from GitHub (two downloads). Returns $false to fall back to PyPI.
function Install-Bundle($m) {
    if ($env:PROCESSOR_ARCHITECTURE -ne "AMD64") { return $false }
    $uv = Get-Uv
    if (-not $uv) { return $false }
    $tools = Join-Path $script:AppDir ".tools"
    $want = Get-ReqHash
    $done = Join-Path $tools "packages.done"
    $vpy = Join-Path $script:AppDir ".venv\Scripts\python.exe"
    if ((Test-Path $done) -and ((Get-Content $done -Raw).Trim() -eq $want) -and (Test-Path $vpy)) {
        & $vpy -c "import $m" 2>$null | Out-Null
        if ($LASTEXITCODE -eq 0) { return $true }
    }
    # The bundle is for Python 3.12: build a new environment next to the current one and swap it in when it works.
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $tools "python"
    & $uv python install -q 3.12 2>$null | Out-Null
    if ($LASTEXITCODE -ne 0) { return $false }
    $py = (& $uv python find 3.12 2>$null | Select-Object -Last 1)
    if ($LASTEXITCODE -ne 0 -or -not $py) { return $false }
    $py = $py.Trim()
    $pk = Join-Path $tools "packages"; $zip = Join-Path $tools "packages.zip"
    $new = Join-Path $script:AppDir ".venv.new"; $old = Join-Path $script:AppDir ".venv.old"
    foreach ($d in @($pk, $zip, $new)) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }
    Progress 0.02 "Downloading Python packages…"
    $got = Get-Parallel $BundleUrl $zip "Downloading Python packages" 0.02 0.68
    try {
        if (-not $got) { throw "download failed" }
        Expand-Archive $zip -DestinationPath $pk -Force
    } catch { foreach ($d in @($pk, $zip)) { if (Test-Path $d) { Remove-Item -Recurse -Force $d } }; return $false }
    Remove-Item -Force $zip
    $sumFile = Join-Path $pk "requirements.sha256"
    if (-not (Test-Path $sumFile) -or (Get-Content $sumFile -Raw).Trim() -ne $want) {  # not rebuilt yet
        Remove-Item -Recurse -Force $pk; return $false
    }
    # the name model, from spaCy's own releases on GitHub (only the one in use; kept in .tools\models for updates)
    $models = Join-Path $tools "models"
    New-Item -ItemType Directory -Force $models | Out-Null
    $mw = Join-Path $models "$m-$SpacyModelsVersion-py3-none-any.whl"
    if (-not (Test-Path $mw)) {
        $got = Get-Parallel "https://github.com/explosion/spacy-models/releases/download/$m-$SpacyModelsVersion/$m-$SpacyModelsVersion-py3-none-any.whl" $mw "Downloading the name model" 0.70 0.25
        if (-not $got) { Remove-Item -Recurse -Force $pk; return $false }
    }
    Progress 0.97 "Installing…"
    $ok = $false
    & $uv venv -q --seed --relocatable --python $py $new 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $npy = Join-Path $new "Scripts\python.exe"
        & $uv pip install -q --python $npy --no-index --find-links $pk --find-links $models -r requirements.txt $m | Out-Null
        if ($LASTEXITCODE -eq 0) {
            & $npy -c "import fitz, spacy, fastapi, $m" 2>$null | Out-Null
            $ok = ($LASTEXITCODE -eq 0)
        }
    }
    Remove-Item -Recurse -Force $pk
    if (-not $ok) { if (Test-Path $new) { Remove-Item -Recurse -Force $new }; return $false }
    try {  # fails if the app is running from the old environment: then keep it and use the slower way
        if (Test-Path $old) { Remove-Item -Recurse -Force $old }
        $venv = Join-Path $script:AppDir ".venv"
        if (Test-Path $venv) { Rename-Item $venv ".venv.old" }
        Rename-Item $new ".venv"
        if (Test-Path $old) { Remove-Item -Recurse -Force $old -ErrorAction SilentlyContinue }
    } catch {
        if (-not (Test-Path (Join-Path $script:AppDir ".venv")) -and (Test-Path $old)) { Rename-Item $old ".venv" }
        if (Test-Path $new) { Remove-Item -Recurse -Force $new -ErrorAction SilentlyContinue }
        return $false
    }
    Set-Content $done $want | Out-Null
    return $true
}

function Do-Packages {
    Say "Installing packages (the first time takes a few minutes)"
    $m0 = Get-ModelChoice
    if (Install-Bundle $m0) { Ok "Installed in .venv"; return }
    if (-not $script:Py) { Do-Python | Out-Null }
    $vpy = Join-Path $script:AppDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $vpy)) {
        Say "Creating the app's Python environment (.venv)"
        $a = $script:Py.Args + @("-m", "venv", ".venv")
        & $script:Py.Exe @a
        if ($LASTEXITCODE -ne 0) { Fail "Could not create .venv." }
    }
    $m = Get-ModelChoice
    $extra = @()
    & $vpy -c "import $m" 2>$null
    if ($LASTEXITCODE -ne 0) { $extra = @("https://github.com/explosion/spacy-models/releases/download/$m-$SpacyModelsVersion/$m-$SpacyModelsVersion-py3-none-any.whl") }
    $uv = Get-Uv
    if ($uv) {
        $env:UV_CACHE_DIR = Join-Path $script:AppDir ".tools\cache"
        & $uv pip install -q --python $vpy -r requirements.txt @extra
        if ($LASTEXITCODE -eq 0) { Ok "Installed in .venv"; return }
    }
    Say "Fast install not available; using pip (slower)"
    & $vpy -m pip install -q --disable-pip-version-check -r requirements.txt @extra
    if ($LASTEXITCODE -ne 0) { Fail "Package install failed." }
    Ok "Installed in .venv"
}

# 4. Name-detection model (downloaded once; the choice is kept in .env).
function Do-Model {
    $vpy = Join-Path $script:AppDir ".venv\Scripts\python.exe"
    if (-not (Test-Path $vpy)) { Fail "Packages are not installed yet." }
    $m = Get-ModelChoice
    & $vpy -c "import $m" 2>$null  # normally installed with the packages already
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
