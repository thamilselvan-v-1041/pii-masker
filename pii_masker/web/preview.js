"use strict";
(() => {
  const TOKEN = document.querySelector('meta[name="app-token"]').content;
  const VID = document.querySelector('meta[name="version-id"]').content;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const LEGACY = "(?:PER|ORG|EML|PHN|ADR|IDN|ACC|CRD|UPI|URL|IPA|DOB|LOC|CUS|DOC)_[0-9A-Za-z]{9}";
  const isLegacy = (t) => new RegExp(`^${LEGACY}$`, "i").test(t);
  // Placeholders: the old PER_XXXXXXXXX shape, plus this file's current ones (random, as long as their value).
  let TOKEN_RE = new RegExp(`(?<![A-Za-z0-9])${LEGACY}(?![A-Za-z0-9])`, "gi");
  const keyOf = (m) => m.toUpperCase();
  const typeOf = (tok) => tok.slice(0, 3).toUpperCase();  // every placeholder starts with its type: PER_, EML_, ...
  const TYPE_NAMES = { PER: "Person", ORG: "Organisation", EML: "Email", PHN: "Phone", ADR: "Address", IDN: "ID number", ACC: "Bank account",
    CRD: "Card", UPI: "UPI", URL: "Personal URL", IPA: "IP address", DOB: "Date of birth", LOC: "Location", CUS: "Custom", DOC: "Document" };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const reEsc = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const colName = (i) => { let s = ""; i += 1; while (i) { const m = (i - 1) % 26; s = String.fromCharCode(65 + m) + s; i = Math.floor((i - 1) / 26); } return s; };

  const cache = {};
  const state = { base: null, mode: "both", hiddenTypes: new Set(), cursor: {}, picked: new Set(), canKeep: false, canMask: false, toMask: [], dragJust: false };

  async function api(path, raw = false, body = undefined) {
    const res = await fetch(path, body === undefined ? { headers: { "X-PII-Token": TOKEN } }
      : { method: "POST", headers: { "X-PII-Token": TOKEN, "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!res.ok) { let m = res.statusText; try { m = (await res.json()).detail || m; } catch (_) { /* */ } throw new Error(m); }
    return raw ? res : res.json();
  }
  const load = async (vid) => (cache[vid] ||= await api(`/api/versions/${vid}/render`));
  function toast(msg, kind = "") {
    const el = document.createElement("div"); el.className = `toast ${kind}`; el.textContent = msg;
    $("#toasts").appendChild(el); setTimeout(() => el.remove(), 6000);
  }

  // ------------------------------------------------------------------ highlighting
  let byToken = {};
  let valueRe = null, byValue = {};

  function prepare(entities) {
    byToken = {}; byValue = {};
    for (const e of entities) byToken[e.token.toUpperCase()] = e;
    const current = entities.map((e) => e.token).sort((a, b) => b.length - a.length);
    TOKEN_RE = new RegExp(`(?<![A-Za-z0-9])(?:${[LEGACY, ...current.map(reEsc)].join("|")})(?![A-Za-z0-9])`, "gi");
    const vals = entities.filter((e) => !e.part && !e.retired && e.value.length >= 2).sort((a, b) => b.value.length - a.value.length);
    for (const e of vals) byValue[esc(e.value).toLowerCase()] ||= e;
    valueRe = vals.length ? new RegExp(`(?<![A-Za-z0-9])(?:${vals.map((e) => reEsc(esc(e.value))).join("|")})(?![A-Za-z0-9])`, "gi") : null;
  }

  // Plain views (original / what the AI sees) keep an unstyled <mark> only so a list click can find and select it.
  function hlTokens(text, both) {
    return esc(text).replace(TOKEN_RE, (m) => {
      const k = keyOf(m);
      const e = byToken[k];
      const t = e ? e.type : typeOf(m);
      if (!both) return `<mark class="pii" data-k="${k}" data-t="${t}">${m}</mark>`;
      const title = e ? `${TYPE_NAMES[t] || t} · ${m}` : "Placeholder not found in this project's vault";
      const inner = e ? `<span class="rv">${esc(e.value)}</span><span class="tk">${m}</span>` : m;
      return `<mark class="pii chip t-${t}" data-k="${k}" data-t="${t}" title="${esc(title)}">${inner}</mark>`;
    });
  }
  function hlValues(text) {
    const h = esc(text);
    if (!valueRe) return h;
    return h.replace(valueRe, (m) => {
      const e = byValue[m.toLowerCase()];
      if (!e) return m;
      return `<mark class="pii" data-k="${e.token.toUpperCase()}" data-t="${e.type}">${m}</mark>`;
    });
  }

  // One element per line of a text file. A value that runs over two lines (an address) stays in one mark.
  function lines(html) {
    const out = [];
    let depth = 0, from = 0;
    for (const m of html.matchAll(/<mark\b|<\/mark>|\n/g)) {
      if (m[0] === "\n") { if (!depth) { out.push(html.slice(from, m.index)); from = m.index + 1; } }
      else depth += m[0] === "</mark>" ? -1 : 1;
    }
    out.push(html.slice(from));
    return out.map((l) => `<div class="ln">${l || "​"}</div>`).join("");
  }

  // ------------------------------------------------------------------ drawing
  function draw(r, display) {
    const hl = display === "real" ? hlValues : (t) => hlTokens(t, display === "both");
    const tabs = [], sections = [];
    const isSheet = r.blocks.some((b) => b.type === "sheet");
    let paper = [];
    const flushPaper = () => { if (paper.length) { sections.push({ html: `<div class="paper">${paper.join("")}</div>` }); paper = []; } };
    const table = (rows) => `<table>${rows.map((row) => `<tr>${row.map((c) => `<td>${hl(c)}</td>`).join("")}</tr>`).join("")}</table>`;
    const para = (b) => b.style === "h1" ? `<h1>${hl(b.text)}</h1>` : b.style === "h2" ? `<h2>${hl(b.text)}</h2>`
      : `<p class="${b.style}">${hl(b.text)}</p>`;

    for (const b of r.blocks) {
      if (b.type === "sheet") {
        const ncol = Math.max(0, ...b.rows.map((x) => x.length));
        const head = `<thead><tr><th></th>${Array.from({ length: ncol }, (_, i) => `<th>${colName(i)}</th>`).join("")}</tr></thead>`;
        const body = b.rows.map((row, i) => `<tr class="${i === 0 ? "hdr" : ""}"><td class="rn">${i + 1}</td>${Array.from({ length: ncol }, (_, j) => {
          const c = row[j] ?? "";
          return c.startsWith("=") ? `<td class="formula">${esc(c)}</td>` : `<td>${hl(c)}</td>`;
        }).join("")}</tr>`).join("");
        tabs.push(b.name);
        sections.push({ tab: true, html: `<table class="xl">${head}<tbody>${body}</tbody></table>` });
      } else if (b.type === "page") {
        flushPaper();
        const boxes = b.boxes.map((x) => {
          const e = x.value ? { value: x.value, token: x.token, type: (byToken[x.token.toUpperCase()] || {}).type || typeOf(x.token) } : byToken[x.token.toUpperCase()];
          const t = e ? e.type : typeOf(x.token);
          const style = `left:${(x.x0 / b.w) * 100}%;top:${(x.y0 / b.h) * 100}%;width:${((x.x1 - x.x0) / b.w) * 100}%;height:${((x.y1 - x.y0) / b.h) * 100}%`;
          if (display !== "both") return `<div class="box" data-k="${x.token.toUpperCase()}" data-t="${t}" style="${style}"></div>`;
          const title = e ? `${TYPE_NAMES[t] || t} · ${x.token}` : "not in vault";
          const lbl = e && !x.value ? `<span class="lbl">${esc(e.value)}</span>` : "";
          const tip = `<span class="tip"><span class="tip-type">${esc(TYPE_NAMES[t] || t)}</span>${esc(x.token)}</span>`;
          return `<div class="box chip t-${t}" data-k="${x.token.toUpperCase()}" data-t="${t}" style="${style}" aria-label="${esc(title)}">${lbl}${tip}</div>`;
        }).join("");
        sections.push({ html: `<div class="page" data-w="${b.w}" data-h="${b.h}" data-no="${b.no}"><img src="${b.image}" alt="Page ${b.no}" draggable="false" style="aspect-ratio:${b.w} / ${b.h}">${boxes}</div><div class="page-no">Page ${b.no}</div>` });
      } else if (b.type === "slide") {
        flushPaper();
        sections.push({ html: `<div class="paper"><div class="slide-no">Slide ${b.no}</div>${b.items.map((it) => it.type === "table" ? table(it.rows) : para(it)).join("")}</div>` });
      } else if (b.type === "table") paper.push(table(b.rows));
      else if (b.type === "p") paper.push(para(b));
      else if (b.type === "text") paper.push(`<div class="textdoc">${lines(hl(b.text))}</div>`);
    }
    flushPaper();
    if (r.truncated) sections.push({ html: `<p class="muted" style="text-align:center">Preview shows the first part of a very large file.</p>` });

    const body = $("#pvBody");
    document.body.dataset.display = display;
    body.innerHTML = sections.map((s, i) => `<section data-i="${i}" ${s.tab ? "data-tab" : ""}>${s.html}</section>`).join("");
    const tabEl = $("#pvTabs");
    tabEl.innerHTML = isSheet && tabs.length > 1 ? tabs.map((n, i) => `<button data-tab="${i}">${esc(n)}</button>`).join("") : "";
    const showTab = (i) => {
      state.tab = i;
      $$("section[data-tab]", body).forEach((s, j) => { s.hidden = j !== i; });
      $$("button", tabEl).forEach((b, j) => b.classList.toggle("on", j === i));
    };
    $$("button", tabEl).forEach((b) => { b.onclick = () => {
      const body = $("#pvBody"), to = +b.dataset.tab;
      (state.tabScroll ||= {})[state.tab || 0] = body.scrollTop;
      showTab(to);
      body.scrollTop = state.tabScroll[to] || 0;
    }; });
    if (tabEl.innerHTML) showTab(state.tab && state.tab < tabs.length ? state.tab : 0);
    state.showTab = showTab;
    applyHidden();
    side();
    fitObserver.disconnect();
    $$(".page", body).forEach((pg) => fitObserver.observe(pg));
    fitLabels();
    drawPending();
    if (state.sel) select(state.sel, false);
  }

  // PDF "Masked + real values": the real value sits inside its box, sized to the line it replaces.
  function fitLabels() {
    $$(".page", $("#pvBody")).forEach((pg) => {
      const minPx = (pg.clientWidth / (+pg.dataset.w || 612)) * 8.5;  // never smaller than ~8.5pt body text
      $$(".box.chip .lbl", pg).forEach((l) => {
        l.style.fontSize = `${Math.max(minPx, l.parentElement.clientHeight * 0.74)}px`;
      });
    });
  }
  // re-fit when a page image loads or the page is resized (labels are measured from the box height)
  const fitObserver = new ResizeObserver(() => fitLabels());

  // ------------------------------------------------------------------ side panel
  function side() {
    const marks = $$("[data-k]", $("#pvBody"));
    const count = {}, typeCount = {};
    for (const m of marks) { count[m.dataset.k] = (count[m.dataset.k] || 0) + 1; typeCount[m.dataset.t] = (typeCount[m.dataset.t] || 0) + 1; }
    const list = Object.keys(count).map((k) => byToken[k] || { token: k, type: typeOf(k), value: "(not in vault)" });
    list.sort((a, b) => a.type.localeCompare(b.type) || (count[b.token.toUpperCase()] - count[a.token.toUpperCase()]));
    $("#pvLegend").innerHTML = Object.entries(typeCount).sort((a, b) => b[1] - a[1]).map(([t, n]) =>
      `<button class="t-${t} ${state.hiddenTypes.has(t) ? "off" : ""}" data-type="${t}" title="Show / hide">${esc(TYPE_NAMES[t] || t)} ${n}</button>`).join("");
    $$("#pvLegend button").forEach((b) => { b.onclick = () => {
      const t = b.dataset.type; state.hiddenTypes.has(t) ? state.hiddenTypes.delete(t) : state.hiddenTypes.add(t);
      b.classList.toggle("off"); applyHidden(); }; });
    const q = ($("#pvFilter").value || "").toLowerCase();
    const shown = list.filter((e) => !q || e.value.toLowerCase().includes(q) || e.token.toLowerCase().includes(q));
    const canKeep = state.canKeep;
    const groups = [];
    for (const e of shown) { const g = groups[groups.length - 1]; if (g && g.type === e.type) g.items.push(e); else groups.push({ type: e.type, items: [e] }); }
    const row = (e) => { const k = e.token.toUpperCase();
      return `<div class="pv-item t-${e.type} ${state.sel === k ? "on" : ""} ${canKeep ? "pick" : ""}" data-k="${k}">`
        + (canKeep ? `<input type="checkbox" class="pv-check" data-k="${k}" ${state.picked.has(k) ? "checked" : ""} title="Choose to keep this value unmasked">` : "")
        + `<span class="val">${esc(e.value)}</span><span class="cnt">×${count[k]}</span>
       <span class="tok">${esc(e.token)} · ${esc(TYPE_NAMES[e.type] || e.type)}</span></div>`; };
    const head = (g) => { const ks = g.items.map((e) => e.token.toUpperCase()), n = ks.filter((k) => state.picked.has(k)).length;
      return `<label class="pv-group t-${g.type}">` + (canKeep ? `<input type="checkbox" class="pv-check-all" data-type="${g.type}" ${n && n === ks.length ? "checked" : ""} ${n && n < ks.length ? "data-mixed" : ""} title="Choose all ${esc(TYPE_NAMES[g.type] || g.type)} values">` : "")
        + `<span>${esc(TYPE_NAMES[g.type] || g.type)}</span><span class="cnt">${g.items.length}</span></label>`; };
    const shownKeys = shown.map((e) => e.token.toUpperCase()), nShown = shownKeys.filter((k) => state.picked.has(k)).length;
    const all = canKeep && shown.length > 1 ? `<label class="pv-all"><input type="checkbox" class="pv-check-shown" ${nShown && nShown === shownKeys.length ? "checked" : ""} ${nShown && nShown < shownKeys.length ? "data-mixed" : ""}>`
      + `<span>${q ? `Select all ${shown.length} matching “${esc(q)}”` : `Select all ${shown.length}`}</span></label>` : "";
    $("#pvList").innerHTML = all + (groups.map((g) => head(g) + g.items.map(row).join("")).join("") || `<p class="muted">Nothing masked in this file.</p>`);
    state.shownKeys = shownKeys;
    markPicked();
    $$(".pv-check-all[data-mixed], .pv-check-shown[data-mixed]").forEach((c) => { c.indeterminate = true; });
    state.groupKeys = Object.fromEntries(groups.map((g) => [g.type, g.items.map((e) => e.token.toUpperCase())]));
    $("#pvList").onclick = (ev) => {
      if (ev.target.classList.contains("pv-check")) { const k = ev.target.dataset.k; ev.target.checked ? state.picked.add(k) : state.picked.delete(k); side(); return; }
      if (ev.target.classList.contains("pv-check-shown")) { const on = ev.target.checked; for (const k of state.shownKeys || []) on ? state.picked.add(k) : state.picked.delete(k); side(); return; }
      if (ev.target.closest(".pv-all")) return;
      if (ev.target.classList.contains("pv-check-all")) { const on = ev.target.checked; for (const k of state.groupKeys[ev.target.dataset.type] || []) on ? state.picked.add(k) : state.picked.delete(k); side(); return; }
      if (ev.target.closest(".pv-group")) return;
      const it = ev.target.closest(".pv-item"); if (it) jump(it.dataset.k);
    };
    keepBar();
    const r = state.base.report;
    const leak = state.base.version.kind === "masked" && r?.leak_check
      ? (r.leak_check.passed ? `<span class="status ok">✓ Leak check passed</span>` : `<span class="status bad">✕ Leak check failed</span>`) : "";
    $("#pvStats").innerHTML = leak;
  }
  $("#pvFilter").oninput = side;

  // ------------------------------------------------------------------ keep values unmasked
  // The user picks values (one by one, or a whole type) that should stay as real text in the masked file.
  // They go on the project's never-mask list and the file is masked again; nothing changes until confirmed.
  function keepBar() {
    const bar = $("#pvKeep"), n = state.picked.size;
    bar.hidden = !state.canKeep || !n;
    if (bar.hidden) return;
    bar.innerHTML = `<span><b>${n}</b> chosen</span><button class="btn small ghost" data-act="clear">Clear</button>`
      + `<button class="btn small primary" data-act="keep">Never mask (${n})…</button>`;
  }
  $("#pvKeep").onclick = (ev) => {
    const act = ev.target.dataset.act;
    if (act === "clear") { state.picked.clear(); side(); }
    if (act === "keep") confirmKeep([...state.picked]);
  };
  function confirmKeep(keys) {
    const vals = keys.map((k) => byToken[k]).filter(Boolean);
    if (!vals.length) return;
    const m = document.createElement("div"); m.className = "modal";
    m.innerHTML = `<div class="modal-box pv-confirm"><div class="modal-head"><h2>Never mask ${vals.length} value${vals.length > 1 ? "s" : ""}?</h2></div>
      <div class="modal-body"><p class="callout warn">These values will appear as <b>real text</b> in the masked file, so the AI <b>will see them</b>.</p>
      <ul class="pv-keep-list">${vals.map((e) => `<li class="t-${e.type}"><span class="val">${esc(e.value)}</span> <span class="muted">${esc(TYPE_NAMES[e.type] || e.type)}</span></li>`).join("")}</ul>
      <p class="muted">They are added to this project's never-mask list (you can remove them there) and this file is masked again as a new version. Other files in the project change the next time they are masked.</p></div>
      <div class="modal-foot"><button class="btn" data-act="no">Cancel</button><button class="btn primary" data-act="yes">Never mask</button></div></div>`;
    document.body.appendChild(m);
    m.onclick = async (ev) => {
      const act = ev.target.dataset.act;
      if (ev.target === m || act === "no") { m.remove(); return; }
      if (act !== "yes") return;
      ev.target.disabled = true; ev.target.textContent = "Masking again…";
      try {
        const v = state.base.version;
        const nv = await api(`/api/documents/${v.document_id}/keep-unmasked`, false, { tokens: vals.map((e) => e.token) });
        goToVersion(nv);
      } catch (e) { m.remove(); toast(e.message, "bad"); }
    };
  }

  // The placeholders chosen to never mask are outlined in the file too.
  function markPicked() {
    $$("[data-k]", $("#pvBody")).forEach((m) => m.classList.toggle("picked", state.picked.has(m.dataset.k)));
  }

  // A small menu at a clicked placeholder: its real value (shown on this computer only), never mask it, or choose it.
  function closePop() { const p = $("#pvPop"); if (p) p.parentNode.removeChild(p); }
  function openPop(el, k) {
    closePop();
    const e = byToken[k], n = $$(`[data-k="${k}"]`, $("#pvBody")).length, on = state.picked.has(k);
    const pop = document.createElement("div");
    pop.id = "pvPop"; pop.className = `pv-pop t-${e.type}`;
    pop.innerHTML = `<div class="pv-pop-val">${esc(e.value)}</div>
      <div class="pv-pop-meta">${esc(TYPE_NAMES[e.type] || e.type)} · ${n} place${n > 1 ? "s" : ""} in this file · <code>${esc(e.token)}</code></div>
      <div class="pv-pop-acts"><button class="btn small primary" data-act="never">Never mask</button>
        <button class="btn small" data-act="pick">${on ? "Remove from selection" : "Add to selection"}</button></div>
      <div class="pv-pop-tip">Tip: ⌘/Ctrl-click or Shift-click placeholders to choose several.</div>`;
    document.body.appendChild(pop);
    const r = el.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
    const left = Math.max(8, Math.min(r.left + window.scrollX, window.scrollX + document.documentElement.clientWidth - w - 8));
    const below = r.bottom + h + 8 < window.innerHeight;
    pop.style.left = `${left}px`;
    pop.style.top = `${(below ? r.bottom + 6 : r.top - h - 6) + window.scrollY}px`;
    pop.onclick = (ev) => {
      const act = ev.target.dataset.act;
      if (act === "never") { closePop(); confirmKeep([k]); }
      if (act === "pick") { state.picked.has(k) ? state.picked.delete(k) : state.picked.add(k); closePop(); side(); }
    };
  }
  document.addEventListener("click", (ev) => { if (!state.dragJust && !ev.target.closest("#pvPop, [data-k]")) closePop(); });
  document.addEventListener("keydown", (ev) => { if (ev.key === "Escape") closePop(); });
  $("#pvBody").addEventListener("scroll", closePop, true);

  function applyHidden() {
    $$("[data-t]", $("#pvBody")).forEach((m) => m.classList.toggle("hide", state.hiddenTypes.has(m.dataset.t)));
  }

  // Selection: every place of the chosen value gets a yellow highlight (a colour no entity type uses),
  // the current place gets a dark ring, and the list row stays marked until something else is chosen.
  function select(k, move = true) {
    const body = $("#pvBody");
    $$(".sel, .cur", body).forEach((x) => x.classList.remove("sel", "cur"));
    $$(".pv-item.on").forEach((x) => x.classList.remove("on"));
    state.sel = k;
    const where = $("#pvWhere");
    if (!k) { where.hidden = true; return; }
    const all = $$(`[data-k="${k}"]`, body);
    const row = $(`.pv-item[data-k="${k}"]`);
    if (row) row.classList.add("on");
    if (!all.length) { where.hidden = true; return; }
    all.forEach((x) => x.classList.add("sel"));
    if (move) state.cursor[k] = ((state.cursor[k] ?? -1) + 1) % all.length;
    const i = Math.min(state.cursor[k] ?? 0, all.length - 1);
    const el = all[i];
    el.classList.add("cur");
    const e = byToken[k];
    where.hidden = false;
    where.innerHTML = `<b>${esc(e ? e.value : k)}</b><span>${i + 1} of ${all.length}</span>` +
      `<button data-d="-1" title="Previous place">‹</button><button data-d="1" title="Next place">›</button>` +
      `<button data-d="0" title="Clear selection (Esc)">✕</button>`;
    // after the bar above the list is shown (it moves the list), bring the chosen row into view
    if (row) row.scrollIntoView({ block: "nearest", behavior: "smooth" });
    if (!move) return;
    const sec = el.closest("section[data-tab]");
    if (sec && sec.hidden && state.showTab) state.showTab($$("section[data-tab]", body).indexOf(sec));
    el.scrollIntoView({ block: "center", inline: "center", behavior: "smooth" });
  }
  const jump = (k) => select(k, true);
  // "Masked + real values": clicking a value in the file selects it, here and in the side list.
  $("#pvBody").addEventListener("click", (ev) => {
    if (state.dragJust) return;  // the end of a drag over text or a box drawn on a page, not a click
    const el = ev.target.closest("[data-k]");
    if (!el) { closePop(); return; }
    const k = el.dataset.k;
    if (state.canKeep && byToken[k]) {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey) {  // choose several straight from the file
        ev.preventDefault(); closePop();
        state.picked.has(k) ? state.picked.delete(k) : state.picked.add(k);
        side(); return;
      }
      openPop(el, k);
    }
    if (document.body.dataset.display !== "both") return;
    if (!$(`.pv-item[data-k="${k}"]`) && $("#pvFilter").value) { $("#pvFilter").value = ""; side(); }  // row hidden by the filter
    state.cursor[k] = $$(`[data-k="${k}"]`, $("#pvBody")).indexOf(el);
    select(k, false);
  });
  $("#pvWhere").onclick = (ev) => {
    const d = ev.target.dataset.d;
    if (d === undefined || !state.sel) return;
    if (d === "0") { select(null); return; }
    const n = $$(`[data-k="${state.sel}"]`, $("#pvBody")).length;
    if (d === "-1") state.cursor[state.sel] = ((state.cursor[state.sel] ?? 0) - 2 + 2 * n) % n;
    select(state.sel, true);
  };
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") { if (document.body.classList.contains("full")) setFull(false); else select(null); }
    if ((ev.key === "f" || ev.key === "F") && !ev.metaKey && !ev.ctrlKey && !/INPUT|TEXTAREA|SELECT/.test(ev.target.tagName)) setFull(!document.body.classList.contains("full"));
  });

  // Full view: the file fills the window (screen-wide when the browser allows), the side list and header are hidden.
  function setFull(on) {
    document.body.classList.toggle("full", on);
    // keep the selection bar (value, "1 of 3", ‹ ›) on screen: it lives in the side panel, which full view hides
    const where = $("#pvWhere");
    if (on) document.body.appendChild(where); else $("#pvFilter").parentElement.insertBefore(where, $("#pvList"));
    const b = $("#pvFull");
    b.textContent = on ? "⤡" : "⤢";
    b.title = on ? "Exit full view (Esc)" : "Full view (F)";
    b.setAttribute("aria-label", on ? "Exit full view" : "Full view");
    try {
      if (on && !document.fullscreenElement && document.documentElement.requestFullscreen) document.documentElement.requestFullscreen().catch(() => {});
      if (!on && document.fullscreenElement) document.exitFullscreen().catch(() => {});
    } catch (_) { /* full view still works without browser full screen */ }
    const cur = $(".cur", $("#pvBody"));
    setTimeout(() => { fitLabels(); if (cur) cur.scrollIntoView({ block: "center" }); }, 60);
  }
  $("#pvFull").onclick = () => setFull(!document.body.classList.contains("full"));
  document.addEventListener("fullscreenchange", () => { if (!document.fullscreenElement && document.body.classList.contains("full")) setFull(false); });


  // ------------------------------------------------------------------ mask text the detector missed
  // Drag over text in the file, or draw a box on a PDF page, to mask what is there. The text goes on the
  // project's always-mask list and the file is masked again; nothing changes until confirmed.
  const MASK_TYPES = ["PER", "ORG", "ADR", "LOC", "IDN", "PHN", "EML", "DOB", "ACC", "CUS"];
  const typeSelect = (sel = "CUS") => `<select class="pv-type">${MASK_TYPES.map((t) => `<option value="${t}" ${t === sel ? "selected" : ""}>${esc(TYPE_NAMES[t])}</option>`).join("")}</select>`;
  const norm = (s) => String(s || "").split(/\s+/).filter(Boolean).join(" ");
  const flagDrag = () => { state.dragJust = true; setTimeout(() => { state.dragJust = false; }, 60); };

  // The chosen text in real values: placeholders in the selection count as the values they stand for.
  function selectedText(range) {
    const frag = range.cloneContents();
    frag.querySelectorAll(".tip, .lbl, .tk").forEach((x) => x.parentNode.removeChild(x));
    frag.querySelectorAll(".ln").forEach((l) => l.append("\n"));
    frag.querySelectorAll("mark[data-k]").forEach((m) => { const e = byToken[m.dataset.k]; if (e && !m.querySelector(".rv")) m.textContent = e.value; });
    return norm(frag.textContent);
  }

  function maskPop(anchor, terms, box, draft) {
    closePop();
    const pop = document.createElement("div");
    pop.id = "pvPop"; pop.className = "pv-pop pv-mask-pop";
    const many = terms.length > 1;
    pop.innerHTML = terms.length ? `<div class="pv-pop-meta">${box ? "Text in this box" : "Chosen text"}${many ? " · one value per line" : ""}</div>
      <div class="pv-mask-terms">${terms.map((t, i) => `<label><input type="checkbox" data-i="${i}" checked ${many ? "" : "hidden"}><span class="val">${esc(t)}</span></label>`).join("")}</div>
      <div class="pv-mask-type">Mask as ${typeSelect()}</div>
      <div class="pv-pop-acts"><button class="btn small primary" data-act="now">Mask now…</button><button class="btn small" data-act="add">Add to list</button></div>
      <div class="pv-pop-tip">Masked here and wherever it appears in this project's files.</div>`
      : `<div class="pv-pop-val">No text found in this box</div><div class="pv-pop-meta">Draw the box over the words to mask. Scanned pages (pictures of text) can't be read here.</div>`;
    document.body.appendChild(pop);
    const r = anchor, w = pop.offsetWidth, h = pop.offsetHeight;
    const left = Math.max(8, Math.min(r.left + window.scrollX, window.scrollX + document.documentElement.clientWidth - w - 8));
    const below = r.bottom + h + 8 < window.innerHeight;
    pop.style.left = `${left}px`;
    pop.style.top = `${(below ? r.bottom + 6 : r.top - h - 6) + window.scrollY}px`;
    const chosen = () => $$(".pv-mask-terms input", pop).filter((c) => c.checked).map((c) => ({ term: terms[+c.dataset.i], type: $(".pv-type", pop).value, box }));
    pop.onclick = (ev) => {
      const act = ev.target.dataset.act;
      if (!act) return;
      const list = chosen();
      if (!list.length) { toast("Tick at least one line.", "bad"); return; }
      closePop(); getSelection().removeAllRanges();
      if (act === "now") confirmMask(list);
      if (act === "add") addToMask(list);
    };
    // when the menu closes without a choice, the box being drawn goes too
    const gone = new MutationObserver(() => {
      if (document.body.contains(pop)) return;
      gone.disconnect();
      if (draft && draft.classList.contains("draft") && draft.parentNode) draft.parentNode.removeChild(draft);
    });
    gone.observe(document.body, { childList: true });
  }

  function addToMask(list) {
    for (const t of list) if (!state.toMask.some((x) => x.term.toLowerCase() === t.term.toLowerCase())) state.toMask.push(t);
    dropDraft(); drawPending(); maskBar();
  }

  function maskBar() {
    const bar = $("#pvAdd"), n = state.toMask.length;
    bar.hidden = !n;
    if (!n) return;
    bar.innerHTML = `<div class="pv-add-head"><span><b>${n}</b> to mask</span><button class="btn small ghost" data-act="clear">Clear</button>`
      + `<button class="btn small primary" data-act="mask">Mask (${n})…</button></div>`
      + `<ul>${state.toMask.map((t, i) => `<li class="t-${t.type}"><span class="val">${esc(t.term)}</span><span class="muted">${esc(TYPE_NAMES[t.type] || t.type)}</span><button data-rm="${i}" title="Remove" aria-label="Remove">✕</button></li>`).join("")}</ul>`;
  }
  $("#pvAdd").onclick = (ev) => {
    const act = ev.target.dataset.act, rm = ev.target.dataset.rm;
    if (rm !== undefined) { state.toMask.splice(+rm, 1); drawPending(); maskBar(); }
    if (act === "clear") { state.toMask = []; drawPending(); maskBar(); }
    if (act === "mask") confirmMask(state.toMask);
  };

  function confirmMask(list) {
    const m = document.createElement("div"); m.className = "modal";
    m.innerHTML = `<div class="modal-box pv-confirm"><div class="modal-head"><h2>Mask ${list.length} value${list.length > 1 ? "s" : ""}?</h2></div>
      <div class="modal-body"><p class="callout">The AI will see a placeholder instead of ${list.length > 1 ? "these values" : "this value"}.</p>
      <ul class="pv-keep-list">${list.map((t) => `<li class="t-${t.type}"><span class="val">${esc(t.term)}</span> <span class="muted">${esc(TYPE_NAMES[t.type] || t.type)}</span></li>`).join("")}</ul>
      <p class="muted">They are added to this project's always-mask list (you can remove them there) and this file is masked again as a new version. Other files in the project change the next time they are masked.</p></div>
      <div class="modal-foot"><button class="btn" data-act="no">Cancel</button><button class="btn primary" data-act="yes">Mask</button></div></div>`;
    document.body.appendChild(m);
    m.onclick = async (ev) => {
      const act = ev.target.dataset.act;
      if (ev.target === m || act === "no") { m.parentNode.removeChild(m); return; }
      if (act !== "yes") return;
      ev.target.disabled = true; ev.target.textContent = "Masking…";
      try {
        const v = state.base.version;
        const nv = await api(`/api/documents/${v.document_id}/always-mask`, false, { terms: list.map(({ term, type }) => ({ term, type })) });
        state.toMask = [];
        goToVersion(nv);
      } catch (e) { m.parentNode.removeChild(m); toast(e.message, "bad"); }
    };
  }

  // Dragging over text: when the mouse is let go, offer to mask what was chosen.
  $("#pvBody").addEventListener("mouseup", (ev) => {
    if (!state.canMask || ev.button !== 0 || state.drawing) return;
    const sel = getSelection();
    if (!sel.rangeCount || sel.isCollapsed) return;
    const range = sel.getRangeAt(0);
    if (!$("#pvBody").contains(range.commonAncestorContainer)) return;
    const text = selectedText(range);
    if (text.length < 2) return;
    const inMark = range.commonAncestorContainer.parentElement?.closest("mark[data-k]");
    if (inMark && byToken[inMark.dataset.k]?.value === text) return;  // already masked
    flagDrag();
    const rects = range.getClientRects(), r = rects[rects.length - 1] || range.getBoundingClientRect();
    setTimeout(() => maskPop(r, [text.slice(0, 500)]), 0);
  });

  // Drawing a box on a PDF page: press on the page (not on a masked box) and drag.
  const boxStyle = (pg, x0, y0, x1, y1) => `left:${(Math.min(x0, x1) / +pg.dataset.w) * 100}%;top:${(Math.min(y0, y1) / +pg.dataset.h) * 100}%;`
    + `width:${(Math.abs(x1 - x0) / +pg.dataset.w) * 100}%;height:${(Math.abs(y1 - y0) / +pg.dataset.h) * 100}%`;
  const pageBox = (pg, cls, x0, y0, x1, y1) => {
    const d = document.createElement("div");
    d.className = cls; d.style.cssText = boxStyle(pg, x0, y0, x1, y1);
    pg.appendChild(d);
    return d;
  };
  const toPdf = (pg, ev) => {
    const r = pg.getBoundingClientRect();
    return [Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)) * +pg.dataset.w, Math.max(0, Math.min(1, (ev.clientY - r.top) / r.height)) * +pg.dataset.h];
  };
  function dropDraft() { $$(".pv-draw.draft").forEach((d) => d.parentNode.removeChild(d)); }
  function drawPending() {
    $$(".pv-draw.pending").forEach((d) => d.parentNode.removeChild(d));
    for (const t of state.toMask) {
      const pg = t.box && $(`.page[data-no="${t.box.page}"]`, $("#pvBody"));
      if (pg) pageBox(pg, "pv-draw pending", t.box.x0, t.box.y0, t.box.x1, t.box.y1).title = `To mask: ${t.term}`;
    }
  }
  $("#pvBody").addEventListener("mousedown", (ev) => {
    const pg = ev.target.closest(".page");
    if (!state.canMask || !pg || ev.button !== 0 || ev.target.closest(".box")) return;
    ev.preventDefault();
    closePop(); dropDraft();
    const [sx, sy] = toPdf(pg, ev);
    const d = pageBox(pg, "pv-draw draft", sx, sy, sx, sy);
    state.drawing = true;
    let end = [sx, sy];
    const move = (e) => { end = toPdf(pg, e); d.style.cssText = boxStyle(pg, sx, sy, end[0], end[1]); };
    const up = async () => {
      document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
      state.drawing = false; flagDrag();
      const px = d.getBoundingClientRect();
      if (px.width < 6 || px.height < 4) { dropDraft(); return; }
      const box = { page: +pg.dataset.no, x0: Math.min(sx, end[0]), y0: Math.min(sy, end[1]), x1: Math.max(sx, end[0]), y1: Math.max(sy, end[1]) };
      try {
        const res = await api(`/api/documents/${state.base.version.document_id}/text-in-box`, false, box);
        const lines = [...new Set(res.lines.map(norm).filter((l) => l.length >= 2))];
        maskPop(d.getBoundingClientRect(), lines, box, d);
        if (!lines.length) setTimeout(dropDraft, 1500);
      } catch (e) { dropDraft(); toast(e.message, "bad"); }
    };
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  });

  // ------------------------------------------------------------------ keep the place after masking again
  // Mask and Never mask open the new version as a fresh page. The scroll position, view and sheet tab are
  // kept for that page, so the file reopens where the change was made.
  const VIEW_KEY = "pv-keep-view";
  function goToVersion(nv) {
    const v = state.base.version, b = $("#pvBody");
    try {
      sessionStorage.setItem(VIEW_KEY, JSON.stringify({ doc: v.document_id, top: b.scrollTop, left: b.scrollLeft,
        list: $("#pvList").scrollTop, mode: state.mode, tab: state.tab || 0, t: Date.now() }));
    } catch (_) { /* the page still opens, at the top */ }
    if (v.kind === "masked") location.href = `/preview/${nv.id}`; else location.reload();
  }
  async function restoreView() {
    let s = null;
    try { s = JSON.parse(sessionStorage.getItem(VIEW_KEY) || "null"); sessionStorage.removeItem(VIEW_KEY); } catch (_) { return; }
    if (!s || s.doc !== state.base.version.document_id || Date.now() - s.t > 5 * 60 * 1000) return;
    if (s.mode && s.mode !== state.mode && $(`#pvMode button[data-mode="${s.mode}"]:not([disabled])`)) await setMode(s.mode);
    if (s.tab && state.showTab && $(`#pvTabs button[data-tab="${s.tab}"]`)) state.showTab(s.tab);
    const b = $("#pvBody");
    // PDF pages are pictures: wait until they have their height, or the position can't be reached
    await Promise.all($$("img", b).map((i) => (i.complete ? 0 : new Promise((r) => { i.addEventListener("load", r); i.addEventListener("error", r); }))));
    b.scrollTop = s.top; b.scrollLeft = s.left;
    $("#pvList").scrollTop = s.list;
  }

  // ------------------------------------------------------------------ Claude is waiting for the user's OK
  // When Claude masks a file with review on, it gets the masked copy only after the user confirms it here.
  // The user can mask or unmask anything first (each change makes a new version; the bar stays).
  function reviewBar() {
    const bar = $("#pvReview"), base = state.base;
    bar.hidden = !base.review;
    if (!base.review) return;
    const masked = base.siblings.filter((s) => s.kind === "masked");
    const target = base.version.kind === "masked" ? base.version.id : masked.length ? masked[masked.length - 1].id : null;
    const latest = masked.length && masked[masked.length - 1].id === target;
    bar.innerHTML = `<div class="pv-review-text"><b>Claude is waiting for your OK.</b> Check the masked file: drag or draw a box to mask
      something, or click a placeholder to never mask it. Claude gets the masked file only after you confirm.
      ${latest ? "" : `<span class="warn">You are on an older version; confirming sends this one.</span>`}</div>
      <button class="btn small" data-act="cancel">Cancel</button>
      <button class="btn small primary" data-act="confirm" ${target ? "" : "disabled"}>Confirm, send masked file to Claude</button>`;
    bar.onclick = async (ev) => {
      const act = ev.target.dataset.act;
      if (!act) return;
      if (act === "cancel" && !confirm("Cancel? Claude will not get this file.")) return;
      $$("button", bar).forEach((b) => { b.disabled = true; });
      try {
        await api(`/api/documents/${base.version.document_id}/review`, false, { decision: act, version_id: target });
        base.review = false;
        bar.className = `pv-review done ${act}`;
        bar.innerHTML = act === "confirm"
          ? `<div class="pv-review-text"><b>Confirmed.</b> Claude now has the masked file (v${base.siblings.find((s) => s.id === target)?.no ?? ""}) and continues. You can close this tab.</div>`
          : `<div class="pv-review-text"><b>Cancelled.</b> Claude did not get this file.</div>`;
      } catch (e) { toast(e.message, "bad"); $$("button", bar).forEach((b) => { b.disabled = false; }); }
    };
  }

  // The Open and Download buttons say which file they give: the one behind the selected tab.
  function fileButtons() {
    const label = { real: "the original file", tok: "the masked file (what the AI sees)", both: "the masked file with real values beside each placeholder" }[state.mode];
    state.fileLabel = label;
    $("#pvOpen").title = `Open ${label}`;
    $("#pvDownload").textContent = { real: "Download original", tok: "Download masked", both: "Download masked + real" }[state.mode] || "Download this file";
    $("#pvDownload").title = `Download ${label}`;
  }

  // ------------------------------------------------------------------ modes
  function counterpart(base) {
    const v = base.version, sib = base.siblings;
    if (v.kind === "masked" || v.kind === "unmasked") return v.parent_id && sib.find((s) => s.id === v.parent_id);
    const kids = sib.filter((s) => s.kind === (v.kind === "original" ? "masked" : "unmasked") && s.id !== v.id);
    return kids.length ? kids[kids.length - 1] : null;
  }

  async function setMode(mode) {
    state.mode = mode;
    $$("#pvMode button").forEach((b) => b.classList.toggle("on", b.dataset.mode === mode));
    const base = state.base, other = counterpart(base);
    const realBase = base.real_values;
    let r = base, display;
    if (mode === "real") { if (!realBase) r = await load(other.id); display = "real"; }
    else { if (realBase) r = await load(other.id); display = mode; }
    const here = viewAnchor();  // the place being read, kept in the next view
    // Open / Download act on the file behind this tab
    const maskedVid = realBase ? other?.id : base.version.id, realVid = realBase ? base.version.id : other?.id;
    state.file = mode === "real" ? { vid: realVid, view: "file" } : { vid: maskedVid, view: mode === "both" ? "both" : "file" };
    fileButtons();
    prepare([...base.entities, ...(r.entities || [])]);
    draw(r, display);
    toAnchor(here);
  }

  // The three views show the same file, but a placeholder and its real value differ in length, so a pixel
  // position would drift. The place is kept as "this paragraph / row / page, this far down it".
  const ANCHORS = ".page, p, h1, h2, tr, .slide-no, .textdoc .ln";
  const anchors = () => $$(ANCHORS, $("#pvBody")).filter((e) => e.offsetParent !== null);
  function viewAnchor() {
    const b = $("#pvBody");
    if (!b.querySelector("section")) return null;  // first drawing
    if (b.scrollTop < 2) return { i: -1, left: b.scrollLeft };
    const top = b.getBoundingClientRect().top, els = anchors();
    for (let i = 0; i < els.length; i++) {
      const r = els[i].getBoundingClientRect();
      if (r.bottom > top + 1) return { i, f: r.height ? Math.max(0, (top - r.top) / r.height) : 0, left: b.scrollLeft };
    }
    return { i: els.length - 1, f: 1, left: b.scrollLeft };
  }
  function toAnchor(a) {
    if (!a) return;
    const b = $("#pvBody");
    b.scrollLeft = a.left;
    if (a.i < 0) { b.scrollTop = 0; return; }
    const els = anchors(), el = els[Math.min(a.i, els.length - 1)];
    if (!el) return;
    const r = el.getBoundingClientRect();
    b.scrollTop += r.top - b.getBoundingClientRect().top + a.f * r.height;
  }

  // ------------------------------------------------------------------ versions of this file
  // Beside the file name: which version is open, and every saved version of this file with why it was made.
  const when = (t) => new Date(t * 1000).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  function versions(base) {
    const v = base.version, sib = base.siblings;
    const latest = {};
    for (const x of sib) latest[x.kind] = x.id;  // siblings come oldest first
    const older = latest[v.kind] !== v.id;
    const btn = $("#pvVer"), pop = $("#pvVerList");
    btn.innerHTML = `v${v.no} · ${older ? "older copy" : "latest"} <span class="caret">▾</span>`;
    btn.classList.toggle("older", older);
    pop.innerHTML = `<div class="pv-ver-head">Versions of this file</div>` + [...sib].reverse().map((x) => {
      const firstMasked = sib.find((y) => y.kind === "masked")?.id === x.id;
      const why = (x.note || "").replace(/^Masked · /, "").replace(/^Masked$/, firstMasked ? "first masking" : "masked again");
      const meta = [x.kind === "masked" ? why : (x.note || ""), x.masked != null && x.masked !== undefined ? `${x.masked} values masked` : "", x.created ? when(x.created) : ""].filter(Boolean).join(" · ");
      return `<a class="pv-ver-row ${x.id === v.id ? "cur" : ""}" role="menuitem" href="/preview/${x.id}">`
        + `<span class="no">v${x.no}</span><span class="kind ${x.kind}">${esc(x.kind_label)}</span>`
        + (latest[x.kind] === x.id ? `<span class="tag">latest</span>` : "")
        + (x.id === v.id ? `<span class="open">open</span>` : "")
        + `<span class="meta">${esc(meta)}</span></a>`;
    }).join("");
    const show = (on) => {
      pop.hidden = !on; btn.setAttribute("aria-expanded", on);
      if (!on) return;
      pop.style.left = "0px";  // keep the list inside the window
      const over = pop.getBoundingClientRect().right - (innerWidth - 12);
      if (over > 0) pop.style.left = -over + "px";
    };
    btn.onclick = (ev) => { ev.stopPropagation(); show(pop.hidden); };
    document.addEventListener("click", (ev) => { if (!ev.target.closest(".pv-ver-wrap")) show(false); });
    document.addEventListener("keydown", (ev) => { if (ev.key === "Escape" && !pop.hidden) { show(false); ev.stopImmediatePropagation(); } }, true);
  }

  // Claude opens the review page in its own browser pane, and opening a page there gives Claude an outline of what is
  // on screen. So the review page starts with no file content: real values load only after the user clicks.
  function reviewGate() {
    if (new URLSearchParams(location.search).get("review") !== "1") return Promise.resolve();
    $("#pvBody").innerHTML = `<div class="pv-gate"><h2>Check the masked file before Claude gets it</h2>
      <p>Claude is waiting for your OK. The file, with your real values, is shown only after you click: Claude's browser tools
      can't see anything on this page before that.</p><button class="btn primary" id="pvGateGo">Show the file</button></div>`;
    return new Promise((ok) => {
      $("#pvGateGo").onclick = () => {
        history.replaceState(null, "", location.pathname);
        $("#pvBody").innerHTML = `<div class="pv-loading"><div class="spinner"></div> Rendering the full file…</div>`;
        ok();
      };
    });
  }

  async function main() {
    if (!VID) { $("#pvBody").innerHTML = `<p>Unknown file.</p>`; return; }
    await reviewGate();
    const base = (state.base = await load(VID));
    $("#pvName").textContent = base.version.filename;
    $("#pvKind").textContent = base.kind_label;
    $("#pvKind").className = `kind ${base.version.kind}`;
    document.title = `Preview · ${base.version.filename}`;
    versions(base);
    const appName = ({ docx: "Word", docm: "Word", rtf: "Word", xlsx: "Excel", xlsm: "Excel", csv: "Excel", tsv: "Excel",
    pptx: "PowerPoint", pptm: "PowerPoint", pdf: "PDF viewer", html: "browser", htm: "browser", eml: "Mail",
    txt: "text editor", text: "text editor", log: "text editor", md: "text editor", markdown: "text editor",
    json: "text editor", xml: "text editor" })[(base.version.filename.split(".").pop() || "").toLowerCase()] || "app";
    $("#pvOpen").textContent = `Open in ${appName}`;
    const fileUrl = (what) => `/api/versions/${state.file?.vid || VID}/${what}?view=${state.file?.view || "file"}`;
    $("#pvOpen").onclick = async () => {
      try { await api(fileUrl("open"), false, {}); toast(`Opening ${state.fileLabel || "this file"} in ${appName}…`, "ok"); }
      catch (e) { toast(e.message, "bad"); }
    };
    $("#pvDownload").onclick = async () => {
      try {
        const res = await api(fileUrl("download"), true);
        const cd = res.headers.get("Content-Disposition") || "", m = cd.match(/filename\*=UTF-8''([^;]+)/);
        const a = document.createElement("a"); a.href = URL.createObjectURL(await res.blob());
        a.download = m ? decodeURIComponent(m[1]) : base.version.filename; a.click();
      } catch (e) { toast(e.message, "bad"); }
    };
    const other = counterpart(base);
    const masked = !base.real_values;
    state.canKeep = base.version.kind === "masked" || (base.version.kind === "original" && !!other);
    state.canMask = base.version.kind === "masked" || base.version.kind === "original";
    $("#pvMaskHint").hidden = !state.canMask;
    const modes = [
      { id: "tok", label: "Masked (what the AI sees)", ok: masked || !!other },
      { id: "both", label: "Masked + real values", ok: masked || !!other },
      { id: "real", label: masked ? "Original file" : "Real values", ok: !masked || !!other },
    ];
    $("#pvMode").innerHTML = modes.map((m) => `<button data-mode="${m.id}" ${m.ok ? "" : "disabled title='No matching version'"}>${m.label}</button>`).join("");
    $$("#pvMode button").forEach((b) => { b.onclick = () => setMode(b.dataset.mode).catch((e) => toast(e.message, "bad")); });
    await setMode(masked ? "both" : (other ? "both" : "real"));
    await restoreView();
    reviewBar();
  }
  main().catch((e) => { $("#pvBody").innerHTML = `<p class="callout bad">${esc(e.message)}</p>`; });
})();
