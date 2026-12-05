# Tutorial

A step-by-step tour of Portfolio Intelligence AI, from installation to a tracked stock idea. It takes about 20
minutes. The screenshots use the built-in **fictional demo portfolio** and example inputs.

> Decision support only, not investment advice. Read the [disclaimer](../DISCLAIMER.md) first.

## Contents

1. [Install and start](#1-install-and-start)
2. [Markets: the daily picture](#2-markets-the-daily-picture)
3. [Portfolio Doctor: check what you own](#3-portfolio-doctor-check-what-you-own)
4. [Build a portfolio: a plan for new money](#4-build-a-portfolio-a-plan-for-new-money)
5. [Stocks: research one company in depth](#5-stocks-research-one-company-in-depth)
6. [Pick journal: keep score honestly](#6-pick-journal-keep-score-honestly)
7. [AI team: let the agents watch](#7-ai-team-let-the-agents-watch)
8. [Better data: Screener.in import and checking AI data](#8-better-data-screenerin-import-and-checking-ai-data)
9. [Working from Claude Code or the command line](#9-working-from-claude-code-or-the-command-line)
10. [Troubleshooting](#10-troubleshooting)

---

## 1. Install and start

**You need:**
- Python 3.11 or newer.
- Optional: [Claude Code](https://claude.com/claude-code), signed in, for the AI features. The app uses your
  Claude login, so no API key is required.

Clone the repository and start it:

```bash
git clone https://github.com/heysanjeevv/PortfolioIntelligenceAI.git
```

```bash
cd PortfolioIntelligenceAI && ./start.sh
```

On the first run `start.sh` creates a virtual environment and installs the requirements. It then opens
http://127.0.0.1:8765. Run `./start.sh` again whenever you want to use the app.

**Your copy is yours.** Everything you add (holdings, research, journal) stays in the `data/` folder on your
computer and is never uploaded. A fresh copy contains only fictional demo companies. The screenshots in this tutorial
show companies researched with the AI desk.

**First start.** The app downloads about a year of NSE end-of-day files, index closes, today's AMFI NAVs and the
Nifty 50/100/500 member lists. This takes 2–3 minutes and about 60 MB; the dot at the top right turns green when it
is done. After that it checks for new data every 30 minutes while it runs.

## 2. Markets: the daily picture

![Markets](screenshots/01-markets.png)

The Markets page shows:
- index levels and their P/E;
- the top gainers and losers among stocks that traded at least ₹50 Cr;
- how many stocks rose and fell.

All figures are from NSE's published end-of-day files. **Sync now** fetches anything new. Use the search box at the
top to look up any NSE stock.

## 3. Portfolio Doctor: check what you own

Open **Portfolio Doctor**. You can:
- drop broker screenshots, a holdings PDF, Excel or CSV;
- add holdings by hand;
- click **Try the demo portfolio**.

**Step 1: confirm what was read.** Every value carries a confidence level. Amber means hard to read and red means
a conflict. Nothing is analysed until the important fields are confirmed.

![Confirm holdings](screenshots/02-doctor-confirm.png)

**Step 2: read the report.** Click **Analyse my portfolio**. You get:
- a health score with its parts;
- allocation against a target for your risk level;
- sector exposure against a cap;
- a proposal for every holding, with exact quantities, charges and estimated tax.

![Doctor report](screenshots/03-doctor-report.png)

![Proposals for every holding](screenshots/03b-doctor-actions.png)

An independent auditor re-checks every proposal: it recomputes quantities, cash, caps and tax drag, and it can
modify or reject a proposal. The report ends with a one-year look-back of your current portfolio against the
proposed one and Nifty 50.

![Doctor backtest](screenshots/04-doctor-backtest.png)

> The look-back uses today's choices, so a good past result is not proof that the proposal is better.

**Save for monitoring** stores the portfolio encrypted on your computer, so the AI team can watch it.

## 4. Build a portfolio: a plan for new money

Open **Build a portfolio** and enter:
- the amount to invest now and every month;
- your horizon and target return;
- your age, income and expenses;
- your risk level and a **stock strategy**: Quality, Value, Growth or Low volatility.

Then click **Create my plan**. You get an investment policy, a check of how realistic your target return is, an
allocation, and real instruments for each part (ETFs, AMFI direct-growth funds, gold, debt).

![Build plan](screenshots/05-build-plan.png)

**Direct stocks.** This section only lists companies that pass every check and suit your risk level. Each pick
says whether its data was checked by you or collected by AI. Below the picks you see:
- companies that did not pass, each with one plain reason;
- companies that suit your risk level but are not researched yet.

**Add these picks to the journal** records them so you can keep score later (see step 6).

![Build stocks](screenshots/06-build-stocks.png)

The plan is replayed over the last year against conservative, balanced and growth mixes.

![Build backtest](screenshots/07-build-backtest.png)

## 5. Stocks: research one company in depth

**Stocks · Nifty 500** lists every member with price facts: 1-year return, volatility, worst fall, beta and daily
traded value. It also shows each company's research status. You can filter by index, industry or status, and sort
any column.

![Stocks](screenshots/08-stocks.png)

**Click a company to open its research report.** It is written for someone with no finance background, and it is
rebuilt from the latest data every time you open it.

![Research report](screenshots/17-report-summary.png)

- **The bottom line and "in one minute".** One sentence on what the checks say, then the five or six facts that
  matter most, each marked strong, average or weak.
- **The scorecard.** Business quality, financial strength, management, clean accounts, the industry comparison
  and two views of the price, each from 0 to 100 with a one-line explanation.

![Scorecard](screenshots/18-report-scorecard.png)

- **Charts.** ₹100 invested a year ago in the share and in Nifty 50; sales; profit against the cash that actually
  arrived; margin and return on equity.

![Share price vs Nifty 50](screenshots/18b-report-price.png)

![How the business makes money](screenshots/19-report-money.png)

- **Is the price fair?** What growth today's price needs, the value in a bad, a normal and a good future, and the
  P/E compared with the industry.

![Is the price fair?](screenshots/20-report-fair-price.png)

- **And more:** "Can you trust the accounts?", the industry comparison, reasons to like it and what could go
  wrong (items from AI research are labelled), the kill criteria, a glossary of every term used, and the sources.
- **What changed.** From the second day on, a box at the top lists what changed since the last report: price,
  verdict, scores, value and new data.
- **Print / save PDF** gives a clean, light document to keep or share.
- **Research with AI** on a company that is not researched yet collects its figures; the report rebuilds itself
  when the research finishes.

**The analyst view.** **Analyst detail** in the report (or the search box at the top) opens the drawer with every
table and number.

**Overview and the business in plain words.** "For every ₹100 invested it earns ₹37", "turned 115% of profit
into cash". Each point is computed from the numbers and marked good, ok or weak.

![Stock overview](screenshots/10-stock-overview.png)

**Deeper checks and forensic accounting.**
- The headline points.
- The accounting-quality checks: accruals, cash conversion, receivable and inventory build-up, other income and
  contingent liabilities.
- Altman Z'', Piotroski F and Beneish M, when the balance-sheet data is on file.

![Forensic checks](screenshots/11-stock-forensic.png)

**Valuation: what the price assumes.**
- A reverse DCF shows the growth rate today's price needs and compares it with what the company actually
  delivered.
- Bear, base and bull values are plotted against today's price, with every assumption written out.

![Valuation](screenshots/12-stock-valuation.png)

**Against its sector, and kill criteria.**
- The company is scored against norms for its own sector.
- Kill criteria are measurable conditions that would break the case. A new idea may not start with one already
  breached.

![Sector and kill criteria](screenshots/13-stock-kill-criteria.png)

From the drawer you can:
- **Research with AI**, which collects 5 years of figures with sources;
- **Import a Screener.in Excel** file (10 years of figures);
- **Add to pick journal**.

The full rule set is in [METHODOLOGY.md](METHODOLOGY.md).

## 6. Pick journal: keep score honestly

Every idea you add is frozen with:
- that day's price, scores and verdict;
- its bear/base/bull values;
- its kill criteria.

The journal then shows the return since the pick against **Nifty 50 over the same days**, and whether the
thesis still holds.

- **Hit rate.** The share of ideas older than 90 days that beat Nifty 50.
- **Close.** Records an exit at the latest close.

![Pick journal](screenshots/09-pick-journal.png)

> One good or bad month proves nothing. Judge the process after 20 or more ideas have been held for 90+ days.

## 7. AI team: let the agents watch

Open **Monitor** and switch monitoring on. The agents run while the app is open.

| Agent | Runs in | What it does |
|---|---|---|
| Market watcher | Python | Syncs NSE/AMFI data, detects splits and bonuses, re-runs your analysis |
| Quarterly results tracker | Claude | New quarter → refresh fundamentals |
| News & filings analyst | Claude | Rates how material each news item is |
| Annual report reviewer | Claude | Audit opinion, related parties, contingent liabilities |
| Fund monitor | Claude | Manager, expense ratio, size and mandate changes |
| Fundamentals analyst | Claude | Fills missing or stale data for your holdings |
| Nifty 500 research desk | Claude | Researches 0, 5, 10 or 20 companies a day, starting with Nifty 50 |
| Thesis & kill-criteria checker | Python | Re-tests every journal pick daily |
| Chief portfolio officer | Claude | A daily brief in English, Hindi or Hinglish |

![Monitor](screenshots/14-monitor.png)

Claude agents use your Claude plan's limits. Portfolio agents start after you click **Save for monitoring** in
Portfolio Doctor. The research desk and the thesis checker work without a saved portfolio.

## 8. Better data: Screener.in import and checking AI data

**Check AI-collected data.** On the **AI research** page, open a company and compare a few numbers with its annual
report or the listed sources. Then click **I checked these numbers**. Until you do, its data confidence is capped
at 75.

![AI research](screenshots/15-ai-research.png)

**Import 10 years from Screener.in:**
1. Sign in to Screener.in, open a company and click **Export to Excel**.
2. In the app, open the company on the Stocks page and use **Import Screener.in Excel**.
3. The importer reads the "Data Sheet" tab and validates it. It keeps the governance, thesis and sector data from
   earlier AI research.

The export adds the balance-sheet detail the forensic models need.

**Fund look-through.** On **Data & sources**, import your fund's monthly portfolio file from the AMC website.
Portfolio Doctor then sees the stocks inside your funds.

![Data and sources](screenshots/16-data.png)

## 9. Working from Claude Code or the command line

Open the folder in Claude Code. `CLAUDE.md` and the `portfolio-analyst` skill teach it the commands below. Add
`--json` to any command for machine-readable output.

```bash
.venv/bin/python -m pia.cli status
```

```bash
.venv/bin/python -m pia.cli doctor samples/demo_holdings.csv --age 35 --horizon 10 --risk moderate --confirm-all
```

```bash
.venv/bin/python -m pia.cli build --initial 500000 --monthly 20000 --age 32 --horizon 10 --income 120000 --expenses 60000
```

```bash
.venv/bin/python -m pia.cli report INFY
```

```bash
.venv/bin/python -m pia.cli stock INFY
```

```bash
.venv/bin/python -m pia.cli import-screener ~/Downloads/Infosys.xlsx --symbol INFY
```

```bash
.venv/bin/python -m pia.cli journal --add INFY
```

```bash
.venv/bin/python -m pia.cli agents run thesis
```

## 10. Troubleshooting

| Problem | Fix |
|---|---|
| The top-right dot stays amber | The first download is still running, or NSE's archive is slow. Wait, or click **Sync now** on Markets. |
| "Claude Code not found" | Install Claude Code and sign in (`claude` in a terminal). Everything except the AI features works without it. |
| A stock shows "not enough data to judge" | Research it with AI, or import a Screener.in file. |
| The forensic section lists missing inputs | Import a Screener.in Excel file, or click **Research again**: new research asks for balance-sheet detail. |
| A company you like does not appear in Build | Open it on the Stocks page: the verdict gives the exact reason, for example valuation, a breached kill criterion or a sector cap. |
| Port 8765 is busy | Stop the other process, or run `PIA_PORT=8766 .venv/bin/python -m pia.cli serve`. |
