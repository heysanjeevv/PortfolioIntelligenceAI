# HTTP API

Base URL: `http://127.0.0.1:8765`. The server binds to localhost only. The user is identified by the optional `X-PIA-User` header (default `local`), and uploads and journal rows are scoped to that user. There is no authentication, because this is a single-user local app; do not expose it on a network.

| Method & path | Purpose |
|---|---|
| `GET /api/status` | Capabilities: OCR backends available, data feeds (honestly "none configured"), trading "disabled" |
| `POST /api/doctor/sessions` | Start an extraction session → `{session_id}` |
| `POST /api/doctor/sessions/{sid}/upload` | Multipart `files` (png/jpg/webp/pdf/csv/xlsx), optional form `cloud_ocr=true` to allow Claude vision for these images. Returns the confirmation table |
| `POST /api/doctor/sessions/{sid}/manual` | Add a holding by hand: `{name, quantity, avg_price?, symbol?, ltp?, buy_date?}` |
| `GET /api/doctor/sessions/{sid}` | Current confirmation table, questions, `ready_to_confirm` |
| `POST /api/doctor/sessions/{sid}/edits` | `{edits:[{id, field, value} | {id, action:"remove"|"keep"|"confirm"}]}` |
| `POST /api/doctor/sessions/{sid}/analyze` | `{profile, cash?, other_assets?, today?}` → full report (adds `report_id`). **409** while any critical field is unresolved |
| `DELETE /api/doctor/sessions/{sid}` | Delete the session and its stored files |
| `GET /api/uploads` / `DELETE /api/uploads` / `DELETE /api/uploads/{fid}` | List or delete this user's encrypted uploads (metadata only: names are hashed) |
| `POST /api/build` | Mode A: `{profile, initial, monthly, session_id?, today?}`. Pass `session_id` to count confirmed existing holdings |
| `GET /api/journal/proposals?report_id=` | Proposals recorded from reports |
| `POST /api/journal/proposals/{pid}` | `{status: approved|rejected|deferred, note?}`. Records your decision only; **no order is placed** |
| `GET /api/market/status` | Last NSE session, sessions stored, NAV date, freshness, sync progress, last error |
| `POST /api/market/sync` | Start a background sync (no-op if one is running) |
| `GET /api/market/overview` | Key indices with 30-session sparkline, top gainers/losers among stocks with turnover ≥ ₹50 cr, breadth |
| `GET /api/market/quote/{symbol}` | Last close, change, period high/low and return, 60-session sparkline (end of day) |
| `GET /api/market/search?q=` | Symbol / company-name search over the NSE master |
| `GET /api/stocks?index=nifty500` | Nifty 500 scan: price facts and research status for every member (also `nifty50`, `nifty100`) |
| `GET /api/stocks/{symbol}/report` | Plain-language research report, rebuilt on every request: `bottom_line`, `one_minute`, `scorecard`, `price_chart` (share and Nifty 50 indexed to 100), `financials`, `valuation`, `strengths`, `risks`, `watch` (kill criteria), `peers`, `glossary`, `sources`, `changes` (since the last report on an earlier day) |
| `GET /api/stocks/{symbol}` | One company: plain-language points (each computed in Python), scores, verdict, yearly sales and profit, thesis, `deep` (forensic, reverse_dcf, scenarios, sector, kill_criteria, assumptions), `deep_points`, `peers`, `contradictions` |
| `POST /api/fundamentals/import-screener` | Multipart `file` (Screener.in "Export to Excel" .xlsx) and `symbol`: parse the Data Sheet, validate, save |
| `GET /api/journal` | Pick journal with return vs Nifty 50, thesis status, flags and hit-rate summary |
| `POST /api/journal` | `{picks:[{symbol, quantity?, strategy?, risk?, why?}], source?}`: freeze and record ideas (1-30) |
| `POST /api/journal/{id}/close` | Record an exit at the latest close |
| `DELETE /api/journal/{id}` | Delete an entry |
| `GET /api/funds` | Fund portfolio disclosures on file |
| `POST /api/funds/import` | Multipart `file` (AMC .xlsx/.csv), optional `key`: parse, map ISINs to NSE symbols, save |
| `DELETE /api/funds/{key}` | Delete one disclosure file |
| `POST /api/monitor/portfolio` | `{session_id, profile, cash?, other_assets?}`: save the confirmed holdings (encrypted) for the agent team |
| `DELETE /api/monitor/portfolio` | Delete the saved portfolio and its latest report |
| `GET /api/monitor` | Settings, agent status, Claude Code status, saved-portfolio summary, latest brief, latest report summary |
| `POST /api/monitor/settings` | `{enabled?, language?, coverage_per_day? (0-50), agents?:{key:bool}}` |
| `POST /api/monitor/agents/{key}/run` | Run one agent now in the background (`market`, `news`, `results`, `annual_report`, `funds`, `fundamentals`, `chief`). **409** if no portfolio is saved |
| `GET /api/monitor/insights?since=&symbol=&agent=&limit=` | Findings feed, newest first |
| `GET /api/reports/latest` | Latest report for the saved portfolio |
| `GET /api/ai/status` | Claude Code found or not, and recent AI jobs |
| `POST /api/ai/research` | `{symbols:[...]}` (up to 10): background research jobs. **503** without Claude Code |
| `GET /api/ai/jobs`, `GET /api/ai/jobs/{id}` | Job status and result |
| `GET /api/ai/fundamentals` | Every fundamentals file with provenance, issues, sources and annual rows |
| `POST /api/ai/fundamentals/{symbol}/verify` | Mark AI-collected data as checked by the user |
| `POST /api/ai/ask` | `{question, context}` (context = a Doctor report or Build plan; compacted server-side) → `{answer}` |
| `POST /api/ai/shortlist` | `{bucket, candidates}` → job; picks outside the candidate list are discarded |
| `GET /api/sample/{name}` | Demo files from `samples/` |

## Report shape (`analyze`)

Top-level keys:
- `generated_on`, `disclaimer`, `report_id`, `expectation_check` (when a return expectation was given).
- `summary`: values, P&L, health scores, data confidence, prices validated.
- `risk_profile`; `limits`: position cap, sector cap, target allocation.
- `concentration`, `lookthrough`, `correlation`.
- `positions[]`: price source, validation, research and scores.
- `actions[]`:
  - classification, priority, reasons, quantity with step-by-step working, and tax options;
  - `checklist` for averaging;
  - `audit` (approved, modified or rejected, with findings);
  - triggers and invalidators.
- `action_summary`: cash needed, proceeds, costs, tax and assumptions, plan issues.
- `restructuring`: current, proposed, deltas, gaps, contribution plan.
- `data_sources`.
