# Configuration, data and integrations

No paid or licensed data provider is configured. Market data comes from free, official public files; everything else is local, opt-in, or a file you supply.

## Market data (automatic)

| Source | URL pattern | What | When published |
|---|---|---|---|
| NSE Bhavcopy (UDiFF CM) | `nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_YYYYMMDD_F_0000.csv.zip` | OHLC, previous close, volume, turnover for every NSE security; equity, SME, ETF and SGB series kept | after market close, usually by 6–7 pm IST |
| NSE index closes | `nsearchives.nseindia.com/content/indices/ind_close_all_DDMMYYYY.csv` | Every NSE index with P/E, P/B, dividend yield | after close |
| AMFI NAV | `portal.amfiindia.com/spages/NAVAll.txt` | NAV of every mutual fund scheme | evening, around 9–11 pm IST |

- No account or key is needed. Requests identify the app honestly in the User-Agent and are spaced 0.3 s apart.
- Only bulk files are downloaded, so nothing about your holdings is sent.
- Holidays are learned (a 404 more than two days old is remembered) and never requested again.
- If a download fails, the last good data stays in use, its date is shown everywhere, and prices older than 5 days are marked stale in the analysis.
- NSE's website JSON API (live quotes) returns 403 to automated clients. The app does not try to get around that, so there are **no intraday prices**.

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PIA_HOST` / `PIA_PORT` | `127.0.0.1` / `8765` | Bind address. Keep it on localhost |
| `PIA_SECRET_KEY` | a `.key` file (0600) created in `data/uploads_secure/` on first run | Fernet key for uploads at rest |
| `PIA_UPLOAD_TTL_HOURS` | `24` | Encrypted uploads are purged after this many hours |
| `PIA_DATA_DIR` | `./data` | Reference, fundamentals and fund-disclosure directory |
| `PIA_MARKET_DIR` | `./data/market` | Where synced NSE and AMFI files are stored |
| `PIA_AUTO_SYNC` | `1` | `0` disables the background sync (use the Sync now button or `POST /api/market/sync`) |
| `PIA_MARKET_HISTORY_SESSIONS` | `250` | Trading sessions of history to keep (about one year) |
| `PIA_ALLOW_CLOUD_OCR` | unset | `1` sends **all** screenshots to Claude vision; otherwise only uploads where you tick the box |
| `ANTHROPIC_API_KEY` | unset | Needed only for Claude vision |

## Screenshot OCR backends

1. **Tesseract (local, private).** Install with `brew install tesseract`; then `pytesseract` finds it. Not installed on the build machine, so this path is **untested end-to-end**.
2. **Claude vision (cloud, opt-in).** Uses `claude-opus-5-5`, structured JSON output, server-side fallback, refusal check. The image leaves your machine. The model only transcribes. Its rows still go through validation and your confirmation, and any instructions inside an image are ignored. It has **not been called against the live API** during testing.
3. With neither available, image uploads return a clear message; CSV, Excel, text-PDF and manual entry still work.

## Data files

**Prices.** `data/reference/*eod_prices.csv` with columns `symbol,trade_date,close,volume,turnover_inr`. The bundled NSE file covers 26 Oct – 3 Dec 2026, so prices older than 5 days are marked stale and analysis says so. Refresh by dropping in newer Bhavcopy exports.

**Symbol master.** `data/reference/*symbols.csv` with `symbol,name,industry,isin` (extra columns are ignored).

**Fundamentals.** One `data/fundamentals/SYMBOL.json` per company:

```json
{
  "symbol": "ABC", "name": "ABC Ltd", "sector": "Industrials", "template": "industrial",
  "market_cap_cr": 45000, "as_of": "2026-11-15",
  "annual": [{"fy": "FY2026", "revenue": 1000, "ebit": 150, "pat": 100, "cfo": 120, "capex": 40,
              "debt": 200, "equity": 800, "interest": 10, "shares": 10}],
  "governance": {"promoter_holding_pct": 55, "promoter_holding_pct_1y_ago": 56,
                 "promoter_pledge_pct": 0, "auditor_qualification": false, "related_party_concern": false},
  "valuation": {"sector_median_pe": 28, "own_5y_median_pe": 30},
  "sources": [{"name": "Annual report FY2026", "url": "..."}]
}
```

Amounts are in ₹ crore; `shares` in crore. Use `template: "bank"` or `"nbfc"` for lenders (rows carry `pat`, `equity`, `total_assets`, `gnpa_pct`, `car_pct`, `nim_pct`, `shares`). Every number should come from a filing you can cite in `sources`. Real companies without a file get RESEARCH REQUIRED. That is deliberate.

**Fund disclosures.** `data/funds/SCHEME.json`:

```json
{"key": "XYZFLEXI", "name": "XYZ Flexi Cap Fund - Direct Growth", "asset_class": "equity",
 "as_of": "2026-10-31", "source": "AMC monthly portfolio disclosure",
 "holdings": [{"symbol": "ABC", "weight": 0.061, "sector": "Industrials"}]}
```

The file name (without `.json`) and `name` are both used to match the scheme name in your statement. Weights are fractions.

## Integrations not built

- Licensed market or fundamentals feeds, AMFI NAV feed, corporate-action feed.
- Broker APIs (deliberately: no credentials, no orders).
- News and events.
