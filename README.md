# Crypto Market

Web app + REST API για ζωντανές τιμές crypto με σύστημα χρηστών, portfolios και
**ρεαλιστικό spot trading**: bid/ask spread, transaction fees και **depth-aware**
εκτέλεση (διάσχιση order book με slippage & partial fills).

Οι τιμές αντλούνται από **pluggable provider** — CoinGecko (mid price, δωρεάν,
χωρίς key) ή **Binance** (πραγματικό bid/ask + order-book depth).

## Χαρακτηριστικά

- **Ζωντανές τιμές** των top-N coins, με **bid/ask**, ένδειξη **UP/DOWN** (24ωρη
  μεταβολή) και **tick** (άνοδος/πτώση από το προηγούμενο poll).
- **Pluggable πηγή τιμών** (`MARKET_PROVIDER`): CoinGecko ή Binance — δες
  [Πηγές τιμών](#πηγές-τιμών-providers).
- **Polling** στο διάστημα που επιτρέπει το API (default 20s). Ο server κάνει ένα
  fetch και το σερβίρει σε όλους τους clients (σέβεται το rate limit).
- **Σύστημα χρηστών** (`user1`, `user2`, …) — ο καθένας με αρχικό κεφάλαιο σε FIAT
  (default 10.000 EUR) και δικό του **portfolio**.
- **Ρεαλιστική εκτέλεση** — αγορά στα asks / πώληση στα bids, **προμήθεια** ανά
  συναλλαγή, **slippage** & **partial fills** όταν η εντολή ξεπερνά το βάθος. Δες
  [Μοντέλο εκτέλεσης](#μοντέλο-εκτέλεσης).
- Παρακολούθηση μέσης τιμής & **P&L** ανά holding· **time-series** αξίας ανά χρήστη.
- Όλες οι λειτουργίες διαθέσιμες **από το UI και από REST API**.
- **Σελίδα ανά coin** (`/coin/{id}`): ιστορικό τιμής με **markers αγορών/πωλήσεων**
  όλων των χρηστών (χρώμα ανά χρήστη, hover για λεπτομέρειες + αιτιολογικό).
- Persistence σε `data/users.json` (χρήστες/portfolios), `data/history.json`
  (καμπύλη αξίας ανά χρήστη) και **`data/prices.db`** (SQLite — πλήρες per-coin
  snapshot ανά poll: price/bid/ask/market_cap/volume/rank + order book).

## Εκκίνηση

### Docker (συνιστάται)

```powershell
docker compose up -d --build
```

Ρυθμίσεις (provider, fees, κ.λπ.) στο [`docker-compose.yml`](docker-compose.yml)
στο `environment`.

### Τοπικά (uvicorn)

```powershell
.\run.ps1
# ή χειροκίνητα:
C:\Users\someo\.conda\envs\cryptomarket\python.exe -m uvicorn app.main:app --reload
```

Άνοιξε: <http://127.0.0.1:8000> · Interactive API docs: <http://127.0.0.1:8000/docs>

## Ρυθμίσεις (env vars)

| Var | Default | Περιγραφή |
|-----|---------|-----------|
| `FIAT_CURRENCY` | `EUR` | Νόμισμα αποτίμησης |
| `TOP_N_COINS` | `30` | Πλήθος coins που παρακολουθούνται (CoinGecko: έως 250 σε 1 call· Binance: **κάθε coin = 1 depth call/poll**) |
| `POLL_INTERVAL_SECONDS` | `20` | Διάστημα polling |
| `INITIAL_FIAT_BALANCE` | `10000` | Αρχικό κεφάλαιο νέου χρήστη |
| `SEED_USERS` | `user1,user2,user3` | Αρχικοί χρήστες |
| `MARKET_PROVIDER` | `coingecko` | Πηγή τιμών: `coingecko` (mid + συνθετικό spread) ή `binance` (πραγματικό bid/ask + depth) |
| `FEE_BPS` | `10` | Προμήθεια ανά συναλλαγή σε basis points (10 = 0,10%). `0` = χωρίς fee |
| `SPREAD_BPS` | `0` | Συνθετικό bid/ask spread σε bps (**μόνο** `coingecko`). `0` = bid==ask |
| `DEPTH_LEVELS` | `20` | Επίπεδα order book ανά πλευρά για depth-aware fills (**μόνο** `binance`) |
| `DEPTH_CONCURRENCY` | `16` | Μέγιστα ταυτόχρονα depth requests/poll (cap στο fan-out· σημαντικό για μεγάλο `TOP_N_COINS`) |
| `COINGECKO_API_KEY` | — | (προαιρετικό) Demo/Pro key (provider=`coingecko`) |
| `COINGECKO_BASE` | `https://api.coingecko.com/api/v3` | Base URL CoinGecko |
| `BINANCE_BASE` | `https://api.binance.com` | Primary base URL για τον Binance provider |
| `BINANCE_BASES` | `BINANCE_BASE` + api1-3 + data-api.binance.vision | Λίστα endpoints με **failover** (5xx/451/conn errors)· ίδιο universe/ids |
| `HISTORY_MAX_POINTS` | `1000` | Μέγιστα σημεία στην καμπύλη αξίας ανά χρήστη |
| `PRICE_HISTORY_MAX_POINTS` | `1000` | Μέγιστα snapshots ανά coin στο price history (SQLite) |
| `PRICE_PRUNE_EVERY` | `30` | Κάθε πόσα polls να γίνεται trim του price DB |
| `PRICE_STORE_BOOK` | `1` | Αποθήκευση και του order book ανά snapshot (`0` = μόνο scalars, λιγότερος χώρος) |
| `HTTP_TIMEOUT` | `15` | Timeout (s) για τα upstream API requests |

## Πηγές τιμών (providers)

Επιλογή με `MARKET_PROVIDER`. Το REST API surface είναι ίδιο και στους δύο·
αλλάζει η πηγή και η ποιότητα των δεδομένων.

| | `coingecko` (default) | `binance` |
|--|----------------------|-----------|
| Τιμή | ένα **mid/reference** price | πραγματικό **last** + bid/ask |
| Spread | συνθετικό (`SPREAD_BPS`), default 0 | **πραγματικό** από το βιβλίο |
| Order book / depth | ❌ (όχι) | ✅ `DEPTH_LEVELS` επίπεδα/πλευρά |
| Coin universe | top-N κατά **market cap** | top-N κατά **24h volume** |
| Metadata (name/logo/cap) | ✅ πλήρες | ❌ μόνο symbol |
| FIAT pricing | οποιοδήποτε νόμισμα απευθείας | USDT pairs → μετατροπή σε FIAT |
| Coin `id` | CoinGecko slug (`bitcoin`, `ethereum`) | base asset σε πεζά (`btc`, `eth`) |

> ⚠️ **Προσοχή στα coin ids:** διαφέρουν ανά provider. Οι clients (και το bot)
> πρέπει να διαβάζουν τα `id` **δυναμικά** από `GET /api/market`, όχι hardcoded.
> Αλλαγή provider με υπάρχοντα holdings → οι παλιές θέσεις (παλιά ids) δεν
> αποτιμώνται· κάνε reset των χρηστών.

## Μοντέλο εκτέλεσης

Κάθε εντολή δίνει **είτε** `amount` (ποσό FIAT) **είτε** `quantity` (αριθμός coins)
— όχι και τα δύο. Προαιρετικά δέχεται **`reasoning`** (free-text, ≤500 χαρ.): το
αιτιολογικό της απόφασης, που αποθηκεύεται στο transaction και εμφανίζεται στο
ιστορικό + στα tooltips της καμπύλης.

```powershell
# Αγορά 500 EUR σε BTC με αιτιολογικό
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/users/user1/buy `
  -ContentType application/json `
  -Body '{"coin_id":"btc","amount":500,"reasoning":"RSI<30 oversold + MA crossover"}'
```

1. **Πλευρά βιβλίου:** BUY γεμίζει στα **asks**, SELL στα **bids**.
2. **Depth-aware fill** (όταν υπάρχει βιβλίο, δηλ. `binance`): η εντολή
   **διασχίζει τα επίπεδα** από την καλύτερη τιμή προς τα κάτω. Η τιμή που
   επιστρέφεται (`price`) είναι η **μέση τιμή εκτέλεσης**.
   - **Slippage** = κόστος vs best price (επιστρέφεται σε FIAT).
   - **Partial fill** = αν η εντολή ξεπερνά το διαθέσιμο βάθος (ή τα holdings σε
     SELL), εκτελείται ό,τι μπορεί και `partial=true`.
   - Χωρίς πραγματικό βιβλίο (`coingecko`): single-price fill στο bid/ask.
3. **Προμήθεια** (`FEE_BPS`): χρεώνεται σε κάθε πλευρά. Στο **BUY** προστίθεται στο
   cost basis (capitalized)· στο **SELL** αφαιρείται από τα proceeds.
4. **Όρια:** SELL ποτέ πάνω από τα holdings· BUY ποτέ πάνω από το διαθέσιμο cash
   (notional + fee).

### Κόστος συναλλαγής — γιατί δεν υπάρχει gas / blockchain fee

Το app μοντελοποιεί **spot trading σε exchange** (όπως το Binance). Σ' αυτό το
μοντέλο, το **μόνο** κόστος ανά συναλλαγή είναι το **trading fee** (`FEE_BPS`,
default 0,10%) **+ το πραγματικό bid/ask spread**. Αυτό είναι πλήρες — δεν λείπει
κάποιο fee.

**Δεν υπάρχει gas / blockchain fee ανά trade**, επειδή το spot trade **δεν αγγίζει
το blockchain**: είναι εσωτερική εγγραφή στο ledger του exchange, όχι on-chain
συναλλαγή. Το δυναμικό gas (π.χ. ETH) αφορά **on-chain / DEX** συναλλαγές, όχι
exchange spot.

Blockchain network fees ισχύουν **μόνο** σε **deposits / withdrawals** (κίνηση
crypto μέσα/έξω από το exchange). Εκεί το Binance χρεώνει **σταθερό fee ανά
asset/network** (όχι live gas), διαθέσιμο από signed endpoint
(`/sapi/v1/capital/config/getall`, **απαιτεί API key**). Το app **δεν** έχει
deposits/withdrawals — ξεκινάς με fiat balance και κάνεις μόνο spot trades —
οπότε withdrawal fees **δεν** εφαρμόζονται. Η προσθήκη «gas ανά trade» θα έκανε το
μοντέλο *λιγότερο* ρεαλιστικό για spot.

## REST API

| Method | Path | Περιγραφή |
|--------|------|-----------|
| GET  | `/api/market` | Τιμές + **bid/ask** + UP/DOWN + `source`/`fee_bps`/`spread_bps` |
| GET  | `/api/market/{coin_id}` | Ένα coin (με bid/ask + order book) |
| GET  | `/api/market/{coin_id}/depth` | Order book (επίπεδα `[τιμή, ποσότητα]`) για υπολογισμό slippage |
| GET  | `/api/market/{coin_id}/history` | Ιστορικό τιμής (sampled/poll) + markers αγορών/πωλήσεων όλων των χρηστών |
| GET  | `/api/config` | Παράμετροι execution: `provider`, `fee_bps`, `spread_bps`, `depth_levels`, fiat, poll |
| GET  | `/api/overview` | Equity curves όλων των χρηστών + combined valuation |
| GET  | `/api/users` | Λίστα χρηστών (summary) |
| POST | `/api/users` | Δημιουργία χρήστη `{username, initial_balance?}` |
| GET  | `/api/users/{username}` | Πλήρες record χρήστη |
| GET  | `/api/users/{username}/portfolio` | Portfolio με αποτίμηση & P&L (αναλυτικά holdings) |
| GET  | `/api/users/{username}/value` | **Τρέχουσα αξία χαρτοφυλακίου** (cash + crypto, σύνοψη) |
| GET  | `/api/users/{username}/transactions` | Ιστορικό συναλλαγών |
| POST | `/api/users/{username}/buy` | Αγορά `{coin_id, amount?\|quantity?}` |
| POST | `/api/users/{username}/sell` | Πώληση `{coin_id, amount?\|quantity?}` |

### Βασικά πεδία απαντήσεων

**Coin** (στο `/api/market`):

| Πεδίο | Σημασία |
|-------|---------|
| `price` | mid/last (για αποτίμηση) |
| `bid` / `ask` | best τιμές — πουλάς / αγοράζεις |
| `bids` / `asks` | order book `[[τιμή, ποσότητα], …]` (`null` χωρίς βιβλίο) |
| `market_cap` | `null` σε exchange provider (Binance) |
| `volume_24h` | 24ωρος όγκος (fiat) — διαθέσιμο και στους δύο providers |
| `change_24h_pct`, `direction_24h`, `tick` | δείκτες κίνησης |

**OrderResult** (απάντηση `/buy` & `/sell`):

| Πεδίο | Σημασία |
|-------|---------|
| `quantity` | πόσα coins **όντως** εκτελέστηκαν |
| `requested_quantity` | πόσα ζητήθηκαν (quantity-mode) |
| `partial` | `true` αν δεν καλύφθηκε όλη η εντολή |
| `price` | **μέση** τιμή εκτέλεσης |
| `total` | notional (excl. fee) |
| `slippage` | κόστος vs best price (FIAT) |
| `fee` | προμήθεια (FIAT) |
| `fiat_balance` | νέο υπόλοιπο cash |

**Transaction** (στο `/transactions`): όπως πάνω — `quantity` (filled), `price`
(avg), `total`, `fee`, `slippage`, `reasoning` (προαιρετικό αιτιολογικό),
`timestamp_iso`.

**PortfolioView** (στο `/portfolio`) & **OverviewResponse** (στο `/overview`) —
P&L σε πολλά επίπεδα (δες [P&L: ποιο πεδίο για τι](#pl-ποιο-πεδίο-για-τι)):

| Πεδίο | Σημασία |
|-------|---------|
| `total_pnl` / `combined_pnl` | **μη πραγματοποιημένο** P&L (μόνο ανοιχτές θέσεις: market value − cost basis) |
| `realized_pnl` / `combined_realized` | **πραγματοποιημένο** P&L από κλεισμένα round-trips (incl. fees/spread) |
| `lifetime_pnl` / `combined_lifetime_pnl` | **realized + unrealized** = συνολικό P&L vs **κεφάλαιο** (= value − capital) |
| `combined_starting_capital` | κατατεθειμένο κεφάλαιο (= value − lifetime_pnl) |
| `combined_total_return` (`_pct`) | μεταβολή αξίας από την **έναρξη tracking** (chart metric· **≠** vs κεφάλαιο) |
| `invested` / `combined_invested` | cost basis ανοιχτών θέσεων |

### P&L: ποιο πεδίο για τι

Υπάρχουν **δύο διαφορετικά** «return», μην τα μπερδεύεις:

- **P&L vs κεφάλαιο** → `lifetime_pnl` / `combined_lifetime_pnl` = `realized + unrealized`.
  Ισούται με `value − starting_capital`, αλλά **baseline-independent**: δεν χρειάζεται
  αποθηκευμένο initial balance και **δεν επηρεάζεται** από resets της καμπύλης.
  **Αυτό θέλει ένας bot/client** για «πόσο κερδίζω σε σχέση με το κεφάλαιό μου».
- **Απόδοση καμπύλης** → `combined_total_return` = `value − tracking_baseline`
  (το πρώτο σημείο του `history.json`). Είναι **chart metric** (normalized=100 στην
  έναρξη). Μετά από wipe του history, το baseline = η τρέχουσα αξία, οπότε το
  `total_return` **διαφέρει** από το `lifetime_pnl` — **όχι bug**, απλώς διαφορετικό μέγεθος.

Επιμέρους: το **unrealized** (`total_pnl`) ταλαντεύεται με την αγορά και αγνοεί ό,τι
έχει κλείσει· το **realized** (`realized_pnl`) είναι το κλειδωμένο αποτέλεσμα incl.
fees + spread. Με συχνό churn, θετικό unrealized μπορεί να συνυπάρχει με αρνητικό
realized/lifetime (το trading αιμορραγεί spread + fees).

### Παραδείγματα (PowerShell)

> Τα `coin_id` παρακάτω είναι CoinGecko ids (default provider). Με
> `MARKET_PROVIDER=binance` χρησιμοποίησε Binance ids (`btc`, `eth`, …) —
> διάβασέ τα από `GET /api/market`.

```powershell
# Τιμές (με bid/ask)
Invoke-RestMethod http://127.0.0.1:8000/api/market | Select -Expand coins | Select -First 5

# Παράμετροι execution (fee/spread/provider)
Invoke-RestMethod http://127.0.0.1:8000/api/config

# Order book ενός coin (για υπολογισμό slippage)
Invoke-RestMethod http://127.0.0.1:8000/api/market/bitcoin/depth

# Αγορά 500 EUR σε Bitcoin για τον user1
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/users/user1/buy `
  -ContentType application/json -Body '{"coin_id":"bitcoin","amount":500}'

# Πώληση 0.001 BTC
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/users/user1/sell `
  -ContentType application/json -Body '{"coin_id":"bitcoin","quantity":0.001}'

# Portfolio
Invoke-RestMethod http://127.0.0.1:8000/api/users/user1/portfolio
```

## Concurrency

FastAPI + uvicorn σε **ένα async event loop / έναν worker**. Οι αναγνώσεις τιμών
σερβίρονται από in-memory cache (ένα upstream fetch ανά poll για όλους τους
clients). Οι συναλλαγές σειριοποιούνται κάτω από έναν global `asyncio.Lock`, ώστε
το critical section (έλεγχος υπολοίπου → μεταβολή holdings → flush) να είναι
**ατομικό** και χωρίς races. Το slow I/O προς το exchange γίνεται εκτός lock.

## Δομή

```text
app/
  config.py      ρυθμίσεις (env vars)
  providers.py   MarketProvider interface + CoinGecko/Binance υλοποιήσεις
  market.py      MarketService: polling, cache, tick, accessors (price/book)
  trading.py     execute_order: depth-aware fills, fees, slippage, P&L views
  models.py      Pydantic schemas (Coin, Order*, Transaction, …)
  storage.py     UserStore (JSON-backed, atomic υπό lock)
  history.py     time-series αξίας ανά χρήστη
  routers/       api.py (REST) · ui.py (HTML σελίδες)
templates/ static/   server-rendered shells + JS/CSS (live data μέσω REST)
```

Ιστορικό αλλαγών: [`CHANGELOG.md`](CHANGELOG.md).
Μελλοντικά features: [`docs/future-shorting.md`](docs/future-shorting.md) (short selling — parked).
