# Acceptance report

## v4.3.0 update (2026-12-05)

`133 passed, 2 skipped`. The skips are the Tesseract test and the backtest test, which needs market history; the
backtest was run live instead. New file `tests/test_universe_funds_backtest.py` (10 tests) covers:
- index-list parsing and tiers;
- suitability by risk level;
- price facts;
- AMC disclosure import and ISIN classification;
- fund matching by name;
- backtest cash and proxy behaviour;
- plain-language explanations;
- the research desk agent.

Verified live:
- NSE Nifty 50/100/500 lists downloaded (50/100/500 members).
- Scan of all 500 in about 10 s; the Stocks page and the INFY plain-language drawer render.
- Build with medium risk and the Value strategy picks INFY (AI data) and lists RELIANCE as "priced high now".
- The Build backtest renders: plan −1.1%, Nifty 50 −0.9% over 28 Nov 2025 – 4 Dec 2026.
- The fund import card appears on the Data page.

Not verified:
- the research desk agent running live;
- real AMC files from every fund house.

---

## v4.2.0 update (2026-12-05)

`125 passed, 1 skipped` (the Tesseract test). New tests:
- `tests/test_agents.py` (7) covers the agents with mock Claude runners:
  - encryption at rest;
  - news symbol filtering and dedupe;
  - a new quarter queueing a fundamentals refresh;
  - fund and annual-report severity;
  - brief language with no tools;
  - the scheduler running only when enabled;
  - failure recording.
- `tests/test_ai_and_cli.py` (7) covers:
  - validated saving of AI fundamentals with provenance;
  - shortlist picks outside the list being discarded;
  - plan sections adding up to the amount invested;
  - the monitor API and its guards;
  - AI endpoints returning 503 without Claude Code;
  - the CLI doctor and build commands.

Verified live on this machine:
- Build shows plan sections with real NSE ETFs and AMFI funds.
- In Doctor, "Save for monitoring" works.
- On the Monitor page, the market watcher ran (0 new sessions, as data was current).
- The AI research drawer shows the RELIANCE data with its sources.
- Ask Claude answered in Hinglish via the Claude Code login.
- The CLI `status`, `doctor`, `build` and `agents` commands work.

Not verified live:
- the Claude news, results, annual-report, funds, fundamentals and brief agents on a real portfolio;
- "Pick best with AI".

Each uses the Claude plan. Their code paths are covered by mock-runner tests only.

---

## v4.1.0 update (2026-12-05)

`112 passed, 1 skipped` (the Tesseract test). New file `tests/test_market_and_expectations.py` (19 tests) covers:
- Bhavcopy, index and AMFI parsing;
- sync with a fake fetcher: downloads, no re-download, network failure;
- conservative fund NAV matching;
- every expectation verdict, the rupee gap, short horizons and lower-risk suggestions;
- Indian digit grouping;
- no fictional companies in Build.

Verified live on this machine:
- The first real sync downloaded 250 NSE sessions (through 4 Dec 2026), index history and 14,492 AMFI NAVs with no errors.
- The Markets page shows Nifty 50 at 25,698.90, plus movers and breadth for 4 Dec 2026.
- Build and Doctor were checked in the browser in light and dark themes.

Not verified: behaviour when NSE changes its file format, and AMFI name matching against real broker statements. Matching is tested only with synthetic names.

---

# v4.0.0 (Portfolio Doctor core slice)

Date: 2026-12-05. Machine: macOS, Python 3.12. Command: `.venv/bin/python -m pytest -q`.

```
93 passed, 1 skipped, 1 warning in 11.96s
SKIPPED tests/test_e2e_extraction.py:285: tesseract binary not installed
```

The warning is a third-party deprecation notice from opentelemetry, not from this code.

| File | Tests | Covers |
|---|---|---|
| tests/test_e2e_extraction.py | 24 | Spec tests 1–20, plus prompt injection and PII, Excel, positions-screen layout, and a real-Tesseract test (skipped) |
| tests/test_e2e_decisions.py | 27 | Spec tests 21–40, plus the key principles (no averaging because of a loss, no selling because of a profit, no sizing on unverified data, risk over return) |
| tests/test_e2e_api.py | 10 | Scenario A, scenario B, analysis blocked until confirmation, existing holdings in Mode A, encryption, scoping, deletion, validation, expiry, honest status, journal, UI served |
| tests/test_quant.py | 15 | Return and risk maths against hand-computed values |
| tests/test_sizing_tax.py | 18 | Quantities, averaging, tax rule versions, FIFO, costs, exit comparison, corporate actions |

## Spec test mapping

Tests 1–20 (extraction) and 21–40 (decisions) are each named after the spec scenario, e.g. `test_09_unreadable_quantity_is_not_invented`, `test_29_exact_exit_quantity_matches_worked_example`, `test_40_auditor_rejects_action_failing_calculation_check`.

**Important qualification:** the screenshot tests 1–12 and 15–20 feed deterministic OCR text (`StaticTextBackend`) into the real pipeline. They prove the parsing, confidence, validation, duplicate and confirmation logic. They do **not** prove OCR accuracy on real broker screenshots, because no OCR engine ran.

## Scenario results

**Scenario B: existing investor** (`test_scenario_b_existing_investor_full_flow`, also clicked through in the browser):

1. Upload the demo PDF statement.
2. 11 holdings are extracted, with questions.
3. The user edits one quantity and confirms.
4. Prices are validated for at least 9 holdings, and research, look-through, fund overlap, concentration, actions, tax and restructuring are all produced.
5. Proposals are journalled as "proposed", and approving one returns "No order has been placed".

Demo outcome (fictional companies):

| Holding | Proposal |
|---|---|
| DEMOQUAL | ADD 8 shares |
| DEMOBANK | conditional averaging, 18 shares, new average ₹545.31 |
| DEMOBNK2 | TRIM 28 shares |
| DEMODECL | FULL EXIT (thesis broken) |
| DEMOPLDG | FULL EXIT (governance: pledge, auditor qualification) |
| DEMOCYCL | HOLD (temporary weakness) |
| DEMOPRCY | TRIM 12 shares (valuation and concentration), with tax options |
| DEMOTHIN | RESEARCH REQUIRED |
| DEMOILLQ | WATCHLIST (illiquid) |
| DEMOFLEXI, DEMOLARGE | WATCHLIST (about 58% overlap) |

**Scenario A: new investor** (`test_scenario_a_new_investor`):
- Profile, risk capacity and IPS.
- Goal feasibility with a probability.
- Allocation and selection.
- Three alternatives.
- Monte Carlo (5th percentile below 95th).
- An expectation note instead of extra risk when the 18% target is unrealistic.

Real-stock direct-equity picks are skipped because no fundamentals are on file. That is correct behaviour, not a pass on stock selection quality.

**Browser check** (localhost:8765):
- Demo upload, confirmation table (low-confidence cells highlighted), dashboard, action table, quantity and tax modals, Build mode with existing holdings, decisions page.
- No console errors.

## Not verified

- Tesseract OCR on real screenshots (binary not installed).
- Claude vision OCR against the live API (no credentials or opt-in used during the build).
- Accuracy on real broker exports beyond the synthetic samples. Zerodha, Groww, Upstox and other layouts are handled by header synonyms but were not tested with real files.
- Analysis of real NSE companies: no fundamentals files, so they show RESEARCH REQUIRED by design.
- Mutual fund NAV validation (no AMFI feed).
- Price freshness: bundled EOD data ends 3 Dec 2026.
- Tax edge cases listed as excluded in docs/REGULATORY.md.
