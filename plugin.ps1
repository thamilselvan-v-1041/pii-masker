# Add, remove or check the PII Masker plugin in Claude Code (Windows).
#   powershell -ExecutionPolicy Bypass -File plugin.ps1 add | remove | status
# Exit codes: 0 done (status: installed), 1 failed (status: not installed), 3 Claude Code not found.
param([string]$Action = "status")
$env:Path = "$env:Path;$env:USERPROFILE\.local\bin;$env:LOCALAPPDATA\Programs\claude"
$Market = "pii-masker"; $Source = "thamilselvan-v-1041/pii-masker"; $Plugin = "pii-masker@pii-masker"

if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Write-Output "Claude Code is not installed."; exit 3 }
function Has-Plugin { ((claude plugin list 2>$null) -join "`n") -match [regex]::Escape($Plugin) }
function Has-Market($name) { ((claude plugin marketplace list 2>$null) -join "`n") -match "(?m)^\s*\S?\s*$([regex]::Escape($name))\s*$" }

switch ($Action) {
    "add" {
        if (Has-Plugin) { Write-Output "Plugin already installed."; exit 0 }
        if (-not (Has-Market $Market)) { claude plugin marketplace add $Source *> $null }
        claude plugin install $Plugin *> $null
        if ($LASTEXITCODE -eq 0) { Write-Output "Plugin installed. Restart Claude Code to load it."; exit 0 }
        Write-Output "Could not install the plugin. Inside Claude Code run: /plugin marketplace add $Source, then /plugin install $Plugin"
        exit 1
    }
    "remove" {
        if (Has-Plugin) {
            claude plugin uninstall $Plugin *> $null
            if ($LASTEXITCODE -ne 0) { Write-Output "Could not remove the plugin."; exit 1 }
        }
        foreach ($m in @($Market, "pii-masker-local")) { if (Has-Market $m) { claude plugin marketplace remove $m *> $null } }
        Write-Output "Plugin removed. Restart Claude Code to drop it."
        exit 0
    }
    "status" { if (Has-Plugin) { Write-Output "Plugin installed."; exit 0 } else { Write-Output "Plugin not installed."; exit 1 } }
    default { Write-Output "Usage: plugin.ps1 add | remove | status"; exit 2 }
}
