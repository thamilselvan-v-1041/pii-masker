(() => {
  const TOKEN = document.querySelector('meta[name="app-token"]').content;
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  let items = [], counts = {}, fAction = "";

  // Claude masking on/off switch (on while the server runs)
  function showPlugin(on) {
    $("#pluginToggle").checked = on;
    $("#pluginToggle").disabled = false;
    $("#pluginLabel").textContent = `Claude masking: ${on ? "On" : "Off"}`;
    $("#pluginOff").hidden = on;
  }
  async function loadPlugin() {
    const res = await fetch("/api/plugin", { headers: { "X-PII-Token": TOKEN } });
    if (res.ok) showPlugin((await res.json()).enabled);
  }
  $("#pluginToggle").addEventListener("change", async (e) => {
    const want = e.target.checked;
    e.target.disabled = true;
    const res = await fetch("/api/plugin", { method: "POST", headers: { "X-PII-Token": TOKEN, "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: want }) });
    showPlugin(res.ok ? (await res.json()).enabled : !want);
  });
  loadPlugin();

  async function load() {
    const res = await fetch("/api/activity?limit=1000", { headers: { "X-PII-Token": TOKEN } });
    if (!res.ok) return;
    ({ items, counts } = await res.json());
    render();
  }

  const KIND = { original: "Original", masked: "Masked", ai_result: "AI result", unmasked: "Unmasked" };
  const vlink = (v) => v ? `<a href="/preview/${encodeURIComponent(v.id)}" target="_blank" rel="noopener"><span class="k">${KIND[v.kind] || v.kind}</span>${esc(v.filename)}${v.deleted ? " (deleted)" : ""}</a>` : "";

  function fileCell(p) {
    if (!p) return '<span class="muted">—</span>';
    const [path, inner] = p.split(" :: ");
    const i = path.lastIndexOf("/");
    return `<div>${esc(path.slice(i + 1))}${inner ? ` <span class="muted">›</span> ${esc(inner)}` : ""}</div><div class="dir" title="${esc(path)}">&lrm;${esc(path.slice(0, i + 1))}&lrm;</div>`;
  }

  function resultCell(r) {
    const d = r.detail || {};
    const st = r.status;
    const cls = ["masked", "unmasked", "allowed"].includes(st) ? "b-ok" : st === "partial" ? "b-warn" : "b-bad";
    let sub = "";
    if (r.action === "mask" && d.values_masked != null) {
      const types = Object.entries(d.by_type || {}).map(([k, n]) => `${k} ${n}`).join(" · ");
      sub = `${d.values_masked} values masked${d.cached ? " (reused)" : ""}${types ? `<br>${esc(types)}` : ""}`;
    } else if (r.action === "unmask" && d.placeholders_found != null) {
      sub = `${d.restored}/${d.placeholders_found} placeholders restored${d.unknown ? ` · ${d.unknown} unknown` : ""}`;
    } else if (d.reason || d.error) sub = esc(d.reason || d.error);
    return `<span class="badge ${cls}">${esc(st)}</span>${sub ? `<div class="sub">${sub}</div>` : ""}`;
  }

  function render() {
    const masked = items.filter((r) => r.action === "mask" && r.status !== "failed");
    const values = masked.reduce((a, r) => a + (r.detail?.values_masked || 0), 0);
    const unm = items.filter((r) => r.action === "unmask" && r.status === "unmasked").length;
    const blocked = items.filter((r) => r.status === "blocked" || r.status === "failed").length;
    $("#cards").innerHTML = [
      ["ok", masked.length, "files masked for Claude"], ["pii", values, "values hidden from Claude"],
      ["", unm, "results unmasked locally"], ["bad", blocked, "reads blocked or failed"],
    ].map(([c, n, l]) => `<div class="act-card ${c}"><div class="n">${n.toLocaleString()}</div><div class="l">${l}</div></div>`).join("");

    const q = $("#fText").value.trim().toLowerCase();
    const list = items.filter((r) => {
      if (fAction === "blocked" ? !(r.status === "blocked" || r.status === "failed") : fAction && r.action !== fAction) return false;
      return !q || [r.path, r.tool, r.client, r.session, r.project].some((x) => (x || "").toLowerCase().includes(q));
    });
    $("#empty").hidden = list.length > 0;
    $("#rows").innerHTML = list.map((r) => {
      const t = new Date(r.ts * 1000);
      return `<tr>
        <td class="time" title="${esc(t.toString())}">${t.toLocaleDateString()}<br>${t.toLocaleTimeString()}</td>
        <td><span class="badge b-${esc(r.action)}">${esc(r.action === "hook" ? "hook" : r.action)}</span>${r.project ? `<div class="sub">${esc(r.project)}</div>` : ""}</td>
        <td><div class="tool">${esc(r.tool || "—")}</div><div class="sub">${esc(r.client)}${r.session ? ` · ${esc(r.session.slice(0, 8))}` : ""}</div></td>
        <td class="file">${fileCell(r.path)}</td>
        <td>${resultCell(r)}</td>
        <td class="vlinks">${vlink(r.source)}${vlink(r.result)}</td>
        <td class="time">${r.ms != null ? `${r.ms} ms` : ""}</td></tr>`;
    }).join("");
  }

  $("#fAction").addEventListener("click", (e) => {
    const b = e.target.closest("button"); if (!b) return;
    fAction = b.dataset.v;
    $("#fAction").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b));
    render();
  });
  $("#fText").addEventListener("input", render);
  $("#refresh").addEventListener("click", load);
  setInterval(() => { if ($("#auto").checked && !document.hidden) load(); }, 4000);
  load();
})();
