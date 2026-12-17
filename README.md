# PII Masker

Mask customer PII before giving files to Claude or ChatGPT, then restore the real values in the AI's result, all on your own computer.

**Motto: real PII never leaves this computer.** The AI only sees random placeholders such as `PER_7K3QX9MZ4`. These are never fake names or phone numbers, so they can't belong to a real person.

## Requirements

| | Needed |
|---|---|
| System | macOS 12+, Windows 10/11 or Linux |
| Software | Claude Code. Python 3.10+ and git for the command-line install (the Mac and Windows apps set up Python themselves) |
| Memory | about 400 MB while masking |
| Disk | about 600 MB |
| Internet | first install only; after that it runs offline |

## Install

**Mac (recommended)**
1. Download [PII-Masker.dmg](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/PII-Masker.dmg), open it and drag **PII Masker** to **Applications**.
2. Open PII Masker. The first time, macOS may say it can't check the app: right-click it, choose **Open**, then **Open** again.
3. Choose the install folder and click **Install**. A progress bar shows each step; if something fails, the error says why and the arrow next to it shows the full log. If Claude Code is missing, you can install it or skip.
4. Start the server from the **shield icon** in the menu bar.

**Mac / Linux, terminal.** Run from the folder you want it in (creates `./pii-masker`):
```bash
curl -fsSL https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.sh | bash
```

**Windows** (Windows 10 or 11; not yet tested on a real Windows PC)
1. Download [PII-Masker-Setup.exe](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/PII-Masker-Setup.exe) and run it (no admin rights needed). If SmartScreen warns, click **More info** → **Run anyway**.
2. PII Masker opens: choose the install folder and click **Install**. Same steps, progress bar and error details as on the Mac.
3. Start the server from the **PII Masker icon** in the system tray. If you don't see it, click **^** next to the clock, or open PII Masker again from the Start menu to show its menu.

Or in PowerShell, from the folder you want it in:
```powershell
irm https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.ps1 | iex
```

**Install options** for `./install.sh` (PowerShell: `-Start`, `-NoPlugin`, `-Small`, `-Large`):

| Option | Effect |
|---|---|
| `--start` | Start the server when the install is done |
| `--no-plugin` | Don't add the Claude Code plugin |
| `--install-claude` | Install Claude Code too if it is missing |
| `--small` / `--large` | Smaller (about 150 MB memory, misses more names) or larger (about 750 MB) name model instead of the default medium |
| `--step NAME` | Run one step only: `files`, `python`, `packages`, `model`, `claude`, `plugin` |

## Use

1. Start the server: shield icon → **Start PII Masker server**, or `./start.sh` in the `pii-masker` folder (Windows: `start.bat`).
2. Ask Claude Code about a customer file as usual. The plugin masks it first and unmasks Claude's result on your computer. If the server is stopped, the plugin refuses and Claude gets nothing.

**Menu bar icon** (filled shield = running): Start / Stop server, Open PII Masker, Add / Remove Claude plugin, Logs (server and install), Update…, Show install folder, Uninstall…. If the menu bar is full and macOS hides the icon (Macs with a notch), open PII Masker again from Applications: its menu appears where your pointer is.

The Windows tray icon has the same menu.

**Commands**, inside the `pii-masker` folder (Windows: run the `.ps1` files with `powershell -ExecutionPolicy Bypass -File …`):

| Mac / Linux | Windows | What it does |
|---|---|---|
| `./start.sh` | `start.bat` | Start the server at http://127.0.0.1:8765 (`--port N`, `--no-browser`) |
| `./stop.sh` | `stop.ps1` | Stop the server |
| `./plugin.sh add` / `remove` / `status` | `plugin.ps1 add` / `remove` / `status` | Add, remove or check the Claude Code plugin |
| `./install.sh` | `install.ps1` | Update; finished steps are skipped and your data is kept |
| `./uninstall.sh` | `uninstall.ps1` | Remove everything (below) |

Plugin by hand, inside Claude Code: `/plugin marketplace add thamilselvan-v-1041/pii-masker` then `/plugin install pii-masker@pii-masker`. For Claude desktop: upload [pii-masker-plugin.zip](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/pii-masker-plugin.zip) under Plugins → Upload a plugin. The server must still run on the same computer.

## Update

Menu bar → **Update…**, or run `./install.sh` again. Your vault and masked files are kept.

## Uninstall

Menu bar or tray → **Uninstall…**, or `./uninstall.sh` / `uninstall.ps1` (asks first; `--yes` / `-Yes` skips the question). It stops the server, removes the Claude Code plugin, this install's keychain keys, `~/.pii-masker` and the install folder with its vault and masked files. **Results masked with it can never be unmasked afterwards.** The Mac app then offers to move itself to the Trash; the Windows app offers to remove itself from Windows. A git clone of this repo is never deleted.

Nothing is left in pip's download cache: the installer downloads without caching.

## Good to know

- Each computer has its own vault: files masked on one computer can be unmasked only there.
- Scanned PDFs: macOS reads them with Apple Vision (very accurate); Windows and Linux use RapidOCR (weaker).
- The name model (spaCy, local, not an LLM) is saved in `.env` as `PII_MASKER_NER_MODEL`. Medium can miss a name mid-sentence with little context; use `--large` if that matters.

## Workflow

1. Create a project and drop files on **Mask files** (docx, xlsx, pptx, pdf, csv, tsv, json, txt, md, html, xml, eml, or a **ZIP** of them). A progress panel shows each file; files that could not be masked are listed with the reason (damaged, unsupported, password-protected).
2. Click **Preview** to see the full file (sheets, pages, slides) with every masked place highlighted and colour-coded by type, showing the real value and its placeholder. Switch between *Masked*, *Masked + real values* and *Original file*. The leak check must pass. Download the masked file. It has the same format, and its file name is masked too.
3. In Claude or ChatGPT, attach the masked file and paste the **Copy AI instructions** text, which tells the AI to keep the placeholders exactly as they are.
4. Drop the AI's result on **Unmask AI result**. It is attached to the matching file automatically (or becomes a new file).
5. Download the unmasked result. The report shows how many placeholders were restored, auto-repaired or unknown.

The same value always gets the same placeholder within a project, so results that combine several files still unmask correctly. Placeholders are found by scanning the result, not by position, so the AI can rewrite, reorder or change the format freely.

## Project features

- Projects with rename and description, plus soft delete, restore and permanent delete (which also destroys the vault key).
- Version history for each file: original → masked → AI result → unmasked, with re-mask after dictionary changes.
- Files and versions go to a trash with restore. Permanent delete overwrites the file on disk.
- The **Share** button builds a ZIP of masked files only. Originals, unmasked results and the vault can never be included.
- An always-mask / never-mask dictionary, a vault viewer, activity history, and an "Open project folder" action.
- Originals and unmasked files are encrypted at rest. The vault is encrypted with a per-project key kept in the OS keychain.

## Accuracy (measured)

- Synthetic Indian business corpus (Faker en_IN, about 8.7k PII values in 1,500 documents), medium name model: **recall 100%**, precision about 98%. With the large model: recall 99.99%, precision about 97%.
- Unmasking: 100% on all 7 test formats. Changed case, spacing and single-character typos in placeholders are repaired using a checksum.
- Run `python -m eval.evaluate --docs 1500` and `pytest` (first `pip install -r requirements-dev.txt`; the app itself does not need these tools).

## Sample data

`python -m tools.make_samples` writes `samples/Business_Samples.zip` (client sheet, 2 resume PDFs, company profile with liabilities; all fictitious) plus the list of planted PII values. Current result on it: 229/229 planted values hidden; banks, courts, universities, job titles, skills and amounts kept for analysis.

## Claude integration API (`/api/v1`)

Lets a Claude plugin, hook or script mask files *before* Claude reads them and unmask Claude's results *without* Claude ever seeing real values.

- **Auth:** `Authorization: Bearer <key>` (or `X-API-Key`). The key is created on first start in `data/api_key` (mode 600). The server only listens on 127.0.0.1.
- **Folders:** `workspace/masked/` is the only folder Claude should read. `workspace/results/` holds unmasked results; Claude must never read it. Change the location with `PII_MASKER_WORKSPACE`.

| Endpoint | Body | Returns (never real values) |
|---|---|---|
| `GET /api/v1/health` | | status, detector state, supported types, workspace folders |
| `POST /api/v1/check` | `{"path"}` | `action`: `mask` (sensitive, unmasked), `allow` (masked copy or not sensitive), `deny` (results or app data) |
| `POST /api/v1/mask` | `{"path", "project"?, "text_view"?}` | masked copy in the same format plus a masked `.md` text view (Office/PDF), with counts by type and the leak check. ZIPs give one item per file. The same file is served from cache. |
| `POST /api/v1/unmask` | `{"path", "project"?, "document_id"?, "output_dir"?}` | writes the real file to `results/`; returns its path (withheld when the restored name contains PII) and restored/unknown counts |

It fails closed. Unsupported or damaged files, a failed leak check, paths inside the app data, and unmasking into the masked workspace all return errors and write nothing Claude can read. Original file names are never echoed back; items are labelled by their masked names. Files the API masks are stored in the app under the project "Claude workspace" (or the `project` you pass), with full version history.

```bash
KEY=$(cat data/api_key)
curl -s -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d '{"path":"/Users/me/Reports/Client_Report.xlsx"}' http://127.0.0.1:8765/api/v1/mask
```

## Claude Code plugin and activity log

`claude-plugin/` holds a Claude Code plugin that calls this API automatically: files are masked before Claude reads them, and results are unmasked on this computer. Install and limits: [claude-plugin/README.md](claude-plugin/README.md).

Every API request (mask, unmask, blocked read) is logged with the tool that made it, the file, counts by type and links to the original, masked, AI result and unmasked versions. Open **Claude activity** in the app's top bar (`/activity`).

## Building the desktop apps

**Windows:** `windows/` holds the tray app (`PIIMasker.cs`, .NET Framework 4.8, which Windows 10 and 11 already have) and the Inno Setup installer script. GitHub Actions (`.github/workflows/windows.yml`) builds it on every push that changes the app and saves `releases/PII-Masker-Setup.exe`. To build by hand on Windows: install the .NET SDK and Inno Setup 6, then run `windows\build.ps1`. The exe is not code-signed, so SmartScreen warns until it is.

**Mac:**

`macos/build_dmg.sh` compiles `macos/PIIMasker.swift` into a universal **PII Masker.app** (menu bar app with the installer, carrying this repo's source) and writes `releases/PII-Masker.dmg`. Needs the Xcode command line tools. The app is signed ad hoc only; for sharing without the macOS warning it needs an Apple Developer ID signature and notarization.

## Known limits of the first cut

- Numbers are from synthetic data. Measure on your real files before trusting the 99% figure.
- English text plus Indian ID formats only. Indic scripts are not detected yet.
- The default medium name model can miss a name that appears mid-sentence with little context (for example "Can Priya Ramesh sign on behalf of the company?"); the large model catches it. Install with `--large` if that matters more than disk space, and review masked files before sharing.
- Scanned PDFs are read with local OCR (Apple Vision on macOS, about 99% character accuracy on 150–300 DPI scans; RapidOCR elsewhere, less accurate). The masked copy holds only the recognised text: page images are left out, because a picture of a name cannot be masked reliably. A blank or unreadable scan is refused. Images in other files are still removed.
- Formatting inside a cell or run may be simplified where a placeholder replaced text that spanned several runs.
- A placeholder the AI completely invents or rewrites beyond one character can't be restored. It is listed as "unknown".
