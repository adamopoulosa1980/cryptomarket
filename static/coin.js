// Per-coin page: price history line (sampled each poll) with every user's
// BUY/SELL plotted at their executed price. Pure SVG, no chart libs.
const CUR = window.CURRENCY;
const COIN = window.COIN_ID;
const $ = (s, r = document) => r.querySelector(s);
const SVG_NS = "http://www.w3.org/2000/svg";

const PALETTE = ["#5b8cff", "#16c784", "#f0a830", "#ea3943", "#b15bff",
  "#19c2c2", "#ff8a5b", "#7bd35b", "#ff5bb0", "#9aa6c0"];

const fmtMoney = (n, dp = 2) =>
  n == null ? "—" : Number(n).toLocaleString("el-GR",
    { minimumFractionDigits: dp, maximumFractionDigits: dp });
const fmtPrice = (n) => {
  if (n == null) return "—";
  const dp = n >= 1 ? 2 : n >= 0.01 ? 4 : 8;
  return fmtMoney(n, dp);
};
const fmtDate = (iso) => new Date(iso).toLocaleDateString("el-GR",
  { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
const esc = (s) => String(s).replace(/[&<>"]/g,
  c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const PAD = { l: 64, r: 16, t: 14, b: 28 };
let LAST = null, colorOf = {};

// Time-range filter for the chart (the trades table stays full).
const RANGES = { "1h": 3600, "24h": 86400, "all": null };
let range = localStorage.getItem("cm_coin_range") || "24h";
if (!(range in RANGES)) range = "24h";

function applyRange(data) {
  const dur = RANGES[range];
  if (!dur) return { points: data.points || [], markers: data.markers || [] };
  const ts = [...(data.points || []).map(p => p[0]),
              ...(data.markers || []).map(m => m.timestamp), Date.now() / 1000];
  const lo = Math.max(...ts) - dur;
  return {
    points: (data.points || []).filter(p => p[0] >= lo),
    markers: (data.markers || []).filter(m => m.timestamp >= lo),
  };
}

const el = (tag, attrs = {}) => {
  const n = document.createElementNS(SVG_NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  return n;
};

// keep header user-switch working
const userSel = $("#user-select");
if (userSel) userSel.addEventListener("change", () =>
  location.href = "/portfolio/" + encodeURIComponent(userSel.value));

async function load() {
  try {
    const r = await fetch(`/api/market/${encodeURIComponent(COIN)}/history`);
    if (!r.ok) throw new Error("http " + r.status);
    LAST = await r.json();
    render(LAST);
    $("#footer-status").textContent = "";
  } catch (e) {
    $("#footer-status").textContent = "σφάλμα δικτύου";
  }
}

function render(data) {
  $("#coin-title").textContent = data.symbol || COIN;
  $("#coin-price").textContent = data.current_price != null
    ? fmtPrice(data.current_price) + " " + CUR : "—";
  $("#coin-untracked").hidden = data.tracked !== false;
  // stable colour per user
  const users = [...new Set(data.markers.map(m => m.username))].sort();
  colorOf = {};
  users.forEach((u, i) => { colorOf[u] = PALETTE[i % PALETTE.length]; });
  renderTrades(data);
  renderChart(data);
}

function renderTrades(data) {
  const body = $("#trades-body");
  const rows = [...data.markers].sort((a, b) => b.timestamp - a.timestamp);
  if (!rows.length) {
    body.innerHTML = `<tr><td colspan="7" class="center muted">Καμία συναλλαγή σε αυτό το coin</td></tr>`;
    return;
  }
  body.innerHTML = rows.map(m => `<tr>
    <td class="muted">${fmtDate(m.timestamp_iso)}</td>
    <td><span class="legend-dot" style="background:${colorOf[m.username] || "#9aa6c0"}"></span> ${esc(m.username)}</td>
    <td class="${m.type === "BUY" ? "up" : "down"}">${m.type === "BUY" ? "Αγορά" : "Πώληση"}</td>
    <td class="num">${Number(m.quantity).toPrecision(6)}</td>
    <td class="num">${fmtPrice(m.price)}</td>
    <td class="num">${fmtMoney(m.total)} ${CUR}</td>
    <td class="muted">${m.reasoning ? esc(m.reasoning) : "—"}</td>
  </tr>`).join("");
}

function renderChart(data) {
  const svg = $("#chart");
  svg.innerHTML = "";
  const view = applyRange(data);
  const pts = (view.points || []).map(p => ({ t: p[0], v: p[1] }));
  const W = Math.max(320, $("#chart-wrap").clientWidth);
  const H = 360;
  svg.setAttribute("width", W);
  svg.setAttribute("height", H);
  svg.setAttribute("viewBox", `0 0 ${W} ${H}`);
  $("#legend").innerHTML = "";

  if (pts.length < 2) {
    svg.appendChild(el("text", { x: W / 2, y: H / 2, fill: "#8b93a7",
      "text-anchor": "middle" })).textContent = range !== "all"
        ? "Καμία τιμή σε αυτό το διάστημα — δοκίμασε «Όλα»"
        : "Δεν υπάρχει ακόμη αρκετό ιστορικό τιμής (συλλέγεται σε κάθε ανανέωση)";
    return;
  }

  // Domain: price (Y) over time (X). Include marker prices so they're on-canvas.
  let tMin = Infinity, tMax = -Infinity, vMin = Infinity, vMax = -Infinity;
  for (const p of pts) {
    if (p.t < tMin) tMin = p.t; if (p.t > tMax) tMax = p.t;
    if (p.v < vMin) vMin = p.v; if (p.v > vMax) vMax = p.v;
  }
  for (const m of (view.markers || [])) {
    if (m.timestamp < tMin) tMin = m.timestamp;
    if (m.timestamp > tMax) tMax = m.timestamp;
    if (m.price < vMin) vMin = m.price; if (m.price > vMax) vMax = m.price;
  }
  const padV = (vMax - vMin || vMax || 1) * 0.08;
  vMin -= padV; vMax += padV;
  const tSpan = tMax - tMin || 1, vSpan = vMax - vMin || 1;

  const plotW = W - PAD.l - PAD.r, plotH = H - PAD.t - PAD.b;
  const X = (t) => PAD.l + (t - tMin) / tSpan * plotW;
  const Y = (v) => PAD.t + (1 - (v - vMin) / vSpan) * plotH;

  // grid + Y labels (price)
  for (const v of niceTicks(vMin, vMax, 5)) {
    const y = Y(v);
    svg.appendChild(el("line", { x1: PAD.l, y1: y, x2: W - PAD.r, y2: y, stroke: "#1c2333" }));
    const lbl = el("text", { x: PAD.l - 8, y: y + 4, fill: "#8b93a7", "text-anchor": "end", "font-size": "11" });
    lbl.textContent = fmtPrice(v);
    svg.appendChild(lbl);
  }
  // X date labels
  const xCount = Math.min(5, Math.max(2, Math.floor(plotW / 130)));
  for (let i = 0; i <= xCount; i++) {
    const t = tMin + (tSpan * i) / xCount;
    const lbl = el("text", { x: X(t), y: H - 8, fill: "#8b93a7", "font-size": "11",
      "text-anchor": i === 0 ? "start" : i === xCount ? "end" : "middle" });
    lbl.textContent = fmtDate(new Date(t * 1000).toISOString());
    svg.appendChild(lbl);
  }

  // price line
  svg.appendChild(el("polyline", {
    points: pts.map(p => `${X(p.t)},${Y(p.v)}`).join(" "),
    fill: "none", stroke: "#5b8cff", "stroke-width": "2",
    "stroke-linejoin": "round", "stroke-linecap": "round", opacity: "0.95",
  }));

  // markers: triangle up = BUY, down = SELL, coloured per user
  const tip = $("#chart-tip");
  for (const m of (view.markers || [])) {
    const x = X(Math.min(Math.max(m.timestamp, tMin), tMax)), y = Y(m.price);
    const col = colorOf[m.username] || "#9aa6c0";
    const tri = m.type === "BUY"
      ? `${x},${y - 7} ${x - 6},${y + 5} ${x + 6},${y + 5}`
      : `${x},${y + 7} ${x - 6},${y - 5} ${x + 6},${y - 5}`;
    const poly = el("polygon", { points: tri, fill: col, stroke: "#0b0e14",
      "stroke-width": "1", class: "mk" });
    poly.addEventListener("mouseenter", (ev) => showTip(ev, m));
    poly.addEventListener("mouseleave", () => { tip.hidden = true; });
    svg.appendChild(poly);
  }

  renderLegend(data);
}

function showTip(ev, m) {
  const tip = $("#chart-tip");
  const wrap = $("#chart-wrap").getBoundingClientRect();
  const verb = m.type === "BUY" ? "Αγορά" : "Πώληση";
  const reason = m.reasoning ? `<br><span class="muted">💬 ${esc(m.reasoning)}</span>` : "";
  tip.innerHTML = `<strong>${esc(m.username)}</strong> · `
    + `<span class="${m.type === "BUY" ? "up" : "down"}">${verb}</span><br>`
    + `${Number(m.quantity).toPrecision(6)} @ ${fmtPrice(m.price)} `
    + `<span class="muted">(${fmtMoney(m.total)} ${CUR})</span><br>`
    + `<span class="muted">${fmtDate(m.timestamp_iso)}</span>${reason}`;
  tip.hidden = false;
  let x = ev.clientX - wrap.left + 12, y = ev.clientY - wrap.top + 12;
  if (x + tip.offsetWidth > wrap.width) x = wrap.width - tip.offsetWidth - 6;
  tip.style.left = x + "px";
  tip.style.top = y + "px";
}

function renderLegend(data) {
  const users = [...new Set(data.markers.map(m => m.username))].sort();
  $("#legend").innerHTML = users.map(u =>
    `<span class="legend-item"><span class="legend-dot" style="background:${colorOf[u]}"></span>${esc(u)}</span>`
  ).join("") || "";
}

function niceTicks(lo, hi, count) {
  const step = niceStep((hi - lo) / count);
  const out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(v);
  return out;
}
function niceStep(raw) {
  const mag = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const norm = (raw || 1) / mag;
  return (norm >= 5 ? 5 : norm >= 2 ? 2 : 1) * mag;
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => { if (LAST) renderChart(LAST); }, 150);
});

// range filter buttons (1h / 24h / all)
function setupRange() {
  const btns = document.querySelectorAll("#range-filter button");
  btns.forEach(b => {
    b.classList.toggle("active", b.dataset.range === range);
    b.addEventListener("click", () => {
      range = b.dataset.range;
      localStorage.setItem("cm_coin_range", range);
      btns.forEach(x => x.classList.toggle("active", x === b));
      if (LAST) renderChart(LAST);
    });
  });
}
setupRange();

load();
setInterval(load, 15000);
