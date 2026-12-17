# PII Masker

Mask customer PII before giving files to Claude or ChatGPT, then restore the real values in the AI's result, all on your own computer.

**Motto: real PII never leaves this computer.** The AI only sees random placeholders such as `PER_7K3QX9MZ4`. These are never fake names or phone numbers, so they can't belong to a real person.

## Requirements

| | Needed |
|---|---|
| System | macOS, Windows or Linux |
| Software | Python 3.10 or newer, git, Claude Code |
| Memory (RAM) | about 400 MB while masking (medium name model, the default); 4 GB total is enough |
| Disk | about 1 GB free (about 600 MB for the app and name model, plus download space) |
| Internet | first install only; after that it runs fully offline |

## Quick start

Everything runs on your own computer: masking, the vault of real values, and unmasking. Claude only ever receives the masked copy.

See [Requirements](#requirements). The first install downloads a few hundred MB of packages and the name model; none of your files are uploaded.

**macOS / Linux**, one command. Run it from the folder you want the app in; it creates a `pii-masker` folder there and adds the Claude Code plugin:
```bash
curl -fsSL https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.sh | bash
```

**Windows** (PowerShell):
```powershell
irm https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.ps1 | iex
```

Already cloned the repo? Run `./install.sh` (or `install.ps1` on Windows) inside it. Options: `--start` to start the app afterwards, `--no-plugin` to skip the Claude Code plugin, `--small` or `--large` to pick another name model (see [Name model](#name-model)) (in PowerShell: `-Start`, `-NoPlugin`, `-Small`, `-Large`). Running it again is safe: it updates the app and skips what is already installed.

New computer with nothing installed? Follow [Install on a new computer](#install-on-a-new-computer-step-by-step).

Then start the app whenever you want to use it, from the folder you installed in, and keep its window open:
```bash
cd pii-masker && ./start.sh
```
On Windows, double-click `start.bat` in the `pii-masker` folder. The app opens at http://127.0.0.1:8765.

Ask Claude about a customer file as usual. The plugin masks it before Claude reads it and unmasks Claude's result on your computer. If the app is not running, the plugin refuses to mask and Claude gets nothing. Details: [claude-plugin/README.md](claude-plugin/README.md).

If Claude Code was not installed yet when you ran the installer, add the plugin in Claude Code:
```
/plugin marketplace add thamilselvan-v-1041/pii-masker
/plugin install pii-masker@pii-masker
```

**Claude desktop / claude.ai plugin upload:** download [pii-masker-plugin.zip](https://github.com/thamilselvan-v-1041/pii-masker/raw/main/releases/pii-masker-plugin.zip) and upload it under Plugins → Upload a plugin (maintainers: rebuild it with `tools/build_plugin_zip.sh` after changing the plugin). The app above must still be installed and running on the same computer; where Claude cannot run commands on your computer (cloud or sandboxed sessions) the plugin refuses to mask, so Claude gets nothing.

Scanned PDFs: on macOS, text is read with Apple Vision (about 99% accurate). On Windows and Linux, RapidOCR is used, which is less accurate on scans.

## Install on a new computer (step by step)

These steps start from a computer with nothing installed. Skip any step whose tool you already have.

### macOS

1. **Open Terminal** (Cmd+Space, type "Terminal", press Enter).
2. **Install git**. Skip this if `git --version` already shows a version.
   ```bash
   xcode-select --install
   ```
   Click **Install** in the window that appears and wait for it to finish.
3. **Install Homebrew**, if it is not installed yet:
   ```bash
   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
   ```
   When it finishes, run the two `eval ...` lines it prints under "Next steps".
4. **Install Python**:
   ```bash
   brew install python
   ```
5. **Install Claude Code**:
   ```bash
   curl -fsSL https://claude.ai/install.sh | bash
   ```
6. **Sign in to Claude Code once**: run `claude`, sign in in the browser, then type `/exit`.
   ```bash
   claude
   ```
7. **Install PII Masker and its Claude Code plugin** (about 2 minutes):
   ```bash
   curl -fsSL https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.sh | bash
   ```
   It ends with "PII Masker is installed in ./pii-masker". To install somewhere else, `cd` to that folder first.
8. **Start the app**, and leave this Terminal window open:
   ```bash
   cd pii-masker && ./start.sh
   ```
   Your browser opens http://127.0.0.1:8765.
9. **Use it**: open a **new** Terminal window, go to your work folder, run `claude` and ask about a customer file. Claude only ever sees the masked copy.

### Windows

1. **Install Python** from https://www.python.org/downloads/. On the first screen, tick **Add python.exe to PATH**, then click **Install Now**.
2. **Install git** from https://git-scm.com/download/win. The default options are fine.
3. **Open PowerShell** from the Start menu and install Claude Code:
   ```powershell
   irm https://claude.ai/install.ps1 | iex
   ```
4. **Sign in to Claude Code once**: run `claude`, sign in, then type `/exit`.
5. **Close PowerShell, open a new window** (so it finds the new programs), and install PII Masker and its plugin:
   ```powershell
   irm https://raw.githubusercontent.com/thamilselvan-v-1041/pii-masker/main/install.ps1 | iex
   ```
6. **Start the app**: double-click `start.bat` in the `pii-masker` folder the installer created, and keep that window open.
7. **Use it**: run `claude` in another PowerShell window and work as usual.

The Windows installer has not yet been tested on a real Windows machine. If a step fails, please open an issue with the error.

### Every day after that

1. Start the app: `./start.sh` inside the `pii-masker` folder on macOS, or double-click `start.bat` there on Windows.
2. Use Claude Code.
3. When you are done, press **Ctrl+C** in the app window. Do not use Ctrl+Z: it only pauses the app, and the plugin then cannot mask anything.

### Updating

Run the same install command again (step 7 on macOS, step 5 on Windows). It updates the app and skips what is already installed. Your vault and data are kept.

### Good to know

- **Each computer has its own vault.** Files masked on one computer can be unmasked only on that same computer.
- **If the app is not running**, the plugin refuses to mask and Claude gets nothing, so real data never slips through.
- **Scanned PDFs**: macOS reads them with Apple Vision (very accurate); Windows and Linux use RapidOCR, which is weaker on scans.

## Run (manual setup)

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt && .venv/bin/python -m spacy download en_core_web_md
```

```bash
.venv/bin/python -m pii_masker
```

The app opens at http://127.0.0.1:8765. Options: `--port`, `--data <folder>` (default `./data`), `--no-browser`, `--keystore file` (default: macOS Keychain).

### Name model

Names, companies and places have no fixed pattern, so the app finds them with a local spaCy name model (not an LLM). Pick its size with an install option; the choice is saved in `.env` as `PII_MASKER_NER_MODEL`.

| Install option | Model | Memory while masking | Download |
|---|---|---|---|
| (default) | `en_core_web_md` | about 400 MB | about 50 MB |
| `--small` | `en_core_web_sm` | about 150 MB | about 15 MB; misses more names |
| `--large` | `en_core_web_lg` | about 750 MB | about 400 MB |

On the synthetic test set below, medium and large give the same result, but medium can miss some mid-sentence names (see [Known limits](#known-limits-of-the-first-cut)).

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

## Known limits of the first cut

- Numbers are from synthetic data. Measure on your real files before trusting the 99% figure.
- English text plus Indian ID formats only. Indic scripts are not detected yet.
- The default medium name model can miss a name that appears mid-sentence with little context (for example "Can Priya Ramesh sign on behalf of the company?"); the large model catches it. Install with `--large` if that matters more than disk space, and review masked files before sharing.
- Scanned PDFs are read with local OCR (Apple Vision on macOS, about 99% character accuracy on 150–300 DPI scans; RapidOCR elsewhere, less accurate). The masked copy holds only the recognised text: page images are left out, because a picture of a name cannot be masked reliably. A blank or unreadable scan is refused. Images in other files are still removed.
- Formatting inside a cell or run may be simplified where a placeholder replaced text that spanned several runs.
- A placeholder the AI completely invents or rewrites beyond one character can't be restored. It is listed as "unknown".
