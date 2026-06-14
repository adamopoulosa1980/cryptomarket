# Changelog

Όλες οι αξιοσημείωτες αλλαγές στο project. Μορφή βασισμένη σε
[Keep a Changelog](https://keepachangelog.com/), με ημερομηνίες σε ISO 8601.

## [Unreleased] — 2026-06-13

Ρεαλιστικό μοντέλο εκτέλεσης: bid/ask spread, transaction fees, pluggable
πηγή τιμών και **depth-aware** εκτέλεση (διάσχιση order book με slippage &
partial fills). Πλήρως backward-compatible — όλα τα νέα πεδία έχουν defaults.

### Added

- **Pluggable market provider** (`app/providers.py`): interface `MarketProvider`
  με δύο υλοποιήσεις, επιλογή μέσω `MARKET_PROVIDER`.
  - `CoinGeckoProvider` — mid price + προαιρετικό συνθετικό spread· πλήρες coin
    universe + metadata (name/image/market cap/rank).
  - `BinanceProvider` — πραγματικό best bid/ask + order book depth από το
    exchange· universe = top-N {FIAT} pairs κατά 24h volume (USDT→FIAT μετατροπή).
- **Νέο endpoint** `GET /api/config` — παράμετροι execution σε ένα σημείο
  (`provider`, `fee_bps`, `spread_bps`, `depth_levels`, `fiat_currency`,
  `poll_interval_seconds`, `top_n_coins`), ώστε clients/bot να τιμολογούν εντολή
  πριν τη στείλουν.
- **Νέο endpoint** `GET /api/market/{coin_id}/depth` — order book ανά coin
  (`bids`/`asks` ως επίπεδα `[τιμή, ποσότητα]` + `has_book`) για υπολογισμό
  μέσης τιμής/slippage πριν την εντολή.
- **`Coin`**: πεδία `bid`, `ask` (best τιμές), `bids`/`asks` (πλήρες order
  book· `null` όταν ο provider δεν έχει βιβλίο), και `volume_24h` (24ωρος όγκος
  σε fiat· διαθέσιμο και στους δύο providers). Το `market_cap` είναι `null` σε
  exchange provider (Binance).
- **`MarketSnapshot`**: πεδία `fee_bps`, `spread_bps`· το `source` δείχνει τον
  ενεργό provider.
- **`OrderResult`**: `requested_quantity`, `partial` (ανεπαρκές βάθος),
  `slippage`, `fee`.
- **`Transaction`**: πεδία `fee` και `slippage`.
- **`PortfolioView`**: πεδίο `realized_pnl` (realized P&L από κλεισμένα
  round-trips). **`OverviewResponse`**: `combined_realized`,
  `combined_total_return`, `combined_total_return_pct`. (Additive — δεν επηρεάζει
  το atlas bot· διαθέσιμα αν θέλει self-evaluation πέρα από το unrealized.)
- **`lifetime_pnl` / `combined_lifetime_pnl` + `combined_starting_capital`**
  (PortfolioView / OverviewResponse): ρητό **P&L vs κεφάλαιο** =
  `realized + unrealized` = `value − starting_capital`, **baseline-independent**.
  Για atlas: χρησιμοποίησε **`combined_lifetime_pnl`** για «P&L vs κεφάλαιο» —
  **όχι** το `combined_total_return` (που είναι chart metric vs tracking baseline
  και διαφέρει μετά από history reset). Additive, self-documenting.
- **Νέα env vars**: `MARKET_PROVIDER` (`coingecko`), `FEE_BPS` (`10`),
  `SPREAD_BPS` (`0`), `DEPTH_LEVELS` (`20`), `BINANCE_BASE`.
- **Optional `reasoning` στα orders** (για το atlas bot):
  - `POST /api/users/{u}/buy` & `/sell` δέχονται προαιρετικό **`reasoning`**
    (free-text, ≤500 χαρ.) στο JSON body — π.χ. το decision logic του bot.
    Παράδειγμα: `{"coin_id":"btc","amount":500,"reasoning":"RSI<30 + MA cross"}`.
  - Αποθηκεύεται στο `Transaction.reasoning` (φαίνεται στο `/transactions`).
  - **Εμφάνιση:** στο ιστορικό συναλλαγών (💬 + hover) και στα **tooltips των
    BUY/SELL markers** στην καμπύλη (`/overview` → `ValuePoint.reasoning`).
  - **Πλήρως additive & backward-compatible:** το πεδίο είναι optional — εντολές
    χωρίς `reasoning` δουλεύουν ακριβώς όπως πριν. Καμία αλλαγή σε υπάρχοντα πεδία.
- **Per-coin σελίδα `/coin/{id}` + price history (SQLite)**:
  - Νέο `GET /api/market/{coin_id}/history` — γραμμή τιμής (sampled κάθε poll) +
    **markers αγορών/πωλήσεων όλων των χρηστών** στην εκτελεσμένη τιμή τους
    (με reasoning). Additive· δεν αγγίζει τα υπάρχοντα market/trading endpoints.
  - Νέα σελίδα `/coin/{id}` (link 📈 από τον πίνακα αγοράς): chart τιμής με
    markers (χρώμα ανά χρήστη, ▲ Αγορά / ▼ Πώληση) + πίνακας συναλλαγών, με
    φίλτρα χρόνου **1ω / 24ω / Όλα** (zoom· persist localStorage).
  - **Donut κατανομής (portfolio):** clickable slices → `/coin/{id}`, hover focus
    (dim others + pop· το κέντρο δείχνει το slice), entrance animation, και
    legend hover → highlight slice.
  - Links προς `/coin/{id}` από **παντού** όπου εμφανίζεται coin: πίνακας αγοράς,
    trade modal (τίτλος), portfolio (Holdings, ιστορικό, legend κατανομής), και
    **clickable markers** στην καμπύλη Επισκόπησης (νέο `coin_id` στα `ValuePoint`
    — additive). Όλα relative, δουλεύουν πίσω από το domain/proxy.
  - **Νέο SQLite store** (`app/price_history.py`, `data/prices.db`): αποθηκεύει
    **πλήρες** per-coin snapshot ανά poll — price/bid/ask/market_cap/volume/rank
    (στήλες) + order book (JSON blob). O(1) inserts, indexed per-coin queries,
    auto-prune στα `PRICE_HISTORY_MAX_POINTS`/coin. Νέα env:
    `PRICE_HISTORY_MAX_POINTS`, `PRICE_PRUNE_EVERY`, `PRICE_STORE_BOOK`.
- **Overview: «Συνολική Απόδοση» KPI = lifetime vs κεφάλαιο** — δείχνει πλέον
  `combined_lifetime_pnl / combined_starting_capital` (realized + unrealized,
  σταθερό, ειλικρινές) αντί για το rolling-window curve return που ολίσθαινε
  καθώς κόβονταν παλιά σημεία (`HISTORY_MAX_POINTS`). Label: «vs κεφάλαιο».
- **Overview: φίλτρο χρηστών** — interactive checkboxes (legend) για εμφάνιση/
  απόκρυψη καμπυλών ανά χρήστη· με έναν επιλεγμένο, το chart auto-scale-άρει για
  ευανάγνωστο. Σταθερά χρώματα ανά χρήστη· η επιλογή persist-άρει (localStorage).
  UI-only (καμία αλλαγή API).
- **Charts & realized P/L στο UI**:
  - Overview equity curve: τα **SELL markers χρωματίζονται** πράσινο/κόκκινο κατά
    realized P/L, με το ποσό στο tooltip. Νέο πεδίο `pnl` στα `ValuePoint` markers
    του `/api/overview` (additive· ο atlas δεν χρησιμοποιεί το `/overview`).
  - Portfolio: νέο **donut «Κατανομή Χαρτοφυλακίου»** (μετρητά + holdings κατά αξία)
    και στήλη **P/L** στο ιστορικό συναλλαγών — υπολογισμένη **client-side** (καμία
    αλλαγή στο `/transactions` API).
- **UI**: στήλες Bid/Ask στον πίνακα αγοράς· το trade modal διασχίζει το βιβλίο
  client-side και δείχνει μέση τιμή, slippage, προμήθεια και προειδοποίηση
  μερικής εκτέλεσης· στήλες Slippage/Προμήθεια στο ιστορικό συναλλαγών· το
  footer δείχνει τον ενεργό provider· η στήλη «Market Cap» γίνεται δυναμικά
  «Όγκος 24ω» όταν ο provider δεν δίνει market cap (Binance).
- **Cache-busting**: τα static (JS/CSS) σερβίρονται με `?v=<mtime>` ώστε ο
  browser να φορτώνει φρέσκα αρχεία μετά από κάθε deploy.

### ⚠️ Επιπτώσεις στο atlas bot

Αλλαγές που επηρεάζουν consumers του API (το bot πρέπει να προσαρμοστεί):

- **Coin ids εξαρτώνται από τον provider** — Binance: base symbol πεζά (`btc`,
  `eth`)· CoinGecko: slug (`bitcoin`). Διάβασε τα `id` δυναμικά από
  `GET /api/market`, μη τα κάνεις hardcode (αλλιώς 400 «No live price»).
- **`OrderResult.quantity` = πραγματικά εκτελεσμένη ποσότητα** (όχι η ζητούμενη)·
  έλεγξε το `partial` flag πριν υποθέσεις πλήρη εκτέλεση.
- **Fees ενεργά** (`fee_bps`) — υπολόγισε `notional ± fee` στο cash math.
- **Slippage** σε μεγάλες εντολές — η `price` είναι μέση τιμή εκτέλεσης.

### Changed

- **Εκτέλεση εντολών** (`app/trading.py`): BUY γεμίζει στα asks, SELL στα bids.
  Με πραγματικό βιβλίο η εντολή **διασχίζει τα επίπεδα** (μέση τιμή + slippage +
  partial fill)· χωρίς βιβλίο (CoinGecko) γίνεται single-price fill στο bid/ask.
- **`OrderResult.quantity`** / **`Transaction.quantity`**: πλέον = ποσότητα που
  **πραγματικά εκτελέστηκε** (μετά το book-walk), όχι η ζητούμενη.
- **`OrderResult.price`** / **`Transaction.price`**: πλέον = **μέση** τιμή
  εκτέλεσης, όχι best.
- **Προμήθεια**: χρεώνεται `FEE_BPS` σε κάθε BUY/SELL — στο BUY προστίθεται στο
  cost basis (capitalized), στο SELL αφαιρείται από τα proceeds.
- **`MarketService`**: delegate-άρει το fetch σε `MarketProvider`· νέοι accessors
  `execution_price()` και `book()`.

- **`DEPTH_CONCURRENCY`** (env, default 16): cap στα ταυτόχρονα depth requests
  ανά poll. Ο `BinanceProvider` τραβάει 1 depth call/coin· το semaphore αποτρέπει
  εξάντληση του HTTP connection pool σε μεγάλο `TOP_N_COINS`.
- **Binance endpoint failover** (`BINANCE_BASES`): ο `BinanceProvider` δοκιμάζει
  εναλλακτικά endpoints (api1-3 + data-api.binance.vision) σε 5xx/451/connection
  errors· working endpoint γίνεται sticky. Ίδιο universe/ids → seamless. Δεν
  επηρεάζει το API contract (resilience only)· βελτιώνει τη διαθεσιμότητα που
  εξαρτάται το atlas.

### Changed (config)

- **`TOP_N_COINS` 30 → 200** (deployment): παρακολουθούνται 200 coins.
  Επίπτωση στο atlas: **περισσότερα διαθέσιμα coins** στο `/api/market` και
  **σχεδόν μηδενικές stranded positions** (το όριο top-N απομακρύνεται). Additive —
  καμία breaking αλλαγή· απλώς μεγαλύτερη λίστα/μεγαλύτερο payload.

### Docs

- README: ενότητα «Κόστος συναλλαγής» — γιατί το spot trading δεν έχει
  gas/blockchain fee ανά συναλλαγή (μόνο trading fee + spread)· τα network fees
  αφορούν μόνο deposits/withdrawals, που δεν μοντελοποιούνται.

### Compatibility

- Πλήρως backward-compatible: όλα τα νέα πεδία έχουν defaults (`fee=0`,
  `slippage=0`, `bid/ask/bids/asks=null`, `partial=false`).
- Με τα defaults (`coingecko`, `SPREAD_BPS=0`) η μόνη ορατή αλλαγή συμπεριφοράς
  είναι ότι η προμήθεια `FEE_BPS=10` (0,10%) είναι πλέον ενεργή.
- Χωρίς migration: υπάρχοντα `data/users.json` και portfolios δουλεύουν ως έχουν.
- Depth-aware fills ενεργοποιούνται μόνο με `MARKET_PROVIDER=binance` (ο
  CoinGecko δεν παρέχει order book).
