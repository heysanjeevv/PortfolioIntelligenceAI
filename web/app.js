"use strict";
// All text that came from uploads, market files or data files is untrusted: always pass it through esc().
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const isNum = (v) => v !== null && v !== undefined && !isNaN(v);
const inr = (v, d = 0) => !isNum(v) ? "—" : (v < 0 ? "−₹" : "₹") + Math.abs(Number(v)).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
const inrShort = (v) => {
  if (!isNum(v)) return "—";
  const a = Math.abs(v), s = v < 0 ? "−₹" : "₹";
  if (a >= 1e7) return s + (a / 1e7).toFixed(2) + " Cr";
  if (a >= 1e5) return s + (a / 1e5).toFixed(2) + " L";
  return s + Math.round(a).toLocaleString("en-IN");
};
const fmt = (v, d = 2) => !isNum(v) ? "—" : Number(v).toLocaleString("en-IN", { maximumFractionDigits: d, minimumFractionDigits: d });
const pct = (v, d = 1) => !isNum(v) ? "—" : (v * 100).toFixed(d) + "%";
const spct = (v, d = 2) => !isNum(v) ? "—" : (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d) + "%";
const num = (v) => { const x = parseFloat(String(v).replace(/[₹,\s]/g, "")); return isNaN(x) ? 0 : x; };
const score = (v) => !isNum(v) ? "—" : Math.round(v);
const dateIN = (iso) => { if (!iso) return "—"; const d = new Date(iso + (iso.length === 10 ? "T00:00:00" : "")); return d.toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric" }); };
const cls = (v) => (v > 0 ? "up" : v < 0 ? "down" : "");
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

let SID = null, TABLE = null, REPORT = null, STATUS = null, BUILD = null, LAST_PROFILE = null, MON_TIMER = null;

async function api(path, opts = {}) {
  const r = await fetch(path, opts);
  const body = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(body.detail || r.statusText);
  return body;
}
const post = (p, b) => api(p, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(b) });

// ---------------------------------------------------------------- ui primitives
function toast(msg, err = false) {
  const t = document.createElement("div");
  t.className = "toast" + (err ? " err" : "");
  t.textContent = msg;
  $("#toasts").appendChild(t);
  setTimeout(() => t.remove(), err ? 6000 : 3500);
}
function drawer(title, sub, html) {
  $("#drawer-root").innerHTML = `<div class="scrim" data-close></div><aside class="drawer" role="dialog" aria-modal="true">
    <div class="drawer-h"><div><h2>${title}</h2>${sub ? `<div class="small muted" style="margin-top:4px">${sub}</div>` : ""}</div>
    <button class="btn icon sm" data-close aria-label="Close">✕</button></div><div class="drawer-b">${html}</div></aside>`;
  $$("[data-close]", $("#drawer-root")).forEach((b) => b.addEventListener("click", closeDrawer));
}
function closeDrawer() { $("#drawer-root").innerHTML = ""; }
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
function confirmDlg(text) { return window.confirm(text); }

// Tooltip layer for chart marks: any element with data-tip.
document.addEventListener("mousemove", (e) => {
  const t = e.target.closest && e.target.closest("[data-tip]"), tip = $("#tip");
  if (!t) { tip.classList.add("hidden"); return; }
  tip.textContent = t.dataset.tip;
  tip.classList.remove("hidden");
  const x = Math.min(e.clientX + 14, window.innerWidth - tip.offsetWidth - 8);
  tip.style.left = x + "px"; tip.style.top = (e.clientY + 14) + "px";
});

// ---------------------------------------------------------------- charts (SVG)
function sparkline(values, { w = 220, h = 44, color } = {}) {
  const v = (values || []).filter(isNum);
  if (v.length < 2) return `<svg width="100%" height="${h}"></svg>`;
  const min = Math.min(...v), max = Math.max(...v), rng = max - min || 1;
  const pts = v.map((y, i) => [(i / (v.length - 1)) * w, h - 3 - ((y - min) / rng) * (h - 6)]);
  const line = pts.map((p, i) => (i ? "L" : "M") + p[0].toFixed(1) + " " + p[1].toFixed(1)).join(" ");
  const c = color || (v[v.length - 1] >= v[0] ? css("--up") : css("--down"));
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" width="100%" height="${h}" preserveAspectRatio="none" aria-hidden="true">
    <path class="area" d="${line} L${w} ${h} L0 ${h} Z" fill="${c}"/><path d="${line}" fill="none" stroke="${c}" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linejoin="round"/></svg>`;
}
// Donut: categorical slots in fixed order (equity, debt, gold, cash), 2px surface gap between segments.
const SLOT = { equity: "--s1", debt: "--s2", gold: "--s4", cash: "--s3" };
function donut(alloc, { size = 132, label = "", sub = "" } = {}) {
  const order = ["equity", "debt", "gold", "cash"];
  const keys = [...order.filter((k) => alloc[k] > 0.0005), ...Object.keys(alloc).filter((k) => !order.includes(k) && alloc[k] > 0.0005)];
  const total = keys.reduce((s, k) => s + alloc[k], 0) || 1;
  const r = size / 2 - 8, C = 2 * Math.PI * r, gap = 2;
  let off = 0;
  const segs = keys.map((k) => {
    const len = (alloc[k] / total) * C;
    const s = `<circle r="${r}" cx="${size / 2}" cy="${size / 2}" fill="none" stroke="var(${SLOT[k] || "--ink-3"})" stroke-width="14"
      stroke-dasharray="${Math.max(len - gap, 0.5)} ${C}" stroke-dashoffset="${-off}" transform="rotate(-90 ${size / 2} ${size / 2})" data-tip="${esc(k)}: ${pct(alloc[k] / total)}"/>`;
    off += len; return s;
  }).join("");
  return `<div class="ring" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}">${segs}</svg><div class="lbl"><div><b>${label}</b><span>${sub}</span></div></div></div>`;
}
function legend(alloc) {
  return `<div class="legend">${Object.entries(alloc).filter(([, v]) => v > 0.0005).map(([k, v]) => `<div><i style="background:var(${SLOT[k] || "--ink-3"})"></i>${esc(k)}<span class="v">${pct(v)}</span></div>`).join("")}</div>`;
}
function scoreRing(v, size = 112) {
  const r = size / 2 - 7, C = 2 * Math.PI * r, s = isNum(v) ? Math.max(0, Math.min(100, v)) : 0;
  const col = s >= 70 ? "var(--up)" : s >= 50 ? "var(--warn)" : "var(--down)";
  return `<div class="ring" style="width:${size}px;height:${size}px"><svg width="${size}" height="${size}">
    <circle r="${r}" cx="${size / 2}" cy="${size / 2}" fill="none" stroke="var(--sunken)" stroke-width="9"/>
    <circle r="${r}" cx="${size / 2}" cy="${size / 2}" fill="none" stroke="${col}" stroke-width="9" stroke-linecap="round" stroke-dasharray="${(s / 100) * C} ${C}" transform="rotate(-90 ${size / 2} ${size / 2})"/></svg>
    <div class="lbl"><div><b>${score(v)}</b><span>of 100</span></div></div></div>`;
}
const meter = (label, v) => `<div class="meter"><span>${esc(label)}</span><div class="track"><div class="fill" style="width:${isNum(v) ? v : 0}%;background:${v >= 70 ? "var(--up)" : v >= 50 ? "var(--warn)" : "var(--down)"}"></div></div><b>${score(v)}</b></div>`;

// ---------------------------------------------------------------- navigation
function show(mode) {
  $$(".mode").forEach((m) => m.classList.toggle("hidden", m.id !== mode));
  $$(".nav").forEach((b) => b.classList.toggle("on", b.dataset.mode === (mode === "report" ? "stocks" : mode)));
  clearInterval(MON_TIMER); MON_TIMER = null;
  if (mode === "monitor") { loadMonitor(); MON_TIMER = setInterval(loadMonitor, 8000); }
  if (mode === "research") loadResearch();
  if (mode === "stocks") loadStocks();
  if (mode === "markets") loadMarkets();
  if (mode === "data") loadData();
  history.replaceState(null, "", "#" + mode);
  window.scrollTo({ top: 0 });
}
$$("[data-mode]").forEach((b) => b.addEventListener("click", () => show(b.dataset.mode)));
function step(n) {
  $$("#stepper li").forEach((li) => { const s = +li.dataset.step; li.classList.toggle("on", s === n); li.classList.toggle("done", s < n); });
}

// ---------------------------------------------------------------- market chrome
async function refreshStatus() {
  try { STATUS = await api("/api/status"); } catch { return; }
  const m = STATUS.market_data, el = $("#sync");
  const busy = m.progress && m.progress.running;
  const state = busy ? "busy" : m.fresh ? "ok" : "stale";
  const label = busy ? `Syncing ${m.progress.done}/${m.progress.target}` : m.last_session ? `EOD · ${dateIN(m.last_session)}` : "No market data yet";
  el.innerHTML = `<span class="dot ${state}"></span><span>${esc(label)}</span>`;
  el.title = m.last_error ? "Last error: " + m.last_error : (m.intraday || "");
  const o = STATUS.ocr;
  const cloud = o.claude_code || o.claude_vision_configured;
  $("#cloudocr").disabled = !cloud;
  if (!cloud) $("#ocrnote").textContent = "(needs Claude Code installed and signed in)";
  if (busy) setTimeout(refreshStatus, 2500);
}
async function loadTicker() {
  try {
    const ov = await api("/api/market/overview");
    $("#ticker").innerHTML = ov.indices.length ? ov.indices.map((i) => `<span class="tick"><span class="faint">${esc(i.index)}</span><b class="tnum">${fmt(i.close)}</b><span class="chg ${cls(i.change_pct)}">${spct(i.change_pct)}</span></span>`).join("")
      : `<span class="faint small">Market data not synced yet</span>`;
    return ov;
  } catch { return null; }
}
async function loadMarkets() {
  const ov = await loadTicker();
  if (!ov) return;
  const st = ov.status;
  $("#mk-sub").textContent = st.last_session ? `End-of-day data from NSE and AMFI · last session ${dateIN(st.last_session)}${st.fresh ? "" : " (stale)"}` : "No market data yet: click Sync now";
  const tiles = ov.indices.slice(0, 4);
  $("#mk-indices").innerHTML = tiles.length ? tiles.map((i) => `<div class="card idx"><div class="name"><span>${esc(i.index)}</span>${i.pe ? `<span class="faint xs">P/E ${fmt(i.pe, 1)}</span>` : ""}</div>
      <div class="v tnum">${fmt(i.close)}</div><div><span class="chg ${cls(i.change_pct)}">${spct(i.change_pct)}</span> <span class="faint xs tnum">${i.change > 0 ? "+" : ""}${fmt(i.change)}</span></div>
      ${sparkline(i.spark)}</div>`).join("")
    : [1, 2, 3, 4].map(() => `<div class="card idx"><div class="skel" style="width:60%"></div><div class="skel" style="width:40%;height:22px;margin-top:8px"></div></div>`).join("");
  const mv = ov.movers;
  $("#mk-date").textContent = mv.trade_date ? dateIN(mv.trade_date) + " · turnover ≥ ₹50 Cr" : "";
  $("#mk-breadth").innerHTML = mv.advances !== undefined ? `<span class="up">${mv.advances} up</span> · <span class="down">${mv.declines} down</span>` : "";
  const tbl = (title, rows) => `<div style="border-right:1px solid var(--line)"><table class="t"><thead><tr><th>${title}</th><th class="num">Close</th><th class="num">Change</th></tr></thead><tbody>
    ${rows.map((r) => `<tr class="click" data-q="${esc(r.symbol)}"><td><span class="nm">${esc(r.symbol)}</span></td><td class="num">${fmt(r.close)}</td><td class="num"><span class="chg ${cls(r.change_pct)}">${spct(r.change_pct)}</span></td></tr>`).join("") || `<tr><td colspan="3" class="empty">No data</td></tr>`}</tbody></table></div>`;
  $("#mk-movers").innerHTML = tbl("Gainers", mv.gainers) + tbl("Losers", mv.losers);
  $$("#mk-movers [data-q]").forEach((tr) => tr.addEventListener("click", () => quoteDrawer(tr.dataset.q)));
}
$("#btn-sync").addEventListener("click", async () => {
  const r = await post("/api/market/sync", {});
  toast(r.started ? "Sync started: downloading NSE and AMFI files" : "A sync is already running");
  setTimeout(refreshStatus, 600);
  const poll = setInterval(async () => {
    await refreshStatus();
    if (!STATUS.market_data.progress.running) { clearInterval(poll); loadMarkets(); toast(STATUS.market_data.progress.message); }
  }, 3000);
});

// search + quote
let qTimer = null, qSel = -1;
$("#q").addEventListener("input", (e) => {
  clearTimeout(qTimer);
  const v = e.target.value.trim();
  if (v.length < 2) { $("#qres").classList.add("hidden"); return; }
  qTimer = setTimeout(async () => {
    const rows = await api("/api/market/search?q=" + encodeURIComponent(v)).catch(() => []);
    qSel = -1;
    $("#qres").innerHTML = rows.map((r) => `<button data-s="${esc(r.symbol)}"><b>${esc(r.symbol)}</b><span>${esc(r.name)}</span></button>`).join("") || `<div class="empty">No match</div>`;
    $("#qres").classList.remove("hidden");
    $$("#qres button").forEach((b) => b.addEventListener("mousedown", () => quoteDrawer(b.dataset.s)));
  }, 160);
});
$("#q").addEventListener("keydown", (e) => {
  const items = $$("#qres button");
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); qSel = (qSel + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length; items.forEach((b, i) => b.classList.toggle("on", i === qSel)); }
  if (e.key === "Enter" && items.length) quoteDrawer(items[Math.max(qSel, 0)].dataset.s);
});
$("#q").addEventListener("blur", () => setTimeout(() => $("#qres").classList.add("hidden"), 150));
async function quoteDrawer(sym) {
  $("#qres").classList.add("hidden"); $("#q").value = "";
  try {
    const q = await api("/api/market/quote/" + encodeURIComponent(sym));
    const pos = q.high_52w > q.low_52w ? (q.close - q.low_52w) / (q.high_52w - q.low_52w) : 0.5;
    drawer(`${esc(q.symbol)} <span class="chg ${cls(q.change_pct)}" style="font-size:13px;margin-left:6px">${spct(q.change_pct)}</span>`, esc(q.name || ""),
      `<div style="font-size:30px;font-weight:650;letter-spacing:-.02em" class="tnum">₹${fmt(q.close)}</div>
       <div class="small muted">Close on ${dateIN(q.trade_date)} · ${esc(q.source)}</div>
       <div style="margin:18px 0">${sparkline(q.spark, { h: 120, w: 640 })}<div class="xs faint">Last ${q.spark.length} sessions</div></div>
       <div class="kv"><div><span>Period low</span><b>₹${fmt(q.low_52w)}</b></div><div><span>Period high</span><b>₹${fmt(q.high_52w)}</b></div><div><span>Return over ${q.period_sessions} sessions</span><b class="${cls(q.return_period)}">${pct(q.return_period)}</b></div></div>
       <div class="hbar" style="grid-template-columns:1fr"><div class="track" style="background:var(--sunken);border-radius:999px;height:6px"><div class="fill" style="width:${(pos * 100).toFixed(1)}%;height:6px;border-radius:999px"></div></div></div>
       <p class="xs faint">Position within the period range. ISIN ${esc(q.isin || "—")}. Prices are end-of-day; no live quote source is configured.</p>
       <div class="row" style="margin:14px 0"><button class="btn primary" id="qd-report">Open the full research report</button></div>
       ${eventsList(q.events)}`);
    $("#qd-report").addEventListener("click", () => { closeDrawer(); openReport(q.symbol); });
  } catch (e) { toast(e.message, true); }
}

// ---------------------------------------------------------------- profile form
// Inputs live in the HTML with ids "<prefix>-<field>"; only fields present on the page are sent.
const PROFILE_KEYS = ["age", "horizon_years", "risk_tolerance", "target_return_pct", "monthly_income", "monthly_expenses",
  "emergency_fund_months", "liabilities", "liquidity_need_12m", "tax_slab_pct", "max_position_pct"];
function readProfile(prefix) {
  const p = {};
  PROFILE_KEYS.forEach((k) => {
    const el = $(`#${prefix}-${k}`);
    if (!el) return;
    const v = el.value.trim();
    if (k === "risk_tolerance") p[k] = v; else if (v !== "") p[k] = num(v);
  });
  return p;
}
// Indian digit grouping for rupee inputs (5,00,000) when the field loses focus.
$$(".prefix input").forEach((inp) => inp.addEventListener("blur", () => {
  if (inp.value.trim() === "") return;
  const n = num(inp.value); inp.value = n ? n.toLocaleString("en-IN") : "0";
}));

// ---------------------------------------------------------------- doctor: upload
const drop = $("#drop");
["dragover", "dragenter"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((e) => drop.addEventListener(e, () => drop.classList.remove("over")));
drop.addEventListener("drop", (ev) => { ev.preventDefault(); $("#files").files = ev.dataTransfer.files; listFiles(); });
$("#files").addEventListener("change", listFiles);
function listFiles() { $("#filelist").innerHTML = [...$("#files").files].map((f) => `<span class="chip">${esc(f.name)}</span>`).join(""); }

async function ensureSession() { if (!SID) SID = (await post("/api/doctor/sessions", {})).session_id; }
async function busy(btn, label, fn) {
  const old = btn.innerHTML; btn.disabled = true; btn.textContent = label;
  try { return await fn(); } finally { btn.disabled = false; btn.innerHTML = old; }
}
async function uploadFiles(fileList) {
  await ensureSession();
  const fd = new FormData();
  [...fileList].forEach((f) => fd.append("files", f));
  fd.append("cloud_ocr", $("#cloudocr").checked ? "true" : "false");
  TABLE = await api(`/api/doctor/sessions/${SID}/upload`, { method: "POST", body: fd });
  renderConfirm();
}
$("#btn-upload").addEventListener("click", (e) => {
  if (!$("#files").files.length) return toast("Choose at least one file first.", true);
  busy(e.currentTarget, "Reading…", () => uploadFiles($("#files").files)).catch((er) => toast(er.message, true));
});
$("#btn-sample").addEventListener("click", (e) => busy(e.currentTarget, "Loading…", async () => {
  const blob = await (await fetch("/api/sample/demo_holdings.csv")).blob();
  await uploadFiles([new File([blob], "demo_holdings.csv", { type: "text/csv" })]);
  $("#cash").value = "50000"; $("#monthly").value = "30000";
  $("#pd-monthly_income").value = "2,00,000"; $("#pd-monthly_expenses").value = "1,10,000"; $("#pd-emergency_fund_months").value = "6";
  $("#pd-age").value = "35"; $("#pd-horizon_years").value = "10";
}).catch((er) => toast(er.message, true)));
$("#manual").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  await ensureSession();
  const f = new FormData(ev.target);
  try {
    TABLE = await post(`/api/doctor/sessions/${SID}/manual`, {
      name: f.get("name"), quantity: num(f.get("quantity")),
      avg_price: f.get("avg_price") ? num(f.get("avg_price")) : null, buy_date: f.get("buy_date") || null,
    });
    ev.target.reset(); renderConfirm(); toast("Holding added");
  } catch (e) { toast(e.message, true); }
});

// ---------------------------------------------------------------- doctor: confirm
const COLS = [["name", "Holding"], ["symbol", "Symbol"], ["instrument_type", "Type"], ["quantity", "Qty", 1], ["avg_price", "Avg price", 1], ["ltp", "Price", 1], ["invested", "Invested", 1], ["current_value", "Value", 1], ["pnl", "P&L", 1]];
function renderConfirm() {
  step(2);
  $("#d-confirm").classList.remove("hidden");
  const t = TABLE;
  const pending = t.holdings.filter((h) => !h.duplicate_of && h.critical_unresolved.length).length;
  $("#c-top").innerHTML = `<div class="row" style="align-items:flex-start;gap:20px">
    <div style="flex:1;min-width:260px">${t.sources.map((s) => `<div class="small" style="margin-bottom:6px"><b>${esc(s.file)}</b> <span class="faint">· ${esc(s.engine || s.kind)} · ${s.rows_found} rows${s.snapshot_date ? " · as of " + esc(s.snapshot_date) : ""}</span>${s.warnings.length ? `<div class="flags">${s.warnings.map(esc).join("<br>")}</div>` : ""}</div>`).join("")}</div>
    <div class="callout ${pending ? "warn" : "good"}" style="flex:1;min-width:280px"><div class="ic">${pending ? "!" : "✓"}</div><div>
      <h4>${pending ? `${pending} holding${pending > 1 ? "s need" : " needs"} your check` : "Ready to analyse"}</h4>
      ${t.questions.length ? `<ul class="qlist">${t.questions.slice(0, 6).map((q) => `<li>${esc(q.text)}</li>`).join("")}</ul>` : `<p>Every critical value is confirmed or read clearly.</p>`}
      <p class="xs">Click any cell to correct it. Hover a cell to see exactly what was read and where.</p></div></div></div>`;
  const head = `<thead><tr>${COLS.map(([, l, n]) => `<th class="${n ? "num" : ""}">${l}</th>`).join("")}<th>Notes</th><th></th></tr></thead>`;
  const rows = t.holdings.map((h) => {
    const cells = COLS.map(([k, , n]) => {
      const f = h.fields[k] || { value: null, status: "missing", confidence: 0 };
      const c = ["cell", n ? "num" : "", f.status === "conflict" ? "conf" : f.needs_review && ["quantity", "avg_price", "symbol"].includes(k) ? "lowc" : "", f.status && f.status.startsWith("user") ? "userok" : ""].join(" ");
      const tip = `Read "${f.raw ?? ""}" · ${f.source ?? ""} ${f.location ?? ""} · confidence ${Math.round((f.confidence || 0) * 100)}% · ${f.status}`;
      const val = !isNum(f.value) && (f.value === null || f.value === undefined) ? "?" : (n ? Number(f.value).toLocaleString("en-IN", { maximumFractionDigits: 3 }) : f.value);
      return `<td class="${c}" data-id="${esc(h.id)}" data-f="${k}" title="${esc(tip)}">${esc(val)}</td>`;
    }).join("");
    const dup = h.duplicate_of ? `<button class="btn sm" data-act="keep" data-id="${esc(h.id)}">Not a duplicate</button> ` : "";
    return `<tr class="${h.duplicate_of ? "dup" : ""}">${cells}<td class="flags">${h.flags.map(esc).join("<br>")}</td>
      <td class="num">${dup}<button class="btn sm icon" title="Values are correct" data-act="confirm" data-id="${esc(h.id)}">✓</button> <button class="btn sm icon" title="Remove" data-act="remove" data-id="${esc(h.id)}">✕</button></td></tr>`;
  }).join("");
  $("#confirm").innerHTML = head + "<tbody>" + rows + "</tbody>";
  $$("#confirm td.cell").forEach((td) => td.addEventListener("click", () => editCell(td)));
  $$("#confirm button[data-act]").forEach((b) => b.addEventListener("click", () => sendEdits([{ id: b.dataset.id, action: b.dataset.act }])));
}
async function sendEdits(edits) {
  try { TABLE = await post(`/api/doctor/sessions/${SID}/edits`, { edits }); renderConfirm(); } catch (e) { toast(e.message, true); }
}
function editCell(td) {
  if (td.querySelector("input")) return;
  const cur = td.textContent === "?" ? "" : td.textContent;
  td.innerHTML = `<input class="inl" value="${esc(cur)}">`;
  const inp = td.querySelector("input");
  inp.focus(); inp.select();
  let done = false;
  const commit = (save) => {
    if (done) return; done = true;
    if (save && inp.value !== cur) sendEdits([{ id: td.dataset.id, field: td.dataset.f, value: inp.value }]);
    else td.textContent = cur || "?";
  };
  inp.addEventListener("keydown", (e) => { if (e.key === "Enter") commit(true); if (e.key === "Escape") commit(false); });
  inp.addEventListener("blur", () => commit(true));
}
$("#btn-confirm-all").addEventListener("click", () => {
  const ids = TABLE.holdings.filter((h) => !h.duplicate_of).map((h) => ({ id: h.id, action: "confirm" }));
  if (confirmDlg("Confirm that every remaining value matches your broker statement?")) sendEdits(ids);
});
$("#btn-delete").addEventListener("click", async () => {
  if (!SID || !confirmDlg("Delete all uploaded files for this session? The extracted table will be discarded.")) return;
  const r = await api(`/api/doctor/sessions/${SID}`, { method: "DELETE" });
  toast(`Deleted ${r.deleted_files} file(s)`);
  SID = null; TABLE = null; $("#d-confirm").classList.add("hidden"); $("#d-results").classList.add("hidden"); step(1);
});
$("#btn-analyze").addEventListener("click", (e) => {
  $("#analyze-msg").textContent = "";
  const profile = readProfile("pd");
  profile.monthly_investment = num($("#monthly").value);
  const other = {}; if (num($("#oa-debt").value)) other.debt = num($("#oa-debt").value); if (num($("#oa-gold").value)) other.gold = num($("#oa-gold").value);
  busy(e.currentTarget, "Analysing…", async () => {
    LAST_PROFILE = { profile, cash: num($("#cash").value), other };
    REPORT = await post(`/api/doctor/sessions/${SID}/analyze`, { profile, cash: LAST_PROFILE.cash, other_assets: other });
    renderReport(REPORT);
  }).catch((er) => { $("#analyze-msg").textContent = er.message; });
});

// ---------------------------------------------------------------- expectation check (shared)
function expectationCard(x) {
  if (!x) return "";
  const kind = { realistic: "good", conservative: "info", stretch: "warn", unlikely: "warn", unrealistic: "bad", below_inflation: "warn", invalid: "bad" }[x.verdict] || "info";
  const icon = { good: "✓", info: "i", warn: "!", bad: "!" }[kind];
  const il = x.illustration;
  let bars = "";
  if (il) {
    const rows = [["Your expectation", il.at_your_expectation, "var(--ink-3)"], ["Realistic (plan assumption)", il.at_plan_assumption, "var(--s1)"], ["Bad case (1 in 10)", il.bad_case_10pct, "var(--s2)"], ["Good case (1 in 10)", il.good_case_90pct, "var(--s3)"], ["Money you put in", il.invested, "var(--line-2)"]];
    const mx = Math.max(...rows.map((r) => r[1] || 0)) || 1;
    bars = `<h3 class="sec" style="margin-top:16px">What ₹ it means after ${il.years} years</h3><div class="compare">${rows.map(([l, v, c]) => `<span>${l}</span><div class="row" style="gap:8px;flex-wrap:nowrap"><div class="b" style="width:${(v / mx) * 75}%;background:${c}" data-tip="${esc(l)}: ${inr(v)}"></div><b class="tnum small">${inrShort(v)}</b></div>`).join("")}</div>`;
  }
  return `<div class="callout ${kind}"><div class="ic">${icon}</div><div style="flex:1">
    <h4>${esc(x.headline)}</h4>${x.detail.map((d) => `<p>${esc(d)}</p>`).join("")}
    ${x.actions && x.actions.length ? `<ul class="qlist" style="margin-top:6px">${x.actions.map((a) => `<li>${esc(a)}</li>`).join("")}</ul>` : ""}
    ${x.likely_range ? `<p class="xs">Likely range for this mix over ${x.horizon_years} years: ${pct(x.likely_range[0])} to ${pct(x.likely_range[1])} a year. ${esc(x.basis)}</p>` : ""}
    ${bars}</div></div>`;
}

// ---------------------------------------------------------------- doctor: report
const PILL = { "STRONG HOLD": "hold", "HOLD": "hold", "ACCUMULATE / ADD": "add", "CONDITIONAL AVERAGING": "add", "PARTIAL EXIT / TRIM": "trim", "FULL EXIT CANDIDATE": "exit", "WATCHLIST": "watch", "RESEARCH REQUIRED": "research" };
const pill = (c) => `<span class="pill ${PILL[c] || ""}">${esc(c)}</span>`;
function qtyText(a) {
  const q = a.quantity;
  if (!q) return a.provisional ? `<span class="faint">provisional</span>` : `<span class="faint">—</span>`;
  if (q.direction === "sell") return `<span class="down">−${q.suggested_qty}</span>`;
  if (q.direction === "buy") return `<span class="up">+${q.suggested_qty}</span>`;
  return "0";
}
function renderReport(r) {
  step(3);
  const s = r.summary, el = $("#d-results");
  el.classList.remove("hidden");
  const posBySym = Object.fromEntries(r.positions.map((p) => [p.symbol, p]));
  const lt = r.lookthrough, h = s.health;
  const sectors = Object.entries(r.concentration.sector_weights).sort((a, b) => b[1] - a[1]);
  const smax = Math.max(r.limits.max_sector, ...sectors.map((x) => x[1]));
  const counts = r.action_summary.by_classification;
  const needResearch = r.actions.filter((a) => a.classification === "RESEARCH REQUIRED" && !(posBySym[a.symbol].research || {}).is_demo && posBySym[a.symbol].asset_class === "equity").map((a) => a.symbol);
  const evCount = r.positions.reduce((n, p) => n + (p.events || []).filter((e) => e.severity !== "info").length, 0);
  el.innerHTML = `
  <div class="toolbar card noprint"><div class="card-b row">
    <div style="flex:1;min-width:240px"><b>Next steps</b><div class="small muted">Save this portfolio so the AI team keeps watching it${needResearch.length ? `, and let Claude research the ${needResearch.length} holding${needResearch.length > 1 ? "s" : ""} that have no company data yet` : ""}.${evCount ? ` ${evCount} price event${evCount > 1 ? "s" : ""} flagged below.` : ""}</div></div>
    <button class="btn primary" id="btn-save-mon"><svg><use href="#i-radar"/></svg>Save for monitoring</button>
    ${needResearch.length ? `<button class="btn" id="btn-research-missing" data-syms="${esc(needResearch.join(","))}"><svg><use href="#i-spark"/></svg>Research ${needResearch.length} with AI</button>` : ""}
    <button class="btn" data-ask><svg><use href="#i-chat"/></svg>Ask Claude</button></div></div>
  <div class="kpis">
    <div class="kpi"><div class="k">Current value</div><div class="v">${inrShort(s.current_market_value)}</div><div class="d faint">${s.holdings_count} holdings · ${s.prices_validated} prices validated</div></div>
    <div class="kpi"><div class="k">Invested</div><div class="v">${inrShort(s.total_invested)}</div><div class="d faint">cost basis</div></div>
    <div class="kpi"><div class="k">Unrealised P&amp;L</div><div class="v ${cls(s.unrealised_pnl)}">${inrShort(s.unrealised_pnl)}</div><div class="d ${cls(s.unrealised_pnl)}">${spct((s.unrealised_pnl_pct || 0) * 100)}</div></div>
    <div class="kpi"><div class="k">Total incl. cash &amp; other</div><div class="v">${inrShort(s.total_portfolio_value)}</div><div class="d faint">cash ${inrShort(s.cash)}</div></div>
    <div class="kpi"><div class="k">Data confidence</div><div class="v">${score(s.data_confidence)}<span class="faint" style="font-size:14px">/100</span></div><div class="d faint">risk capacity: ${esc(r.risk_profile.governing)}</div></div>
  </div>
  ${r.expectation_check ? expectationCard(r.expectation_check) : ""}

  <div class="grid g3">
    <div class="card"><div class="card-h"><h3>Portfolio health</h3></div><div class="card-b">
      <div class="row" style="gap:18px;flex-wrap:nowrap;align-items:center">${scoreRing(h.overall.score)}<p class="small muted" style="margin:0">${esc(h.overall.note)}</p></div>
      <div style="margin-top:14px">${Object.entries(h).filter(([k]) => k !== "overall").map(([k, v]) => meter(k.replace(/_/g, " "), v.score)).join("")}</div></div></div>
    <div class="card"><div class="card-h"><h3>Asset allocation</h3><span class="small faint">vs target</span></div><div class="card-b">
      <div class="row" style="gap:20px;flex-wrap:nowrap">${donut(s.asset_allocation, { label: inrShort(s.total_portfolio_value).replace("₹", "₹"), sub: "total" })}${legend(s.asset_allocation)}</div>
      <p class="xs faint" style="margin-top:12px">Target for ${esc(r.risk_profile.governing)} risk: ${Object.entries(r.limits.target_allocation).map(([k, v]) => `${esc(k)} ${pct(v, 0)}`).join(" · ")}</p></div></div>
    <div class="card"><div class="card-h"><h3>Sector exposure</h3><span class="small faint">cap ${pct(r.limits.max_sector, 0)}</span></div><div class="card-b">
      ${sectors.slice(0, 8).map(([k, v]) => `<div class="hbar"><span title="${esc(k)}">${esc(k)}</span><div class="track"><div class="fill" style="width:${(v / smax) * 100}%" data-tip="${esc(k)}: ${pct(v)}"></div><div class="cap" style="left:${(r.limits.max_sector / smax) * 100}%" title="sector cap"></div></div><b>${pct(v)}</b></div>`).join("")}
      <p class="xs faint" style="margin-top:8px">Effective holdings ${r.concentration.effective_holdings.toFixed(1)} · top 5 ${pct(r.concentration.top5_weight)} · dashed line = cap</p>
      ${r.concentration.breaches.length ? `<div class="flags">${r.concentration.breaches.map(esc).join("<br>")}</div>` : ""}</div></div>
  </div>

  <div class="card">
    <div class="card-h"><h2>Proposals for every holding</h2><div class="row" style="gap:6px">${Object.entries(counts).map(([k, v]) => `<span class="pill ${PILL[k] || ""}" title="${esc(v.join(", "))}">${v.length} · ${esc(k.toLowerCase())}</span>`).join("")}</div></div>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Holding</th><th class="num">Qty</th><th class="num">Price</th><th class="num">Value</th><th class="num">Weight</th><th class="num">P&amp;L</th><th>Proposal</th><th class="num">Change</th><th class="num">Amount</th><th>Auditor</th></tr></thead><tbody>
    ${r.actions.map((a) => { const p = posBySym[a.symbol]; const pl = p.pnl; return `<tr class="click" data-act="${esc(a.symbol)}">
      <td><div class="nm">${esc(a.name)}</div><div class="sy">${esc(a.symbol)} · ${esc(p.sector || p.instrument)}${p.research && p.research.is_demo ? ' · <span class="tag">demo</span>' : ""}</div></td>
      <td class="num">${fmt(p.quantity, 0)}</td><td class="num">${fmt(p.price)}<div class="xs ${p.price_validated ? "faint" : ""}" style="${p.price_validated ? "" : "color:var(--warn)"}">${p.price_validated ? "validated" : "unvalidated"}</div></td>
      <td class="num">${inr(p.value)}</td><td class="num">${pct(p.weight)}</td><td class="num ${cls(pl)}">${inr(pl)}</td>
      <td>${pill(a.classification)}${a.urgency ? `<div class="xs faint" style="margin-top:3px">${esc(a.urgency)}</div>` : ""}</td>
      <td class="num">${qtyText(a)}</td><td class="num">${a.quantity ? inr(a.quantity.amount) : ""}</td>
      <td class="small">${esc(a.audit ? a.audit.verdict : "")}</td></tr>`; }).join("")}
    </tbody></table></div>
    <div class="card-b" style="border-top:1px solid var(--line)">${summaryBlock(r.action_summary)}</div>
  </div>

  <div class="card"><div class="card-h"><h2>Stock research</h2><span class="small faint">Click a row for the evidence</span></div>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Stock</th><th class="num">Fundamentals</th><th class="num">Quality</th><th class="num">Governance</th><th class="num">Valuation</th><th class="num">Risk</th><th class="num">Data conf.</th><th>Thesis</th><th>Price source</th></tr></thead><tbody>
    ${r.positions.filter((p) => p.research).map((p) => { const sc = p.research.scores; const c = (v) => `<td class="num" style="color:${!isNum(v) ? "var(--ink-3)" : v >= 70 ? "var(--up)" : v >= 50 ? "var(--ink)" : "var(--down)"}">${score(v)}</td>`; return `<tr class="click" data-sym="${esc(p.symbol)}"><td><div class="nm">${esc(p.name)}</div><div class="sy">${esc(p.symbol)}</div></td>${c(sc.fundamental)}${c(sc.business_quality)}${c(sc.governance)}${c(sc.valuation)}${c(sc.risk)}${c(sc.data_confidence)}<td>${esc(p.research.thesis_health)}</td><td class="small faint">${esc(p.price_source)}</td></tr>`; }).join("")}
    </tbody></table></div></div>

  ${lt.fund_overlap.length || lt.exposures.some((e) => e.overlap) ? `<div class="card"><div class="card-h"><h2>Fund &amp; ETF look-through</h2></div><div class="card-b">
    ${lt.fund_overlap.length ? `<table class="t"><thead><tr><th>Fund A</th><th>Fund B</th><th class="num">Overlap</th></tr></thead><tbody>${lt.fund_overlap.map((o) => `<tr><td>${esc(o.a)}</td><td>${esc(o.b)}</td><td class="num">${o.overlap_pct}%</td></tr>`).join("")}</tbody></table>` : ""}
    ${lt.exposures.filter((e) => e.overlap).length ? `<p class="small">Held both directly and through funds: ${lt.exposures.filter((e) => e.overlap).map((e) => `<b>${esc(e.symbol)}</b> (${pct(e.weight)} effective)`).join(", ")}</p>` : ""}
    ${lt.disclosures.length ? `<p class="xs faint">Fund holdings as disclosed: ${lt.disclosures.map((d) => `${esc(d.fund)} as of ${esc(d.as_of)}`).join("; ")}</p>` : ""}</div></div>` : ""}

  <div class="card"><div class="card-h"><h2>Restructuring: current vs proposed</h2></div><div class="card-b">${restructureBlock(r.restructuring)}</div></div>

  ${backtestCard(r.backtest, "Last year, replayed: current vs proposed")}

  <div class="card"><div class="card-h"><h2>Report</h2><div class="row noprint">
      <button class="btn" onclick="window.print()"><svg><use href="#i-print"/></svg>Print / PDF</button>
      <button class="btn" id="btn-json"><svg><use href="#i-down"/></svg>JSON</button></div></div>
    <div class="card-b"><p class="small muted" style="margin-top:0">${esc(r.disclaimer)}</p>
    <p class="xs faint" style="margin-bottom:0">Generated ${dateIN(r.generated_on)} · report ${esc(r.report_id || "")} · prices: ${r.data_sources.prices.map(esc).join(" → ")} · ${esc(r.data_sources.market_data || "")} · ${esc(r.data_sources.fundamentals)}</p></div></div>`;
  $$("tr[data-sym]", el).forEach((tr) => tr.addEventListener("click", () => researchDrawer(posBySym[tr.dataset.sym])));
  $$("tr[data-act]", el).forEach((tr) => tr.addEventListener("click", () => actionDrawer(r.actions.find((a) => a.symbol === tr.dataset.act), posBySym[tr.dataset.act])));
  $("#btn-save-mon").addEventListener("click", (e) => busy(e.currentTarget, "Saving…", async () => {
    const res = await post("/api/monitor/portfolio", { session_id: SID, profile: LAST_PROFILE.profile, cash: LAST_PROFILE.cash, other_assets: LAST_PROFILE.other });
    toast(res.note); refreshAlerts();
  }).catch((er) => toast(er.message, true)));
  const rm = $("#btn-research-missing");
  if (rm) rm.addEventListener("click", (e) => busy(e.currentTarget, "Starting…", async () => {
    await startResearch(rm.dataset.syms.split(","));
    show("research");
  }).catch((er) => toast(er.message, true)));
  $$("[data-ask]", el).forEach((b) => b.addEventListener("click", () => askDrawer()));
  $("#btn-json").addEventListener("click", () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(r, null, 2)], { type: "application/json" }));
    a.download = `portfolio-doctor-${r.generated_on}.json`; a.click();
  });
  el.scrollIntoView({ behavior: "smooth" });
}
function summaryBlock(s) {
  return `<div class="kv" style="grid-template-columns:repeat(4,1fr);margin-top:0">
    <div><span>Cash needed for additions</span><b>${inr(s.cash_required_for_additions)}</b></div>
    <div><span>Estimated sale proceeds</span><b>${inr(s.estimated_sale_proceeds)}</b></div>
    <div><span>Estimated charges</span><b>${inr(s.estimated_transaction_costs)}</b></div>
    <div><span>Estimated tax</span><b>${inr(s.estimated_tax)}</b></div></div>
  <p class="xs faint" style="margin:0">Proposals only: nothing is executed. Tax: ${esc(s.tax_assumptions.rules)}, slab ${s.tax_assumptions.slab_rate_used}%. Not modelled: ${s.tax_assumptions.excluded.map(esc).join("; ")}.</p>
  ${s.plan_issues.length ? `<div class="flags" style="margin-top:8px">${s.plan_issues.map(esc).join("<br>")}</div>` : ""}`;
}
function restructureBlock(x) {
  const row = (l, a, b, f = pct) => `<tr><td>${l}</td><td class="num">${f(a)}</td><td class="num">${f(b)}</td></tr>`;
  return `<div class="grid g2">
    <div><div class="row" style="gap:24px;justify-content:center;margin-bottom:16px">
      <div style="text-align:center">${donut(x.current.asset_allocation, { size: 120, label: "Now", sub: "" })}</div>
      <div style="text-align:center">${donut(x.proposed.asset_allocation, { size: 120, label: "After", sub: "" })}</div>
      ${legend(x.proposed.asset_allocation)}</div>
      <table class="t"><thead><tr><th>Measure</th><th class="num">Current</th><th class="num">Proposed</th></tr></thead><tbody>
      ${row("Largest holding", x.current.largest_weight, x.proposed.largest_weight)}
      ${row("Effective holdings", x.current.effective_holdings, x.proposed.effective_holdings, (v) => fmt(v, 1))}
      ${row("Expected return (assumption)", x.current.expected_return_assumption, x.proposed.expected_return_assumption)}
      ${row("Volatility estimate", x.current.volatility_estimate, x.proposed.volatility_estimate)}</tbody></table>
      <p class="xs faint">${esc(x.current.basis)}</p></div>
    <div><table class="t"><thead><tr><th>Holding</th><th class="num">Qty now</th><th class="num">Proposed</th><th class="num">Change</th></tr></thead><tbody>${x.positions.map((p) => { const d = p.proposed_qty - p.current_qty; return `<tr><td>${esc(p.name)}</td><td class="num">${fmt(p.current_qty, 0)}</td><td class="num">${fmt(p.proposed_qty, 0)}</td><td class="num ${cls(d)}">${d ? (d > 0 ? "+" : "−") + fmt(Math.abs(d), 0) : "—"}</td></tr>`; }).join("")}</tbody></table>
    <p class="small muted">Cash ${inr(x.cash.before)} → ${inr(x.cash.after)} after est. charges ${inr(x.cash.estimated_costs)} and tax ${inr(x.cash.estimated_tax)} · turnover ${pct(x.turnover)}</p></div></div>
    ${x.missing_or_underweight_assets.length ? `<h3 class="sec">Missing or underweight</h3>${x.missing_or_underweight_assets.map((g) => `<div class="note"><b>${esc(g.asset_class)}</b>: ${pct(g.current)} vs target ${pct(g.target)}. Add about ${inr(g.amount_to_add)} via ${esc(g.suggestion)}.</div>`).join("")}` : ""}
    ${x.contribution_plan.length ? `<p class="small">With your monthly investment: ${x.contribution_plan.map((c) => `${inr(c.monthly)}/month to ${esc(c.asset_class)} (~${c.months_to_close} months)`).join("; ")}.</p>` : ""}
    ${x.notes.map((n) => `<div class="note">${esc(n)}</div>`).join("")}`;
}
function evidenceTable(ev) {
  if (!ev || !ev.length) return "";
  return `<table class="t" style="margin-top:8px"><thead><tr><th>Metric</th><th class="num">Value</th><th>Period</th><th>Source</th></tr></thead><tbody>${ev.map((e) => `<tr><td>${esc(e.metric)}</td><td class="num">${e.value === null ? "—" : esc(e.value)}</td><td>${esc(e.period)}</td><td class="small">${esc(e.source)}${e.note ? `<div class="faint">${esc(e.note)}</div>` : ""}</td></tr>`).join("")}</tbody></table>`;
}
function researchDrawer(p) {
  const r = p.research;
  drawer(esc(p.name), `${esc(r.sector)} · ${esc(r.template)} template · ${esc(r.market_cap_bucket)} cap · ₹${fmt(r.price)} (${esc(r.price_source)}, ${esc(r.price_date)})`,
    `<div class="kv">${Object.entries(r.scores).slice(0, 6).map(([k, v]) => `<div><span>${esc(k.replace(/_/g, " "))}</span><b>${score(v)}</b></div>`).join("")}</div>
    ${r.fair_value ? `<div class="callout info"><div class="ic">₹</div><div><h4>Indicative value ${inr(r.fair_value.fair_low)} – ${inr(r.fair_value.fair_high)}</h4><p class="small">${esc(r.fair_value.method)}</p></div></div>` : ""}
    ${r.contradictions.map((c) => `<div class="note">${esc(c)}</div>`).join("")}
    ${Object.values(r.opinions).map((o) => `<h3>${esc(o.analyst.replace(/_/g, " "))} · ${score(o.score)}</h3><p class="small" style="margin:0 0 6px">${esc(o.summary)}</p>${o.signals.filter((s) => !s.includes("=")).map((s) => `<div class="flags">${esc(s)}</div>`).join("")}${o.warnings.map((w) => `<div class="xs faint">${esc(w)}</div>`).join("")}${evidenceTable(o.evidence)}`).join("")}`);
}
function actionDrawer(a, p) {
  const q = a.quantity, av = a.averaging, tax = a.tax;
  drawer(`${esc(a.name)} &nbsp;${pill(a.classification)}`, `${esc(a.symbol)} · ${fmt(p.quantity, 0)} @ avg ₹${fmt(p.avg_price)} · ₹${fmt(p.price)} from ${esc(p.price_source)}`,
    `<div class="kv"><div><span>Invested</span><b>${inr(p.invested)}</b></div><div><span>Value now</span><b>${inr(p.value)}</b></div><div><span>Weight</span><b>${pct(p.weight)}</b></div></div>
    ${eventsList(p.events)}
    <h3>Why</h3><ul class="qlist">${a.reasons.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${a.urgency ? `<p class="small"><b>Urgency:</b> ${esc(a.urgency)}</p>` : ""}
    ${q ? `<h3>Quantity calculation</h3><div class="steps">${q.steps.map(esc).join("\n")}</div>
    <div class="callout info" style="margin-top:12px"><div class="ic">=</div><div><h4>${q.direction === "sell" ? `Sell ${q.suggested_qty}, keep ${q.remaining_qty}` : q.direction === "buy" ? `Add ${q.suggested_qty} for about ${inr(q.amount)}` : "No change"}</h4>
      <p class="small">${q.direction === "sell" ? `Estimated proceeds ${inr(q.amount)} before charges and tax.` : q.direction === "buy" ? `New total ${q.remaining_qty}, new average ${inr(q.new_avg_price, 2)}.` : ""} Weight ${pct(q.current_weight)} → ${pct(q.post_weight)}.</p></div></div>`
      : a.provisional ? `<div class="note">No precise quantity: inputs are not verified or not current.</div>` : ""}
    ${av ? `<h3>Averaging checklist · ${esc(av.verdict)} (${av.passed}/${av.total})</h3><ul class="chk">${av.checks.map((c) => `<li class="${c.result}">${esc(c.question)}<span>${esc(c.detail)}</span></li>`).join("")}</ul>` : ""}
    ${tax ? `<h3>Exit options (estimates)</h3><table class="t"><thead><tr><th>Option</th><th class="num">Qty</th><th class="num">Gross</th><th class="num">Charges</th><th class="num">Tax</th><th class="num">Net</th></tr></thead><tbody>${tax.map((t) => `<tr><td>${esc(t.strategy.replace(/_/g, " "))}${t.tax_complete ? "" : " *"}</td><td class="num">${t.quantity}</td><td class="num">${inr(t.gross_proceeds)}</td><td class="num">${inr(t.costs)}</td><td class="num">${inr(t.estimated_tax)}</td><td class="num">${inr(t.net_proceeds)}</td></tr>`).join("")}</tbody></table>
      ${tax.some((t) => !t.tax_complete) ? `<p class="xs faint">* Purchase dates missing: tax shown at the short-term rate (upper bound).</p>` : ""}` : ""}
    ${a.watch_conditions.length ? `<h3>Reassess when</h3><ul class="qlist">${a.watch_conditions.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    <h3>What could change this</h3><ul class="qlist">${a.invalidators.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
    ${a.audit ? `<h3>Independent auditor · ${esc(a.audit.verdict)}</h3>${a.audit.notes.map((n) => `<div class="note">${esc(n)}</div>`).join("")}` : ""}
    <p class="xs faint" style="margin-top:20px">This is a proposal for you to judge; no order is ever placed.</p>`);
}

// ---------------------------------------------------------------- build mode
$("#btn-build").addEventListener("click", (e) => {
  const profile = readProfile("pb");
  const initial = num($("#b-initial").value), monthly = num($("#b-monthly").value);
  const missing = [];
  if (!initial && !monthly) missing.push("how much you will invest (now or every month)");
  if (!profile.horizon_years) missing.push("for how many years");
  if (!profile.age) missing.push("your age");
  $("#b-msg").textContent = missing.length ? "Please add " + missing.join(", ") + "." : "";
  if (missing.length) return;
  profile.monthly_investment = monthly;
  profile.preferences = { strategy: $("#b-strategy").value };
  const gAmt = num($("#b-goalamt").value);
  profile.goals = gAmt ? [{ name: $("#b-goal").value || "Goal", amount: gAmt, years: num($("#b-goalyrs").value) || profile.horizon_years }] : [];
  const body = { profile, initial, monthly };
  if ($("#b-useexisting").checked && SID) body.session_id = SID;
  busy(e.currentTarget, "Building…", async () => renderBuild(await post("/api/build", body))).catch((er) => toast(er.message, true));
});
function renderBuild(r) {
  BUILD = r;
  const risk = r.investor_profile.risk;
  const goal = r.goal_feasibility[0];
  const probCls = goal ? (goal.probability_of_reaching >= 0.75 ? "up" : goal.probability_of_reaching >= 0.5 ? "" : "down") : "";
  $("#b-results").innerHTML = `
  <div class="kpis" style="grid-template-columns:repeat(4,minmax(0,1fr))">
    <div class="kpi"><div class="k">Risk level used</div><div class="v" style="text-transform:capitalize">${esc(risk.governing)}</div><div class="d faint">capacity ${esc(risk.capacity)} · tolerance ${esc(risk.tolerance)}</div></div>
    <div class="kpi"><div class="k">Realistic return (assumption)</div><div class="v">${pct(r.alternatives.find((a) => a.name === r.selected).expected_return_assumption)}</div><div class="d faint">per year, long-run</div></div>
    <div class="kpi"><div class="k">Median outcome</div><div class="v">${inrShort(r.risk_simulation.percentiles["50"])}</div><div class="d faint">bad case ${inrShort(r.risk_simulation.percentiles["10"])}</div></div>
    <div class="kpi"><div class="k">${goal ? esc(goal.goal) + " goal" : "Goal"}</div><div class="v ${probCls}">${goal ? pct(goal.probability_of_reaching, 0) : "—"}</div><div class="d faint">${goal ? `chance · needs ${inrShort(goal.target_future)}` : "no goal entered"}</div></div>
  </div>
  ${expectationCard(r.expectation_check)}
  ${risk.reasons.length ? `<div class="card"><div class="card-h"><h3>Why this risk level</h3></div><div class="card-b">${risk.reasons.map((x) => `<div class="note">${esc(x)}</div>`).join("")}</div></div>` : ""}
  ${planSections(r)}
  <div class="grid g2">
    <div class="card"><div class="card-h"><h3>Target allocation</h3></div><div class="card-b"><div class="row" style="gap:22px;flex-wrap:nowrap">${donut(r.allocation_target, { label: pct(r.allocation_target.equity || 0, 0), sub: "equity" })}${legend(r.allocation_target)}</div>
    </div></div>
    <div class="card"><div class="card-h"><h3>Investment policy</h3></div><div class="card-b" style="padding-top:4px"><table class="t"><tbody>${Object.entries(r.ips).filter(([k]) => !["notes", "constraints", "strategic_allocation"].includes(k)).map(([k, v]) => `<tr><td class="faint" style="text-transform:capitalize">${esc(k.replace(/_/g, " "))}</td><td style="white-space:normal">${esc(v)}</td></tr>`).join("")}</tbody></table></div></div>
  </div>
  ${r.goal_feasibility.length ? `<div class="card"><div class="card-h"><h3>Goal feasibility</h3></div><div class="card-b">${r.goal_feasibility.map((g) => `
    <div class="kv" style="grid-template-columns:repeat(4,1fr)"><div><span>Needed in ${g.years} yrs</span><b>${inrShort(g.target_future)}</b></div><div><span>Return it needs</span><b>${pct(g.required_return)}</b></div><div><span>Plan assumes</span><b>${pct(g.assumed_return)}</b></div><div><span>Chance of reaching</span><b class="${g.probability_of_reaching >= 0.75 ? "up" : g.probability_of_reaching < 0.5 ? "down" : ""}">${pct(g.probability_of_reaching, 0)}</b></div></div>
    <p class="small muted">${inr(g.target_today)} today at ${pct(g.inflation_assumed, 0)} inflation · median ${inrShort(g.median_outcome)} · bad case ${inrShort(g.bad_case_10pct)} · status: <b>${esc(g.status)}</b></p>${g.suggestions.map((s) => `<div class="note">${esc(s)}</div>`).join("")}`).join("")}</div></div>` : ""}
  ${backtestCard(r.backtest, "Last year, replayed: your plan vs other mixes")}
  <div class="card"><div class="card-h"><h3>Alternatives</h3><span class="small faint">simulated, assumptions not forecasts</span></div>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Portfolio</th><th>Allocation</th><th class="num">Return (assumed)</th><th class="num">Median</th><th class="num">Bad case (10%)</th><th class="num">Typical worst fall</th><th></th></tr></thead><tbody>
    ${r.alternatives.map((a) => `<tr><td><span class="nm">${esc(a.name)}</span>${a.name === r.selected ? ' <span class="pill add plain">selected</span>' : ""}</td><td class="small">${Object.entries(a.allocation).map(([k, v]) => `${k} ${pct(v, 0)}`).join(" · ")}</td><td class="num">${pct(a.expected_return_assumption)}</td><td class="num">${inrShort(a.median)}</td><td class="num">${inrShort(a.bad_case_10pct)}</td><td class="num down">${pct(a.median_worst_drawdown)}</td><td class="small" style="color:var(--warn)">${a.within_risk_capacity ? "" : "above your risk capacity"}</td></tr>`).join("")}</tbody></table></div>
    <div class="card-b" style="border-top:1px solid var(--line)"><p class="xs faint" style="margin:0">${esc(r.disclaimer)}</p></div></div>`;
  wirePlanSections(r);
  $("#b-results").scrollIntoView({ behavior: "smooth" });
}

// ---------------------------------------------------------------- data & sources
async function loadData() {
  await refreshStatus();
  const s = STATUS, m = s.market_data, o = s.ocr;
  const row = (k, v, ok) => `<tr><td class="faint">${k}</td><td style="white-space:normal">${ok === true ? '<span class="pill hold plain">ok</span> ' : ok === false ? '<span class="pill trim plain">check</span> ' : ""}${v}</td></tr>`;
  $("#data-body").innerHTML = `
  <div class="card"><div class="card-h"><h3>Market data</h3><button class="btn sm" onclick="document.getElementById('btn-sync').click()">Sync now</button></div><table class="t"><tbody>
    ${row("Status", m.fresh ? "Current" : "Stale or missing", m.fresh)}
    ${row("Last NSE session", dateIN(m.last_session))}${row("Sessions stored", m.sessions)}
    ${row("AMFI NAV date", dateIN(m.nav_date))}${row("Last sync", m.last_sync ? esc(new Date(m.last_sync).toLocaleString("en-IN", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" })) : "—")}
    ${row("Sources", m.sources.map(esc).join(" · "))}${row("Live intraday", esc(m.intraday))}
    ${m.last_error ? row("Last error", esc(m.last_error), false) : ""}</tbody></table>
    <div class="card-b xs faint" style="border-top:1px solid var(--line)">Files are downloaded from nsearchives.nseindia.com and portal.amfiindia.com. Nothing about your holdings is sent. Refreshed automatically every 30 minutes while the app runs.</div></div>
  <div class="card"><div class="card-h"><h3>Analysis inputs</h3></div><table class="t"><tbody>
    ${row("Company fundamentals", `${s.fundamentals_files} files in data/fundamentals (no licensed feed configured)`, s.fundamentals_files > 0 ? null : false)}
    ${row("Screenshot OCR", `Local OCR ${o.local_ocr ? "ready (RapidOCR, offline)" : "not installed"} · Claude ${o.claude_code ? "ready via your Claude Code login (opt-in per upload)" : "not available"}`, o.local_ocr || o.claude_code)}
    ${row("AI team", s.ai && s.ai.available ? "Claude Code found: research, monitoring agents and Ask Claude use your Claude plan (no API key)" : "Claude Code not found: AI features are off; everything else works", s.ai ? s.ai.available : null)}
    ${row("Licensed data feeds", esc(s.licensed_data_feeds))}${row("Trading", esc(s.trading))}${row("Version", esc(s.version))}</tbody></table>
    <div class="card-b xs faint" style="border-top:1px solid var(--line)">${esc(s.disclaimer)}</div></div>` + await fundsCard();
  wireFunds();
}

// ---------------------------------------------------------------- shared helpers (AI team)
const safeUrl = (u) => (/^https?:\/\//i.test(String(u || "")) ? String(u) : "");
const link = (u, label = "source") => safeUrl(u) ? `<a href="${esc(safeUrl(u))}" target="_blank" rel="noopener noreferrer">${esc(label)} ↗</a>` : "";
const timeAgo = (ts) => {
  if (!ts) return "never";
  const s = Date.now() / 1000 - ts, a = Math.abs(s), fut = s < 0;
  const t = a < 90 ? "a minute" : a < 3600 ? Math.round(a / 60) + " min" : a < 86400 * 1.5 ? Math.round(a / 3600) + " h" : Math.round(a / 86400) + " days";
  return fut ? "in " + t : t + " ago";
};
const SEV = { alert: ["sev-alert", "Alert"], watch: ["sev-watch", "Watch"], info: ["sev-info", "Info"] };
const sevTag = (s) => `<span class="sev ${SEV[s] ? SEV[s][0] : "sev-info"}">${SEV[s] ? SEV[s][1] : esc(s)}</span>`;
function eventsList(ev) {
  if (!ev || !ev.length) return "";
  return `<h3>Price &amp; corporate events</h3>${ev.map((e) => `<div class="event">${sevTag(e.severity)}<div><div class="small">${esc(e.text)}</div><div class="xs faint">${dateIN(e.date)} · ${esc(e.type.replace(/_/g, " "))}</div></div></div>`).join("")}`;
}
async function pollJob(id, onDone, every = 3000) {
  const j = await api("/api/ai/jobs/" + id).catch(() => null);
  if (!j) return;
  if (j.status === "done" || j.status === "failed") return onDone(j);
  setTimeout(() => pollJob(id, onDone, every), every);
}

// ---------------------------------------------------------------- ask Claude
const CHAT = [];
function askDrawer() {
  const ctx = REPORT ? "your Portfolio Doctor report" : BUILD ? "your new plan" : null;
  const render = () => CHAT.map((m) => `<div class="msg ${m.role}">${m.role === "you" ? "" : `<div class="xs faint" style="margin-bottom:4px">Claude</div>`}${esc(m.text).replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/\n/g, "<br>")}</div>`).join("");
  drawer("Ask Claude", ctx ? `About ${ctx}. Claude explains the engine's numbers; it never changes them.` : "Run Portfolio Doctor or build a plan first so Claude has something to explain.",
    `<div class="chat" id="chat">${render() || `<div class="empty small">Try: “Why trim this stock?”, “Mera portfolio kitna risky hai?”, “What happens if markets fall 30%?”</div>`}</div>
     <form id="ask-f" class="row" style="margin-top:12px;flex-wrap:nowrap"><textarea id="ask-q" rows="2" class="inp" style="flex:1" placeholder="Ask in English, Hindi or Hinglish" ${ctx ? "" : "disabled"}></textarea><button class="btn primary" ${ctx ? "" : "disabled"}>Ask</button></form>
     <p class="xs faint">Uses your Claude Code login and counts toward your Claude plan limits. The report is sent to Anthropic for the answer; uploaded files are not.</p>`);
  const f = $("#ask-f");
  $("#ask-q").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); f.requestSubmit(); } });
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const q = $("#ask-q").value.trim();
    if (!q) return;
    CHAT.push({ role: "you", text: q }); CHAT.push({ role: "ai", text: "Thinking…" });
    $("#chat").innerHTML = render(); $("#ask-q").value = "";
    try { CHAT[CHAT.length - 1].text = (await post("/api/ai/ask", { question: q, context: REPORT || BUILD })).answer; }
    catch (er) { CHAT[CHAT.length - 1].text = "Could not get an answer: " + er.message; }
    if ($("#chat")) { $("#chat").innerHTML = render(); $("#chat").scrollTop = 1e9; }
  });
}

// ---------------------------------------------------------------- build: plan sections
function candRows(c) {
  return c.map((x) => `<tr><td style="white-space:normal"><div class="nm">${esc(x.name)}</div><div class="sy">${esc(x.symbol ? "NSE: " + x.symbol : x.amc || "")}</div></td>
    <td><span class="tag">${esc(x.type)}</span></td>
    <td class="num">${isNum(x.price) ? "₹" + fmt(x.price) : isNum(x.nav) ? "₹" + fmt(x.nav, 2) : "—"}<div class="xs faint">${dateIN(x.price_date || x.nav_date)}</div></td>
    <td class="num small">${isNum(x.avg_daily_value_cr) ? "₹" + fmt(x.avg_daily_value_cr, 1) + " Cr/day" : `<span class="faint">fund</span>`}</td></tr>`).join("");
}
function planSections(r) {
  const secs = r.plan_sections || [];
  if (!secs.length) return "";
  const tot = secs.filter((x) => x.kind === "invest").reduce((a, x) => a + x.amount_now, 0);
  const totM = secs.reduce((a, x) => a + (x.monthly || 0), 0);
  return `<div class="card"><div class="card-h"><h2>Your plan, section by section</h2><span class="small faint">real instruments traded today · prices from NSE / AMFI</span></div>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Section</th><th class="num">Invest now</th><th class="num">Every month</th><th>What it does</th></tr></thead><tbody>
    ${secs.map((x) => `<tr class="click" data-goto="${esc(x.key)}"><td><span class="nm">${esc(x.title)}</span></td><td class="num">${x.kind === "set_aside" ? `<span class="faint" title="Not part of the amount you invest">(${inr(x.amount_now)} separately)</span>` : inr(x.amount_now)}</td><td class="num">${x.monthly ? inr(x.monthly) : "—"}</td><td class="small" style="white-space:normal">${esc(x.why)}</td></tr>`).join("")}
    <tr class="total"><td><b>Total invested</b></td><td class="num"><b>${inr(tot)}</b></td><td class="num"><b>${inr(totM)}</b></td><td class="xs faint">Emergency fund is set aside separately.</td></tr></tbody></table></div>
    ${r.existing_holdings_considered && r.existing_holdings_considered.total ? `<div class="card-b" style="border-top:1px solid var(--line)"><div class="note" style="margin:0">Your existing holdings (${inr(r.existing_holdings_considered.total)}) were counted first: new money fills the gaps.</div></div>` : ""}</div>
  <div class="sections">${secs.map((x) => `<div class="card psec" id="sec-${esc(x.key)}">
    <div class="card-h"><div><h3>${esc(x.title)}</h3><div class="small muted" style="margin-top:2px">${x.kind === "set_aside" ? `Keep ${inr(x.amount_now)} aside, outside your investment` : `${inr(x.amount_now)} now${x.monthly ? ` · ${inr(x.monthly)}/month` : ""}`}</div></div>
      ${x.shortlist_bucket && x.candidates.length ? `<button class="btn sm" data-shortlist="${esc(x.key)}"><svg><use href="#i-spark"/></svg>Pick best with AI</button>` : ""}</div>
    <div class="card-b" style="padding-bottom:8px"><p class="small muted" style="margin:0">${esc(x.why)}</p><div class="ai-picks" id="picks-${esc(x.key)}"></div></div>
    ${x.key === "stocks" ? (x.picks.length ? `<div class="tbl-wrap"><table class="t"><thead><tr><th>Company</th><th class="num">Shares</th><th class="num">Amount</th><th>Why</th></tr></thead><tbody>${x.picks.map((p) => `<tr><td><div class="nm">${esc(p.name)}</div><div class="sy">${esc(p.symbol)} · <span style="color:${p.verified ? "var(--up)" : "var(--warn)"}">${esc(p.status || "")}</span></div></td><td class="num">${p.quantity}</td><td class="num">${inr(p.amount)}</td><td class="small" style="white-space:normal">${esc(p.why)}</td></tr>`).join("")}</tbody></table></div>`
      : `<div class="card-b" style="padding-top:0"><div class="note">No researched company passes all checks for this risk level yet, so this money stays in index funds.</div></div>`)
      + stockExtras(x)
    : x.candidates.length ? `<div class="tbl-wrap"><table class="t"><thead><tr><th>Option</th><th>Type</th><th class="num">Price / NAV</th><th class="num">Traded</th></tr></thead><tbody>${candRows(x.candidates.slice(0, 5))}</tbody>
      ${x.candidates.length > 5 ? `<tbody class="hidden more-rows">${candRows(x.candidates.slice(5))}</tbody>` : ""}</table></div>
      ${x.candidates.length > 5 ? `<div class="card-b" style="padding-top:6px"><button class="btn sm ghost" data-more>Show all ${x.candidates.length} options</button></div>` : ""}`
    : `<div class="card-b" style="padding-top:0"><div class="note">No current instruments found. Sync market data on the Markets page.</div></div>`}
  </div>`).join("")}</div>
  <p class="xs faint">Options are listed alphabetically or by trading volume, not ranked by performance. “Pick best with AI” asks Claude to compare costs, fund size and tracking error from cited sources, and only from this list.</p>`;
}
function stockExtras(x) {
  const pend = x.pending || [], np = x.not_passed || [];
  return `<div class="card-b" style="padding-top:6px">
    <p class="xs faint" style="margin:0 0 6px">${esc(x.strategy ? x.strategy.title + ": " + x.strategy.desc : "")} ${esc(x.risk_rules || "")}${x.coverage ? ` Researched so far: ${x.coverage.researched} of the Nifty 500.` : ""}</p>
    ${(x.picks || []).length ? `<button class="btn sm" style="margin:0 0 8px" data-journal-picks="${esc(x.picks.map((p) => p.symbol + ":" + p.quantity).join(","))}" data-strategy="${esc(x.strategy ? x.strategy.key : "")}">Add these picks to the journal</button>` : ""}
    ${np.length ? `<h3 class="sec">Researched, did not pass</h3>${np.slice(0, 6).map((n) => `<div class="small"><b>${esc(n.symbol)}</b> <span class="muted">${esc(n.reason)}</span></div>`).join("")}` : ""}
    ${pend.length ? `<h3 class="sec">Suit your risk level · research pending</h3><p class="xs faint" style="margin:0 0 6px">No amount until their fundamentals are collected and pass the checks. Not ranked by recent gains.</p>
      <div class="tbl-wrap"><table class="t"><thead><tr><th>Company</th><th class="num">Volatility</th><th class="num">Worst fall (1y)</th></tr></thead><tbody>${pend.map((c) => `<tr><td><div class="nm">${esc(c.name)}</div><div class="sy">${esc(c.symbol)} · ${esc(c.tier)} · ${esc(c.industry)}</div></td><td class="num">${pct(c.volatility, 0)}</td><td class="num down">${pct(c.max_drawdown, 0)}</td></tr>`).join("")}</tbody></table></div>
      <button class="btn sm" style="margin-top:8px" data-research-pending="${esc(pend.slice(0, 10).map((c) => c.symbol).join(","))}"><svg><use href="#i-spark"/></svg>Research these 10 with AI</button>` : ""}</div>`;
}
function wirePlanSections(r) {
  $$("[data-research-pending]", $("#b-results")).forEach((b) => b.addEventListener("click", () => busy(b, "Starting…", async () => { await startResearch(b.dataset.researchPending.split(",")); show("research"); }).catch((e) => toast(e.message, true))));
  const root = $("#b-results");
  $$("[data-journal-picks]", root).forEach((b) => b.addEventListener("click", () => busy(b, "Adding…", async () => {
    const picks = b.dataset.journalPicks.split(",").map((t) => { const [symbol, q] = t.split(":"); return { symbol, quantity: Number(q), strategy: b.dataset.strategy, risk: $("#pb-risk_tolerance") ? $("#pb-risk_tolerance").value : null }; });
    const r = await post("/api/journal", { picks, source: "Build" }); toast(`Added ${r.symbols.join(", ")} to the pick journal`);
  }).catch((e) => toast(e.message, true))));
  $$("[data-goto]", root).forEach((tr) => tr.addEventListener("click", () => $("#sec-" + tr.dataset.goto).scrollIntoView({ behavior: "smooth", block: "start" })));
  $$("[data-more]", root).forEach((b) => b.addEventListener("click", () => { b.closest(".psec").querySelector(".more-rows").classList.toggle("hidden"); b.remove(); }));
  $$("[data-mode-link]", root).forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); show(a.dataset.modeLink); }));
  $$("[data-shortlist]", root).forEach((b) => b.addEventListener("click", async () => {
    const sec = r.plan_sections.find((x) => x.key === b.dataset.shortlist), box = $("#picks-" + sec.key);
    b.disabled = true; b.textContent = "Claude is comparing…";
    box.innerHTML = `<div class="note">Checking factsheets for ${sec.candidates.length} options. This takes 1-3 minutes.</div>`;
    try {
      const { job } = await post("/api/ai/shortlist", { bucket: sec.shortlist_bucket, candidates: sec.candidates });
      pollJob(job, (j) => {
        b.disabled = false; b.innerHTML = `<svg><use href="#i-spark"/></svg>Ask again`;
        if (j.status === "failed") { box.innerHTML = `<div class="note">AI shortlist failed: ${esc(j.error)}</div>`; return; }
        const d = j.result;
        box.innerHTML = `<div class="picks"><div class="xs faint" style="margin-bottom:6px">AI-collected · check before acting</div>${d.picks.map((p, i) => `<div class="pick"><b class="rank">${i + 1}</b><div><div class="nm">${esc(p.name)}</div>
          <div class="xs muted">${isNum(p.expense_ratio_pct) ? "Expense " + fmt(p.expense_ratio_pct, 2) + "% · " : ""}${isNum(p.aum_cr) ? "Size ₹" + fmt(p.aum_cr, 0) + " Cr · " : ""}${isNum(p.tracking_error_pct) ? "Tracking error " + fmt(p.tracking_error_pct, 2) + "% · " : ""}${link(p.source_url)}</div>
          <div class="small">${esc(p.why)}</div></div></div>`).join("") || `<div class="note">No pick returned.</div>`}${d.notes ? `<div class="xs faint">${esc(d.notes)}</div>` : ""}</div>`;
      });
    } catch (er) { b.disabled = false; b.innerHTML = `<svg><use href="#i-spark"/></svg>Pick best with AI`; box.innerHTML = `<div class="note">${esc(er.message)}</div>`; }
  }));
}

// ---------------------------------------------------------------- monitor
let MON_FILTER = "all", MON_CTRL = false;
const AGENT_SHORT = { coverage: "Research desk", market: "Market", news: "News", results: "Results", annual_report: "Annual reports", funds: "Funds", fundamentals: "Fundamentals", thesis: "Thesis", chief: "Brief" };
function agentSummary(a) {
  const s = a.summary;
  if (a.status === "failed") return `<span class="down">${esc(a.error || "failed")}</span>`;
  if (!s) return `<span class="faint">No run yet</span>`;
  if (s.skipped) return `<span class="faint">${esc(s.skipped)}</span>`;
  const m = {
    market: () => `${s.fetched_sessions} new session(s)${s.analysis ? ` · ${s.analysis.changes} change(s) in your analysis` : ""}`,
    news: () => `${s.new} new item(s) of ${s.items} checked`, annual_report: () => `${s.new} new review(s)`, funds: () => `${s.new} new fund check(s)`,
    results: () => (s.new_quarters || []).length ? `New quarter: ${s.new_quarters.join(", ")}` : `${s.items} checked · nothing new`,
    fundamentals: () => (s.researched || []).length ? `Researched ${s.researched.join(", ")}` : "Nothing stale",
    chief: () => esc(s.headline || ""),
    thesis: () => `${s.checked} journal pick(s) checked` + ((s.changed || []).length ? ` · status changed: ${s.changed.join(", ")}` : " · no change"),
    coverage: () => (s.researched || []).length ? `Researched ${s.researched.join(", ")} · ${s.remaining} to go` : `${s.remaining} companies to go`,
  }[a.key];
  return esc(m ? m() : JSON.stringify(s).slice(0, 80));
}
async function loadMonitor() {
  let m, feed;
  try {
    [m, feed] = await Promise.all([api("/api/monitor"), api("/api/monitor/insights?limit=150" + (MON_FILTER !== "all" && MON_FILTER !== "alerts" ? "&agent=" + MON_FILTER : ""))]);
  } catch (e) { $("#mon-top").innerHTML = `<div class="note">${esc(e.message)}</div>`; return; }
  const st = m.settings, pf = m.portfolio;
  if (!MON_CTRL) {
    MON_CTRL = true;
    $("#mon-controls").innerHTML = `<label class="field" style="margin:0"><select id="mon-cov" aria-label="Research desk companies per day" title="Nifty 500 research desk: companies researched per day (uses your Claude plan)">${[0, 5, 10, 20].map((n) => `<option value="${n}">${n ? `Research ${n} companies/day` : "Research desk off"}</option>`).join("")}</select></label>
      <label class="field" style="margin:0"><select id="mon-lang" aria-label="Brief language">${["English", "Hindi", "Hinglish"].map((l) => `<option>${l}</option>`).join("")}</select></label>
      <label class="switch"><input type="checkbox" id="mon-on"><span class="slider"></span><span id="mon-on-l">Monitoring off</span></label>`;
    $("#mon-on").addEventListener("change", async (e) => { await post("/api/monitor/settings", { enabled: e.target.checked }); toast(e.target.checked ? "Monitoring on: agents run on their schedule while the app is open" : "Monitoring paused"); loadMonitor(); });
    $("#mon-cov").addEventListener("change", async (e) => { await post("/api/monitor/settings", { coverage_per_day: +e.target.value }); toast(+e.target.value ? `Research desk will research ${e.target.value} Nifty 500 companies a day while monitoring is on` : "Research desk off"); });
    $("#mon-lang").addEventListener("change", async (e) => { await post("/api/monitor/settings", { language: e.target.value }); toast("The next brief will be in " + e.target.value); });
    $("#mon-filters").addEventListener("click", (e) => { const b = e.target.closest("[data-f]"); if (b) { MON_FILTER = b.dataset.f; loadMonitor(); } });
  }
  if (document.activeElement !== $("#mon-lang")) $("#mon-lang").value = st.language;
  if (document.activeElement !== $("#mon-cov")) $("#mon-cov").value = String([0, 5, 10, 20].includes(st.coverage_per_day) ? st.coverage_per_day : 10);
  $("#mon-on").checked = !!st.enabled; $("#mon-on-l").textContent = st.enabled ? "Monitoring on" : "Monitoring off";

  const b = m.brief, bd = b ? b.data || {} : {};
  const acts = m.report ? m.report.actions.reduce((o, a) => (o[a.classification] = (o[a.classification] || 0) + 1, o), {}) : {};
  $("#mon-top").innerHTML = `
    ${!m.ai.available ? `<div class="callout warn"><div class="ic">!</div><div><h4>Claude Code not found</h4><p>The market watcher still runs. News, results, annual-report, fund and research agents need Claude Code installed and signed in on this computer (no API key).</p></div></div>` : ""}
    ${!pf ? `<div class="callout info"><div class="ic">i</div><div style="flex:1"><h4>No portfolio saved yet</h4><p>Open Portfolio Doctor, analyse your holdings, then click “Save for monitoring”. It is stored encrypted on this computer.</p></div><button class="btn primary" data-mode="doctor" onclick="show('doctor')">Open Portfolio Doctor</button></div>` : `
    <div class="grid g-7-5">
      <div class="card brief"><div class="card-h"><h3>Today's brief</h3><span class="small faint">${b ? timeAgo(b.created) : ""}</span></div><div class="card-b">
        ${b ? `<h2 style="margin:0 0 8px">${esc(b.title)}</h2><p class="muted" style="margin:0 0 12px">${esc(b.body)}</p>
          ${(bd.review_now || []).length ? `<h3 class="sec">Review now</h3>${bd.review_now.map((x) => `<div class="event">${sevTag("alert")}<div><b>${esc(x.symbol)}</b> <span class="small">${esc(x.why)}</span></div></div>`).join("")}` : ""}
          ${(bd.watch || []).length ? `<h3 class="sec">Keep an eye on</h3><ul class="qlist">${bd.watch.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}`
        : `<p class="muted" style="margin:0">No brief yet. The Chief portfolio officer writes one each day from the other agents' findings. <button class="btn sm" id="brief-now">Write it now</button></p>`}
      </div></div>
      <div class="card"><div class="card-h"><h3>Saved portfolio</h3><button class="btn sm danger" id="mon-del">Delete</button></div><div class="card-b">
        <div class="kv" style="margin-top:0"><div><span>Holdings</span><b>${pf.holdings}</b></div><div><span>Saved</span><b>${timeAgo(pf.saved)}</b></div><div><span>Last analysis</span><b>${m.report ? dateIN(m.report.generated_on) : "—"}</b></div></div>
        <div class="row" style="gap:6px;margin-top:10px">${Object.entries(acts).map(([k, v]) => `<span class="pill ${PILL[k] || ""}">${v} · ${esc(k.toLowerCase())}</span>`).join("")}</div>
        <p class="xs faint" style="margin:12px 0 0">${pf.symbols.map(esc).join(" · ")}</p>
        ${m.fundamentals_queue.length ? `<p class="xs muted" style="margin:6px 0 0">Waiting for fundamentals research: ${m.fundamentals_queue.map(esc).join(", ")}</p>` : ""}
      </div></div>
    </div>`}`;
  const bn = $("#brief-now"); if (bn) bn.addEventListener("click", () => runAgent("chief"));
  const del = $("#mon-del"); if (del) del.addEventListener("click", async () => {
    if (!confirmDlg("Delete the saved portfolio and its latest report from this computer? Findings history is kept.")) return;
    await api("/api/monitor/portfolio", { method: "DELETE" }); await post("/api/monitor/settings", { enabled: false }); toast("Saved portfolio deleted"); loadMonitor();
  });
  $("#mon-agents").innerHTML = m.agents.map((a) => `<div class="card agent ${a.status === "running" ? "running" : ""}"><div class="card-b">
    <div class="row" style="justify-content:space-between;flex-wrap:nowrap"><div class="row" style="gap:8px;flex-wrap:nowrap"><span class="adot ${a.status === "running" ? "busy" : a.status === "failed" ? "bad" : a.status === "ok" ? "ok" : ""}"></span><b>${esc(a.title)}</b></div>
      <span class="tag">${a.ai ? "Claude" : "Python"}</span></div>
    <p class="small muted" style="margin:8px 0">${esc(a.job)}</p>
    <div class="small">${agentSummary(a)}</div>
    <div class="row xs faint" style="justify-content:space-between;margin-top:10px"><span>Every ${a.every_hours >= 24 ? Math.round(a.every_hours / 24) + " day" + (a.every_hours >= 48 ? "s" : "") : a.every_hours >= 1 ? a.every_hours + " h" : Math.round(a.every_hours * 60) + " min"} · last ${a.status === "running" ? "running now" : timeAgo(a.last_run)}${st.enabled && a.next_due ? " · next " + timeAgo(a.next_due) : ""}</span>
      <button class="btn sm" data-run="${esc(a.key)}" ${a.status === "running" || !a.available || (!pf && a.needs_portfolio && a.key !== "market") ? "disabled" : ""}>${a.status === "running" ? "Running…" : "Run now"}</button></div>
  </div></div>`).join("");
  $$("[data-run]").forEach((b) => b.addEventListener("click", () => runAgent(b.dataset.run)));
  const items = MON_FILTER === "alerts" ? feed.filter((i) => i.severity !== "info") : feed;
  $("#mon-filters").innerHTML = [["all", "All"], ["alerts", "Alerts & watch"], ...Object.entries(AGENT_SHORT)].map(([k, l]) => `<button class="chipbtn ${MON_FILTER === k ? "on" : ""}" data-f="${k}">${l}</button>`).join("");
  $("#mon-feed").innerHTML = items.length ? items.map((i) => `<div class="feed-i">${sevTag(i.severity)}<div style="flex:1;min-width:0">
      <div><b>${esc(i.symbol || "")}</b>${i.symbol ? " · " : ""}${esc(i.title)}</div>${i.body ? `<div class="small muted">${esc(i.body)}</div>` : ""}
      <div class="xs faint">${esc(AGENT_SHORT[i.agent] || i.agent)} · ${timeAgo(i.created)} ${i.url ? "· " + link(i.url) : ""}${i.agent !== "market" ? " · AI-collected, check the source" : ""}</div></div></div>`).join("")
    : `<div class="empty">No findings yet. ${pf ? "Run an agent or turn monitoring on." : ""}</div>`;
  refreshAlerts(feed);
}
async function runAgent(key) {
  try {
    const r = await post(`/api/monitor/agents/${key}/run`, {});
    toast(r.started ? `${AGENT_SHORT[key]} agent started${key === "market" ? "" : " · Claude agents take 1-5 minutes"}` : r.reason, !r.started);
    loadMonitor();
  } catch (e) { toast(e.message, true); }
}
async function refreshAlerts(feed) {
  const since = Date.now() / 1000 - 3 * 86400;
  const rows = feed || await api(`/api/monitor/insights?since=${since}&limit=200`).catch(() => []);
  const n = rows.filter((i) => i.created >= since && i.severity === "alert").length;
  $("#nav-alerts").textContent = n; $("#nav-alerts").classList.toggle("hidden", !n);
}

// ---------------------------------------------------------------- AI research
let R_TIMER = null;
async function startResearch(syms) {
  const r = await post("/api/ai/research", { symbols: syms });
  toast(`Researching ${r.jobs.map((j) => j.symbol).join(", ")} · ${r.note}`);
  return r;
}
$("#btn-research").addEventListener("click", (e) => {
  const syms = $("#r-syms").value.split(/[,\s]+/).map((x) => x.trim().toUpperCase()).filter(Boolean);
  if (!syms.length) return toast("Enter at least one NSE symbol.", true);
  busy(e.currentTarget, "Starting…", async () => { await startResearch(syms); $("#r-syms").value = ""; loadResearch(); }).catch((er) => toast(er.message, true));
});
async function loadResearch() {
  clearTimeout(R_TIMER);
  const [st, files] = await Promise.all([api("/api/ai/status").catch(() => null), api("/api/ai/fundamentals").catch(() => [])]);
  if (st) {
    $("#r-ai-note").textContent = st.available ? `${st.how} Each company takes 1-3 minutes and counts toward your Claude plan limits. Results are marked “AI-collected” until you check them.` : "Claude Code was not found on this computer, so AI research is off. Install Claude Code and sign in with your Claude account.";
    $("#btn-research").disabled = !st.available;
    const jobs = st.jobs.filter((j) => j.kind === "research");
    $("#r-jobs").innerHTML = jobs.length ? `<div class="tbl-wrap" style="border-top:1px solid var(--line)"><table class="t"><thead><tr><th>Task</th><th>Status</th><th>Result</th></tr></thead><tbody>${jobs.map((j) => `<tr><td>${esc(j.label)}</td><td>${j.status === "running" || j.status === "queued" ? `<span class="adot busy"></span> ${esc(j.status)}` : j.status === "done" ? (j.result && j.result.saved ? '<span class="pill hold plain">saved</span>' : '<span class="pill trim plain">not saved</span>') : '<span class="pill exit plain">failed</span>'}</td>
      <td class="small" style="white-space:normal">${j.result ? (j.result.saved ? `${j.result.years} years · ${j.result.sources} sources${j.result.issues.length ? " · " + esc(j.result.issues.join("; ")) : ""}` : esc((j.result.issues || []).join("; ") || j.result.notes || "")) : esc(j.error || "")}</td></tr>`).join("")}</tbody></table></div>` : "";
    if (jobs.some((j) => j.status === "running" || j.status === "queued") && !$("#research").classList.contains("hidden")) R_TIMER = setTimeout(loadResearch, 4000);
  }
  $("#r-files").innerHTML = files.length ? `<div class="tbl-wrap"><table class="t"><thead><tr><th>Company</th><th>Sector</th><th class="num">Years</th><th>Data as of</th><th>Source</th><th>Checked</th></tr></thead><tbody>${files.map((f) => `<tr class="click" data-f="${esc(f.symbol)}"><td><div class="nm">${esc(String(f.name || "").replace(/\s*\(NSE:[^)]*\)\s*$/i, ""))}</div><div class="sy">${esc(f.symbol)}</div></td><td class="small">${esc(f.sector)}</td><td class="num">${f.years}</td><td>${dateIN(f.as_of)}</td>
    <td class="small">${f.is_demo ? '<span class="tag">demo · fictional</span>' : `<span title="${esc(f.source)}">${/^AI research/i.test(f.source || "") ? "AI research, cited" : /screener/i.test(f.source || "") ? "Screener.in export" : esc(f.source)}</span>`}</td><td>${f.is_demo ? "" : f.user_verified ? '<span class="pill hold plain">checked by you</span>' : '<span class="pill watch plain">not checked</span>'}${f.issues.length ? ` <span class="xs" style="color:var(--warn)">${f.issues.length} note(s)</span>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<div class="empty">No company data yet.</div>`;
  $$("#r-files [data-f]").forEach((tr) => tr.addEventListener("click", () => { const f = files.find((x) => x.symbol === tr.dataset.f); f.is_demo ? fundDrawer(f) : stockDrawer(f.symbol, f); }));
}
function fundDrawer(f) {
  const cols = [["revenue", "Revenue"], ["ebit", "EBIT"], ["pat", "Net profit"], ["cfo", "Cash from ops"], ["debt", "Debt"], ["equity", "Equity"]];
  const src = (s) => typeof s === "string" ? (safeUrl(s) ? link(s, s.replace(/^https?:\/\/(www\.)?/, "").slice(0, 60)) : esc(s)) : link(s.url, s.title || s.url) || esc(s.title || "");
  drawer(esc(f.name), `${esc(f.symbol)} · ${esc(f.sector)} · data as of ${dateIN(f.as_of)}`,
    `${f.is_demo ? `<div class="callout warn"><div class="ic">!</div><div><h4>Fictional demo company</h4><p>Used only for tests and the demo portfolio.</p></div></div>` : f.user_verified ? `<div class="callout good"><div class="ic">✓</div><div><h4>You checked these numbers</h4><p>${esc(f.source)}</p></div></div>`
      : `<div class="callout warn"><div class="ic">!</div><div style="flex:1"><h4>AI-collected, not yet checked</h4><p>Compare a few numbers with the annual report or the sources below. Until then, data confidence for this stock is capped at 75.</p></div></div>`}
    <h3>Financials <span class="faint small">(₹ crore, consolidated)</span></h3>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Year</th>${cols.map(([, l]) => `<th class="num">${l}</th>`).join("")}</tr></thead><tbody>${f.annual.map((y) => `<tr><td>${esc(y.fy)}</td>${cols.map(([k]) => `<td class="num">${isNum(y[k]) ? fmt(y[k], 0) : "—"}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
    ${f.issues.length ? `<h3>Checks that flagged something</h3>${f.issues.map((x) => `<div class="note">${esc(x)}</div>`).join("")}` : ""}
    ${f.notes ? `<h3>Caveats from the research</h3><p class="small muted">${esc(f.notes)}</p>` : ""}
    ${f.sources.length ? `<h3>Sources</h3><ul class="qlist small">${f.sources.map((s) => `<li>${src(s)}</li>`).join("")}</ul>` : ""}
    ${!f.is_demo && !f.user_verified ? `<div class="row" style="margin-top:16px"><button class="btn primary" id="f-verify">I checked these numbers</button><button class="btn" id="f-redo">Research again</button></div>` : !f.is_demo ? `<div class="row" style="margin-top:16px"><button class="btn" id="f-redo">Research again</button></div>` : ""}`);
  const v = $("#f-verify"); if (v) v.addEventListener("click", async () => { await post(`/api/ai/fundamentals/${encodeURIComponent(f.symbol)}/verify`, {}); toast("Marked as checked"); closeDrawer(); loadResearch(); });
  const rd = $("#f-redo"); if (rd) rd.addEventListener("click", async () => { try { await startResearch([f.symbol]); closeDrawer(); loadResearch(); } catch (e) { toast(e.message, true); } });
}

// ---------------------------------------------------------------- stocks (Nifty 500)
let ST = null, ST_SORT = { k: "tier", dir: 1 };
const TIER_RANK = { "Nifty 50": 0, "Nifty 100": 1, "Nifty 500": 2 };
const TONE = { good: ["✓", "var(--up)"], ok: ["•", "var(--warn)"], weak: ["!", "var(--down)"], info: ["i", "var(--ink-3)"] };
function statusChip(r) {
  if (r.status === "pending") return `<span class="pill plain">research pending</span>`;
  if (r.status === "demo") return `<span class="tag">demo</span>`;
  const cls = r.verdict === "passes" ? "hold" : r.verdict === "expensive" ? "watch" : "trim";
  return `<span class="pill ${cls} plain" title="${esc(r.label)}">${r.verdict === "passes" ? "passes all checks" : esc(r.verdict)}</span>${r.checked ? ' <span class="xs up">checked</span>' : r.status === "researched" ? ' <span class="xs" style="color:var(--warn)">AI data</span>' : ""}`;
}
async function loadStocks() {
  try { ST = await api("/api/stocks?index=nifty500"); } catch (e) { $("#st-table").innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  if (!ST.count) { $("#st-table").innerHTML = `<div class="empty">The Nifty 500 list has not been downloaded yet. Click Sync now on the Markets page.</div>`; return; }
  const c = ST.coverage;
  $("#st-sub").textContent = `${ST.count} companies · prices as of ${dateIN(ST.as_of)} · scanned after each market sync`;
  $("#st-kpis").innerHTML = [["Companies scanned", ST.count, "price facts for all"], ["Fundamentals collected", c.researched, `${c.pending} still to research`],
    ["Pass all checks", c.passes, "quality, fundamentals, governance, valuation"], ["Checked by you", ST.rows.filter((r) => r.checked).length, "AI data you verified"]]
    .map(([k, v, d]) => `<div class="kpi card"><div class="k">${k}</div><div class="v">${v}</div><div class="d faint">${d}</div></div>`).join("");
  const inds = [...new Set(ST.rows.map((r) => r.industry).filter(Boolean))].sort();
  if ($("#st-ind").options.length <= 1) $("#st-ind").innerHTML = `<option value="">All industries</option>` + inds.map((i) => `<option>${esc(i)}</option>`).join("");
  $("#st-note").textContent = ST.note + " Volatility = typical yearly swing; worst fall = biggest drop from a peak in the year; beta = move versus Nifty 50.";
  renderStocks();
  loadJournal();
}
function renderStocks() {
  if (!ST) return;
  const q = $("#st-q").value.trim().toLowerCase(), tier = $("#st-tier").value, stt = $("#st-status").value, ind = $("#st-ind").value;
  let rows = ST.rows.filter((r) => (!q || r.symbol.toLowerCase().includes(q) || (r.name || "").toLowerCase().includes(q))
    && (!tier || (tier === "Nifty 50" ? r.tier === "Nifty 50" : r.tier !== "Nifty 500"))
    && (!stt || (stt === "passes" ? r.verdict === "passes" : r.status === stt)) && (!ind || r.industry === ind));
  const k = ST_SORT.k, val = (r) => k === "tier" ? TIER_RANK[r.tier] * 1000 + (r.status === "researched" ? 0 : 1) : k === "name" ? r.name : r[k];
  rows.sort((a, b) => { const x = val(a), y = val(b); return (x === null || x === undefined) - (y === null || y === undefined) || (x > y ? 1 : x < y ? -1 : 0) * ST_SORT.dir; });
  const th = (key, label, num) => `<th class="${num ? "num" : ""} sortable" data-k="${key}">${label}${ST_SORT.k === key ? (ST_SORT.dir > 0 ? " ↑" : " ↓") : ""}</th>`;
  $("#st-table").innerHTML = `<table class="t"><thead><tr>${th("name", "Company")}${th("tier", "Index")}<th>Industry</th>${th("close", "Price", 1)}${th("ret_1y", "1 year", 1)}${th("volatility", "Volatility", 1)}${th("max_drawdown", "Worst fall", 1)}${th("beta", "Beta", 1)}${th("adv_cr", "Traded/day", 1)}<th>Research</th></tr></thead><tbody>
    ${rows.slice(0, 300).map((r) => `<tr class="click" data-s="${esc(r.symbol)}"><td><div class="nm">${esc(r.name)}</div><div class="sy">${esc(r.symbol)}</div></td><td class="small">${esc(r.tier)}</td><td class="small" style="white-space:normal;max-width:180px">${esc(r.industry)}</td>
      <td class="num">${isNum(r.close) ? "₹" + fmt(r.close) : "—"}</td><td class="num ${cls(r.ret_1y)}">${pct(r.ret_1y, 0)}</td><td class="num">${pct(r.volatility, 0)}</td><td class="num down">${pct(r.max_drawdown, 0)}</td>
      <td class="num">${isNum(r.beta) ? fmt(r.beta, 1) : "—"}</td><td class="num small">${isNum(r.adv_cr) ? "₹" + fmt(r.adv_cr, 0) + " Cr" : "—"}</td><td>${statusChip(r)}</td></tr>`).join("") || `<tr><td colspan="10" class="empty">No company matches.</td></tr>`}</tbody></table>
    ${rows.length > 300 ? `<div class="card-b xs faint">Showing 300 of ${rows.length}. Narrow the filters to see the rest.</div>` : ""}`;
  $$("#st-table th.sortable").forEach((h) => h.addEventListener("click", () => { ST_SORT = { k: h.dataset.k, dir: ST_SORT.k === h.dataset.k ? -ST_SORT.dir : 1 }; renderStocks(); }));
  $$("#st-table [data-s]").forEach((tr) => tr.addEventListener("click", () => openReport(tr.dataset.s)));
}
["#st-q", "#st-tier", "#st-status", "#st-ind"].forEach((id) => $(id).addEventListener(id === "#st-q" ? "input" : "change", renderStocks));
$("#st-research").addEventListener("click", (e) => {
  if (!ST) return;
  const next = ST.rows.filter((r) => r.status === "pending").sort((a, b) => TIER_RANK[a.tier] - TIER_RANK[b.tier]).slice(0, 10).map((r) => r.symbol);
  if (!next.length) return toast("Every company already has data.");
  busy(e.currentTarget, "Starting…", async () => { await startResearch(next); show("research"); }).catch((er) => toast(er.message, true));
});
// grouped bars: revenue (slot 1) and net profit (slot 2) per year, 2px gap between bars
function finBars(annual) {
  const rows = annual.filter((r) => isNum(r.revenue) || isNum(r.pat));
  if (rows.length < 2) return "";
  const W = 560, H = 170, pad = 28, mx = Math.max(...rows.map((r) => Math.max(r.revenue || 0, r.pat || 0))) || 1;
  const gw = (W - pad) / rows.length, bw = Math.min(26, gw / 2 - 6);
  const bar = (x, v, col, label) => { const h = Math.max(0, (v || 0) / mx) * (H - 24); return isNum(v) ? `<rect x="${x}" y="${H - 18 - h}" width="${bw}" height="${h}" rx="3" fill="var(${col})" data-tip="${label}: ₹${fmt(v, 0)} Cr"/><rect x="${x - 6}" y="0" width="${bw + 12}" height="${H}" fill="transparent" data-tip="${label}: ₹${fmt(v, 0)} Cr"/>` : ""; };
  return `<div class="legend" style="margin:6px 0"><div><i style="background:var(--s1)"></i>Sales</div><div><i style="background:var(--s2)"></i>Net profit</div><span class="xs faint">₹ crore</span></div>
    <svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Sales and net profit by year">
    <line x1="${pad}" x2="${W}" y1="${H - 18}" y2="${H - 18}" stroke="var(--line)"/>
    ${rows.map((r, i) => { const x0 = pad + i * gw + gw / 2 - bw - 1; return bar(x0, r.revenue, "--s1", `${r.fy} sales`) + bar(x0 + bw + 2, r.pat, "--s2", `${r.fy} net profit`) + `<text x="${x0 + bw}" y="${H - 4}" text-anchor="middle" font-size="11" fill="var(--ink-3)">${esc(r.fy)}</text>`; }).join("")}</svg>`;
}
async function stockDrawer(sym, fileInfo) {
  let p;
  try { p = await api("/api/stocks/" + encodeURIComponent(sym)); } catch (e) { return toast(e.message, true); }
  const rs = p.research, pts = (list) => list.map((x) => `<div class="point"><b style="color:${TONE[x.tone][1]}">${TONE[x.tone][0]}</b><div><div class="xs faint">${esc(x.topic)}</div><div class="small">${esc(x.text)}</div></div></div>`).join("");
  const verdictBox = rs.status === "pending" ? `<div class="callout info"><div class="ic">i</div><div><h4>Not researched yet</h4><p>${esc(p.summary)}</p></div></div>`
    : `<div class="callout ${rs.verdict === "passes" ? "good" : "warn"}"><div class="ic">${rs.verdict === "passes" ? "✓" : "!"}</div><div><h4>${esc(rs.label)}</h4><p>${esc(p.summary)}</p></div></div>`;
  drawer(`${esc(p.name)}`, `${esc(p.symbol)} · ${esc(p.tier || "")} · ${esc(p.industry || "")}${p.price ? ` · ₹${fmt(p.price.close)} on ${dateIN(p.price.date)}` : ""}`,
    `${verdictBox}
    ${rs.scores ? `<div class="kv kv4">${[["Business quality", "business_quality"], ["Fundamentals", "fundamental"], ["Governance", "governance"], ["Valuation", "valuation"]].map(([l, k]) => `<div><span>${l}</span><b>${score(rs.scores[k])}<span class="faint" style="font-weight:400">/100</span></b></div>`).join("")}</div>` : ""}
    ${p.fundamental_points.length ? `<h3>The business in plain words</h3>${pts(p.fundamental_points)}` : ""}
    ${(p.deep_points || []).length ? `<h3>Deeper checks</h3>${pts(p.deep_points)}` : ""}
    ${(p.contradictions || []).length ? p.contradictions.map((c) => `<div class="note">${esc(c)}</div>`).join("") : ""}
    ${deepSections(p)}
    ${p.annual.length ? `<h3>Sales and profit by year</h3>${finBars(p.annual)}` : ""}
    ${(p.thesis.drivers || []).length ? `<h3>What drives it</h3><ul class="qlist">${p.thesis.drivers.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${(p.thesis.invalidators || []).length ? `<h3>What would break the case</h3><ul class="qlist">${p.thesis.invalidators.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : ""}
    ${p.price_points.length ? `<h3>The share price</h3>${pts(p.price_points)}` : ""}
    <div class="row" style="margin-top:18px">
      ${!p.is_demo ? `<button class="btn" id="sd-report">Full report</button>` : ""}
      ${rs.status === "researched" && !rs.checked_by_user ? `<button class="btn primary" id="sd-raw">Check numbers &amp; sources</button>` : ""}
      ${!p.is_demo ? `<button class="btn" id="sd-research"><svg><use href="#i-spark"/></svg>${rs.status === "pending" ? "Research with AI" : "Research again"}</button>` : ""}
      ${rs.status === "researched" && p.price ? `<button class="btn" id="sd-journal">Add to pick journal</button>` : ""}
    </div>
    ${!p.is_demo ? `<form id="sd-scr" class="row" style="gap:8px;margin-top:12px"><span class="xs faint">10 years of audited figures:</span><input type="file" id="sd-scr-file" accept=".xlsx" class="small"><button class="btn sm">Import Screener.in Excel</button></form>` : ""}
    <p class="xs faint">Every number above is computed by the app from the company's reported figures and NSE prices. ${rs.status === "researched" && !rs.checked_by_user ? "The figures were collected by AI from public sources and are not yet checked by you." : ""} Not investment advice.</p>`);
  const rpb = $("#sd-report"); if (rpb) rpb.addEventListener("click", () => { closeDrawer(); openReport(p.symbol); });
  const raw = $("#sd-raw"); if (raw) raw.addEventListener("click", async () => { const f = fileInfo || (await api("/api/ai/fundamentals")).find((x) => x.symbol === p.symbol); if (f) fundDrawer(f); });
  const rr = $("#sd-research"); if (rr) rr.addEventListener("click", () => busy(rr, "Starting…", async () => { await startResearch([p.symbol]); closeDrawer(); show("research"); }).catch((e) => toast(e.message, true)));
  const jb = $("#sd-journal"); if (jb) jb.addEventListener("click", () => busy(jb, "Adding…", async () => { await post("/api/journal", { picks: [{ symbol: p.symbol }], source: "Stocks page" }); toast(`${p.symbol} added to the pick journal`); loadJournal(); }).catch((e) => toast(e.message, true)));
  const sf = $("#sd-scr"); if (sf) sf.addEventListener("submit", async (e) => {
    e.preventDefault(); const file = $("#sd-scr-file").files[0]; if (!file) return toast("Choose the Excel file you exported from Screener.in.", true);
    const fd = new FormData(); fd.append("file", file); fd.append("symbol", p.symbol);
    try { const r = await api("/api/fundamentals/import-screener", { method: "POST", body: fd }); toast(`Imported ${r.years} years for ${r.symbol}${r.issues.length ? ` (${r.issues.length} note(s))` : ""}`); stockDrawer(p.symbol); }
    catch (er) { toast(er.message, true); }
  });
}

// deeper checks: forensic, what the price assumes, bear/base/bull, sector scorecard, kill criteria, peers
const TONE_TXT = { good: "up", ok: "", weak: "down", info: "faint" };
function scenarioChart(sc, price) {
  if (!sc || !isNum(sc.weighted)) return "";
  const vals = [sc.bear.value, sc.base.value, sc.bull.value, price].filter(isNum), lo = 0, hi = Math.max(...vals) * 1.08 || 1;
  const W = 560, H = 92, L = 10, R = 10, x = (v) => L + (v / hi) * (W - L - R);
  const dot = (v, lbl, col) => `<g data-tip="${lbl}: ₹${fmt(v, 0)}"><circle cx="${x(v)}" cy="40" r="7" fill="var(${col})" stroke="var(--surface)" stroke-width="2"/><text x="${x(v)}" y="66" text-anchor="middle" font-size="11" fill="var(--ink-2)">${lbl}</text><text x="${x(v)}" y="80" text-anchor="middle" font-size="11" fill="var(--ink-3)">₹${fmt(v, 0)}</text><rect x="${x(v) - 16}" y="20" width="32" height="64" fill="transparent"/></g>`;
  return `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="Bear, base and bull value per share against today's price">
    <line x1="${x(sc.bear.value)}" x2="${x(sc.bull.value)}" y1="40" y2="40" stroke="var(--line)" stroke-width="6" stroke-linecap="round"/>
    ${isNum(price) ? `<g data-tip="Today's price: ₹${fmt(price, 0)}"><line x1="${x(price)}" x2="${x(price)}" y1="14" y2="52" stroke="var(--ink)" stroke-width="2" stroke-dasharray="3 2"/><text x="${x(price)}" y="10" text-anchor="middle" font-size="11" fill="var(--ink)">Price ₹${fmt(price, 0)}</text></g>` : ""}
    ${dot(sc.bear.value, "Bear", "--s2")}${dot(sc.base.value, "Base", "--s1")}${dot(sc.bull.value, "Bull", "--s3")}</svg>`;
}
function killNow(c) {
  const v = c.now; if (!isNum(v)) return "—";
  if (["roce", "op_margin", "cfo_to_pat_3y", "revenue_growth_1y", "roa"].includes(c.key)) return pct(v, 1);
  if (c.key === "debt_equity") return fmt(v, 2) + "x";
  if (c.key === "promoter_drop_1y") return fmt(v, 1) + " pts";
  if (c.key === "forensic_red_flags") return fmt(v, 0);
  return fmt(v, 1) + "%";
}
function deepSections(p) {
  const d = p.deep || {}; if (!d.forensic) return "";
  const fz = d.forensic, ss = d.sector || {}, kc = d.kill_criteria || {}, sc = d.scenarios, rd = d.reverse_dcf || {}, A = d.assumptions || {};
  const toneCell = (t) => `<b class="${TONE_TXT[t] || ""}">${{ good: "✓", ok: "•", weak: "!", info: "i" }[t] || ""}</b>`;
  const models = Object.values(fz.models || {});
  const peerRows = (p.peers || []);
  return `
    <h3>Accounting checks (forensic)</h3>
    ${fz.checks.length || models.length ? `<div class="tbl-wrap"><table class="t"><tbody>${fz.checks.map((c) => `<tr><td style="width:24px">${toneCell(c.tone)}</td><td class="small"><b>${esc(c.name)}</b><div class="muted">${esc(c.text)}</div></td></tr>`).join("")}
      ${models.map((m) => `<tr><td>${toneCell(m.zone === "safe" || m.zone === "low" || (m.score !== undefined && m.score >= 7) ? "good" : m.zone === "distress" || m.zone === "high" || (m.score !== undefined && m.score <= 3) ? "weak" : "ok")}</td><td class="small">${esc(m.text)}</td></tr>`).join("")}</tbody></table></div>` : ""}
    <p class="xs faint">${esc(fz.note)}${fz.missing && fz.missing.length ? ` Missing: ${esc(fz.missing.join(", "))}. Import a Screener.in Excel file below to fill them.` : ""}</p>
    <h3>Valuation: what the price assumes</h3>
    ${rd.text ? `<p class="small">${esc(rd.text)}</p>` : `<p class="small muted">Needs a validated NSE price.</p>`}
    ${sc ? `${scenarioChart(sc, p.price && p.price.close)}
      <div class="tbl-wrap"><table class="t"><thead><tr><th>Case</th><th class="num">Value / share</th><th>Assumption</th></tr></thead><tbody>
      ${["bear", "base", "bull"].map((k) => `<tr><td class="small"><b>${k[0].toUpperCase() + k.slice(1)}</b></td><td class="num">₹${fmt(sc[k].value, 0)}</td><td class="small muted" style="white-space:normal">${esc(sc[k].assumption)}</td></tr>`).join("")}
      <tr><td class="small"><b>Weighted</b></td><td class="num"><b>₹${fmt(sc.weighted, 0)}</b></td><td class="small muted">${esc(sc.weights)}${isNum(sc.upside) ? ` · ${spct(sc.upside * 100, 0)} vs today` : ""}</td></tr></tbody></table></div>
      <p class="xs faint">${esc(sc.basis || "")}. Tax ${pct(A.tax, 0)}, cost of capital ${pct(A.cost_of_capital, 0)} (lenders: cost of equity ${pct(A.cost_of_equity_lender, 0)}), growth after year ${A.years} ${pct(A.terminal_growth, 0)}. A cash-flow value is a range, not a target price.</p>` : ""}
    ${ss.items && ss.items.length ? `<h3>Against its sector · ${esc(ss.title)}${isNum(ss.score) ? ` <span class="faint small">${score(ss.score)}/100</span>` : ""}</h3>
      <div class="tbl-wrap"><table class="t"><thead><tr><th>Measure</th><th class="num">Value</th><th class="num">Score</th><th>Norm</th></tr></thead><tbody>
      ${ss.items.map((i) => `<tr><td class="small">${esc(i.label)}</td><td class="num">${!isNum(i.value) ? "—" : i.unit === "%" && Math.abs(i.value) < 2 && !ss.kpis_missing.includes(i.label) && /vs sector|Return on|Gross|Net interest|Capital/.test(i.label) ? pct(i.value, 1) : i.unit === "x" ? fmt(i.value, 2) + "x" : i.unit && i.unit.startsWith("%") ? fmt(i.value, 1) + "%" : i.unit === "Rs" ? "₹" + fmt(i.value, 0) : fmt(i.value, 1)}</td><td class="num">${score(i.score)}</td><td class="small muted" style="white-space:normal">${esc(i.text)}</td></tr>`).join("")}</tbody></table></div>
      ${ss.kpis_missing && ss.kpis_missing.length ? `<p class="xs faint">Sector numbers not on file yet: ${esc(ss.kpis_missing.join(", "))}. "Research again" asks for them.</p>` : ""}` : ""}
    ${kc.criteria && kc.criteria.length ? `<h3>Kill criteria · what would break the case</h3>
      <div class="tbl-wrap"><table class="t"><thead><tr><th>Condition</th><th class="num">Now</th><th>Status</th></tr></thead><tbody>
      ${kc.criteria.map((c) => `<tr><td class="small">${esc(c.text)}</td><td class="num">${killNow(c)}</td><td>${c.status === "ok" ? '<span class="pill hold plain">holds</span>' : c.status === "breached" ? '<span class="pill trim plain">breached</span>' : '<span class="xs faint">no data</span>'}</td></tr>`).join("")}</tbody></table></div>
      <p class="xs faint">Fixed from today's numbers. When you add the stock to the pick journal they are frozen, and the thesis checker re-tests them after every data refresh.</p>` : ""}
    ${peerRows.length > 1 ? `<h3>Researched peers in ${esc(p.industry)}</h3><div class="tbl-wrap"><table class="t"><thead><tr><th>Company</th><th class="num">ROCE</th><th class="num">ROE</th><th class="num">Sales growth</th><th class="num">Margin</th><th class="num">Debt/equity</th></tr></thead><tbody>
      ${peerRows.map((r) => `<tr${r.self ? ' style="font-weight:600"' : ""}><td class="small">${esc(r.name)}</td><td class="num">${pct(r.roce, 0)}</td><td class="num">${pct(r.roe, 0)}</td><td class="num">${pct(r.revenue_cagr, 0)}</td><td class="num">${pct(r.op_margin, 0)}</td><td class="num">${fmt(r.debt_equity, 2)}</td></tr>`).join("")}</tbody></table></div>` : ""}`;
}

// ---------------------------------------------------------------- pick journal (Stocks page)
async function loadJournal() {
  const box = $("#st-journal"); if (!box) return;
  let j; try { j = await api("/api/journal"); } catch (e) { box.innerHTML = `<div class="card-b"><div class="note">${esc(e.message)}</div></div>`; return; }
  const s = j.summary;
  box.innerHTML = `<div class="card-h"><div><h2>Pick journal</h2><div class="xs faint">Every idea recorded with the facts of that day, then tracked against Nifty 50. ${esc(s.note)}</div></div>
      <div class="row" style="gap:20px;flex-wrap:nowrap;flex-shrink:0"><div class="kpi-mini"><span class="xs faint">Ideas</span><b>${s.entries}</b></div><div class="kpi-mini"><span class="xs faint">Hit rate</span><b>${isNum(s.hit_rate) ? pct(s.hit_rate, 0) : "—"}</b></div><div class="kpi-mini"><span class="xs faint">Avg vs Nifty</span><b class="${cls(s.avg_excess)}">${isNum(s.avg_excess) ? spct(s.avg_excess * 100, 1) : "—"}</b></div></div></div>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Company</th><th>Added</th><th class="num">Price then</th><th class="num">Now</th><th class="num">Return</th><th class="num">Nifty 50</th><th class="num">Difference</th><th>Thesis</th><th></th></tr></thead><tbody>
    ${j.entries.map((e) => `<tr><td><div class="nm">${esc(e.name)}</div><div class="sy">${esc(e.symbol)} · ${esc(e.source || "")}${e.strategy ? " · " + esc(e.strategy) : ""}${e.closed ? " · closed" : ""}</div></td><td class="small">${dateIN(e.added)}</td>
      <td class="num">₹${fmt(e.price)}</td><td class="num">${isNum(e.now) ? "₹" + fmt(e.now) : "—"}</td><td class="num ${cls(e.return)}">${isNum(e.return) ? spct(e.return * 100, 1) : "—"}</td><td class="num ${cls(e.nifty_return)}">${isNum(e.nifty_return) ? spct(e.nifty_return * 100, 1) : "—"}</td>
      <td class="num ${cls(e.excess)}">${isNum(e.excess) ? spct(e.excess * 100, 1) : "—"}</td>
      <td>${e.thesis.status === "intact" ? '<span class="pill hold plain">intact</span>' : e.thesis.status === "weakening" ? '<span class="pill watch plain">weakening</span>' : e.thesis.status === "broken" ? '<span class="pill trim plain">broken</span>' : '<span class="xs faint">no data</span>'}${e.flags.length ? `<div class="xs down">${esc(e.flags.join("; "))}</div>` : ""}</td>
      <td class="num" style="white-space:nowrap">${e.closed ? "" : `<button class="btn sm" data-jclose="${esc(e.id)}" title="Record that you exited this idea at today's close">Close</button>`} <button class="btn sm icon" data-jdel="${esc(e.id)}" title="Delete">✕</button></td></tr>`).join("") || `<tr><td colspan="9" class="empty">No ideas recorded yet. Open a researched company and click "Add to pick journal", or add Build's picks.</td></tr>`}</tbody></table></div>`;
  $$("[data-jclose]", box).forEach((b) => b.addEventListener("click", async () => { await post(`/api/journal/${b.dataset.jclose}/close`, {}); loadJournal(); }));
  $$("[data-jdel]", box).forEach((b) => b.addEventListener("click", async () => { if (!confirmDlg("Delete this journal entry?")) return; await api("/api/journal/" + b.dataset.jdel, { method: "DELETE" }); loadJournal(); }));
}

// ---------------------------------------------------------------- backtest chart (lines indexed to 100)
const BT_COL = ["--s1", "--s2", "--s3", "--s4"];
function backtestCard(b, title) {
  if (!b || !b.available) return b ? `<div class="card"><div class="card-h"><h3>${title}</h3></div><div class="card-b"><div class="note">${esc(b.reason || "Not available")}</div></div></div>` : "";
  const names = Object.keys(b.series), W = 720, H = 220, L = 40, B = 22;
  const all = names.flatMap((n) => b.series[n]), lo = Math.min(...all), hi = Math.max(...all), span = hi - lo || 1;
  const n = b.dates.length, x = (i) => L + (i / (n - 1)) * (W - L - 8), y = (v) => 8 + (1 - (v - lo) / span) * (H - B - 16);
  const col = (k, i) => k.startsWith("Nifty 50") ? "var(--ink-3)" : `var(${BT_COL[i % 4]})`;
  const ticks = [lo, (lo + hi) / 2, hi].map((v) => `<line x1="${L}" x2="${W - 8}" y1="${y(v)}" y2="${y(v)}" stroke="var(--grid)"/><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="var(--ink-3)">${v.toFixed(0)}</text>`).join("");
  const lines = names.map((k, i) => `<path d="${b.series[k].map((v, j) => (j ? "L" : "M") + x(j).toFixed(1) + " " + y(v).toFixed(1)).join(" ")}" fill="none" stroke="${col(k, i)}" stroke-width="2" ${k.startsWith("Nifty 50") ? 'stroke-dasharray="4 3"' : ""} vector-effect="non-scaling-stroke"/>`).join("");
  const id = "bt" + Math.random().toString(36).slice(2, 8);
  setTimeout(() => {
    const svg = document.getElementById(id); if (!svg) return;
    const tip = $("#tip"), cross = svg.querySelector(".cross");
    svg.addEventListener("mousemove", (e) => {
      const r = svg.getBoundingClientRect(), px = (e.clientX - r.left) / r.width * W, j = Math.max(0, Math.min(n - 1, Math.round((px - L) / (W - L - 8) * (n - 1))));
      cross.setAttribute("x1", x(j)); cross.setAttribute("x2", x(j)); cross.style.display = "";
      tip.innerHTML = `<b>${dateIN(b.dates[j])}</b><br>` + names.map((k) => `${esc(k)}: ${b.series[k][j].toFixed(1)}`).join("<br>");
      tip.classList.remove("hidden"); tip.style.left = Math.min(e.clientX + 14, innerWidth - tip.offsetWidth - 8) + "px"; tip.style.top = e.clientY + 14 + "px";
    });
    svg.addEventListener("mouseleave", () => { tip.classList.add("hidden"); cross.style.display = "none"; });
  }, 0);
  const m = b.metrics;
  return `<div class="card"><div class="card-h"><h3>${title}</h3><span class="small faint">${dateIN(b.start)} – ${dateIN(b.end)} · ₹100 at the start</span></div><div class="card-b">
    <div class="legend" style="margin-bottom:6px;flex-direction:row;flex-wrap:wrap;gap:8px 18px">${names.map((k, i) => `<div><i style="background:${col(k, i)}"></i>${esc(k)}</div>`).join("")}</div>
    <svg id="${id}" viewBox="0 0 ${W} ${H}" width="100%" height="${H}" role="img" aria-label="${esc(title)}">${ticks}${lines}<line class="cross" y1="4" y2="${H - B}" stroke="var(--ink-3)" style="display:none"/>
      <text x="${L}" y="${H - 4}" font-size="11" fill="var(--ink-3)">${dateIN(b.start)}</text><text x="${W - 8}" y="${H - 4}" text-anchor="end" font-size="11" fill="var(--ink-3)">${dateIN(b.end)}</text></svg>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Portfolio</th><th class="num">Return</th><th class="num">Ups &amp; downs (volatility)</th><th class="num">Worst fall</th></tr></thead><tbody>
      ${names.map((k) => `<tr><td>${esc(k)}</td><td class="num ${cls(m[k].total_return)}">${pct(m[k].total_return)}</td><td class="num">${pct(m[k].volatility)}</td><td class="num down">${pct(m[k].max_drawdown)}</td></tr>`).join("")}</tbody></table></div>
    ${b.rolling && b.rolling.text ? `<p class="small" style="margin:10px 0 4px">${esc(b.rolling.text)}</p>` : ""}
    ${b.notes.map((x) => `<div class="xs faint">${esc(x)}</div>`).join("")}</div></div>`;
}

// ---------------------------------------------------------------- fund portfolio disclosures (Data page)
async function fundsCard() {
  const list = await api("/api/funds").catch(() => []);
  return `<div class="card" style="grid-column:1/-1"><div class="card-h"><h3>Fund portfolios (look-through)</h3>
      <form id="fund-up" class="row" style="gap:8px"><input type="file" id="fund-file" accept=".xlsx,.xlsm,.csv" class="small"><button class="btn sm primary">Import AMC disclosure</button></form></div>
    <div class="card-b small muted" style="padding-bottom:6px">Download your fund's monthly portfolio file from the AMC website (Excel), and import it here. Then Portfolio Doctor sees the stocks inside your funds (overlap with your direct stocks and between funds), and the backtest replays the fund's own basket.</div>
    <div class="tbl-wrap"><table class="t"><thead><tr><th>Fund</th><th>As of</th><th class="num">Stocks mapped</th><th>Mix</th><th></th></tr></thead><tbody>
    ${list.map((f) => `<tr><td><div class="nm">${esc(f.name)}</div><div class="sy">${esc(f.key)}${f.is_demo ? ' · <span class="tag">demo</span>' : ""}</div></td><td>${dateIN(f.as_of)}</td><td class="num">${f.stocks}</td>
      <td class="small">${f.mix ? Object.entries(f.mix).filter(([, v]) => v > 0.001).map(([k, v]) => `${esc(k.replace(/_/g, " "))} ${pct(v, 0)}`).join(" · ") : esc(f.asset_class || "")}</td>
      <td class="num">${f.is_demo ? "" : `<button class="btn sm icon" data-fdel="${esc(f.key)}" title="Delete">✕</button>`}</td></tr>`).join("") || `<tr><td colspan="5" class="empty">No fund portfolios yet.</td></tr>`}</tbody></table></div></div>`;
}
function wireFunds() {
  const f = $("#fund-up"); if (!f) return;
  f.addEventListener("submit", async (e) => {
    e.preventDefault();
    const file = $("#fund-file").files[0]; if (!file) return toast("Choose the AMC Excel file first.", true);
    const fd = new FormData(); fd.append("file", file);
    try { const r = await api("/api/funds/import", { method: "POST", body: fd }); toast(`Imported ${r.imported.map((x) => `${x.name} (${x.stocks} stocks)`).join(", ")}`); loadData(); }
    catch (er) { toast(er.message, true); }
  });
  $$("[data-fdel]").forEach((b) => b.addEventListener("click", async () => { if (!confirmDlg("Delete this fund portfolio file?")) return; await api("/api/funds/" + b.dataset.fdel, { method: "DELETE" }); loadData(); }));
}

// ---------------------------------------------------------------- full research report (plain language)
// Every number and sentence comes from /api/stocks/{symbol}/report, computed in Python. Text from AI research is
// escaped and labelled. Charts: one y-axis each, thin marks, legend + direct labels, hover tooltips.
const RP_TONE = { good: ["✓", "up", "Strong"], ok: ["•", "warnc", "Average"], weak: ["!", "down", "Weak"], info: ["i", "faint", ""], warn: ["!", "warnc", ""], bad: ["!", "down", ""] };
function rpLine(points, series, { h = 220, fy = (v) => fmt(v, 0), base = null } = {}) {
  if (!points || points.length < 2) return "";
  const W = 760, L = 44, R = 150, T = 12, B = 26, vals = points.flatMap((p) => series.map((s) => p[s.key])).filter(isNum);
  let lo = Math.min(...vals), hi = Math.max(...vals); const pad = (hi - lo) * 0.08 || 1; lo -= pad; hi += pad;
  const x = (i) => L + (i / (points.length - 1)) * (W - L - R), y = (v) => T + (1 - (v - lo) / (hi - lo)) * (h - T - B);
  const ticks = [0, 1, 2, 3].map((i) => lo + ((hi - lo) * i) / 3);
  const grid = ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--grid)"/><text x="${L - 6}" y="${y(t) + 4}" text-anchor="end" font-size="11" fill="var(--ink-3)">${esc(fy(t))}</text>`).join("");
  const baseLine = isNum(base) && base > lo && base < hi ? `<line x1="${L}" x2="${W - R}" y1="${y(base)}" y2="${y(base)}" stroke="var(--line-2)" stroke-dasharray="3 3"/>` : "";
  const lines = series.map((s) => {
    const pts = points.map((p, i) => isNum(p[s.key]) ? `${x(i).toFixed(1)},${y(p[s.key]).toFixed(1)}` : null).filter(Boolean).join(" ");
    const last = [...points].reverse().find((p) => isNum(p[s.key])), li = points.lastIndexOf(last);
    return `<polyline points="${pts}" fill="none" stroke="var(${s.color})" stroke-width="2" ${s.dash ? 'stroke-dasharray="5 4"' : ""} stroke-linejoin="round"/>
      ${last ? `<circle cx="${x(li)}" cy="${y(last[s.key])}" r="3.5" fill="var(${s.color})" stroke="var(--surface)" stroke-width="2"/><text x="${x(li) + 8}" y="${y(last[s.key]) + 4}" font-size="11.5" fill="var(--ink-2)">${esc(s.label)} ${esc(fy(last[s.key]))}</text>` : ""}`;
  }).join("");
  const xl = [0, Math.floor((points.length - 1) / 2), points.length - 1].map((i) => `<text x="${x(i)}" y="${h - 6}" text-anchor="${i === 0 ? "start" : i === points.length - 1 ? "end" : "middle"}" font-size="11" fill="var(--ink-3)">${esc(points[i].label)}</text>`).join("");
  const step = (W - L - R) / (points.length - 1);
  const hits = points.map((p, i) => `<rect x="${x(i) - step / 2}" y="${T}" width="${step}" height="${h - T - B}" fill="transparent" data-tip="${esc(p.label + " · " + series.map((s) => s.label + " " + fy(p[s.key])).join(" · "))}"/>`).join("");
  return `<svg viewBox="0 0 ${W} ${h}" width="100%" role="img" aria-label="${esc(series.map((s) => s.label).join(" and "))} over time">${grid}${baseLine}${lines}${xl}${hits}</svg>
    <div class="rp-legend">${series.map((s) => `<span><i style="background:var(${s.color})${s.dash ? ";opacity:.7" : ""}"></i>${esc(s.label)}</span>`).join("")}</div>`;
}
function rpBars(rows, series, { h = 220, fy = (v) => inrShort(v), W = 760 } = {}) {
  rows = rows.filter((r) => series.some((s) => isNum(r[s.key])));
  if (rows.length < 2) return "";
  const L = 80, R = 8, T = 12, B = 26, vals = rows.flatMap((r) => series.map((s) => r[s.key])).filter(isNum);
  const raw = (Math.max(...vals, 0) - Math.min(0, ...vals)) / 3 || 1, mag = 10 ** Math.floor(Math.log10(raw));
  const stp = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((k) => k >= raw);
  const hi = Math.ceil(Math.max(...vals, 0) / stp) * stp || stp, lo = Math.floor(Math.min(0, ...vals) / stp) * stp;
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (h - T - B), gw = (W - L - R) / rows.length, bw = Math.min(28, (gw - 18) / series.length - 2);
  const ticks = []; for (let t = lo; t <= hi + stp / 2; t += stp) ticks.push(t);
  const grid = ticks.map((t) => `<line x1="${L}" x2="${W - R}" y1="${y(t)}" y2="${y(t)}" stroke="var(--grid)"/><text x="${L - 6}" y="${y(t) + 4}" text-anchor="end" font-size="11" fill="var(--ink-3)">${esc(fy(t))}</text>`).join("");
  const bars = rows.map((r, i) => {
    const gx = L + i * gw + (gw - series.length * (bw + 2)) / 2;
    return series.map((s, j) => {
      const v = r[s.key]; if (!isNum(v)) return "";
      const top = Math.min(y(v), y(0)), ht = Math.max(Math.abs(y(v) - y(0)), 1), bx = gx + j * (bw + 2);
      return `<path d="M${bx},${top + ht} V${top + 4} Q${bx},${top} ${bx + 4},${top} H${bx + bw - 4} Q${bx + bw},${top} ${bx + bw},${top + 4} V${top + ht} Z" fill="var(${s.color})" data-tip="${esc(r.fy + " · " + s.label + ": " + fy(v))}"/>`;
    }).join("") + `<text x="${L + i * gw + gw / 2}" y="${h - 6}" text-anchor="middle" font-size="11" fill="var(--ink-3)">${esc(r.fy || "")}</text>`;
  }).join("");
  return `<svg viewBox="0 0 ${W} ${h}" width="100%" role="img" aria-label="${esc(series.map((s) => s.label).join(" and "))} by year">${grid}<line x1="${L}" x2="${W - R}" y1="${y(0)}" y2="${y(0)}" stroke="var(--line-2)"/>${bars}</svg>
    ${series.length > 1 ? `<div class="rp-legend">${series.map((s) => `<span><i style="background:var(${s.color})"></i>${esc(s.label)}</span>`).join("")}</div>` : ""}`;
}
const crShort = (v) => !isNum(v) ? "—" : (v < 0 ? "−₹" : "₹") + (Math.abs(v) >= 100000 ? fmt(Math.abs(v) / 100000, Math.abs(v) % 100000 ? 1 : 0) + " L Cr" : fmt(Math.abs(v), 0) + " Cr");
const rpPts = (list) => list.length ? `<ul class="rp-pts">${list.map((p) => { const t = RP_TONE[p.tone] || RP_TONE.info; return `<li><b class="${t[1]}">${t[0]}</b><div>${p.topic ? `<span class="xs faint">${esc(p.topic)}</span><br>` : ""}${esc(p.text)}</div></li>`; }).join("")}</ul>` : "";
const rpSec = (n, title, lead, body) => body ? `<section class="rp-sec"><div class="rp-num">${n}</div><div class="rp-body"><h2>${esc(title)}</h2>${lead ? `<p class="rp-lead">${esc(lead)}</p>` : ""}${body}</div></section>` : "";

async function openReport(sym) {
  show("report");
  history.replaceState(null, "", "#report/" + encodeURIComponent(sym));
  const root = $("#rp-root");
  root.innerHTML = `<div class="empty">Building the report for ${esc(sym)} from the latest data…</div>`;
  let r; try { r = await api("/api/stocks/" + encodeURIComponent(sym) + "/report"); } catch (e) { root.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const bl = r.bottom_line, bt = RP_TONE[bl.tone] || RP_TONE.info, pr = r.price || {}, v = r.valuation || {}, src = r.sources || {};
  const fin = r.financials || { years: [] }, ys = fin.years || [], pc = r.price_chart || {};
  let n = 0; const nx = () => ++n;
  const dataTag = r.is_demo ? `<span class="tag">fictional demo company</span>` : !r.researched ? `<span class="tag">prices only · not researched</span>` : src.checked ? `<span class="pill hold plain">figures checked by you</span>` : src.ai ? `<span class="pill watch plain">figures collected by AI · not checked by you</span>` : `<span class="tag">${esc(src.method)}</span>`;
  const scoreBars = (r.scorecard || []).map((s) => `<div class="rp-score"><div><b>${esc(s.label)}</b><div class="xs faint">${esc(s.plain)}</div></div>
      <div class="rp-track" data-tip="${esc(s.label)}: ${s.score}/100"><div style="width:${s.score}%;background:var(${s.tone === "good" ? "--up" : s.tone === "ok" ? "--warn" : "--down"})"></div></div>
      <div class="rp-sv"><b>${s.score}</b><span class="${RP_TONE[s.tone][1]}">${RP_TONE[s.tone][0]} ${esc(s.word)}</span></div></div>`).join("");
  const pricePts = (pc.points || []).map((p) => ({ ...p, label: dateIN(p.d) }));
  const sc = v.scenarios;
  const fz = r.forensic, ss = r.sector_view, w = r.watch || {};
  const peers = (r.peers || []).filter((p) => !p.self).length ? r.peers : [];
  root.innerHTML = `
  <div class="rp-bar noprint">
    <button class="btn sm" id="rp-back">← Stocks</button>
    <div class="row" style="gap:8px">
      ${r.researched && !r.is_demo ? `<button class="btn sm" id="rp-detail">Analyst detail</button>` : ""}
      ${!r.is_demo ? `<button class="btn sm" id="rp-research"><svg><use href="#i-spark"/></svg>${r.researched ? "Research again" : "Research with AI"}</button>` : ""}
      ${bl.verdict !== "insufficient" && pr.close && !r.is_demo ? `<button class="btn sm" id="rp-journal">Add to pick journal</button>` : ""}
      <button class="btn sm primary" id="rp-print">Print / save PDF</button></div></div>
  <article class="rp">
    <header class="rp-cover">
      <div class="rp-kicker">Equity research report · in plain language</div>
      <h1>${esc(r.name)}</h1>
      <div class="muted">${esc(r.symbol)} · ${esc(r.tier || "NSE")} · ${esc(r.industry || r.sector || "")}</div>
      <div class="rp-facts">
        <div><span>Share price</span><b class="tnum">${pr.close ? inr(pr.close, 2) : "—"}</b><em>close on ${dateIN(pr.date)}</em></div>
        <div><span>1 year</span><b class="${cls(pr.ret_1y)}">${pct(pr.ret_1y, 0)}</b><em>share price change</em></div>
        <div><span>Report built</span><b>${dateIN(r.generated)}</b><em>rebuilt each time you open it</em></div>
        <div><span>Company figures</span><b>${src.data_as_of ? dateIN(src.data_as_of) : "—"}</b><em>${dataTag}</em></div>
      </div>
      <div class="rp-verdict t-${esc(bl.tone)}"><div class="rp-vicon">${bt[0]}</div><div><div class="xs faint">The bottom line</div><h2>${esc(bl.title)}</h2><p>${esc(bl.text)}</p>
        <p class="xs faint">App verdict: ${esc(bl.label)}${bl.why ? " · " + esc(bl.why) : ""}. This is the result of a published rule set, not a recommendation to buy or sell.</p></div></div>
    </header>

    <section class="rp-sec rp-min"><div class="rp-body"><h2>In one minute</h2>${rpPts(r.one_minute || [])}</div></section>
    ${r.changes && r.changes.since ? `<section class="rp-sec rp-chg"><div class="rp-body"><h2>What changed since ${dateIN(r.changes.since)}</h2>${r.changes.items.length ? `<ul class="rp-pts">${r.changes.items.map((t) => `<li><b class="faint">↻</b><div>${esc(t)}</div></li>`).join("")}</ul>` : `<p class="muted">${esc(r.changes.text)}</p>`}</div></section>` : ""}
    ${scoreBars ? rpSec(nx(), "The scorecard", "Each part of the business scored from 0 to 100 by the app's rules. 70 or more is strong, below 50 is weak.", `<div class="rp-scores">${scoreBars}</div>`) : ""}
    ${rpSec(nx(), "How the share price has done", pc.text || "", (pricePts.length ? `<div class="rp-chart"><div class="rp-ct">₹100 invested a year ago, in the share and in Nifty 50</div>${rpLine(pricePts, [{ key: "stock", label: r.symbol, color: "--s1" }, { key: "nifty", label: "Nifty 50", color: "--ink-3", dash: true }], { base: 100, fy: (x) => "₹" + fmt(x, 0) })}</div>` : "") + rpPts(r.price_points || []))}
    ${ys.length ? rpSec(nx(), "How the business makes money", "Five years of reported figures, in crore rupees (1 crore = 1,00,00,000).", `
      <div class="rp-two"><div class="rp-chart"><div class="rp-ct">Sales (revenue) each year</div>${rpBars(ys, [{ key: "revenue", label: "Sales", color: "--s1" }], { fy: crShort, W: 420, h: 240 })}</div>
      <div class="rp-chart"><div class="rp-ct">${fin.lender ? "Profit each year" : "Profit vs cash actually received"}</div>${rpBars(ys, fin.lender ? [{ key: "pat", label: "Net profit", color: "--s1" }] : [{ key: "pat", label: "Net profit", color: "--s1" }, { key: "cfo", label: "Cash from operations", color: "--s3" }], { fy: crShort, W: 420, h: 240 })}</div></div>
      <div class="rp-chart"><div class="rp-ct">Out of every ₹100 — net profit margin, and return on shareholders' money</div>${rpLine(ys.map((y) => ({ ...y, label: y.fy })), [{ key: "margin", label: "Profit margin", color: "--s1" }, { key: "roe", label: "Return on equity", color: "--s2" }], { h: 200, fy: (x) => pct(x, 0) })}</div>
      ${(fin.notes || []).map((t) => `<p>${esc(t)}</p>`).join("")}${rpPts(r.business_points || [])}`) : ""}
    ${fz ? rpSec(nx(), "Can you trust the accounts?", "Simple checks that look for profit not backed by cash, money stuck with customers or in stock, and signs of stress. A warning is a reason to read the annual report, not proof of wrongdoing.", `
      <div class="rp-gauge"><b>${score(fz.score)}</b><span>/100 clean-accounts score</span></div>
      <ul class="rp-pts">${(fz.checks || []).map((c) => { const t = RP_TONE[c.tone] || RP_TONE.info; return `<li><b class="${t[1]}">${t[0]}</b><div><span class="xs faint">${esc(c.name)}</span><br>${esc(c.text)}</div></li>`; }).join("")}
      ${Object.values(fz.models || {}).map((m) => { const t = RP_TONE[m.tone] || RP_TONE.info; return `<li><b class="${t[1]}">${t[0]}</b><div><span class="xs faint">${esc(m.name)}</span><br>${esc(m.text)}</div></li>`; }).join("")}</ul>
      ${(fz.missing || []).length ? `<p class="xs faint">Not checked because these figures are missing: ${esc(fz.missing.map((k) => ({ cogs: "cost of goods sold", contingent_liabilities: "contingent liabilities", receivables: "money owed by customers", current_assets: "current assets", current_liabilities: "current liabilities", net_fixed_assets: "fixed assets", other_income: "other income" }[k] || k.replace(/_/g, " "))).join(", "))}. A Screener.in import fills these.</p>` : ""}`) : ""}
    ${v.assumes || v.pe_text ? rpSec(nx(), "Is the price fair?", "Two ways of looking at it: what growth the price needs, and what the business could be worth in a bad, a normal and a good future.", `
      ${v.assumes ? `<div class="rp-callout t-${esc(v.assumes_tone === "good" ? "good" : v.assumes_tone === "weak" ? "bad" : "warn")}"><b>What today's price assumes</b><p>${esc(v.assumes)}</p></div>` : ""}
      ${sc ? `<div class="rp-chart"><div class="rp-ct">Value per share in three futures, against today's price</div>${scenarioChart({ ...sc, weighted: v.weighted }, v.price)}</div>
        <table class="t rp-t"><thead><tr><th>Future</th><th class="num">Value / share</th><th>What it assumes</th></tr></thead><tbody>
        ${[["bear", "Bad"], ["base", "Normal"], ["bull", "Good"]].map(([k, l]) => `<tr><td><b>${l}</b></td><td class="num">${inr(sc[k].value)}</td><td class="small">${esc(sc[k].assumption)}</td></tr>`).join("")}</tbody></table>
        <p>${esc(v.weighted_text || "")}</p>` : ""}
      ${v.pe_text ? `<p>${esc(v.pe_text)}</p>` : ""}`) : ""}
    ${ss && (ss.items || []).length ? rpSec(nx(), "Against its own industry", `Judged against what is normal for ${ss.title || "its industry"}: a 20% return on capital is excellent for a power company and ordinary for a consumer brand.`, `
      <table class="t rp-t"><thead><tr><th>Measure</th><th class="num">${esc(r.symbol)}</th><th>What is normal</th><th class="num">Score</th></tr></thead><tbody>
      ${ss.items.map((i) => `<tr><td>${esc(i.label)}</td><td class="num">${i.unit === "x" ? fmt(i.value, 2) + "x" : i.unit === "%" && Math.abs(i.value) < 2 ? pct(i.value, 1) : i.unit && i.unit.startsWith("%") ? fmt(i.value, 1) + "%" : fmt(i.value, 1)}</td><td class="small muted">${esc(i.text)}</td><td class="num"><b class="${i.score >= 70 ? "up" : i.score >= 50 ? "warnc" : "down"}">${score(i.score)}</b></td></tr>`).join("")}</tbody></table>
      ${peers.length ? `<div class="rp-ct" style="margin-top:16px">Other companies in the same industry (researched in this app)</div><table class="t rp-t"><thead><tr><th>Company</th><th class="num">Return on capital</th><th class="num">Margin</th><th class="num">Sales growth</th></tr></thead><tbody>${peers.map((p) => `<tr${p.self ? ' class="rp-self"' : ""}><td>${esc(p.name)}${p.self ? " (this company)" : ""}</td><td class="num">${pct(p.roce ?? p.roe, 0)}</td><td class="num">${pct(p.op_margin, 0)}</td><td class="num">${pct(p.revenue_cagr, 0)}</td></tr>`).join("")}</tbody></table>` : ""}`) : ""}
    ${(r.strengths || []).length || (r.risks || []).length ? rpSec(nx(), "Reasons to like it, and what could go wrong", "", `<div class="rp-two">
      <div><h3 class="up">Reasons to like it</h3><ul class="rp-list">${(r.strengths || []).map((s) => `<li>${esc(s.text)}${s.source === "ai" ? ' <span class="tag">from AI research</span>' : ""}</li>`).join("") || "<li class='faint'>None found.</li>"}</ul></div>
      <div><h3 class="down">What could go wrong</h3><ul class="rp-list">${(r.risks || []).map((s) => `<li>${esc(s.text)}${s.source === "ai" ? ' <span class="tag">from AI research</span>' : ""}</li>`).join("") || "<li class='faint'>None found.</li>"}</ul></div></div>`) : ""}
    ${(w.items || []).length ? rpSec(nx(), "What would change the view", "Measurable conditions fixed from today's numbers. If two or more break, the case for the company no longer holds. The app re-checks them daily for picks in your journal.", `
      <p><b>${esc(w.plain)}</b></p><table class="t rp-t"><thead><tr><th>Condition</th><th class="num">Today</th><th>Status</th></tr></thead><tbody>
      ${w.items.map((c) => `<tr><td>${esc(c.text)}</td><td class="num">${killNow(c)}</td><td>${c.status === "breached" ? '<span class="pill exit plain">breached</span>' : c.status === "holds" ? '<span class="pill hold plain">holds</span>' : '<span class="faint small">no data</span>'}</td></tr>`).join("")}</tbody></table>`) : ""}
    ${rpSec(nx(), "Words used in this report", "", `<dl class="rp-gloss">${(r.glossary || []).map((g) => `<div><dt>${esc(g.term)}</dt><dd>${esc(g.text)}</dd></div>`).join("")}</dl>`)}
    ${rpSec(nx(), "Where the numbers come from", "", `
      <p class="small">Prices: NSE end-of-day files (Bhavcopy) and NSE index closes. Company figures: ${esc(src.method || "—")}${src.retrieved ? `, collected ${dateIN(src.retrieved)}` : ""}. ${src.ai && !src.checked ? "AI can misread figures: compare a few with the annual report, then mark them as checked on the AI research page." : ""}</p>
      ${(src.items || []).length ? `<ul class="rp-src">${src.items.map((s) => `<li>${safeUrl(s.url) ? link(s.url, s.name || s.url) : esc(s.name || "")}</li>`).join("")}</ul>` : ""}
      ${(src.issues || []).length ? `<p class="xs faint">Validation notes: ${esc(src.issues.join(" · "))}</p>` : ""}
      <p class="xs faint">${esc(r.updates)} Every number is computed by Python from the data on this computer; Claude does not write or change this report. Valuation uses a 12% cost of capital, 25% tax and 5% long-run growth.</p>`)}
    <footer class="rp-disc"><b>Not investment advice.</b> Portfolio Intelligence AI is not a SEBI-registered investment adviser or research analyst. This report applies a published rule set to the data on your computer. It does not know your full financial situation. Investments in securities are subject to market risks; you can lose money. Talk to a SEBI-registered adviser before acting.</footer>
  </article>`;
  $("#rp-back").addEventListener("click", () => show("stocks"));
  $("#rp-print").addEventListener("click", () => window.print());
  const d = $("#rp-detail"); if (d) d.addEventListener("click", () => stockDrawer(r.symbol));
  const rr = $("#rp-research"); if (rr) rr.addEventListener("click", () => busy(rr, "Starting…", async () => {
    const res = await startResearch([r.symbol]); const job = (res.jobs || [])[0];
    rr.disabled = true; rr.textContent = "Researching… (1–3 min)";
    if (job && job.job) pollJob(job.job, () => { if (reportHash() === r.symbol) { toast(`New data for ${r.symbol}: report rebuilt.`); openReport(r.symbol); } });
  }).catch((e) => toast(e.message, true)));
  const jb = $("#rp-journal"); if (jb) jb.addEventListener("click", () => busy(jb, "Adding…", async () => { await post("/api/journal", { picks: [{ symbol: r.symbol }], source: "Research report" }); toast(`${r.symbol} added to the pick journal`); }).catch((e) => toast(e.message, true)));
}

// ---------------------------------------------------------------- boot
refreshStatus();
loadTicker();
refreshAlerts();
$("#btn-ask").addEventListener("click", () => askDrawer());
setInterval(() => { refreshStatus(); loadTicker(); }, 5 * 60 * 1000);
const MODES = ["markets", "doctor", "build", "stocks", "monitor", "research", "data"];
const reportHash = () => { const m = /^#report\/([A-Za-z0-9&%\-]{1,40})$/.exec(location.hash || ""); return m ? decodeURIComponent(m[1]).toUpperCase() : null; };
const fromHash = () => { const m = (location.hash || "").slice(1).replace(/[^a-z]/g, ""); return MODES.includes(m) ? m : "markets"; };
window.addEventListener("hashchange", () => { const rs = reportHash(); if (rs) return openReport(rs); const m = fromHash(); if ($("#" + m).classList.contains("hidden")) show(m); });
if (reportHash()) openReport(reportHash()); else show(fromHash());
