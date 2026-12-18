"use strict";
// All text is inserted with textContent (never innerHTML), so code from a scanned
// repository can never run as script in this page.

const $ = (id) => document.getElementById(id);
let jobId = null, timer = null, data = null, sevFilter = "all";

function el(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined) n.textContent = text;
  return n;
}
function show(id, on) { $(id).hidden = !on; }
function fail(msg) { const e = $("error"); e.textContent = msg; e.hidden = !msg; }

async function api(path, body) {
  const opt = body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  };
  const res = await fetch(path, opt);
  const json = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(json.error || "Request failed (" + res.status + ")");
  return json;
}

function params() {
  return {
    path: $("path").value.trim(), mode: $("mode").value, model: $("model").value.trim(),
    base_url: $("baseUrl").value.trim(), scope: $("scope").value, allow_remote: $("remote").checked,
  };
}

$("mode").addEventListener("change", () => {
  const ai = $("mode").value !== "none";
  show("aiBox", ai);
  $("baseUrl").placeholder = $("mode").value === "openai" ? "http://localhost:1234/v1" : "http://localhost:11434";
});

$("test").addEventListener("click", async () => {
  $("testOut").textContent = "Testing…";
  try { $("testOut").textContent = (await api("/api/check-ai", params())).message; }
  catch (e) { $("testOut").textContent = e.message; }
});

$("run").addEventListener("click", async () => {
  fail("");
  const p = params();
  if (!p.path) return fail("Enter the folder to audit.");
  $("run").disabled = true;
  try {
    jobId = (await api("/api/audit", p)).id;
    show("setup", false); show("results", false); show("progress", true);
    $("stop").disabled = false;
    poll();
  } catch (e) { fail(e.message); }
  $("run").disabled = false;
});

$("stop").addEventListener("click", async () => {
  $("stop").disabled = true;
  try { await api("/api/cancel", { id: jobId }); } catch (e) { /* status poll will report */ }
});

$("again").addEventListener("click", () => { show("results", false); show("setup", true); });

function poll() {
  clearTimeout(timer);
  timer = setTimeout(async () => {
    try {
      const s = await api("/api/status?id=" + encodeURIComponent(jobId));
      const labels = { scan: "Finding files…", rules: "Checking rules…", ai: "AI is reviewing your code…", done: "Finishing…" };
      $("stage").textContent = labels[s.stage] || "Working…";
      $("current").textContent = s.current || "";
      $("elapsed").textContent = Math.round(s.elapsed) + " s";
      $("fill").style.width = (s.total ? Math.max(3, (s.done / s.total) * 100) : 3) + "%";
      if (s.state === "done") return finish();
      if (s.state === "error" || s.state === "cancelled") {
        show("progress", false); show("setup", true);
        return fail(s.state === "cancelled" ? "Audit stopped." : s.error);
      }
      poll();
    } catch (e) { show("progress", false); show("setup", true); fail(e.message); }
  }, 600);
}

async function finish() {
  data = await api("/api/result?id=" + encodeURIComponent(jobId));
  const q = "?id=" + encodeURIComponent(jobId) + "&format=";
  $("dlHtml").href = "/api/download" + q + "html";
  $("dlMd").href = "/api/download" + q + "md";
  $("dlJson").href = "/api/download" + q + "json";
  show("progress", false); show("results", true);
  render();
}

function render() {
  $("meta").textContent = data.root + " · " + data.mode + " · " + data.files_scanned + " files";
  const stats = $("stats"); stats.replaceChildren();
  [["Findings", data.findings.length], ["High", data.counts.high], ["Medium", data.counts.medium], ["Low", data.counts.low]]
    .forEach(([k, v]) => { const d = el("div", "stat"); d.append(el("b", "", String(v)), el("span", "muted small", k)); stats.append(d); });

  const notes = $("notes"); notes.replaceChildren();
  if (data.mode.startsWith("rules + AI")) {
    notes.append(el("div", "note", "AI findings are suggestions — verify them. " +
      data.ai_findings_discarded_as_unverifiable + " AI claim(s) were discarded because the quoted code was not in the file."));
  }
  data.warnings.forEach((w) => notes.append(el("div", "note", "⚠ " + w)));

  const q = $("search").value.trim().toLowerCase();
  const rows = data.findings.filter((f) =>
    (sevFilter === "all" || f.severity === sevFilter) &&
    (!q || (f.file + " " + f.title + " " + f.message + " " + f.snippet).toLowerCase().includes(q)));
  const list = $("list"); list.replaceChildren();
  if (!rows.length) { list.append(el("div", "empty", data.findings.length ? "No findings match this filter." : "No findings. The checks that ran found nothing to report.")); return; }
  rows.forEach((f) => {
    const card = el("div", "f " + f.severity);
    const h = el("h3", "", f.title);
    h.append(el("span", "tag", f.severity + " · " + f.check_id + " · " + (f.source === "ai" ? "AI" : "rule")));
    card.append(h, el("div", "loc", f.file + ":" + f.line), el("div", "", f.message));
    card.append(el("div", "muted small", "Salesforce guidance: " + f.sf_ref));
    if (f.fix) { const d = el("div", ""); d.append(el("b", "", "Fix: "), document.createTextNode(f.fix)); card.append(d); }
    card.append(el("pre", "", f.snippet));
    list.append(card);
  });
}

document.querySelectorAll(".chip").forEach((c) => c.addEventListener("click", () => {
  document.querySelectorAll(".chip").forEach((x) => x.classList.remove("on"));
  c.classList.add("on"); sevFilter = c.dataset.sev; render();
}));
$("search").addEventListener("input", () => data && render());
