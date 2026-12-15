# PII Masker plugin for Claude Code

Claude never sees real personal data. When Claude opens a customer file, the plugin has the local PII Masker app mask it first and hands Claude the masked copy. When Claude produces a result, the app restores the real values on this computer, and Claude only gets counts back.

Works in **Claude Code** (terminal, the desktop app's Code tab, IDE extensions). It does **not** apply to files attached with the paperclip in regular Claude chat or claude.ai; for those, mask the file in the app and attach the masked copy.

## Install (once)

1. Install and start the PII Masker app on this computer (see the main [README](../README.md#quick-start)). It writes `~/.pii-masker/connection.json` (owner-only) so the plugin can find it.
2. Add the plugin:
   ```bash
   claude plugin marketplace add thamilselvan-v-1041/pii-masker
   claude plugin install pii-masker@pii-masker
   ```
   From a local copy instead: `claude plugin marketplace add /path/to/pii-masker`.
3. Let `@file` attachments go through the masking hook. Add this to `~/.claude/settings.json` and restart Claude Code:
   ```json
   { "env": { "CLAUDE_CODE_DISABLE_FILE_MENTIONS": "1" } }
   ```
   Without it, the plugin blocks prompts that `@`-mention a customer file (an `@` file is attached before any hook can mask it).

Requires `python3` on the PATH (standard library only).

## Turn masking on or off

Masking is **off by default**. While it is off, the plugin masks and blocks nothing: Claude reads files as they are, and the `mask_file` / `unmask_file` tools answer that masking is turned off. Turn it on before working on customer files:

- In the app: open **Claude activity** (`http://127.0.0.1:8765/activity`) and flip the **Claude masking** switch in the top bar.
- In a terminal: `python3 -m pii_masker plugin on` (also `off` and `status`).

The setting is saved in `~/.pii-masker/plugin.json` and takes effect on Claude's next file read; no restart is needed. Only you can change it: while masking is on, the plugin blocks Claude from editing that file or running the on/off command.

## What happens

| Claude does | Plugin does |
|---|---|
| Reads an `.xlsx .docx .pptx .pdf .csv .tsv .eml .rtf .zip` anywhere, or a `.txt .md .json .log .html .xml` in a protected folder | Masks it through the app and swaps in the masked copy (Office/PDF as masked text). ZIPs: tells Claude the masked file paths. |
| Searches (Grep/Glob) a protected folder, or a folder that contains one | Blocks it. A single sensitive file is searched as its masked copy. |
| Runs a shell command that names an unmasked sensitive file, a protected folder, or the results/data folder | Blocks it. |
| Reads the results folder, the app data folder or the connection file | Blocks it. |
| `@`-mentions a customer file | Blocks the prompt unless step 3 is set. |
| Calls `mask_file` / `unmask_file` / `pii_status` (MCP tools) | Masks, or unmasks into the results folder; returns paths and counts only. |

If the app is not running, or a file cannot be masked safely, the read is **blocked** (fail closed).

Protected folders default to `~/Downloads`, `~/Documents`, `~/Desktop`. Change them by starting the app with `PII_MASKER_PROTECTED_DIRS=/path/one:/path/two`.

Use the `/pii-masker:pii-mask` skill (or just ask Claude to analyse a customer file) for the full workflow: mask → work on placeholders → write the output to the masked workspace's `output` folder → `unmask_file`.

Every request, including blocked ones, is listed on the app's **Claude activity** page (`http://127.0.0.1:8765/activity`): tool, file, values masked by type, links to the original, masked, AI result and unmasked versions.

## Limits

- A script Claude runs can open files by itself (for example a Python file that reads a path it builds at run time). The shell check only sees paths written in the command. For a hard guarantee, also turn on Claude Code's sandbox with file-system rules that deny the protected folders and the results folder.
- `.txt .md .json` and similar files outside protected folders are not masked (they are usually code and docs).
- Scanned PDFs are OCR'd on this computer and masked as text (page images are dropped). Standalone images (`.png .jpg`) are not masked.
- File names in folders that are not protected can be seen by Claude (for example with `ls`).
