# Changelog

## 4.5.0 (2026-12-05)

- **Plain-language equity research report** for any NSE stock (`pia/research/report.py`, `GET /api/stocks/{symbol}/report`,
  `pia.cli report SYMBOL`). Click a company on the Stocks page to open it. Sections:
  - the bottom line, an "in one minute" summary and a 0–100 scorecard;
  - share price vs Nifty 50 (₹100 invested a year ago);
  - sales, profit vs cash received, margin and return on equity charts;
  - "Can you trust the accounts?", "Is the price fair?" (what the price assumes, three futures, P/E);
  - industry comparison and peers, reasons to like it and what could go wrong, kill criteria;
  - a glossary of every term used, sources and data quality.
  - Every number and sentence is computed in Python; text from AI research is labelled.
- **Always current.** The report is rebuilt from the latest data each time it opens, and lists what changed since
  the last report on an earlier day (snapshots in `data/reports/stocks/`, kept on your computer). After "Research
  with AI" it rebuilds itself when the research finishes.
- **Print / save PDF** with a clean light print layout.
- **Personal use.** `start.sh` sets up and starts the app in one command. A fresh copy ships only fictional demo
  companies; your research (`data/fundamentals/`), journal and saved portfolio stay out of git.
- UI fixes: clipped dropdown text, a 4-column score grid, a tidier AI research table, readable sync time.

## 4.4.0 (2026-12-05)

- **Forensic accounting** (`pia/research/deep.py`):
  - Checks: accruals, cash conversion, receivable and inventory days, other-income dependence, contingent
    liabilities, cash and debt together, and borrowing vs sales growth.
  - Models: Altman Z'' (emerging markets), Piotroski F-score and Beneish M-score (5 variables).
  - A check runs only when its inputs exist; missing inputs are listed.
- **Valuation:**
  - Value-driver reverse DCF: the growth today's price needs vs the company's record. Growth must be funded at
    growth / ROIC, so it adds value only above the cost of capital.
  - Bear / base / bull values weighted 25/50/25, with every assumption shown.
  - The cash-flow view is kept separate from the P/E view and reported as a contradiction when they disagree.
- **Sector scorecards:**
  - 16 sector templates with their own ROCE, margin, leverage and growth norms.
  - Sector KPIs: CASA, credit cost, provision cover, attrition, constant-currency growth, volume growth,
    EBITDA/tonne, PLF, order book and more. Net debt/EBITDA is computed in Python.
  - Comparison with researched peers in the same NSE industry.
- **Kill criteria:** measurable conditions fixed from today's numbers. A new idea may not start with one already
  breached; two breaches mark the thesis as broken.
- **Pick journal** (`pia/research/journal.py`):
  - Each idea is frozen with its price, scores, scenarios and kill criteria.
  - Return is tracked against Nifty 50 over the same days, with a hit rate after 90 days.
  - Available on the Stocks page and from Build.
- **Thesis & kill-criteria checker agent:** runs in Python, daily, with no Claude usage. It re-tests journal picks
  and flags prices below the bear case.
- **Screener.in import** (`pia/research/screener_import.py`): 10 years from the "Export to Excel" Data Sheet,
  validated, keeping the earlier governance, thesis and sector data.
- **AI research** now also asks for balance-sheet detail and sector KPIs. Companies researched before this release
  are queued for a refresh after the missing ones.
- **Stricter verdict:** it now also checks forensic score, kill criteria, sector norms and cash-flow
  valuation.
- **Strategy ranking** blends in the forensic, sector and cash-flow scores.
- **CLI:** new `stock`, `import-screener` and `journal` commands.
- **Docs:** new methodology, tutorial and disclaimer. Reproducible screenshots via `scripts/take_screenshots.py`.

## 4.3.0 (2026-12-05)

- **Nifty 500 coverage:**
  - NSE's official Nifty 50/100/500 member lists are downloaded weekly.
  - Every company is scanned after each sync: 1-year return, volatility, worst fall, beta, distance from the
    high, 200-day average and liquidity, plus its research status.
  - New **Stocks** page with filters and sorting.
- **Plain-language company view:**
  - "Sales grew 10% a year", "earns Rs 37 on every Rs 100 of capital", "turned 115% of profit into cash".
  - Each point is computed in Python and tagged good, ok or weak.
  - Includes a sales-and-profit chart, business drivers and what would break the case.
- **Build picks stocks by risk level and strategy:**
  - Strategies: Quality, Value, Growth, Low volatility.
  - The risk level decides which companies are suitable (index tier, volatility, beta, liquidity).
  - The strategy only changes the order among companies that pass every check.
  - Each stock is labelled "checked by you", "AI-collected", "did not pass" (with the reason) or
    "suits your risk level, research pending".
- **Nifty 500 research desk agent:** researches 0, 5, 10 or 20 companies a day (set on the Monitor page). It
  works through Nifty 50, then 100, then 500, and refreshes data older than 4 months.
- **Fund portfolio disclosure importer:**
  - Imports AMC monthly Excel or CSV files, with ISIN-exact mapping to NSE symbols.
  - Splits holdings into listed, unlisted, foreign, debt and fund units.
  - Funds are matched to holdings by scheme name or ISIN, across plans.
- **Backtest:**
  - Doctor: current vs proposed vs Nifty 50. Build: your plan vs the conservative, balanced and growth mixes.
  - Funds are replayed through their disclosed basket where available, otherwise an ETF proxy.
  - Shows a rolling 3-month comparison.
  - Look-ahead and short-window caveats are shown.
- Static assets are versioned, so browsers pick up new UI code.

## 4.2.0 (2026-12-05)

- **AI through Claude Code, no API key:** a headless bridge to the Claude Code CLI using the user's own Claude
  login (`pia/ai/claude_code.py`). Usage counts against the Claude plan. Web tools only for research; Bash, Write
  and Edit are always blocked.
- **AI team (Monitor page):** a Python market watcher plus six Claude agents (news & filings, quarterly results,
  annual reports, funds, fundamentals, and a chief officer who writes a daily brief in English, Hindi or Hinglish).
  Agents run on cadences while the app is open, only after the user saves a portfolio and turns monitoring on.
  Findings are stored with sources and shown as review flags. They never change a proposal.
- **AI research page:** Claude collects 5-year financials with sources; Python validates them, saves provenance
  and caps data confidence at 75 until the user marks the data checked.
- **Build plan sections** replace the old bucket table: emergency fund, index funds/ETFs, flexi-cap funds, direct
  stocks, debt, gold and cash, each listing real instruments with today's NSE/AMFI price and ETF liquidity.
  "Pick best with AI" compares costs, fund size and tracking error, choosing only from that list.
- **Ask Claude** drawer explains a Doctor report or Build plan in the user's language.
- **Screenshots and scanned PDFs:** offline RapidOCR, scanned-PDF rendering (pypdfium2), and an opt-in Claude
  reader using the Claude Code login.
- **Corporate actions:** split/bonus detection and back-adjusted price history, plus price-event alerts in the
  quote and action drawers.
- **Encrypted saved portfolio** for monitoring (`data/monitor`, Fernet).
- **CLI for Claude Code sessions** (`python -m pia.cli`), with `CLAUDE.md` and a `portfolio-analyst` project skill.
- Removed the Decisions page. The journal still records proposals in the backend.

## 4.1.0 (2026-12-05)

- **Real market data:**
  - NSE Bhavcopy (about one year, every listed security), NSE index closes and AMFI daily NAVs, synced automatically in the background.
  - Fund holdings are priced from AMFI NAV.
  - New endpoints: market overview, quote and search.
- **Return-expectation reality check** in Build and Portfolio Doctor:
  - realistic range for the investor's risk level and horizon;
  - the rupee gap, and the monthly amount that would close it;
  - flags for too-high, too-low and below-inflation expectations.
- **Build is simpler:**
  - eight questions, each with its unit (₹ per month, years, % per year);
  - the goal is optional;
  - fictional demo companies are never suggested for real money;
  - an unknown emergency fund is assumed to be 3–6 months, and the plan says so.
- **Redesigned UI:**
  - sidebar app shell, live index ticker, stock search and quote drawer;
  - Markets dashboard;
  - KPI strip, health ring, allocation donuts and sector bars with cap markers;
  - inline cell editing, side drawers instead of modals, toasts instead of alerts;
  - light and dark themes;
  - a Data & sources page.

## 4.0.0 (2026-12-05)

First release of this codebase. No earlier V3 code existed; see the gap analysis in docs/ARCHITECTURE.md.

- Portfolio Doctor:
  - multimodal holdings extraction with per-field confidence, cross-checks, symbol and fund resolution, duplicate and multi-account handling, and a confirmation step;
  - audit, 8-class action engine, averaging checklist, exact quantities, versioned Indian tax and costs, independent auditor, and restructuring.
- Portfolio builder (Mode A): risk capacity vs tolerance, IPS, goal feasibility, allocation net of existing holdings, alternatives, Monte Carlo.
- Encrypted, expiring, per-user upload store; decision journal with accountability and monitoring.
- Local web UI; JSON and print-to-PDF reports.
- Docs, Claude Code skill, and an end-to-end test suite.
