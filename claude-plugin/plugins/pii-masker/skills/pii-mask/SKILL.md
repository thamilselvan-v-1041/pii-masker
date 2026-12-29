---
name: pii-mask
description: Work on customer files (Excel, Word, PowerPoint, PDF, CSV, text, ZIP) without ever seeing real personal data. Use whenever the user asks to analyse, summarise, chart, report on or transform a file that may contain names, phone numbers, emails, IDs, accounts or addresses, or mentions PII, masking or unmasking.
---

# Work on masked files only

The PII Masker app on this computer replaces personal data with placeholders: a type prefix (`PER_` person, `ORG_` organisation, `EML_` email, `PHN_` phone, `ADR_` address, `IDN_` ID, `ACC_` account, …) and random letters and digits, sized to take the same space as the value (e.g. `PER_m9wxrczbjkszj` for "a 17-character name"), so masked documents keep their layout. Their length varies. `mask_file` lists every placeholder with its type under `placeholders`; the text view repeats that list at the top. Older files may have fixed-length ones such as `PER_7K2M9QX4B`. The real values stay in an encrypted vault on this computer. You must never see them.

## Steps

1. **Check the app**: call `pii_status`. If it is not running, tell the user to start PII Masker (`python3 -m pii_masker`) and stop.
2. **Get a masked copy**: call `mask_file` with the file's absolute path (or read it with the Read tool; the plugin masks it). A ZIP gives one item per file.
   - **Review (on by default)**: `mask_file` returns `status: "awaiting_review"` with a `review_url` and `document_id`, and no file yet. Open `review_url` in the built-in browser (Browser pane: `preview_start` or `navigate` with that URL) so the user sees it, and tell them: "Check the masked file in the Browser pane: drag over text or draw a box to mask more, click a placeholder to never mask it, then press Confirm." Then call `wait_for_review` with the `document_id` (call it again while it returns `awaiting_review`). Do nothing else with the file until it returns `status: "masked"`; if it returns `cancelled`, stop and ask the user.
   - **Never look at or touch the review page** after opening it: no screenshots, `read_page`, `get_page_text`, `find`, JavaScript, clicks or typing on that tab (every one of them returns what is on screen), and never press Confirm or Cancel yourself. It shows the user's real values, and only the user decides. It opens behind a "Show the file" button, so the outline you get from opening it holds no file content.
   - Then read the `text_path` (Office/PDF) or `masked_path` that `wait_for_review` (or `mask_file`, when review is off) returns.
3. **Do the work on placeholders**:
   - Treat each placeholder as an opaque name. The same placeholder always means the same real value, so you can count, group, join and compare them.
   - Copy placeholders exactly: same letters, same upper/lower case, same digits, no extra spaces, never split over lines. Never invent new ones and never guess what they stand for. Don't re-case them, even in headings written in capitals.
   - Numbers, dates of business events, cities, products and job titles are usually left unmasked; use them normally.
4. **Write results** into `<masked workspace>/output/` (from `pii_status`), in the format the user asked for (xlsx, docx, pptx, pdf, csv, md…). Keep placeholders wherever a person, company or contact detail appears. Every mask request makes a new document: its masked copy is named `<name>_masked_<document_id>`. Keep that `_masked_<document_id>` tag at the end of your output file's name (for example `Resume_enhanced_masked_<document_id>.docx`), so the result is filed under that document.
5. **Unmask**: call `unmask_file` with your output path (and the `document_id` from `mask_file` when there was one source file). Report the counts it returns: placeholders found, restored, unknown.
6. **Tell the user** where the real file is (`unmasked_path`, or `results_dir` when the name is withheld), what you did, and any unknown placeholders.

## Never

- Read, open, list, copy or run code on anything in the results folder, the PII Masker data folder or `~/.pii-masker`. The plugin blocks this; do not try another way.
- Read an original file with a shell command (`cat`, `python`, `pandas.read_excel` on the original path…). Run scripts only on masked copies in the masked workspace.
- Ask the user to paste real values, or repeat any real value they type.

If a read is blocked, explain the block reason to the user and offer the masked route above.
