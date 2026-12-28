"use strict";
(() => {
  const TOKEN = document.querySelector('meta[name="app-token"]').content;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const TOKEN_RE = /\b(PER|ORG|EML|PHN|ADR|IDN|ACC|CRD|UPI|URL|IPA|DOB|LOC|CUS|DOC)_[0-9A-Z]{9}\b/g;
  const TYPE_NAMES = { PER: "Person", ORG: "Organisation", EML: "Email", PHN: "Phone", ADR: "Address", IDN: "ID number", ACC: "Bank account",
    CRD: "Card", UPI: "UPI", URL: "Personal URL", IPA: "IP address", DOB: "Date of birth", LOC: "Location", CUS: "Custom" };
  const state = { projects: [], pid: null, docs: [], selected: new Set(), meta: null, pendingResultDoc: null };

  // ------------------------------------------------------------------ helpers
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmtSize = (n) => n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : `${(n / 1048576).toFixed(1)} MB`;
  const fmtShort = (t) => new Date(t * 1000).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  const fmtTime = (t) => new Date(t * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  async function api(method, path, body, raw = false) {
    const opts = { method, headers: { "X-PII-Token": TOKEN } };
    if (body instanceof FormData) opts.body = body;
    else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers["Content-Type"] = "application/json"; }
    const res = await fetch(path, opts);
    if (!res.ok) {
      let msg = res.statusText;
      try { msg = (await res.json()).detail || msg; } catch (_) { /* ignore */ }
      throw new Error(typeof msg === "string" ? msg : JSON.stringify(msg));
    }
    return raw ? res : res.json();
  }

  // ------------------------------------------------------------------ Claude masking switch (on while the server runs)
  function showPlugin(on) {
    const t = $("#pluginToggle");
    t.checked = on; t.disabled = false;
    $("#pluginLabel").textContent = `Claude masking: ${on ? "On" : "Off"}`;
    t.closest(".plugin-switch").classList.toggle("off", !on);
  }
  $("#pluginToggle").addEventListener("change", async (e) => {
    const want = e.target.checked;
    e.target.disabled = true;
    try { showPlugin((await api("POST", "/api/plugin", { enabled: want })).enabled); }
    catch (_) { showPlugin(!want); }
    if (!want) toast("Claude masking is off: Claude Code reads files without masking until you turn it back on.", "bad");
  });
  api("GET", "/api/plugin").then((r) => showPlugin(r.enabled)).catch(() => {});

  function toast(msg, kind = "") {
    const el = document.createElement("div");
    el.className = `toast ${kind}`;
    el.textContent = msg;
    $("#toasts").appendChild(el);
    setTimeout(() => el.remove(), kind === "bad" ? 9000 : 4500);
  }

  async function busy(text, fn) {
    $("#busyText").textContent = text;
    $("#busy").hidden = false;
    try { return await fn(); } catch (e) { toast(e.message, "bad"); throw e; } finally { $("#busy").hidden = true; }
  }

  function modal(title, bodyHtml, buttons = [], opts = {}) {
    $("#modal .modal-box").classList.toggle("narrow", !!opts.narrow);
    $("#modalTitle").textContent = title;
    $("#modalBody").innerHTML = bodyHtml;
    const foot = $("#modalFoot");
    foot.innerHTML = "";
    for (const b of buttons) {
      const btn = document.createElement("button");
      btn.className = `btn ${b.cls || ""}`;
      btn.textContent = b.label;
      btn.onclick = b.onClick;
      foot.appendChild(btn);
    }
    $("#modal").hidden = false;
  }
  const closeModal = () => { $("#modal").hidden = true; };
  $("#modalClose").onclick = closeModal;
  $("#modal").addEventListener("click", (e) => { if (e.target.id === "modal") closeModal(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") { closeModal(); $("#moreMenu").hidden = true; } });

  async function saveBlob(res, fallback) {
    const blob = await res.blob();
    const cd = res.headers.get("Content-Disposition") || "";
    const m = cd.match(/filename\*=UTF-8''([^;]+)/);
    const name = m ? decodeURIComponent(m[1]) : fallback;
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 1000);
    return name;
  }

  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); }
    catch (_) {
      const ta = document.createElement("textarea"); ta.value = text; document.body.appendChild(ta); ta.select();
      document.execCommand("copy"); ta.remove();
    }
  }

  // ------------------------------------------------------------------ meta
  async function loadMeta() {
    state.meta = await api("GET", "/api/meta");
    $("#fileInput").accept = state.meta.supported.join(",");
    $("#resultInput").accept = state.meta.supported.join(",");
    const m = state.meta.ner_model;
    const ms = $("#modelStatus");
    ms.textContent = m === "loading" ? "Loading detector…" : m === "unavailable" ? "Patterns only" : "● Ready";
    ms.className = `pill ${m === "loading" || m === "unavailable" ? "warn" : "ok"}`;
    ms.title = m === "loading" ? "The name-detection model is loading" : `Name detection: ${m}`;
    if (m === "loading") setTimeout(loadMeta, 2500);
    if (state.docs) renderDocs();   // Claude app or Claude on the web, now that the server has said
  }

  // ------------------------------------------------------------------ projects
  async function loadProjects(selectId) {
    state.projects = await api("GET", "/api/projects");
    const ul = $("#projectList");
    ul.innerHTML = state.projects.map((p) =>
      `<li data-id="${p.id}" class="${p.id === (selectId || state.pid) ? "active" : ""}"><span>${esc(p.name)}</span><span class="count">${p.documents}</span></li>`).join("");
    $$("li", ul).forEach((li) => li.onclick = () => selectProject(li.dataset.id));
    const target = selectId || state.pid;
    if (target && state.projects.some((p) => p.id === target)) await selectProject(target);
    else if (state.projects.length) await selectProject(state.projects[0].id);
    else { state.pid = null; $("#projectView").hidden = true; $("#emptyState").hidden = false; }
  }

  async function selectProject(pid) {
    state.pid = pid;
    state.selected.clear();
    $$("#projectList li").forEach((li) => li.classList.toggle("active", li.dataset.id === pid));
    const p = state.projects.find((x) => x.id === pid) || await api("GET", `/api/projects/${pid}`);
    $("#emptyState").hidden = true;
    $("#projectView").hidden = false;
    $("#projName").textContent = p.name;
    await loadDocs();
  }

  function newProject() {
    modal("New project", `<div class="form">
      <label>Project name</label><input type="text" id="npName" style="width:100%" placeholder="e.g. FY24 Annual report analysis">
      <label>Description <span class="hint">(optional)</span></label><input type="text" id="npDesc" style="width:100%"></div>`,
      [{ label: "Cancel", onClick: closeModal }, { label: "Create project", cls: "primary", onClick: async () => {
        const name = $("#npName").value.trim();
        if (!name) return toast("Enter a project name", "bad");
        const p = await api("POST", "/api/projects", { name, description: $("#npDesc").value.trim() });
        closeModal();
        await loadProjects(p.id);
        toast("Project created", "ok");
      } }]);
    setTimeout(() => $("#npName").focus(), 50);
  }
  $("#newProjectBtn").onclick = newProject;
  $("#emptyNewBtn").onclick = newProject;

  function inlineEdit(el, field) {
    el.onclick = () => {
      const p = state.projects.find((x) => x.id === state.pid);
      const input = document.createElement("input");
      input.type = "text";
      input.value = field === "name" ? p.name : (p.description || "");
      input.style.width = "100%";
      el.replaceWith(input);
      input.focus();
      const done = async (save) => {
        input.replaceWith(el);
        if (save && input.value.trim() !== (field === "name" ? p.name : p.description || "")) {
          if (field === "name" && !input.value.trim()) return;
          await api("PATCH", `/api/projects/${state.pid}`, { [field]: input.value.trim() });
          await loadProjects(state.pid);
        }
      };
      input.onkeydown = (e) => { if (e.key === "Enter") done(true); if (e.key === "Escape") done(false); };
      input.onblur = () => done(true);
    };
  }
  inlineEdit($("#projName"), "name");

  // ------------------------------------------------------------------ documents
  async function loadDocs() {
    state.docs = await api("GET", `/api/projects/${state.pid}/documents`);
    renderDocs();
  }

  function statusOf(v) {
    const r = v.report;
    if (v.kind === "masked" && r) {
      const ok = r.leak_check && r.leak_check.passed;
      return `<span class="status ${ok ? "ok" : "bad"}">${ok ? "✓ Leak check passed" : "✕ Leak check failed"}</span> <span class="muted">${r.total} values · ${r.unique} unique</span>`;
    }
    if (v.kind === "unmasked" && r) {
      const cls = r.unknown_count ? "warn" : "ok";
      return `<span class="status ${cls}">${r.resolved}/${r.found} restored (${r.accuracy}%)</span>${r.unknown_count ? ` <span class="muted">${r.unknown_count} unknown</span>` : ""}`;
    }
    if (v.kind === "original") return `<span class="muted">Encrypted on disk</span>`;
    if (v.kind === "ai_result") return `<span class="muted">From Claude / ChatGPT</span>`;
    return "";
  }

  const latest = (d, kind) => [...d.versions].reverse().find((v) => v.kind === kind);
  const extOf = (n) => { const e = (n.split(".").pop() || "").toLowerCase(); return ["xlsx", "xlsm", "csv", "tsv", "docx", "docm", "pptx", "pptm", "pdf"].includes(e) ? e : "other"; };
  state.open = new Set();

  // App that opens a file with its full layout and design (the web preview is text only).
  const appFor = (n) => ({ docx: "Word", docm: "Word", rtf: "Word", xlsx: "Excel", xlsm: "Excel", csv: "Excel", tsv: "Excel",
    pptx: "PowerPoint", pptm: "PowerPoint", pdf: "PDF viewer", html: "browser", htm: "browser", eml: "Mail",
    txt: "text editor", text: "text editor", log: "text editor", md: "text editor", markdown: "text editor",
    json: "text editor", xml: "text editor" })[(n.split(".").pop() || "").toLowerCase()] || "app";

  const kindName = (n) => ({ Word: "Word document", Excel: "Spreadsheet", PowerPoint: "Presentation", "PDF viewer": "PDF",
    browser: "Web page", Mail: "Email", "text editor": "Text file" })[appFor(n)] || "File";

  // One pane of a file card: a labelled stage, its status, the file it holds and its buttons (main one first).
  function pane(step, title, hint, body) {
    return `<section class="pane">
      <div class="pane-head"><span class="pane-step">${step}</span><span class="pane-title">${title}</span><span class="pane-hint">${hint}</span></div>
      ${body}</section>`;
  }
  const fileLine = (v) => `<div class="pane-file" title="${esc(v.filename)}"><span class="fname">${esc(v.filename)}</span></div>`;
  const util = (act, label, v, title = "") =>
    `<button class="util" data-act="${act}"${v ? ` data-v="${v.id}"` : ""}${title ? ` title="${esc(title)}"` : ""}>${label}</button>`;
  const btn = (act, label, v, extra = "", title = "", attrs = "") =>
    `<button class="btn small ${extra}" data-act="${act}"${v ? ` data-v="${v.id}"` : ""}${title ? ` title="${esc(title)}"` : ""}${attrs}>${label}</button>`;

  function aiPane(d, m, ai, orig) {
    const hint = "Only placeholders, safe to share";
    if (m) {
      const r = m.report || {}, ok = r.leak_check?.passed;
      return pane("1", "For AI", hint, `
        <div class="pane-status">${ok ? `<span class="status ok">✓ Safe for AI</span>` : `<span class="status bad">✕ Leak check failed</span>`}
          <span class="muted">${r.total ?? 0} values masked</span></div>
        ${fileLine(m)}
        <div class="pane-acts"><span class="acts-label">Work on it in</span>
          ${state.meta?.claude_app === false
            ? btn("webAI", "Claude ↗", m, "primary", "Save the masked copy, copy the instructions and open Claude on the web", ' data-ai="claude"')
            : btn("editClaude", "Claude app", null, "primary", `Open the Claude app with this masked copy attached (document ${d.id})`)}
          ${btn("webAI", "ChatGPT ↗", m, "", "Save the masked copy, copy the instructions and open ChatGPT on the web", ' data-ai="chatgpt"')}
          ${btn("webAI", "Gemini ↗", m, "", "Save the masked copy, copy the instructions and open Gemini on the web", ' data-ai="gemini"')}
        </div>
        <div class="pane-utils">
          ${util("prompt", "Copy AI prompt", m, "Instructions to paste into any AI with the masked file")}
          ${util("preview", "Preview", m)}
          ${util("fixMask", "Fix masking", m, "Masked something by mistake? Choose values to never mask, then this file is masked again")}
          ${util("download", "Download", m)}
        </div>`);
    }
    if (orig) return pane("1", "For AI", hint, `<div class="pane-status"><span class="status warn"><span class="mini-spin"></span> Masking…</span></div>`);
    if (ai) return pane("1", "For AI", "Made by AI, with placeholders", `
        <div class="pane-status"><span class="status neutral">AI result</span><span class="muted">no original file</span></div>
        ${fileLine(ai)}
        <div class="pane-acts">${btn("download", "⬇ Download", ai, "primary")}</div>
        <div class="pane-utils">${util("preview", "Preview", ai)}</div>`);
    return pane("1", "For AI", hint, `<div class="pane-empty">Nothing masked yet.</div>`);
  }

  function realPane(d, un, ai) {
    const hint = "Real values, stays on this computer";
    if (un) {
      const r = un.report || {}, cls = r.unknown_count ? "warn" : "ok";
      return pane("2", "Real values", hint, `
        <div class="pane-status"><span class="status ${cls}">${r.unknown_count ? "!" : "✓"} ${r.resolved ?? 0}/${r.found ?? 0} restored</span>
          ${r.unknown_count ? `<span class="muted">${r.unknown_count} unknown placeholders</span>` : `<span class="muted">${r.accuracy ?? 100}%</span>`}</div>
        ${fileLine(un)}
        <div class="pane-acts">
          ${btn("download", "⬇ Download", un, "primary")}
          ${btn("openApp", `Open in ${appFor(un.filename)}`, un, "", "See the full layout and design")}
        </div>
        <div class="pane-utils">
          ${util("preview", "Preview", un)}
          ${un.report ? util("report", "Restore report", un) : ""}
        </div>`);
    }
    return pane("2", "Real values", hint, `
      <button class="pane-drop" data-act="result">
        <span class="pd-icon">⬆</span>
        <span><b>Upload the AI's result</b><br><span class="muted">${ai ? "Unmasking it puts the real values back" : "The file Claude, ChatGPT or Gemini sent back"}</span></span>
      </button>`);
  }

  function renderDocs() {
    const q = ($("#docSearch").value || "").toLowerCase();
    const docs = state.docs.filter((d) => !q || d.name.toLowerCase().includes(q) || d.versions.some((v) => v.filename.toLowerCase().includes(q)));
    $("#docCount").textContent = state.docs.length ? state.docs.length : "";
    if (!docs.length) {
      $("#docList").innerHTML = `<p class="muted" style="text-align:center;padding:30px 0">${state.docs.length ? "No matching files." : "No files yet. Drop a file on “Mask files” to start."}</p>`;
      return;
    }
    $("#docList").innerHTML = docs.map((d) => {
      const m = latest(d, "masked"), ai = latest(d, "ai_result"), un = latest(d, "unmasked"), orig = latest(d, "original");
      const ext = extOf(d.name);
      const last = d.versions[d.versions.length - 1];
      const open = state.open.has(d.id), menu = state.menuDoc === d.id;
      return `<article class="doc" data-doc="${d.id}">
        <header class="doc-head">
          <div class="ext ${ext}">${ext === "other" ? "file" : ext}</div>
          <div class="doc-id">
            <div class="doc-title" title="${esc(d.name)}">${esc(d.name)}</div>
            <div class="doc-meta">${kindName(d.name)}${orig ? "" : " · made by AI"} · updated ${last ? fmtTime(last.created) : ""} · <span class="mono">ID ${d.id}</span></div>
          </div>
          <div class="doc-tools">
            <button class="chip-btn ${open ? "on" : ""}" data-act="versions" title="All versions of this file">History · ${d.versions.length}</button>
            <div class="menu">
              <button class="icon-btn" data-act="more" title="More actions" aria-label="More actions">⋯</button>
              ${menu ? `<div class="menu-pop doc-menu">
                <button data-act="result"><span class="mi">⬆</span><span>Upload AI result<small>Unmask a file the AI returned</small></span></button>
                ${orig ? `<button data-act="remask"><span class="mi">↻</span><span>Mask again<small>Use the current rules</small></span></button>` : ""}
                <hr><button class="danger" data-act="trashDoc"><span class="mi">🗑</span><span>Delete file<small>Moves it and its versions to trash</small></span></button></div>` : ""}
            </div>
          </div>
        </header>
        <div class="panes">${aiPane(d, m, ai, orig)}${realPane(d, un, ai)}</div>
        ${open ? `<table class="versions"><thead><tr><th></th><th>Ver.</th><th>Kind</th><th>File</th><th class="when">Saved</th><th></th></tr></thead><tbody>${d.versions.map((v) => `
          <tr data-v="${v.id}">
            <td class="sel">${["masked", "ai_result"].includes(v.kind) ? `<input type="checkbox" data-sel="${v.id}" ${state.selected.has(v.id) ? "checked" : ""} title="Select for sharing">` : ""}</td>
            <td class="vno">v${v.no}</td>
            <td><span class="kind ${v.kind}">${esc(v.kind_label)}</span></td>
            <td class="fname" title="${esc(v.filename)} · ${fmtSize(v.size)}">${esc(v.filename)}</td>
            <td class="when">${fmtShort(v.created)}</td>
            <td class="acts">
              <button class="util" data-act="preview">Preview</button>
              <button class="util" data-act="openApp" title="Open in ${appFor(v.filename)} to see the full layout and design">Open</button>
              <button class="util" data-act="download">Download</button>
              <button class="util danger" data-act="trashVer" title="Move this version to trash">Delete</button>
            </td>
          </tr>`).join("")}</tbody></table>` : ""}
      </article>`;
    }).join("");
  }

  // ChatGPT / Gemini on the web cannot reach this computer: save the masked copy, copy the instructions,
  // then open the site from a button in the dialog (a click, so the browser does not block the new tab).
  const WEB_AI = {
    claude: { name: "Claude", url: "https://claude.ai/new" },
    chatgpt: { name: "ChatGPT", url: "https://chatgpt.com/" },
    gemini: { name: "Gemini", url: "https://gemini.google.com/app" },
  };
  async function sendToWebAI(key, ver) {
    const ai = WEB_AI[key];
    if (!ai || !ver) return;
    const { prompt } = await api("GET", `/api/prompt?filename=${encodeURIComponent(ver.filename)}`);
    await copyText(prompt);
    const res = await api("GET", `/api/versions/${ver.id}/download`, undefined, true);
    const name = await saveBlob(res, ver.filename);
    modal(`Work on this file in ${ai.name}`, `
      <ol class="steps">
        <li class="done"><b>Masked copy saved</b><span>${esc(name)} is in your Downloads folder. It holds only placeholders.</span></li>
        <li class="done"><b>Instructions copied</b><span>They tell ${ai.name} to keep every placeholder exactly as written.</span></li>
        <li><b>In ${ai.name}</b><span>Attach the masked copy, paste the instructions (⌘V / Ctrl+V), then type your request. Ask for a file back.</span></li>
        <li><b>Back here</b><span>Drop the file ${ai.name} returns on <b>Unmask AI result</b> to put the real values back.</span></li>
      </ol>
      <p class="callout warn">Attach only the masked copy. Never attach or paste the original file.</p>`,
      [{ label: "Close", onClick: closeModal },
       { label: `Open ${ai.name} ↗`, cls: "primary", onClick: () => { window.open(ai.url, "_blank", "noopener"); closeModal(); } }],
      { narrow: true });
  }

  $("#docSearch").oninput = renderDocs;
  $("#docList").addEventListener("change", (e) => {
    const id = e.target.dataset.sel;
    if (!id) return;
    if (e.target.checked) state.selected.add(id); else state.selected.delete(id);
  });
  $("#docList").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-act]");
    if (!btn) return;
    const did = btn.closest(".doc")?.dataset.doc;
    const vid = btn.dataset.v || btn.closest("tr")?.dataset.v;
    const doc = state.docs.find((d) => d.id === did);
    const ver = doc?.versions.find((v) => v.id === vid);
    const act = btn.dataset.act;
    try {
      if (act !== "more" && state.menuDoc) { state.menuDoc = null; renderDocs(); }
      if (act === "more") {
        e.stopPropagation();
        state.menuDoc = state.menuDoc === did ? null : did;
        renderDocs();
      } else if (act === "versions") {
        state.open.has(did) ? state.open.delete(did) : state.open.add(did);
        renderDocs();
      } else if (act === "download") {
        const res = await api("GET", `/api/versions/${vid}/download`, undefined, true);
        const name = await saveBlob(res, ver.filename);
        toast(`Downloaded ${name}`, "ok");
      } else if (act === "editClaude") {
        const r = await api("POST", `/api/documents/${did}/edit-in-claude`);
        toast(`Opening Claude with ${r.file}. When Claude returns the edited file, drop it on “Unmask AI result”: the ID in its name files it under this document.`, "ok");
      } else if (act === "webAI") {
        await sendToWebAI(btn.dataset.ai, ver);
      } else if (act === "openApp") {
        await api("POST", `/api/versions/${vid}/open`);
        toast(`Opening ${ver.filename} in ${appFor(ver.filename)}…`, "ok");
      } else if (act === "preview" || act === "fixMask") window.open(`/preview/${vid}`, "_blank");
      else if (act === "report") showReport(ver);
      else if (act === "prompt") {
        const { prompt } = await api("GET", `/api/prompt?filename=${encodeURIComponent(ver.filename)}`);
        await copyText(prompt);
        toast("AI instructions copied. Paste them into Claude / ChatGPT together with the masked file.", "ok");
      } else if (act === "trashVer") {
        if (!confirm(`Move ${ver.filename} (v${ver.no}) to trash?`)) return;
        await api("DELETE", `/api/versions/${vid}`);
        await loadDocs();
        toast("Moved to trash");
      } else if (act === "trashDoc") {
        if (!confirm(`Move "${doc.name}" and all its versions to trash?`)) return;
        await api("DELETE", `/api/documents/${did}`);
        await loadProjects(state.pid);
        toast("Moved to trash");
      } else if (act === "remask") {
        await busy("Masking…", () => api("POST", `/api/documents/${did}/mask`));
        await loadDocs();
        toast("New masked version created", "ok");
      } else if (act === "result") {
        state.pendingResultDoc = did;
        $("#resultInput").click();
      }
    } catch (err) { toast(err.message, "bad"); }
  });

  // ------------------------------------------------------------------ uploads
  // ---- uploads with live progress (ZIPs are unpacked on the server)
  function xhrUpload(url, fd, onPct) {
    return new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open("POST", url);
      x.setRequestHeader("X-PII-Token", TOKEN);
      x.upload.onprogress = (e) => { if (e.lengthComputable) onPct(Math.round((e.loaded / e.total) * 100)); };
      x.onload = () => {
        let body = {};
        try { body = JSON.parse(x.responseText); } catch (_) { /* */ }
        x.status < 300 ? resolve(body) : reject(new Error(body.detail || x.statusText || "Upload failed"));
      };
      x.onerror = () => reject(new Error("Upload failed: the app is not reachable."));
      x.send(fd);
    });
  }

  const ICON = { queued: "○", masking: "◐", done: "✓", warning: "!", failed: "✕" };
  function jobPanel(id) {
    let el = document.getElementById(`job-${id}`);
    if (!el) {
      el = document.createElement("div");
      el.className = "job";
      el.id = `job-${id}`;
      $("#jobs").prepend(el);
    }
    return el;
  }

  function drawJob(el, j, uploadPct) {
    const total = j.total || 0, done = j.processed || 0;
    const ok = j.items.filter((x) => x.status === "done").length;
    const warn = j.items.filter((x) => x.status === "warning").length;
    const bad = j.items.filter((x) => x.status === "failed").length;
    const finished = j.state === "finished";
    const pct = uploadPct !== undefined ? uploadPct : total ? Math.round((done / total) * 100) : 0;
    const title = uploadPct !== undefined ? `Uploading… ${uploadPct}%`
      : finished ? `${ok + warn} of ${total} file${total === 1 ? "" : "s"} masked${bad ? ` · ${bad} failed` : ""}`
        : `Masking ${Math.min(done + 1, total)} of ${total}${j.current ? ` · ${j.current}` : ""}`;
    const items = finished ? [...j.items].sort((a, b) => (b.status === "failed") - (a.status === "failed")) : j.items;
    el.className = `job ${finished ? (bad ? "has-failed" : "all-ok") : "running"}`;
    el.innerHTML = `
      <div class="job-head">
        <div class="job-title">${finished ? (bad ? "⚠" : "✓") : `<span class="mini-spin"></span>`} ${esc(title)}</div>
        <div class="job-acts">
          ${finished && ok ? `<button class="btn small" data-jact="zip">⬇ All masked files (ZIP)</button>` : ""}
          ${finished ? `<button class="icon-btn" data-jact="close" title="Dismiss">✕</button>` : ""}
        </div>
      </div>
      <div class="bar"><div style="width:${pct}%"></div></div>
      ${items.length ? `<div class="job-items">${items.map((x) => `
        <div class="ji ${x.status}">
          <span class="ji-icon">${x.status === "masking" ? `<span class="mini-spin"></span>` : ICON[x.status]}</span>
          <span class="ji-name" title="${esc(x.source || x.name)}">${esc(x.source || x.name)}</span>
          <span class="ji-msg">${x.status === "done" ? `${x.values} values masked`
            : x.status === "queued" ? "Waiting" : x.status === "masking" ? "Masking…" : esc(x.error || "")}</span>
          ${x.masked_version ? `<button class="link-btn" data-jact="preview" data-v="${x.masked_version}">Preview</button>` : "<span></span>"}
        </div>`).join("")}</div>` : ""}`;
    el.onclick = async (e) => {
      const b = e.target.closest("[data-jact]");
      if (!b) return;
      if (b.dataset.jact === "close") el.remove();
      else if (b.dataset.jact === "preview") window.open(`/preview/${b.dataset.v}`, "_blank");
      else if (b.dataset.jact === "zip") {
        const ids = j.items.filter((x) => x.status === "done").map((x) => x.masked_version);
        const res = await api("POST", `/api/projects/${j.project_id}/share`, { version_ids: ids }, true);
        toast(`Saved ${await saveBlob(res, "masked_files.zip")}`, "ok");
      }
    };
  }

  async function uploadOriginals(files) {
    if (!state.pid) return toast("Create a project first", "bad");
    if (!files.length) return;
    const pid = state.pid;
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    const tmp = jobPanel(`up${Date.now()}`);
    const pending = { state: "running", total: files.length, processed: 0, items: files.map((f) => ({ name: f.name, status: "queued" })) };
    drawJob(tmp, pending, 0);
    let job;
    try {
      job = await xhrUpload(`/api/projects/${pid}/uploads`, fd, (p) => drawJob(tmp, pending, p));
    } catch (e) {
      drawJob(tmp, { ...pending, state: "finished", items: pending.items.map((x) => ({ ...x, status: "failed", error: e.message })) });
      return;
    }
    tmp.id = `job-${job.id}`;
    let seen = -1;
    while (true) {
      drawJob(tmp, job);
      if (job.processed !== seen) {
        seen = job.processed;
        if (state.pid === pid) await loadDocs().catch(() => {});
      }
      if (job.state === "finished") break;
      await new Promise((r) => setTimeout(r, 700));
      try { job = await api("GET", `/api/jobs/${job.id}`); } catch (e) { toast(e.message, "bad"); break; }
    }
    if (state.pid === pid) await loadProjects(pid).catch(() => {});
    const bad = job.items.filter((x) => x.status === "failed").length;
    toast(bad ? `${bad} file${bad > 1 ? "s" : ""} could not be masked. See the list for reasons.` : "All files masked", bad ? "bad" : "ok");
  }

  async function uploadResult(file, docId) {
    const fd = new FormData();
    fd.append("file", file);
    if (docId) fd.append("doc_id", docId);
    const doc = await busy("Unmasking the AI result…", () => api("POST", `/api/projects/${state.pid}/ai-results`, fd));
    await loadProjects(state.pid);
    const un = [...doc.versions].reverse().find((v) => v.kind === "unmasked");
    if (un) showReport(un, true);
  }

  $("#fileInput").onchange = async (e) => { const f = [...e.target.files]; e.target.value = ""; await uploadOriginals(f).catch(() => {}); };
  $("#resultInput").onchange = async (e) => {
    const f = e.target.files[0]; e.target.value = "";
    if (f) await uploadResult(f, state.pendingResultDoc === undefined ? matchDoc(f.name) : state.pendingResultDoc).catch(() => {});
    state.pendingResultDoc = null;
  };
  // attach an AI result to the file it came from when its name matches a masked copy; otherwise it becomes a new file
  function matchDoc(name) {
    const stem = (n) => n.replace(/\.[^.]+$/, "").toLowerCase().replace(/[\s_\-()]+/g, "");
    const s = stem(name);
    const hit = state.docs.find((d) => d.versions.some((v) => v.kind === "masked" && (stem(v.filename) === s || s.startsWith(stem(v.filename)))));
    return hit ? hit.id : null;
  }
  function dropTarget(el, onFiles, onClick) {
    ["dragenter", "dragover"].forEach((ev) => el.addEventListener(ev, (e) => { e.preventDefault(); el.classList.add("over"); }));
    ["dragleave", "drop"].forEach((ev) => el.addEventListener(ev, (e) => { e.preventDefault(); el.classList.remove("over"); }));
    el.addEventListener("drop", (e) => onFiles([...e.dataTransfer.files]));
    el.addEventListener("click", (e) => { if (!e.target.closest("button")) onClick(); });
    el.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onClick(); } });
  }
  dropTarget($("#maskDrop"), (f) => uploadOriginals(f).catch(() => {}), () => $("#fileInput").click());
  dropTarget($("#resultDrop"), async (files) => { for (const f of files) await uploadResult(f, matchDoc(f.name)).catch(() => {}); },
    () => { state.pendingResultDoc = undefined; $("#resultInput").click(); });

  // ------------------------------------------------------------------ preview & reports
  // Placeholders: the old PER_XXXXXXXXX shape plus the current ones the server found in this text (they have no fixed shape).
  function highlightTokens(text, tokens = []) {
    const cur = [...tokens].sort((a, b) => b.length - a.length).map(reEsc);
    const rx = cur.length ? new RegExp(`${TOKEN_RE.source}|(?<![A-Za-z0-9])(?:${cur.join("|")})(?![A-Za-z0-9])`, "g") : TOKEN_RE;
    return esc(text).replace(rx, (m) => `<mark class="tok">${m}</mark>`);
  }
  function highlightValues(text, values) {
    let html = esc(text);
    const vals = [...new Set(values.filter((v) => v && v.length >= 3))].sort((a, b) => b.length - a.length).slice(0, 400);
    if (!vals.length) return html;
    const rx = new RegExp(vals.map((v) => reEsc(esc(v))).join("|"), "gi");
    return html.replace(rx, (m) => `<mark class="real">${m}</mark>`);
  }

  async function showPreview(doc, ver) {
    const p = await api("GET", `/api/versions/${ver.id}/preview`);
    const parent = ver.parent_id && doc.versions.find((v) => v.id === ver.parent_id);
    if (ver.kind === "masked" && parent) {
      const o = await api("GET", `/api/versions/${parent.id}/preview`);
      const values = (ver.report?.entities || []).map((e) => e.value);
      modal(`Preview · ${ver.filename}`, `<div class="preview two">
        <div class="pane"><h4>Original (stays on this computer)</h4>${highlightValues(o.text, values)}</div>
        <div class="pane"><h4>Masked (what the AI will see)</h4>${highlightTokens(p.text, p.tokens)}</div></div>
        ${p.truncated ? `<p class="muted">Preview truncated.</p>` : ""}`);
    } else if (ver.kind === "unmasked" && parent) {
      const o = await api("GET", `/api/versions/${parent.id}/preview`);
      modal(`Preview · ${ver.filename}`, `<div class="preview two">
        <div class="pane"><h4>AI result (masked)</h4>${highlightTokens(o.text, o.tokens)}</div>
        <div class="pane"><h4>Unmasked (real values restored)</h4>${esc(p.text)}</div></div>`);
    } else {
      modal(`Preview · ${ver.filename}`, `<div class="preview">${highlightTokens(p.text, p.tokens)}</div>${p.truncated ? `<p class="muted">Preview truncated.</p>` : ""}`);
    }
  }

  function showReport(ver, fresh = false) {
    const r = ver.report;
    if (!r) return;
    const dl = { label: "Download", cls: "primary", onClick: async () => {
      const res = await api("GET", `/api/versions/${ver.id}/download`, undefined, true); await saveBlob(res, ver.filename); } };
    if (r.mode === "mask") {
      const lc = r.leak_check || {};
      const byType = Object.entries(r.by_type || {}).map(([t, n]) => `<div class="stat"><div class="n">${n}</div><div class="l">${esc(TYPE_NAMES[t] || t)}</div></div>`).join("");
      const rows = (r.entities || []).map((e) => `<tr><td>${esc(TYPE_NAMES[e.type] || e.type)}</td><td><mark class="real">${esc(e.value)}</mark></td>
        <td><mark class="tok">${esc(e.token)}</mark></td><td>${e.count}</td><td class="muted">${esc((e.sources || []).join(", "))}</td></tr>`).join("");
      modal(`${fresh ? "Masked · " : "Masking report · "}${ver.filename}`, `
        ${lc.passed ? `<div class="callout ok">✓ Leak check passed: none of the detected values appear anywhere in the masked file (text, comments, headers, metadata, charts).</div>`
          : `<div class="callout bad">✕ Leak check failed. These values are still in the file: ${esc((lc.values_found || []).join(", "))}. Do not share it. Add them under "Always / never mask" and re-mask.</div>`}
        ${(r.warnings || []).map((w) => `<div class="callout warn">${esc(w)}</div>`).join("")}
        <div class="stats"><div class="stat"><div class="n">${r.total}</div><div class="l">Values masked</div></div>
          <div class="stat"><div class="n">${r.unique}</div><div class="l">Unique values</div></div>${byType}
          <div class="stat"><div class="n">${r.seconds}s</div><div class="l">Time</div></div></div>
        <p class="muted">Check the list. If something was missed, add it under <b>More → Always / never mask</b> and click <b>Re-mask</b>.</p>
        <table class="grid"><thead><tr><th>Type</th><th>Original value</th><th>Placeholder</th><th>Count</th><th>Detected by</th></tr></thead><tbody>${rows || `<tr><td colspan=5 class="muted">No PII detected.</td></tr>`}</tbody></table>`,
        [{ label: "Close", onClick: closeModal }, dl]);
    } else {
      const unk = (r.unknown || []).map((u) => `<li><code>${esc(u)}</code></li>`).join("");
      const rep = (r.repaired || []).map((x) => `<li><code>${esc(x.seen)}</code> → <code>${esc(x.token)}</code></li>`).join("");
      modal(`${fresh ? "Unmasked · " : "Unmasking report · "}${ver.filename}`, `
        ${r.unknown_count ? `<div class="callout warn">${r.unknown_count} placeholder(s) could not be matched to this project's vault and were left as they are (the AI may have invented or altered them).</div>`
          : `<div class="callout ok">✓ All ${r.found} placeholders were restored to their real values.</div>`}
        ${(r.warnings || []).map((w) => `<div class="callout warn">${esc(w)}</div>`).join("")}
        <div class="stats"><div class="stat"><div class="n">${r.found}</div><div class="l">Placeholders found</div></div>
          <div class="stat"><div class="n">${r.resolved}</div><div class="l">Restored</div></div>
          <div class="stat"><div class="n">${r.accuracy}%</div><div class="l">Restored rate</div></div>
          <div class="stat"><div class="n">${(r.repaired || []).length}</div><div class="l">Auto-repaired</div></div>
          <div class="stat"><div class="n">${r.seconds}s</div><div class="l">Time</div></div></div>
        ${rep ? `<h4>Auto-repaired (AI changed a character; checksum matched one placeholder)</h4><ul>${rep}</ul>` : ""}
        ${unk ? `<h4>Not restored</h4><ul>${unk}</ul>` : ""}`,
        [{ label: "Close", onClick: closeModal }, dl]);
    }
  }

  // ------------------------------------------------------------------ project tools
  $("#copyPromptBtn").onclick = async () => {
    const { prompt } = await api("GET", "/api/prompt?filename=file.xlsx");
    await copyText(prompt);
    toast("AI instructions copied", "ok");
  };

  $("#moreBtn").onclick = (e) => { e.stopPropagation(); $("#moreMenu").hidden = !$("#moreMenu").hidden; };
  document.addEventListener("click", (e) => {
    $("#moreMenu").hidden = true;
    if (state.menuDoc && !e.target.closest(".doc-menu, [data-act=more]")) { state.menuDoc = null; renderDocs(); }
  });
  $$(".toolbar > .tool[data-act]").forEach((b) => { b.onclick = () => (TOOLS[b.dataset.act] || (() => {}))().catch((err) => toast(err.message, "bad")); });
  $("#moreMenu").addEventListener("click", async (e) => {
    const act = e.target.closest("button")?.dataset.act;
    $("#moreMenu").hidden = true;
    try { await (TOOLS[act] || (() => {}))(); } catch (err) { toast(err.message, "bad"); }
  });

  const TOOLS = {
    refresh() {
      modal("Update masking to current rules", `<p>Masks every file in this project again with the current rules, as a new version. Earlier versions are kept.</p>
        <p>Values the current rules don't treat as personal data (product and brand names such as <b>Zoho Cliq</b>, and words on your never-mask list) stop being masked.
        Their placeholders still unmask in AI results you already have.</p>`,
        [{ label: "Cancel", onClick: closeModal }, { label: "Update masking", cls: "primary", onClick: async () => {
          closeModal();
          const r = await busy("Masking all files again…", () => api("POST", `/api/projects/${state.pid}/refresh`));
          await loadDocs();
          toast(`${r.remasked} file(s) masked again · ${r.retired} value(s) no longer masked` + (r.failed.length ? ` · ${r.failed.length} failed` : ""),
            r.failed.length ? "bad" : "ok");
        } }]);
    },
    async share() {
      const items = state.docs.flatMap((d) => d.versions.filter((v) => ["masked", "ai_result"].includes(v.kind)).map((v) => ({ d, v })));
      if (!items.length) return toast("No masked files to share yet.", "bad");
      modal("Share masked files", `<p>Creates a ZIP with <b>masked files only</b>. Originals, unmasked results and the vault are never included.</p>
        <table class="grid"><thead><tr><th></th><th>File</th><th>Version</th><th>Status</th></tr></thead><tbody>
        ${items.map(({ d, v }) => `<tr><td><input type="checkbox" data-share="${v.id}" ${state.selected.has(v.id) ? "checked" : ""}></td>
          <td class="fname">${esc(v.filename)}</td><td>v${v.no} · ${esc(v.kind_label)}</td><td>${statusOf(v)}</td></tr>`).join("")}</tbody></table>`,
        [{ label: "Cancel", onClick: closeModal }, { label: "Download share ZIP", cls: "primary", onClick: async () => {
          const ids = $$("input[data-share]:checked").map((i) => i.dataset.share);
          const res = await api("POST", `/api/projects/${state.pid}/share`, { version_ids: ids }, true);
          const name = await saveBlob(res, "masked_share.zip");
          closeModal();
          toast(`Saved ${name}`, "ok");
        } }]);
    },
    async dictionary() {
      const d = await api("GET", `/api/projects/${state.pid}/dictionary`);
      const types = Object.keys(TYPE_NAMES).map((t) => `${t} = ${TYPE_NAMES[t]}`).join(", ");
      modal("Always mask / never mask", `<div class="form">
        <label>Always mask <span class="hint">One per line. Optional type after "|", e.g. <code>Sri Lakshmi Traders | ORG</code>. Types: ${esc(types)}</span></label>
        <textarea id="denyBox" rows="8">${esc((d.deny || []).map((x) => `${x.term} | ${x.type}`).join("\n"))}</textarea>
        <label>Never mask <span class="hint">One per line. Words that are wrongly masked, e.g. your own company name or product names.</span></label>
        <textarea id="allowBox" rows="6">${esc((d.allow || []).join("\n"))}</textarea>
        <p class="muted">After saving, click <b>↻ Re-mask</b> on a file to apply the changes.</p></div>`,
        [{ label: "Cancel", onClick: closeModal }, { label: "Save", cls: "primary", onClick: async () => {
          const deny = $("#denyBox").value.split("\n").map((l) => l.trim()).filter(Boolean).map((l) => {
            const [term, type] = l.split("|").map((s) => s.trim());
            return { term, type: (type || "CUS").toUpperCase() };
          });
          const allow = $("#allowBox").value.split("\n").map((l) => l.trim()).filter(Boolean);
          await api("PUT", `/api/projects/${state.pid}/dictionary`, { deny, allow });
          closeModal();
          toast("Saved. Re-mask files to apply.", "ok");
        } }]);
    },
    async entities() {
      const list = await api("GET", `/api/projects/${state.pid}/entities`);
      const render = (q) => list.filter((e) => !q || e.value.toLowerCase().includes(q) || e.token.toLowerCase().includes(q))
        .map((e) => `<tr><td>${esc(TYPE_NAMES[e.type] || e.type)}${e.part ? ` <span class="muted">(name part)</span>` : ""}</td>
          <td><mark class="real">${esc(e.value)}</mark></td><td><mark class="tok">${esc(e.token)}</mark></td></tr>`).join("");
      modal(`Masked values in this project (${list.length})`, `<p class="muted">The vault is encrypted on disk with a key kept in your system keychain. The same value always gets the same placeholder across all files in this project.</p>
        <input type="search" id="entQ" placeholder="Search value or placeholder…" style="width:320px;margin-bottom:10px">
        <table class="grid"><thead><tr><th>Type</th><th>Real value</th><th>Placeholder</th></tr></thead><tbody id="entBody">${render("")}</tbody></table>`);
      $("#entQ").oninput = (e) => { $("#entBody").innerHTML = render(e.target.value.toLowerCase()); };
    },
    async history() {
      const ev = await api("GET", `/api/projects/${state.pid}/history`);
      modal("Activity history", `<table class="grid"><thead><tr><th>When</th><th>Action</th><th>Details</th></tr></thead><tbody>
        ${ev.map((x) => `<tr><td class="muted" style="white-space:nowrap">${fmtTime(x.ts)}</td><td>${esc(x.action)}</td><td>${esc(x.detail)}</td></tr>`).join("")}</tbody></table>`);
    },
    async trash() {
      const t = await api("GET", `/api/projects/${state.pid}/trash`);
      const row = (kind, id, name, when) => `<tr><td>${esc(name)}</td><td class="muted">${fmtTime(when)}</td><td style="text-align:right;white-space:nowrap">
        <button class="btn small" data-restore="${kind}:${id}">Restore</button> <button class="btn small danger" data-purge="${kind}:${id}">Delete permanently</button></td></tr>`;
      const rows = t.documents.map((d) => row("documents", d.id, `📄 ${d.name} (whole file)`, d.deleted_at))
        .concat(t.versions.map((v) => row("versions", v.id, `${v.filename} (v${v.no} of ${v.doc_name})`, v.deleted_at)));
      modal("Trash", rows.length ? `<table class="grid"><thead><tr><th>Item</th><th>Deleted</th><th></th></tr></thead><tbody>${rows.join("")}</tbody></table>`
        : `<p class="muted">Trash is empty.</p>`);
      $("#modalBody").onclick = async (e) => {
        const r = e.target.dataset.restore, p = e.target.dataset.purge;
        if (!r && !p) return;
        const [kind, id] = (r || p).split(":");
        if (p && !confirm("Delete permanently? The file is overwritten and cannot be recovered.")) return;
        if (r) await api("POST", `/api/${kind}/${id}/restore`); else await api("DELETE", `/api/${kind}/${id}?permanent=true`);
        await loadProjects(state.pid);
        await TOOLS.trash();
      };
    },
    async settings() {
      const p = await api("GET", `/api/projects/${state.pid}`);
      const s = p.settings || {};
      modal("Project settings", `<div class="form">
        <label><input type="checkbox" id="setImg" ${s.strip_images !== false ? "checked" : ""}> Remove images from masked files <span class="hint">(recommended: photos, signatures and scanned IDs can contain PII)</span></label>
        <label><input type="checkbox" id="setLoc" ${s.mask_locations ? "checked" : ""}> Also mask well-known cities / states / countries <span class="hint">(off: kept for regional analysis; addresses are always masked)</span></label></div>`,
        [{ label: "Cancel", onClick: closeModal }, { label: "Save", cls: "primary", onClick: async () => {
          await api("PATCH", `/api/projects/${state.pid}`, { settings: { strip_images: $("#setImg").checked, mask_locations: $("#setLoc").checked } });
          closeModal(); toast("Settings saved. Re-mask files to apply.", "ok");
        } }]);
    },
    async reveal() {
      const r = await api("POST", `/api/projects/${state.pid}/reveal`);
      toast(`Opened ${r.path}`);
    },
    async deleteProject() {
      const p = state.projects.find((x) => x.id === state.pid);
      if (!confirm(`Move project "${p.name}" to deleted projects? You can restore it later.`)) return;
      await api("DELETE", `/api/projects/${state.pid}`);
      state.pid = null;
      await loadProjects();
      toast("Project moved to deleted projects");
    },
  };

  $("#projectTrashBtn").onclick = async () => {
    const list = await api("GET", "/api/projects?deleted=true");
    modal("Deleted projects", list.length ? `<table class="grid"><thead><tr><th>Project</th><th>Deleted</th><th></th></tr></thead><tbody>
      ${list.map((p) => `<tr><td>${esc(p.name)}</td><td class="muted">${fmtTime(p.deleted_at)}</td><td style="text-align:right;white-space:nowrap">
        <button class="btn small" data-prestore="${p.id}">Restore</button> <button class="btn small danger" data-ppurge="${p.id}">Delete permanently</button></td></tr>`).join("")}
      </tbody></table>` : `<p class="muted">No deleted projects.</p>`);
    $("#modalBody").onclick = async (e) => {
      const r = e.target.dataset.prestore, p = e.target.dataset.ppurge;
      if (r) { await api("POST", `/api/projects/${r}/restore`); closeModal(); await loadProjects(r); toast("Project restored", "ok"); }
      if (p && confirm("Delete this project permanently? All files, the vault and its key are destroyed. Masked files already shared can then never be unmasked.")) {
        await api("DELETE", `/api/projects/${p}?permanent=true`); closeModal(); await loadProjects(); toast("Project deleted permanently");
      }
    };
  };

  // ------------------------------------------------------------------ start
  loadMeta().catch((e) => toast(e.message, "bad"));
  loadProjects().catch((e) => toast(e.message, "bad"));
})();
