# Research methodology

How Portfolio Intelligence AI judges a listed Indian company and decides whether it may appear as a stock idea.

Python computes every number on this page. Claude collects reported figures with sources; it does not score,
size or choose stocks. All thresholds and assumptions below are in the source code, and the UI shows them.

## The process at a glance

| Step | What happens | Code |
|---|---|---|
| 1. Universe | Nifty 500 from NSE's official constituent lists, refreshed weekly | `pia/market/members.py` |
| 2. Price facts | 1-year return, volatility, worst fall, beta vs Nifty 50, 200-day average, traded value, computed from NSE Bhavcopy files after every sync | `pia/market/scan.py` |
| 3. Data | Fundamentals from AI research (cited and validated), a Screener.in Excel export, or a JSON file. Missing values stay missing | `pia/ai/research.py`, `pia/research/screener_import.py` |
| 4. Seven analysts | Fundamentals, business quality, governance, trend, valuation, risk, data confidence | `pia/research/analysts.py` |
| 5. Deeper checks | Forensic accounting, reverse DCF, bear/base/bull value, sector scorecard, kill criteria | `pia/research/deep.py` |
| 6. Verdict | One plain reason: passes, expensive, weak, thesis, governance, forensic, illiquid or insufficient | `scan.stock_verdict` |
| 7. Suitability | Your risk level decides which companies are allowed at all | `pia/builder/stocks.py` |
| 8. Strategy | Quality, Value, Growth or Low volatility re-orders companies that already pass. It never lowers the bar | `pia/builder/stocks.py` |
| 9. Sizing | Equal weight within position and sector caps, whole shares, computed in Python | `pia/builder/stocks.py` |
| 10. Accountability | Pick journal tracks each idea vs Nifty 50. The thesis checker re-tests kill criteria daily | `pia/research/journal.py`, `pia/agents/team.py` |
| 11. Report | Everything above in plain language, with charts, rebuilt on every open | `pia/research/report.py` |

## 1. Data and its confidence

| Source | Confidence |
|---|---|
| AI research through your Claude Code login | Capped at 75 until you click "I checked these numbers" |
| Screener.in "Export to Excel" file you upload | Normal (10 years from exchange filings) |
| JSON file | Normal |

- **Validation.** Every file passes `validate_fundamentals`: at least 3 years, no impossible values, profit not
  above revenue, sensible growth jumps, share count × NSE price vs reported market cap, balance-sheet
  consistency, and source URLs present.
- **Prices.** Prices come only from NSE and AMFI files. AI is never used for a price.
- **Demo companies.** Fictional companies (`is_demo`) are never sent to Claude and never suggested for real money.

## 2. The seven analysts (0–100 each)

| Analyst | Looks at |
|---|---|
| Fundamentals | Sales and profit growth (CAGR), ROE, ROCE, margin, debt/equity, interest cover, cash from operations vs profit. Lenders: ROA, gross NPA, capital adequacy |
| Business quality | Worst-year ROCE, how steady ROCE and margins are, share of years with free cash flow |
| Governance | Promoter pledge, fall in promoter stake, auditor qualification or resignation, regulatory action, related-party concerns |
| Trend | Sales or profit falling two years running, a loss, margin down more than 3 points, debt rising, negative operating cash |
| Valuation | EPS × fair P/E: the lower of the sector median and the company's own 5-year median P/E, adjusted ×0.75–1.3 for quality. Lenders: justified P/B |
| Risk | Volatility, liquidity, market-cap bucket |
| Data confidence | Years of data, completeness, age, price validity, governance data, provenance |

**Contradictions.** The analysts do not vote. Disagreements are reported in words, for example "good business,
expensive price" or "cheap but weak business (possible value trap)".

## 3. Forensic accounting checks

A check runs only when its inputs are on file. Missing inputs are listed, and the app suggests the Screener import
to fill them.

| Check | Warning level |
|---|---|
| Accruals: (profit − operating cash) / assets | above 5% amber, above 10% red |
| Cash conversion: operating cash / profit, all years | below 90% amber, below 70% red |
| Receivable days vs a year earlier | up more than 10 days amber; up more than 20 days and 25% red |
| Inventory days vs a year earlier | same as receivable days |
| Other income / net profit | above 25% amber, above 50% red |
| Contingent liabilities / equity | above 30% amber, above 75% red |
| Large cash and large debt together | cash above 25% of assets while debt/equity is above 0.4 |
| Borrowing growth vs sales growth (3 years) | debt growing 15+ points faster while debt/equity is above 0.5 |
| **Altman Z''** (emerging markets): 3.25 + 6.56·WC/TA + 3.26·RE/TA + 6.72·EBIT/TA + 1.05·BVE/TL | above 5.85 safe, below 4.35 distress |
| **Piotroski F-score**: the 9 tests (profit, cash, ROA change, accruals, leverage, liquidity, dilution, margin, asset turnover) | 7+ strong, 3 or less weak. Needs at least 7 tests runnable |
| **Beneish M-score** (5 variables: DSRI, GMI, AQI, SGI, DEPI) | above −1.78 warning, −2.22 to −1.78 grey. Fast growth alone can raise it |

**Score.**
- Start at 90.
- Each red check −25, each amber −8.
- Altman distress −25, grey −8.
- Piotroski ≤3: −15; ≥7: +5.
- Beneish high −20, grey −6.
- Below 50 makes the verdict "forensic".

Lenders are skipped: these models are built for non-financial companies.

## 4. Valuation: what the price assumes

**Value-driver DCF.** Growth has to be paid for.

- Inputs: after-tax operating profit (EBIT × (1 − 25%)), with an after-tax return on capital (ROIC) computed from
  capital employed net of cash.
- To grow at g, the business reinvests g / ROIC of its profit each year. So growth adds value only when ROIC is
  above the 12% cost of capital.
- Horizon: 10 years, then 5% growth forever.

**Reverse DCF.** Solves for the growth rate the current enterprise value (market cap + debt − cash) implies, and
compares it with the company's own record: the lower of sales and profit CAGR. Possible outcomes:

- **Undemanding:** implied growth is 3+ points below the record.
- **In line:** within 3 points of the record.
- **Demanding:** 3–10 points above the record.
- **Very demanding:** more than 10 points above.
- **Unexplained:** no growth rate within what ROIC can fund explains the price. The price then assumes ROIC
  improves or growth lasts longer than 10 years.

**Lenders.** At P/B x, the implied lasting ROE is x·(13% − 6%) + 6%, compared with the latest ROE.

**Bear / base / bull** (weighted 25 / 50 / 25):

| Case | Normal case (ROIC above cost of capital) | When ROIC is below cost of capital |
|---|---|---|
| Bear | growth 6 points below its record, ROIC 20% lower | ROIC 20% lower |
| Base | growth at its record, capped at 18% | ROIC unchanged |
| Bull | growth 4 points above its record, ROIC 10% higher | ROIC rises to 15% |

For lenders the three cases are ROE −4, 0 and +2 points.

**Two views, kept separate.** The P/E view is relative to the market; the cash-flow view is absolute. Indian
markets often trade above a 12%-cost-of-capital DCF, so the two are reported side by side, not averaged, and a
disagreement is shown as a contradiction. The cash-flow view blocks a pick only when:

- implied growth is more than 10 points above the record and the P/E view is below 55; or
- the price is unexplained, the cash-flow score is below 25 and the P/E view is below 65.

## 5. Sector scorecards

Each company is judged against norms for its own sector. A 20% ROCE is excellent for a utility and ordinary for
an FMCG company. Sectors are matched from NSE's industry and the company's sector name.

| Sector | ROCE ok / good | Margin ok / good | Debt/equity tolerated | Sector KPIs (when on file) |
|---|---|---|---|---|
| IT services | 20% / 30% | 15% / 22% | 0.3 | constant-currency growth, attrition |
| FMCG | 25% / 40% | 12% / 20% | 0.3 | volume growth |
| Pharma & healthcare | 14% / 20% | 15% / 22% | 0.5 | R&D % of sales, open US FDA issues |
| Auto | 14% / 20% | 8% / 13% | 0.6 | volume growth |
| Cement | 9% / 14% | 10% / 17% | 1.0 | EBITDA per tonne, capacity used |
| Metals & mining | 10% / 16% | 10% / 18% | 1.0 | capacity used |
| Oil, gas & fuels | 9% / 14% | 6% / 12% | 1.0 | – |
| Power & utilities | 8% / 12% | 15% / 25% | 2.0 | plant load factor |
| Capital goods | 14% / 20% | 9% / 14% | 0.6 | order book / sales |
| Chemicals | 14% / 20% | 12% / 18% | 0.6 | capacity used |
| Real estate | 8% / 13% | 15% / 25% | 0.8 | pre-sales growth |
| Telecom | 7% / 12% | 15% / 25% | 2.0 | revenue per user growth |
| Consumer, retail, services | 15% / 22% | 7% / 12% | 0.5 | same-store growth |
| Banks | ROA, gross NPA, capital adequacy, NIM | | | CASA, credit cost, provision cover, net NPA |
| NBFCs | as banks | | | loan book growth, credit cost |
| Insurance | | | | solvency, VNB margin, 13-month persistency, combined ratio |

- **Computed KPI.** Net debt / EBITDA is computed in Python whenever depreciation is on file.
- **Score.** A sector score below 50 makes the verdict "weak".
- **Peers.** The company is compared with researched companies in the same NSE industry.

## 6. Kill criteria

Measurable conditions, fixed from today's numbers:

- ROCE stays above the larger of 10% and today's ROCE − 5 points.
- Margin stays above today's margin − 4 points.
- At least 70% of profit arrives as cash over 3 years.
- Debt/equity stays below the larger of today's + 0.5 and 1.0.
- Sales do not fall more than 5% in a year.
- Promoter pledge stays below 10%.
- Promoter stake does not fall more than 5 points in a year.
- No new accounting red flags.
- Lenders: gross NPA stays below today's + 1.5 points, capital adequacy stays above 12%, and ROA stays above
  today's − 0.4 points.

Status:
- **Intact:** none breached.
- **Weakening:** one breached.
- **Broken:** two or more breached.

A new idea may not start with a criterion already breached. When you add a stock to the pick journal its
criteria are frozen, and the **Thesis & kill-criteria checker** agent (Python, daily) re-tests them on the latest
data. It also flags a price below the bear-case value.

## 7. Suitability and strategy

| Risk level | Universe | Volatility | Beta | Traded per day | Stocks |
|---|---|---|---|---|---|
| Low | Nifty 100 | ≤ 28% | ≤ 1.0 | ≥ ₹50 Cr | 5 |
| Medium | Nifty 500 | ≤ 38% | ≤ 1.3 | ≥ ₹20 Cr | 7 |
| High | Nifty 500 | ≤ 55% | ≤ 1.8 | ≥ ₹5 Cr | 10 |

**Strategy score.** Calculated only for companies that pass. Weights are quality / fundamentals / valuation:

| Strategy | Weights | Extra |
|---|---|---|
| Quality | 0.5 / 0.3 / 0.2 | – |
| Value | 0.25 / 0.2 / 0.55 | – |
| Growth | 0.3 / 0.5 / 0.2 | bonus for sales and profit growth |
| Low volatility | 0.4 / 0.3 / 0.3 | penalty of 60 × volatility |

- **Quality** blends in the forensic and sector scores, 20% each.
- **Valuation** averages the P/E view and the cash-flow view.
- **Never by momentum.** Nothing is ranked by recent price gains.

## 8. The research report

`pia/research/report.py` assembles the plain-language report from the same results; it adds no new judgement.

- **Bottom line.** One sentence per verdict code (passes, expensive, weak, thesis, governance, forensic,
  illiquid, insufficient).
- **Scorecard.** 70+ strong, 50–69 average, below 50 weak.
- **Price chart.** The share and Nifty 50 each start at ₹100 on the first common session, over up to 250 sessions.
- **Money trail.** Net margin = profit / sales; return on equity = profit / equity, per year. Cash conversion
  uses the last 3 years of operating cash / profit (skipped for lenders, where deposits flow through operating cash).
- **Is the price fair?** The reverse-DCF sentence, the bear/base/bull values and their 25/50/25 weighting, and
  P/E = price / latest EPS compared with the sector median P/E (cheaper below 0.9×, dearer above 1.1×).
- **What changed.** A snapshot (price, verdict, scores, weighted value, kill-criteria status, data date) is kept per
  company per day, up to 60. The report compares today with the most recent earlier day. It reports score moves of
  5 points or more and value moves of 5% or more.
- **AI text.** Growth drivers and risks collected by AI research are shown as data and labelled "from AI research".

## 9. Validation, honestly

| Done | Not done, and why |
|---|---|
| 151 automated tests, including known-answer tests for every formula above | No 10-year backtest of the scoring. Point-in-time fundamentals and survivorship-free price history for the Nifty 500 are paid datasets; a backtest on today's survivors would flatter the method |
| One-year look-back of portfolios vs Nifty 50, with a rolling 3-month comparison | The look-back uses today's choices, so it is not proof of skill |
| Pick journal: a forward, out-of-sample track record from the day you start | Twenty or more ideas held 90+ days are needed before the hit rate means much |
