# PII Masker

Mask customer PII before giving files to Claude or ChatGPT, then restore the real values in the AI's result, all on your own computer.

**Motto: real PII never leaves this computer.** The AI only sees random placeholders such as `PER_7K3QX9MZ4`. These are never fake names or phone numbers, so they can't belong to a real person.

## Downloads

| File | For |
|---|---|
| [PII-Masker.dmg](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/PII-Masker.dmg) | Mac app: installer + menu bar icon |
| [PII-Masker-Setup.exe](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/PII-Masker-Setup.exe) | Windows app: installer + system tray icon |
| [pii-masker-plugin.zip](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/pii-masker-plugin.zip) | Plugin upload in the Claude desktop app (the server must still be installed) |

## Requirements

| | Needed |
|---|---|
| System | macOS 12+, Windows 10/11 or Linux |
| Software | Claude Code. For the terminal install also Python 3.10+ and git; the Mac and Windows apps set up Python themselves if it is missing |
| Memory | about 400 MB while masking |
| Disk | about 600 MB |
| Internet | first install only; after that everything runs offline |

## Install

### Mac app
1. Open **PII-Masker.dmg** and drag **PII Masker** to **Applications**.
2. Open PII Masker. The first time macOS may say it can't check the app: right-click it → **Open** → **Open**.
3. Choose the install folder (default `~/pii-masker`) and click **Install**.
4. Start the server from the **mask icon** in the menu bar.

### Windows app (not yet tested on a real Windows PC)
1. Run **PII-Masker-Setup.exe** (no admin rights needed). If SmartScreen warns: **More info** → **Run anyway**. Optional: desktop shortcut, start the tray icon at sign-in.
2. PII Masker opens: choose the install folder and click **Install**.
3. Start the server from the **mask icon** in the system tray (click **^** next to the clock if it is hidden).

Both apps show one progress bar with the current step (copy files, Python, packages, name model, Claude Code, plugin). If a step fails, the message says why and **▶** shows the full log. If Claude Code is missing, you can install it or skip and add the plugin later from the icon menu. The install never starts the server: you start it from the icon.

### Terminal (Mac, Linux, Windows)
Run in the folder you want the app in; it creates a `pii-masker` folder there.

Mac / Linux:
```bash
curl -fsSL https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.sh | bash
```
Windows (PowerShell):
```powershell
irm https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.ps1 | iex
```
From a clone: `./install.sh`, or `powershell -ExecutionPolicy Bypass -File install.ps1` on Windows.

### Install options

| Mac / Linux | Windows | Effect |
|---|---|---|
| `--start` | `-Start` | Start the server when the install is done |
| `--no-plugin` | `-NoPlugin` | Don't add the Claude Code plugin |
| `--install-claude` | `-InstallClaude` | Install Claude Code too if it is missing |
| `--small` | `-Small` | Small name model: about 150 MB memory, misses more names |
| `--large` | `-Large` | Large name model: about 750 MB memory, best at names |
| `--step NAME` | `-Step NAME` | Run one step only: `files`, `python`, `packages`, `model`, `claude`, `plugin` |
| `PII_MASKER_DIR=path` | `$env:PII_MASKER_DIR="path"` | Install into another folder than `./pii-masker` |

The default name model is medium (about 400 MB memory). The choice is saved in `.env` and kept on updates.

## Use

1. Start the server from the icon (**Start PII Masker server**), or with `./start.sh` / `start.bat`.
2. Ask Claude Code about a customer file as usual. The plugin masks the file first and unmasks Claude's result on your computer.
3. To work in the browser instead, click **Open PII Masker** in the icon menu.

**Claude masking follows the server:** it turns **on** when the server starts and **off** when it stops. While the server runs you can switch it off and on with **Claude masking** in the web page header. When it is off, Claude Code reads files **without** masking, so keep the server running while you work on customer files. Stopping waits for masking in progress to finish (up to 2 minutes) before the server exits.

### Menu bar / tray icon

The icon is filled while the server runs and an outline when it is stopped.

| Menu item | What it does |
|---|---|
| Start / Stop PII Masker server | Starts or stops the server in the background |
| Open PII Masker | Opens the web page (http://127.0.0.1:8765, or the next free port if 8765 is busy) |
| Add / Remove Claude plugin | Adds or removes the plugin in Claude Code (or **Install Claude Code…** when it is missing) |
| Logs → Server log / Install log | Live view of `app.log` / `install.log`, with **Show in folder** and **Clear** |
| Update… | Reinstalls the bundled version; your data is kept |
| Show install folder | Opens the install folder |
| Uninstall… | Removes everything (see [Uninstall](#uninstall)) |

If the menu bar (Mac with a notch) or tray hides the icon, open PII Masker again from Applications / the Start menu: its menu appears where your pointer is.

## Update

Icon menu → **Update…**, or run `./install.sh` / `install.ps1` again. Finished steps are skipped; your vault, projects and masked files are kept. For a new app version, install the new DMG or Setup.exe first.

## Uninstall

Icon menu → **Uninstall…**, or `./uninstall.sh` / `uninstall.ps1` (asks first; `--yes` / `-Yes` skips the question). It removes:

1. the running server,
2. the Claude Code plugin,
3. this install's encryption keys (Keychain / Credential Manager),
4. `~/.pii-masker` (the plugin's connection file),
5. the install folder, with the vault and masked files.

**Results masked with this install can never be unmasked afterwards.** The Mac app then offers to move itself to the Trash; the Windows app offers to remove itself from Windows. A git clone of this repo is never deleted, and nothing is left in pip's download cache.
