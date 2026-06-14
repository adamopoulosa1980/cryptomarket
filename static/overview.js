// Overview page: combined valuation of ALL users + a normalized equity-curve
// chart with markers at every BUY/SELL over time. Pure SVG, no chart libs.
const CUR = window.CURRENCY;
const $ = (s, r = document) => r.querySelector(s);
const SVG_NS = "http://www.w3.org/2000/svg";

// ---- header user-switch + "Portfolio →" link (shared with the market page) --
const userSel = $("#user-select");
const STORE_KEY = "cm_user";
function syncPortfolioLink() {
  const a = $("#go-portfolio");
  if (a && userSel) a.href = "/portfolio/" + encodeURIComponent(userSel.value);
}
if (userSel) {
  const saved = localStorage.getItem(STORE_KEY);
  if (saved && [...userSel.options].some(o => o.value === saved)) userSel.value = saved;
  userSel.addEventListener("change", () => {
    localStorage.setItem(STORE_KEY, userSel.value);
    syncPortfolioLink();
  });
}
syncPortfolioLink();

const PALETTE = [
  "#5b8cff", "#16c784", "#f0a830", "#ea3943", "#b15bff",
  "#19c2c2", "#ff8a5b", "#7bd35b", "#ff5bb0", "#9aa6c0",
];

const fmtMoney = (n, dp = 2) =>
  n == null ? "—" : Number(n).toLocaleString("el-GR",
    { minimumFractionDigits: dp, maximumFractionDigits: dp });
const signed = (n) => (n >= 0 ? "+" : "") + fmtMoney(n);
const cls = (n) => (n > 0 ? "up" : n < 0 ? "down" : "flat");
const fmtDate = (iso) => new Date(iso).toLocaleDateString("el-GR",
  { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const esc = (s) => String(s).replace(/[&<>"]/g,
  c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const PAD = { l: 46, r: 16, t: 14, b: 28 };
let LAST = null;  // cache last payload for resize redraws
let selectedUsers = null;         // Set of usernames shown on the chart (null until first render)
let colorOf = {};                 // stable username -> colour (independent of filter/sort)
const SEL_KEY = "cm_overview_users";

// Stable colours: assign by sorted username so a user keeps its colour regardless
// of value-sort order or which users are filtered out.
function buildColors(users) {
  const names = [...users].map(u => u.username).sort();
  colorOf = {};
  names.forEach((n, i) => { colorOf[n] = PALETTE[i % PALETTE.length]; });
}
function initSelection(users) {
  const all = users.map(u => u.username);
  if (selectedUsers) {  // drop users no longer present, keep the rest
    selectedUsers = new Set([...selectedUsers].filter(n => all.includes(n)));
    return;
  }
  try {
    const saved = JSON.parse(localStorage.getItem(SEL_KEY) || "null");
    if (Array.isArray(saved)) { selectedUsers = new Set(saved.filter(n => all.includes(n))); return; }
  } catch (e) { /* ignore */ }
  selectedUsers = new Set(all);  // default: everyone
}
function saveSelection() {
  try { localStorage.setItem(SEL_KEY, JSON.stringify([...selectedUsers])); } catch (e) { /* ignore */ }
}

const el = (tag, attrs = {}) => {
  const n = document.createElementNS(SVG_NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  return n;
};

async function load() {
  try {
    const r = await fetch("/api/overview");
    if (!r.ok) throw new Error("http " + r.status);
    LAST = await r.json();
    render(LAST);
    $("#footer-status").textContent = "";
  } catch (e) {
    $("#footer-status").textContent = "σφάλμα δικτύου";
  }
}

function render(data) {
  $("#kpi-value").textContent = fmtMoney(data.combined_value) + " " + CUR;
  $("#kpi-invested").textContent = fmtMoney(data.combined_invested) + " " + CUR;

  // Lifetime P/L vs deposited capital (realized + unrealized) — the honest,
  // baseline-independent top-line. NOT the rolling-window curve return.
  const ret = $("#kpi-return");
  const lifePct = data.combined_starting_capital > 0
    ? data.combined_lifetime_pnl / data.combined_starting_capital * 100 : 0;
  ret.textContent = `${signed(data.combined_lifetime_pnl)} (${lifePct.toFixed(2)}%)`;
  ret.className = "kpi-val " + cls(data.combined_lifetime_pnl);

  // Realized P&L from closed round-trips (includes fees + spread paid).
  const rz = $("#kpi-realized");
  rz.textContent = `${signed(data.combined_realized)} ${CUR}`;
  rz.className = "kpi-val " + cls(data.combined_realized);

  // Unrealized P&L on currently-open holdings only.
  const pnl = $("#kpi-pnl");
  pnl.textContent = `${signed(data.combined_pnl)} (${data.combined_pnl_pct.toFixed(2)}%)`;
  pnl.className = "kpi-val " + cls(data.combined_pnl);
  $("#kpi-users").textContent = data.users.length;
  $("#ov-updated").textContent = data.priced_at
    ? "Τιμές: " + fmtDate(data.priced_at) : "—";
  $("#ov-stale").hidden = !data.stale;

  buildColors(data.users);
  initSelection(data.users);
  renderRank(data);
  renderChart(data);
}

function renderRank(data) {
  const body = $("#rank-body");
  if (!data.users.length) {
    body.innerHTML = `<tr><td colspan="5" class="center muted">Κανένας χρήστης</td></tr>`;
    return;
  }
  body.innerHTML = data.users.map((u, i) => `<tr>
    <td><span class="legend-dot" style="background:${PALETTE[i % PALETTE.length]}"></span>
        <strong>${u.username}</strong></td>
    <td class="num">${fmtMoney(u.start_value)} ${CUR}</td>
    <td class="num">${fmtMoney(u.current_value)} ${CUR}</td>
    <td class="num ${cls(u.total_return)}">${signed(u.total_return)} (${u.total_return_pct.toFixed(2)}%)</td>
    <td class="actions-col"><a class="btn btn-sm" href="/portfolio/${encodeURIComponent(u.username)}">Portfolio →</a></td>
  </tr>`).join("");
}

function renderChart(data) {
  const svg = $("#chart");
  svg.innerHTML = "";
  const sel = selectedUsers || new Set(data.users.map(u => u.username));
  const series = data.users.filter(u => u.points && u.points.length && sel.has(u.username));
  const W = Math.max(320, $("#chart-wrap").clientWidth);
  const H = 360;
  svg.setAttribute("width", W);
  svg.setAttribute("height", H);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);

  if (!series.length) {
    svg.appendChild(el("text", { x: W / 2, y: H / 2, fill: "#8b93a7",
      "text-anchor": "middle" })).textContent =
      data.users.length ? "Επίλεξε χρήστη παρακάτω" : "Καμία δεδομένα";
    renderToggles(data);
    return;
  }

  // Domains across all users.
  let tMin = Infinity, tMax = -Infinity, vMin = Infinity, vMax = -Infinity;
  for (const u of series) for (const p of u.points) {
    if (p.timestamp < tMin) tMin = p.timestamp;
    if (p.timestamp > tMax) tMax = p.timestamp;
    if (p.norm < vMin) vMin = p.norm;
    if (p.norm > vMax) vMax = p.norm;
  }
  // Always include the 100 baseline.
  vMin = Math.min(vMin, 100); vMax = Math.max(vMax, 100);
  // Enforce a minimum window (±1% around 100) so sub-percent noise isn't
  // zoomed to fill the height and made to look like dramatic swings.
  const MIN_SPAN = 2;
  if (vMax - vMin < MIN_SPAN) {
    const mid = (vMax + vMin) / 2;
    vMin = mid - MIN_SPAN / 2; vMax = mid + MIN_SPAN / 2;
  }
  const padV = (vMax - vMin) * 0.08;
  vMin -= padV; vMax += padV;
  const tSpan = tMax - tMin || 1;
  const vSpan = vMax - vMin || 1;
  const yDp = vSpan >= 50 ? 0 : vSpan >= 10 ? 1 : 2;  // label precision

  const plotW = W - PAD.l - PAD.r;
  const plotH = H - PAD.t - PAD.b;
  const X = (t) => PAD.l + (t - tMin) / tSpan * plotW;
  const Y = (v) => PAD.t + (1 - (v - vMin) / vSpan) * plotH;

  // --- grid + Y axis labels (normalized %) ---
  const yTicks = niceTicks(vMin, vMax, 5);
  for (const v of yTicks) {
    const y = Y(v);
    const isBase = Math.abs(v - 100) < 1e-9;
    svg.appendChild(el("line", { x1: PAD.l, y1: y, x2: W - PAD.r, y2: y,
      stroke: isBase ? "#4a577a" : "#1c2333",
      "stroke-dasharray": isBase ? "4 4" : "0" }));
    const lbl = el("text", { x: PAD.l - 8, y: y + 4, fill: "#8b93a7",
      "text-anchor": "end", "font-size": "11" });
    lbl.textContent = v.toFixed(yDp);
    svg.appendChild(lbl);
  }

  // --- X axis date labels ---
  const xCount = Math.min(5, Math.max(2, Math.floor(plotW / 130)));
  for (let i = 0; i <= xCount; i++) {
    const t = tMin + (tSpan * i) / xCount;
    const x = X(t);
    const lbl = el("text", { x, y: H - 8, fill: "#8b93a7",
      "text-anchor": i === 0 ? "start" : i === xCount ? "end" : "middle",
      "font-size": "11" });
    lbl.textContent = fmtDate(new Date(t * 1000).toISOString());
    svg.appendChild(lbl);
  }

  // --- one value curve + BUY/SELL markers per user ---
  const tip = $("#chart-tip");
  series.forEach((u, i) => {
    const color = colorOf[u.username] || PALETTE[i % PALETTE.length];
    const pts = u.points.map(p => `${X(p.timestamp)},${Y(p.norm)}`).join(" ");
    if (u.points.length === 1) {
      const p = u.points[0];
      svg.appendChild(el("circle", { cx: X(p.timestamp), cy: Y(p.norm),
        r: "3", fill: color }));
    } else {
      svg.appendChild(el("polyline", { points: pts, fill: "none",
        stroke: color, "stroke-width": "2", "stroke-linejoin": "round",
        "stroke-linecap": "round", opacity: "0.95" }));
    }

    for (const p of (u.markers || [])) {
      // BUY: hollow dot in the series colour. SELL: filled green/red by the
      // realized P/L of that sale.
      let fill = "#0b0e14", stroke = color;
      if (p.event === "SELL") {
        fill = (p.pnl ?? 0) >= 0 ? "#16c784" : "#ea3943";
        stroke = fill;
      }
      const c = el("circle", {
        cx: X(p.timestamp), cy: Y(p.norm), r: "4.5",
        fill, stroke, "stroke-width": "2", class: "mk",
      });
      c.addEventListener("mouseenter", (ev) => showTip(ev, u, p));
      c.addEventListener("mouseleave", () => { tip.hidden = true; });
      if (p.coin_id) c.addEventListener("click", () =>
        location.href = "/coin/" + encodeURIComponent(p.coin_id));
      svg.appendChild(c);
    }
  });

  renderToggles(data);
}

function showTip(ev, u, p) {
  const tip = $("#chart-tip");
  const wrap = $("#chart-wrap").getBoundingClientRect();
  const verb = p.event === "BUY" ? "Αγορά" : "Πώληση";
  let pnlLine = "";
  if (p.event === "SELL" && p.pnl != null) {
    const k = p.pnl >= 0 ? "up" : "down";
    pnlLine = `<br>Realized P/L: <span class="${k}">${signed(p.pnl)} ${CUR}</span>`;
  }
  const headCls = p.event === "BUY" ? "muted" : ((p.pnl ?? 0) >= 0 ? "up" : "down");
  const reason = p.reasoning ? `<br><span class="muted">💬 ${esc(p.reasoning)}</span>` : "";
  tip.innerHTML = `<strong>${u.username}</strong><br>
    <span class="${headCls}">${verb} ${p.symbol || ""}</span>
    ${p.total != null ? "· " + fmtMoney(p.total) + " " + CUR : ""}${pnlLine}<br>
    <span class="muted">${fmtDate(p.timestamp_iso)}</span><br>
    Αξία: ${fmtMoney(p.value)} ${CUR} <span class="muted">(${p.norm.toFixed(1)})</span>${reason}`
    + (p.coin_id ? `<br><span class="muted">↗ κλικ για ιστορικό ${esc(p.symbol || "")}</span>` : "");
  tip.hidden = false;
  let x = ev.clientX - wrap.left + 12;
  let y = ev.clientY - wrap.top + 12;
  if (x + tip.offsetWidth > wrap.width) x = wrap.width - tip.offsetWidth - 6;
  tip.style.left = x + "px";
  tip.style.top = y + "px";
}

// Interactive legend: a checkbox per user to show/hide its curve. Selecting one
// user lets the chart auto-scale to it (far more readable than all at once).
function renderToggles(data) {
  const box = $("#legend");
  if (!data.users.length) { box.innerHTML = ""; return; }
  const sel = selectedUsers || new Set(data.users.map(u => u.username));
  box.innerHTML = `<span class="muted toggle-lbl">Εμφάνιση:</span>` + data.users.map(u => {
    const c = colorOf[u.username] || "#9aa6c0";
    const k = sel.has(u.username) ? "checked" : "";
    return `<label class="legend-item toggle">
      <input type="checkbox" data-user="${esc(u.username)}" ${k}>
      <span class="legend-dot" style="background:${c}"></span>
      ${esc(u.username)}
      <span class="${cls(u.total_return)}">${u.total_return_pct >= 0 ? "+" : ""}${u.total_return_pct.toFixed(1)}%</span>
    </label>`;
  }).join("");
  box.querySelectorAll("input[type=checkbox]").forEach(cb => {
    cb.addEventListener("change", () => {
      if (!selectedUsers) selectedUsers = new Set(data.users.map(u => u.username));
      if (cb.checked) selectedUsers.add(cb.dataset.user);
      else selectedUsers.delete(cb.dataset.user);
      saveSelection();
      if (LAST) renderChart(LAST);
    });
  });
}

// Pick ~`count` round-ish tick values spanning [lo, hi].
function niceTicks(lo, hi, count) {
  const span = hi - lo;
  const step = niceStep(span / count);
  const start = Math.ceil(lo / step) * step;
  const out = [];
  for (let v = start; v <= hi + 1e-9; v += step) out.push(Math.round(v * 100) / 100);
  return out;
}
function niceStep(raw) {
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const step = norm >= 5 ? 5 : norm >= 2 ? 2 : 1;
  return step * mag;
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (LAST) renderChart(LAST); }, 150);
});

load();
setInterval(load, 15000);
