# Feature status

What is implemented and tested, what is partial, and what is deliberately not built. Updated for v4.5.0.

| Area | Status |
|---|---|
| CSV / Excel / text-PDF holdings extraction (header synonyms, any broker layout) | ✅ implemented, tested |
| Screenshot pipeline: preprocessing, table and card layouts, confidence, cross-checks, ticker correction, duplicates, multi-account | ✅ tested with deterministic OCR text |
| Screenshot OCR | ✅ RapidOCR (offline) read all 9 demo rows correctly. ✅ Opt-in Claude reader through your Claude Code login |
| Scanned (image-only) PDFs | ✅ rendered page by page (up to 20 pages) and read with OCR |
| Confirmation step before analysis | ✅ analysis is blocked until critical fields are confirmed |
| Quant engine: CAGR, XIRR, volatility, beta, Sharpe, Sortino, drawdown, VaR, CVaR, Monte Carlo, min-variance | ✅ unit-tested with known values |
| Quantity engine: trim, exit, averaging, caps per investor and market-cap bucket | ✅ |
| Indian tax and costs: versioned STCG/LTCG by sale date, FIFO lots, debt-fund slab rule, STT/stamp/exchange/SEBI/GST/DP | ✅ estimates. Surcharge, 87A, loss set-off and grandfathering **not modelled** |
| Seven research analysts with evidence and contradictions; lender template | ✅ deterministic |
| Forensic accounting (8 checks, Altman Z'', Piotroski F, Beneish M) | ✅ tested. Needs balance-sheet detail (new AI research or Screener import) |
| Reverse DCF, bear/base/bull scenarios, lender ROE method | ✅ tested |
| Sector scorecards (16 templates, sector KPIs, peers) | ✅ tested. KPI coverage depends on the data collected |
| Kill criteria, thesis checker agent, pick journal with hit rate | ✅ tested, verified live |
| Plain-language research report (charts, glossary, sources, what changed, print/PDF) | ✅ tested, verified live for an IT company, a bank, a company that fails a check and an unresearched one |
| Action engine, averaging checklist, independent auditor | ✅ |
| Fund / ETF look-through and overlap | ✅ from AMC disclosure files you import |
| AMC disclosure importer | ✅ tested with a synthetic AMC-style sheet. ⚠️ Not yet tried on every AMC's real layout |
| Screener.in Excel import | ✅ tested with a synthetic file in Screener's Data Sheet layout. ⚠️ Real exports vary slightly by company type |
| Build: real ETFs, AMFI direct funds, gold, debt; stocks by risk level and strategy | ✅ |
| Backtest: one-year look-back with a rolling 3-month comparison | ✅ not a forecast; the window is short |
| Market data: NSE Bhavcopy (about 250 sessions), index closes, AMFI NAVs, Nifty 50/100/500 lists | ✅ synced automatically |
| Nifty 500 scan and Stocks page | ✅ about 10 s for 500 companies |
| Fundamentals coverage of the Nifty 500 | ⚠️ grows through the research desk (10 companies a day by default) and Screener imports |
| AI team (9 agents) | ✅ market watcher, research desk and thesis checker verified live. ⚠️ Portfolio agents (news, results, annual report, funds, fundamentals, brief) are tested with a mock runner; they run live once a portfolio is saved |
| Encrypted uploads (deleted within 24 hours) and encrypted saved portfolio | ✅ |
| Live intraday quotes | ❌ needs a broker market-data API |
| Audited point-in-time fundamentals database; 10-year survivorship-free backtest | ❌ needs a paid licence (see [METHODOLOGY.md](METHODOLOGY.md#9-validation-honestly)) |
| Broker connections, order placement | ❌ deliberately not built |
