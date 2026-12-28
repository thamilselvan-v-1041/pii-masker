# PII Masker

Mask customer PII before giving files to Claude or ChatGPT, then restore the real values in the AI's result, all on your own computer.

**Motto: real PII never leaves this computer.** The AI only sees placeholders such as `PER_m9wxrczbjkszj`: a type (`PER_` person, `EML_` email, `PHN_` phone…) and random letters and digits, taking the same space as the value they replace (English, Tamil, Hindi…), so documents keep their layout. They are never fake names or phone numbers, so they can't belong to a real person.

Personal data is found in English, Tamil and Hindi documents: Tamil and Hindi names, addresses, accounts and IDs are found after labels (பெயர்:, முகவரி:, नाम:, पता:…), titles (திரு., श्री…) and relation words (த/பெ, पुत्री…), and in columns with Tamil or Hindi headers. A Tamil or Hindi name in running text with no such cue is not found: add it to the project's always-mask list.

## Downloads

| Operating system | Download | Released |
|---|---|---|
| <img src="docs/windows.svg" width="20" height="20" alt="Windows"> **Windows** (10 / 11) | [**PII-Masker-Setup.exe**](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/PII-Masker-Setup.exe) | 21 Dec 2026, 04:16 PM IST |
| <img src="docs/windows.svg" width="20" height="20" alt="Windows"> **Windows** (10 / 11) | [**PII-Masker-Setup.exe**](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/PII-Masker-Setup.exe) | 28 Dec 2026, 11:16 AM IST |

## Requirements

| | Needed |
|---|---|
| System | macOS 12+ or Windows 10/11 |
| Software | Claude Code (the app sets up Python itself if it is missing) |
| Memory | about 400 MB while masking |
| Disk | about 600 MB |
| Internet | first install only; after that everything runs offline |

## Install

### Mac app
1. Open **PII-Masker.dmg** and drag **PII Masker** to **Applications**.
2. Open PII Masker. The first time macOS may say it can't check the app: right-click it → **Open** → **Open**.
3. Choose the install folder (default `~/pii-masker`) and click **Install**.
4. When the install finishes, the server starts and the web page opens. Later, start or stop it from the **mask icon** in the menu bar.

### Windows app (not yet tested on a real Windows PC)
1. Run **PII-Masker-Setup.exe** (no admin rights needed). If SmartScreen warns: **More info** → **Run anyway**. Optional: desktop shortcut, start the tray icon at sign-in.
2. PII Masker opens: choose the install folder and click **Install**.
3. When the install finishes, the server starts and the web page opens. Later, start or stop it from the **mask icon** in the system tray (click **^** next to the clock if it is hidden).

Both apps show one progress bar with the current step (copy files, Python, packages, name model, Claude Code, plugin). If a step fails, the message says why and **▶** shows the full log. If Claude Code is missing, you can install it or skip and add the plugin later from the icon menu.

## Menu bar / tray icon

The icon is filled while the server runs and an outline when it is stopped.

| Menu item | What it does |
|---|---|
| Start / Stop PII Masker server | Starts or stops the server in the background |
| Open PII Masker | Opens the PII Masker web page in your browser |
| Add / Remove Claude plugin | Adds or removes the plugin in Claude Code (or **Install Claude Code…** when it is missing) |
| Logs → Server log / Install log | Live view of `app.log` / `install.log`, with **Show in folder** and **Clear** |
| Update… | Reinstalls the bundled version; your data is kept |
| Show install folder | Opens the install folder |
| Uninstall… | Stops the server, removes the Claude plugin, this install's keys and the install folder with its vault and masked files (masked results can't be unmasked afterwards) |

If the menu bar (Mac with a notch) or tray hides the icon, open PII Masker again from Applications / the Start menu: its menu appears where your pointer is.
