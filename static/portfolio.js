// Portfolio page: KPIs, holdings (with live P&L) and transaction history.
const CUR = window.CURRENCY;
const USER = window.USERNAME;
const $ = (s, r = document) => r.querySelector(s);

const fmtMoney = (n, dp = 2) =>
  n == null ? "—" : Number(n).toLocaleString("el-GR",
    { minimumFractionDigits: dp, maximumFractionDigits: dp });
const fmtPrice = (n) => {
  if (n == null) return "—";
  const dp = n >= 1 ? 2 : n >= 0.01 ? 4 : 8;
  return fmtMoney(n, dp);
};
const signed = (n) => (n >= 0 ? "+" : "") + fmtMoney(n);
const cls = (n) => (n > 0 ? "up" : n < 0 ? "down" : "flat");
const esc = (s) => String(s).replace(/[&<>"]/g,
  c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

const SVG_NS = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs = {}) => {
  const n = document.createElementNS(SVG_NS, tag);
  for (const k in attrs) n.setAttribute(k, attrs[k]);
  return n;
};
const PALETTE = ["#16c784", "#f0a830", "#ea3943", "#b15bff", "#19c2c2",
  "#ff8a5b", "#7bd35b", "#ff5bb0", "#9aa6c0", "#5bd0ff"];

// Realized P/L per transaction id (SELL rows), replaying average-cost accounting
// client-side — keeps the /transactions API untouched (no schema change).
function realizedMap(txns) {
  const chron = [...txns].sort((a, b) => a.timestamp - b.timestamp);
  const qty = {}, cost = {}, out = {};
  for (const t of chron) {
    const c = t.coin_id;
    if (t.type === "BUY") {
      qty[c] = (qty[c] || 0) + t.quantity;
      cost[c] = (cost[c] || 0) + t.total + (t.fee || 0);
    } else {
      const q = qty[c] || 0, cb = cost[c] || 0, frac = q > 0 ? t.quantity / q : 0;
      const rel = cb * frac;
      out[t.id] = (t.total - (t.fee || 0)) - rel;
      qty[c] = q - t.quantity; cost[c] = cb - rel;
    }
  }
  return out;
}

// SVG donut: full portfolio allocation (cash + each holding by market value).
function arcPath(cx, cy, rO, rI, a0, a1) {
  const p = (r, a) => [cx + r * Math.cos(a), cy + r * Math.sin(a)];
  const [x0o, y0o] = p(rO, a0), [x1o, y1o] = p(rO, a1);
  const [x0i, y0i] = p(rI, a1), [x1i, y1i] = p(rI, a0);
  const big = (a1 - a0) > Math.PI ? 1 : 0;
  return `M${x0o},${y0o} A${rO},${rO} 0 ${big} 1 ${x1o},${y1o} `
    + `L${x0i},${y0i} A${rI},${rI} 0 ${big} 0 ${x1i},${y1i} Z`;
}

function renderAllocation(pf) {
  const svg = $("#alloc-chart"), legend = $("#alloc-legend");
  if (!svg) return;
  svg.innerHTML = "";
  const slices = [{ key: "cash", label: "Μετρητά", value: pf.fiat_balance, color: "#5b8cff" }];
  (pf.holdings || []).forEach((h, i) =>
    slices.push({ key: h.coin_id, coin_id: h.coin_id, label: h.symbol, value: h.market_value, color: PALETTE[i % PALETTE.length] }));
  const data = slices.filter(s => s.value > 0.005);
  const total = data.reduce((s, x) => s + x.value, 0);
  const cx = 90, cy = 90, rO = 80, rI = 52, w = rO - rI;
  if (total <= 0) {
    svg.appendChild(svgEl("circle", { cx, cy, r: (rO + rI) / 2, fill: "none", stroke: "#232b3d", "stroke-width": w }));
    legend.innerHTML = "";
    return;
  }
  // entrance animation only on first paint (not on the 10s refresh)
  if (!allocAnimated) {
    svg.classList.add("animate");
    allocAnimated = true;
    svg.addEventListener("animationend", () => svg.classList.remove("animate"), { once: true });
  } else {
    svg.classList.remove("animate");
  }

  let a = -Math.PI / 2;
  for (const s of data) {
    const frac = s.value / total;
    let node;
    if (frac > 0.9999) {  // single slice → full ring
      node = svgEl("circle", { cx, cy, r: (rO + rI) / 2, fill: "none", stroke: s.color, "stroke-width": w, class: "donut-slice" });
    } else {
      const a1 = a + frac * 2 * Math.PI;
      node = svgEl("path", { d: arcPath(cx, cy, rO, rI, a, a1), fill: s.color, class: "donut-slice" });
      a = a1;
    }
    node.dataset.coin = s.key;
    const pct = (s.value / total * 100).toFixed(1);
    const ttl = svgEl("title"); ttl.textContent = `${s.label}: ${fmtMoney(s.value)} ${CUR} (${pct}%)`;
    node.appendChild(ttl);
    node.addEventListener("mouseenter", () => setCenter(fmtMoney(s.value, 0), s.label));
    node.addEventListener("mouseleave", () => setCenter(fmtMoney(total, 0), CUR + " σύνολο"));
    if (s.coin_id) {
      node.style.cursor = "pointer";
      node.addEventListener("click", () => location.href = "/coin/" + encodeURIComponent(s.coin_id));
    }
    svg.appendChild(node);
  }

  const t1 = svgEl("text", { id: "alloc-c1", x: cx, y: cy - 1, "text-anchor": "middle", "font-size": "14", "font-weight": "700", fill: "#e6e9f0" });
  t1.textContent = fmtMoney(total, 0);
  const t2 = svgEl("text", { id: "alloc-c2", x: cx, y: cy + 15, "text-anchor": "middle", "font-size": "10", fill: "#8b93a7" });
  t2.textContent = CUR + " σύνολο";
  svg.appendChild(t1); svg.appendChild(t2);

  legend.innerHTML = data.map(s => {
    const lbl = s.coin_id
      ? `<a class="coin-link" href="/coin/${encodeURIComponent(s.coin_id)}">${s.label}</a>`
      : s.label;
    return `<span class="legend-item" data-coin="${s.key}"><span class="legend-dot" style="background:${s.color}"></span>`
      + `${lbl} <span class="muted">${(s.value / total * 100).toFixed(1)}%</span></span>`;
  }).join("");
  // hover a legend row → focus its slice
  legend.querySelectorAll("[data-coin]").forEach(li => {
    li.addEventListener("mouseenter", () => focusSlice(svg, li.dataset.coin, true));
    li.addEventListener("mouseleave", () => focusSlice(svg, li.dataset.coin, false));
  });
}

let allocAnimated = false;
function setCenter(big, small) {
  const c1 = $("#alloc-c1"), c2 = $("#alloc-c2");
  if (c1) c1.textContent = big;
  if (c2) c2.textContent = small;
}
function focusSlice(svg, key, on) {
  svg.querySelectorAll(".donut-slice").forEach(s => {
    s.style.opacity = on ? (s.dataset.coin === key ? "1" : "0.35") : "";
  });
}

// keep the header user-switch in sync with the page we're on
const userSel = $("#user-select");
if (userSel) {
  if ([...userSel.options].some(o => o.value === USER)) userSel.value = USER;
  userSel.addEventListener("change", () => {
    location.href = "/portfolio/" + encodeURIComponent(userSel.value);
  });
}
const goPf = $("#go-portfolio");
if (goPf) goPf.href = "/portfolio/" + encodeURIComponent(USER);

async function load() {
  try {
    const [pfR, txR] = await Promise.all([
      fetch(`/api/users/${encodeURIComponent(USER)}/portfolio`),
      fetch(`/api/users/${encodeURIComponent(USER)}/transactions`),
    ]);
    if (!pfR.ok) { $("#holdings-body").innerHTML = `<tr><td colspan="6" class="center down">Ο χρήστης δεν βρέθηκε</td></tr>`; return; }
    renderPortfolio(await pfR.json());
    renderTxns(await txR.json());
  } catch (e) {
    $("#footer-status").textContent = "σφάλμα δικτύου";
  }
}

function renderPortfolio(pf) {
  $("#kpi-fiat").textContent = fmtMoney(pf.fiat_balance) + " " + CUR;
  $("#kpi-crypto").textContent = fmtMoney(pf.crypto_value) + " " + CUR;
  $("#kpi-total").textContent = fmtMoney(pf.total_value) + " " + CUR;
  const pnlEl = $("#kpi-pnl");
  pnlEl.textContent = `${signed(pf.total_pnl)} (${pf.total_pnl_pct.toFixed(2)}%)`;
  pnlEl.className = "kpi-val " + cls(pf.total_pnl);
  const rz = $("#kpi-realized");
  if (rz) {
    rz.textContent = `${signed(pf.realized_pnl ?? 0)} ${CUR}`;
    rz.className = "kpi-val " + cls(pf.realized_pnl ?? 0);
  }

  renderAllocation(pf);

  const body = $("#holdings-body");
  if (!pf.holdings.length) {
    body.innerHTML = `<tr><td colspan="6" class="center muted">Κανένα crypto ακόμη — αγόρασε από την <a href="/">Αγορά</a></td></tr>`;
    return;
  }
  body.innerHTML = pf.holdings.map(h => `<tr>
    <td><a class="coin-link" href="/coin/${encodeURIComponent(h.coin_id)}"><strong>${h.symbol}</strong> 📈</a></td>
    <td class="num">${Number(h.quantity).toPrecision(6)}</td>
    <td class="num">${fmtPrice(h.avg_price)}</td>
    <td class="num">${fmtPrice(h.current_price)}</td>
    <td class="num">${fmtMoney(h.market_value)} ${CUR}</td>
    <td class="num ${cls(h.pnl)}">${signed(h.pnl)} (${h.pnl_pct.toFixed(2)}%)</td>
  </tr>`).join("");
}

function renderTxns(txns) {
  const body = $("#txn-body");
  if (!txns.length) { body.innerHTML = `<tr><td colspan="9" class="center muted">Καμία συναλλαγή</td></tr>`; return; }
  const pnlOf = realizedMap(txns);
  body.innerHTML = txns.map(t => {
    const pnl = t.type === "SELL" ? pnlOf[t.id] : null;
    const pnlCell = pnl == null
      ? `<td class="num muted">—</td>`
      : `<td class="num ${cls(pnl)}">${signed(pnl)}</td>`;
    const note = t.reasoning
      ? ` <span class="note" title="${esc(t.reasoning)}">💬</span>` : "";
    return `<tr${t.reasoning ? ` title="${esc(t.reasoning)}"` : ""}>
    <td class="muted">${new Date(t.timestamp_iso).toLocaleString("el-GR")}</td>
    <td class="${t.type === "BUY" ? "up" : "down"}">${t.type === "BUY" ? "Αγορά" : "Πώληση"}${note}</td>
    <td><a class="coin-link" href="/coin/${encodeURIComponent(t.coin_id)}"><strong>${t.symbol}</strong></a></td>
    <td class="num">${Number(t.quantity).toPrecision(6)}</td>
    <td class="num">${fmtPrice(t.price)}</td>
    <td class="num muted">${fmtMoney(t.slippage ?? 0)} ${CUR}</td>
    <td class="num muted">${fmtMoney(t.fee ?? 0)} ${CUR}</td>
    <td class="num">${fmtMoney(t.total)} ${CUR}</td>
    ${pnlCell}
  </tr>`;
  }).join("");
}

load();
setInterval(load, 10000);  // refresh valuations every 10s
