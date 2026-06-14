// Market page: live price table + trade modal. Talks to the same REST API
// that external clients use.
const CUR = window.CURRENCY;
const POLL = window.POLL;
const $ = (s, r = document) => r.querySelector(s);

const fmtMoney = (n, dp = 2) =>
  n == null ? "—" : Number(n).toLocaleString("el-GR",
    { minimumFractionDigits: dp, maximumFractionDigits: dp });
const fmtPrice = (n) => {
  if (n == null) return "—";
  const dp = n >= 1 ? 2 : n >= 0.01 ? 4 : 8;
  return fmtMoney(n, dp);
};
const fmtCap = (n) => {
  if (!n) return "—";
  if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
  if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
  return fmtMoney(n, 0);
};
const arrow = (d) => d === "up" ? "▲" : d === "down" ? "▼" : "■";

// Walk an order-book side (best level first) the same way the engine does, to
// preview the average fill price / slippage of an order before sending it.
function walkBook(levels, { targetQty = null, targetNotional = null } = {}) {
  const EPS = 1e-15;
  let filled = 0, notional = 0;
  for (const [p, a] of levels) {
    if (p <= 0 || a <= 0) continue;
    let take = a;
    if (targetQty != null) take = Math.min(take, targetQty - filled);
    if (targetNotional != null) take = Math.min(take, (targetNotional - notional) / p);
    if (take <= EPS) break;
    filled += take; notional += take * p;
    if (targetQty != null && filled >= targetQty - EPS) break;
    if (targetNotional != null && notional >= targetNotional - EPS) break;
  }
  return { filled, notional };
}

let coins = [];
let feeBps = 0;                       // taker fee, from /api/market (so trades can be priced)
let nextPollAt = Date.now() + POLL * 1000;

// ---- user switch ----------------------------------------------------------
const userSel = $("#user-select");
const STORE_KEY = "cm_user";
if (userSel) {
  const saved = localStorage.getItem(STORE_KEY);
  if (saved && [...userSel.options].some(o => o.value === saved)) userSel.value = saved;
  userSel.addEventListener("change", () => {
    localStorage.setItem(STORE_KEY, userSel.value);
    syncPortfolioLink();
  });
}
function currentUser() { return userSel ? userSel.value : null; }
function syncPortfolioLink() {
  const a = $("#go-portfolio");
  if (a) a.href = "/portfolio/" + encodeURIComponent(currentUser());
}
syncPortfolioLink();

// ---- market table ---------------------------------------------------------
async function loadMarket() {
  try {
    const r = await fetch("/api/market");
    const data = await r.json();
    coins = data.coins;
    feeBps = data.fee_bps || 0;
    render(data);
    nextPollAt = Date.now() + data.poll_interval_seconds * 1000;
    $("#stale-badge").hidden = !data.stale;
  } catch (e) {
    $("#footer-status").textContent = "σφάλμα δικτύου";
  }
}

function render(data) {
  const body = $("#market-body");
  if (!coins.length) { body.innerHTML = `<tr><td colspan="9" class="center muted">Χωρίς δεδομένα</td></tr>`; return; }
  // Market cap is provider-specific (CoinGecko has it, Binance doesn't). Fall
  // back to 24h volume and relabel the column header accordingly.
  const useVol = !coins.some(c => c.market_cap != null);
  const capHeader = $("#cap-header");
  if (capHeader) capHeader.textContent = useVol ? "Όγκος 24ω" : "Market Cap";
  body.innerHTML = coins.map(c => {
    const chg = c.change_24h_pct;
    const chgCls = c.direction_24h;
    const chgTxt = chg == null ? "—" : (chg >= 0 ? "+" : "") + chg.toFixed(2) + "%";
    return `<tr data-id="${c.id}">
      <td class="muted">${c.rank ?? ""}</td>
      <td><div class="coin-cell">
        ${c.image ? `<img src="${c.image}" alt="">` : ""}
        <div><div><a class="coin-link" href="/coin/${encodeURIComponent(c.id)}">${c.name} 📈</a></div><div class="coin-sym">${c.symbol}</div></div>
      </div></td>
      <td class="num" data-price>${fmtPrice(c.price)}</td>
      <td class="num down">${fmtPrice(c.bid)}</td>
      <td class="num up">${fmtPrice(c.ask)}</td>
      <td class="num"><span class="chg-pill ${chgCls}">${arrow(chgCls)} ${chgTxt}</span></td>
      <td class="num tick ${c.tick}">${arrow(c.tick)}</td>
      <td class="num muted">${fmtCap(c.market_cap ?? c.volume_24h)}</td>
      <td class="actions-col"><button class="btn btn-primary btn-trade" data-trade="${c.id}">Συναλλαγή</button></td>
    </tr>`;
  }).join("");
  $("#last-updated").textContent = data.last_updated_iso
    ? "Τελευταία ανανέωση: " + new Date(data.last_updated_iso).toLocaleTimeString("el-GR") : "—";
  body.querySelectorAll("[data-trade]").forEach(btn =>
    btn.addEventListener("click", () => openTrade(btn.dataset.trade)));
}

// countdown to next poll
setInterval(() => {
  const s = Math.max(0, Math.round((nextPollAt - Date.now()) / 1000));
  $("#countdown").textContent = "επόμενη σε " + s + "s";
}, 250);

// ---- trade modal ----------------------------------------------------------
const modal = $("#trade-modal");
let tradeCoin = null, tradeSide = "BUY";

function openTrade(coinId) {
  tradeCoin = coins.find(c => c.id === coinId);
  if (!tradeCoin) return;
  tradeSide = "BUY";
  $("#trade-title").innerHTML = `<a class="coin-link" href="/coin/${encodeURIComponent(tradeCoin.id)}">${tradeCoin.name} (${tradeCoin.symbol}) 📈</a>`;
  $("#trade-user").textContent = currentUser();
  $("#trade-ask").textContent = fmtPrice(tradeCoin.ask ?? tradeCoin.price) + " " + CUR;
  $("#trade-bid").textContent = fmtPrice(tradeCoin.bid ?? tradeCoin.price) + " " + CUR;
  $("#trade-fee-rate").textContent = (feeBps / 100).toFixed(2) + "%";
  $("#seg-buy").classList.add("active");
  $("#seg-sell").classList.remove("active");
  $("#trade-value").value = "";
  $("#trade-err").hidden = true;
  $("#trade-est").textContent = "";
  modal.hidden = false;
}
function closeTrade() { modal.hidden = true; }

$("#modal-close").addEventListener("click", closeTrade);
modal.addEventListener("click", e => { if (e.target === modal) closeTrade(); });

document.querySelectorAll(".seg-btn").forEach(b => b.addEventListener("click", () => {
  tradeSide = b.dataset.side;
  document.querySelectorAll(".seg-btn").forEach(x => x.classList.remove("active"));
  b.classList.add("active");
  updateEst();
}));

const modeSel = $("#trade-mode"), valInput = $("#trade-value"), valLabel = $("#value-label");
modeSel.addEventListener("change", () => {
  valLabel.firstChild.textContent = modeSel.value === "amount"
    ? `Ποσό σε ${CUR} ` : "Ποσότητα (coins) ";
  updateEst();
});
valInput.addEventListener("input", updateEst);

function updateEst() {
  const v = parseFloat(valInput.value);
  if (!tradeCoin || !v || v <= 0) { $("#trade-est").textContent = ""; return; }
  // BUY fills against the asks, SELL against the bids — same as the engine.
  const best = tradeSide === "BUY"
    ? (tradeCoin.ask ?? tradeCoin.price)
    : (tradeCoin.bid ?? tradeCoin.price);
  const levels = tradeSide === "BUY" ? tradeCoin.asks : tradeCoin.bids;
  const byQty = modeSel.value === "quantity";
  const feeRate = feeBps / 10000;

  let filled, notional, partial = false;
  if (levels && levels.length) {              // depth-aware preview
    ({ filled, notional } = walkBook(levels,
      byQty ? { targetQty: v } : { targetNotional: v }));
    partial = byQty ? filled < v - 1e-9 : notional < v - 1e-9;
  } else {                                    // no book → single-price fill
    notional = byQty ? v * best : v;
    filled = byQty ? v : v / best;
  }
  if (filled <= 0) { $("#trade-est").textContent = "⚠ Καμία ρευστότητα στο βιβλίο"; return; }

  const avg = notional / filled;
  const fee = notional * feeRate;
  const slip = Math.abs(avg - best) * filled;
  const cash = tradeSide === "BUY" ? notional + fee : notional - fee;
  const cashLabel = tradeSide === "BUY" ? "κόστος" : "έσοδα";
  let txt = `≈ ${filled.toPrecision(6)} ${tradeCoin.symbol} @ ${fmtPrice(avg)}`
    + ` · slippage ${fmtMoney(slip)} ${CUR} · προμήθεια ${fmtMoney(fee)} ${CUR}`
    + ` · ${cashLabel} ${fmtMoney(cash)} ${CUR}`;
  if (partial) txt += " · ⚠ μερική εκτέλεση (ανεπαρκές βάθος)";
  $("#trade-est").textContent = txt;
}

$("#trade-submit").addEventListener("click", async () => {
  const v = parseFloat(valInput.value);
  const err = $("#trade-err");
  err.hidden = true;
  if (!v || v <= 0) { err.textContent = "Δώσε έγκυρη τιμή."; err.hidden = false; return; }
  const body = { coin_id: tradeCoin.id };
  body[modeSel.value] = v;  // amount | quantity
  const url = `/api/users/${encodeURIComponent(currentUser())}/${tradeSide.toLowerCase()}`;
  try {
    const r = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json();
    if (!r.ok) { err.textContent = data.detail || "Σφάλμα συναλλαγής."; err.hidden = false; return; }
    closeTrade();
    const partialTxt = data.partial ? " (μερική εκτέλεση)" : "";
    flashStatus(`${tradeSide === "BUY" ? "Αγορά" : "Πώληση"} ${data.quantity} ${data.symbol} @ ${fmtPrice(data.price)}${partialTxt} · slippage ${fmtMoney(data.slippage)} ${CUR} · προμήθεια ${fmtMoney(data.fee)} ${CUR} · υπόλοιπο ${fmtMoney(data.fiat_balance)} ${CUR}`);
  } catch (e) {
    err.textContent = "Σφάλμα δικτύου."; err.hidden = false;
  }
});

function flashStatus(msg) {
  const el = $("#footer-status");
  el.textContent = "✓ " + msg;
  el.classList.remove("flash"); void el.offsetWidth; el.classList.add("flash");
}

// ---- boot -----------------------------------------------------------------
loadMarket();
setInterval(loadMarket, POLL * 1000);
