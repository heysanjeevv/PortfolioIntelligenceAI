<div align="center">

# Portfolio Intelligence AI

**Institutional-style equity research and portfolio decision support for Indian investors, running on your own computer.**

Plain-language research reports · Nifty 500 coverage · forensic accounting · reverse DCF · sector scorecards · kill criteria · pick journal · an AI agent team

![Python](https://img.shields.io/badge/python-3.11%2B-3776AB)
![Tests](https://img.shields.io/badge/tests-pytest-success)
![Data](https://img.shields.io/badge/data-NSE%20%2B%20AMFI%20end--of--day-orange)
![No trading](https://img.shields.io/badge/orders-never%20placed-lightgrey)
![License](https://img.shields.io/badge/license-MIT-blue)

![Plain-language research report](docs/screenshots/17-report-summary.png)

</div>

> [!IMPORTANT]
> **Decision support only, not investment advice.** The authors are not SEBI-registered investment advisers or
> research analysts. The app never places orders and never asks for broker passwords. Read the
> [disclaimer](DISCLAIMER.md) before use.

## Why this exists

Most retail tools show you numbers. Portfolio managers apply a **process**:
- clean data;
- business quality judged against the company's own sector;
- accounting red flags;
- a view on what the price already assumes;
- written conditions that would break the case;
- a record of every call.

Portfolio Intelligence AI turns that process into transparent, testable code.

- **Python computes every number.** Quantities, tax, scores, valuations and limits are deterministic and covered
  by tests.
- **AI collects, it never decides.** Claude (through your own Claude Code login, no API key) gathers reported
  financials with citations, summarises news and explains reports. It never sizes a trade or changes a proposal.
- **Nothing is invented.** Missing data stays missing and leads to *research required*. AI-collected data is
  capped at 75% confidence until you check it.

## Features

| | |
|---|---|
| **Portfolio Doctor** | Upload broker screenshots, PDFs, Excel or CSV. Then: confirm what was read → audit → 7 research analysts per stock → a proposal for every holding with exact quantities, Indian tax and charges → independent auditor → restructured portfolio → one-year look-back |
| **Build a portfolio** | Risk capacity, investment policy and a return-expectation reality check, then an allocation with real ETFs, AMFI direct funds, gold and debt. Direct stocks are chosen by risk level and strategy (Quality, Value, Growth, Low volatility), plus a look-back against standard mixes |
| **Research report** | Click any stock for a full equity research report written for someone with no finance background: the bottom line, a one-minute summary, a scorecard, charts of price, sales, profit and cash, whether the accounts can be trusted, whether the price is fair, risks, a glossary and sources. Rebuilt from the latest data every time you open it, with "what changed since last time". Print or save as PDF |
| **Stocks · Nifty 500** | Every member scanned after each sync: returns, volatility, worst fall, beta, liquidity and research status. Open a company for its full research view |
| **Forensic accounting** | Accruals, cash conversion, receivable and inventory build-up, other-income dependence, contingent liabilities, cash-and-debt together, plus Altman Z'', Piotroski F and Beneish M |
| **Valuation** | Value-driver reverse DCF (what growth the price needs vs what the company delivered), bear/base/bull values with written assumptions, and P/E or P/B methods. Relative and absolute views are kept separate |
| **Sector scorecards** | 16 sector templates with their own ROCE, margin and leverage norms, plus sector KPIs (CASA, credit cost, attrition, EBITDA/tonne, PLF and more), and comparison with researched peers |
| **Kill criteria** | Measurable conditions that would break the case, frozen when you pick a stock and re-tested every day |
| **Pick journal** | Every idea tracked against Nifty 50 over the same days, with its thesis status and hit rate |
| **AI agent team** | 9 agents (2 in Python, 7 using Claude): market watcher, results, news, annual reports, funds, fundamentals, Nifty 500 research desk, thesis checker and a daily brief |
| **Data import** | Screener.in "Export to Excel" (10 years), AMC monthly portfolio disclosures (fund look-through), JSON |
| **Privacy** | Local-first. Uploads are encrypted and deleted within 24 hours; the saved portfolio is encrypted at rest. Text in files and web pages is treated as data, never as instructions |

## Screenshots

| Research report | Charts in plain words |
|---|---|
| ![Report](docs/screenshots/18-report-scorecard.png) | ![Report charts](docs/screenshots/19-report-money.png) |
| **Portfolio Doctor** | **Build a portfolio** |
| ![Doctor](docs/screenshots/03-doctor-report.png) | ![Build](docs/screenshots/05-build-plan.png) |
| **Forensic checks** | **Sector scorecard and kill criteria** |
| ![Forensic](docs/screenshots/11-stock-forensic.png) | ![Kill criteria](docs/screenshots/13-stock-kill-criteria.png) |
| **Nifty 500 scan** | **AI agent team** |
| ![Stocks](docs/screenshots/08-stocks.png) | ![Monitor](docs/screenshots/14-monitor.png) |

More, step by step, in the **[tutorial](docs/TUTORIAL.md)**.

## Quick start

Needs Python 3.11+ (macOS or Linux; on Windows use WSL). Claude Code is optional, for the AI features.

```bash
git clone https://github.com/heysanjeevv/PortfolioIntelligenceAI.git
```

```bash
cd PortfolioIntelligenceAI && ./start.sh
```

`start.sh` creates a virtual environment on first run, installs the requirements and opens
**http://127.0.0.1:8765**. Run it again any time to start the app.

- **First start.** The app downloads about a year of NSE end-of-day data, index closes, AMFI NAVs and the
  Nifty 500 lists (2–3 minutes).
- **Demo.** In **Portfolio Doctor**, click **Try the demo portfolio**. It uses fictional companies.
- **Manual setup.** `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, then
  `.venv/bin/python -m pia.cli serve`.

Run the tests:

```bash
.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -m pytest -q
```

## Made for personal use

Each person runs their own copy, on their own computer, for their own portfolio. There is no server, no account
and no shared database.

| | |
|---|---|
| **Your holdings** | Uploads are encrypted and deleted within 24 hours. A portfolio you save for monitoring is encrypted in `data/monitor/` |
| **Your research** | Company data you collect (AI research or Screener imports) is saved in `data/fundamentals/`. A fresh copy ships only fictional demo companies, so you build your own coverage |
| **Your journal** | Your pick journal is in `data/journal/` |
| **Your AI usage** | AI features run through **your own** Claude Code login and count against your own Claude plan. No API key and no shared billing |
| **Never published** | All of these folders are in `.gitignore`, so a `git push` of your copy does not upload them |

- **Back up.** Copy the `data/` folder.
- **Start over.** Delete `data/fundamentals/` (except the `DEMO*` files), `data/journal/` and `data/monitor/`.
- **Settings.** Monitoring is off until you switch it on. The research desk then covers 10 companies a day
  (0, 5 or 20 also work) on the Monitor page.

The screenshots in this README show companies researched on the author's machine. Your copy starts with demo data
only.

## How a stock is judged

```mermaid
flowchart LR
  U[Nifty 500<br/>NSE lists] --> P[Price facts<br/>NSE Bhavcopy]
  P --> D[Fundamentals<br/>AI research · Screener · JSON]
  D --> V{Validate<br/>in Python}
  V --> A[7 analysts<br/>quality · fundamentals · governance<br/>trend · valuation · risk · data]
  A --> X[Deeper checks<br/>forensic · reverse DCF · scenarios<br/>sector scorecard · kill criteria]
  X --> R{Verdict<br/>one plain reason}
  R -->|passes| S[Suits your risk level?]
  S --> T[Strategy order<br/>never by momentum]
  T --> Q[Python sizing<br/>caps, whole shares]
  Q --> J[Pick journal<br/>vs Nifty 50]
  J --> K[Thesis checker<br/>daily]
```

Every threshold, formula and assumption is documented in **[docs/METHODOLOGY.md](docs/METHODOLOGY.md)**.

## Using it from Claude Code

Open the folder in [Claude Code](https://claude.com/claude-code). [`CLAUDE.md`](CLAUDE.md) and the
`portfolio-analyst` skill teach it to drive the CLI:

```bash
.venv/bin/python -m pia.cli report INFY
```

| Command | What it does |
|---|---|
| `status`, `sync` | Data status, download NSE/AMFI files |
| `doctor FILES… --confirm-all` | Full Portfolio Doctor report |
| `build --initial … --monthly …` | New portfolio plan |
| `report SYMBOL` | The plain-language research report |
| `stock SYMBOL` | Verdict, plain-language points, forensic, valuation, kill criteria |
| `import-screener FILE --symbol S` | Import a Screener.in Excel export |
| `import-fundamentals FILE` | Validate and save a fundamentals JSON |
| `journal [--add S …]` | Pick journal vs Nifty 50 |
| `agents [run KEY]`, `monitor --on`, `insights` | The agent team |
| `serve` | The dashboard (`./start.sh` does setup and this in one step) |

Add `--json` to any command for machine-readable output. AI calls use your Claude plan through the Claude Code
CLI: `ANTHROPIC_API_KEY` is removed from the child environment, and Bash, Write and Edit are always disallowed for
those runs.

## How it compares with a PMS research desk

| Capability | Status |
|---|---|
| Rule-based universe, suitability, sizing and caps | ✅ |
| Sector-relative quality, governance and trend analysis | ✅ |
| Forensic accounting screens | ✅ when balance-sheet detail is on file |
| Reverse DCF, scenarios, relative valuation | ✅ with stated assumptions |
| Written kill criteria, daily re-checks, idea journal | ✅ |
| Independent auditor of every proposal | ✅ |
| Nifty 500 fundamentals coverage | ⚠️ grows through the AI research desk (10 companies a day by default) or Screener imports |
| Audited, point-in-time fundamentals database | ❌ needs a paid licence (Capitaline, CMIE Prowess, ACE Equity); import hooks exist |
| 10–15 year survivorship-free backtest of the scoring | ❌ needs that paid data; the pick journal builds a forward track record instead |
| Management meetings, channel checks, earnings estimates | ❌ human judgement; out of scope for software |
| Live intraday prices | ❌ needs a broker market-data API; end-of-day only |

The aim is a disciplined, auditable process, not a black box that claims to beat the market.

## Project layout

```
pia/
  market/      NSE/AMFI sync, Nifty 500 lists, daily scan, corporate actions, AMC disclosure importer
  research/    data providers, 7 analysts, deep checks (forensic, DCF, sector, kill criteria),
               plain-language explanations, research report, Screener import, pick journal
  doctor/      audit, actions, independent auditor, restructuring
  builder/     risk profile, plan builder, stock selection by risk and strategy
  engines/     quant, sizing, Indian tax and costs, backtest
  ai/          Claude Code bridge, research, shortlist, Ask Claude, background jobs
  agents/      agent team, encrypted store, scheduler
  api/         FastAPI app
web/           dashboard (plain HTML/CSS/JS, no build step)
docs/          tutorial, methodology, architecture, API, security, regulatory notes, screenshots
tests/         pytest suite with fixtures
```

## Documentation

- [Tutorial](docs/TUTORIAL.md): installation to a tracked idea, with screenshots
- [Methodology](docs/METHODOLOGY.md): every rule, formula and threshold
- [Architecture](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Configuration](docs/API_CONFIGURATION.md)
- [Feature status](docs/FEATURE_STATUS.md) · [Security review](docs/SECURITY_REVIEW.md) · [Regulatory notes](docs/REGULATORY.md) · [Changelog](CHANGELOG.md)

## Data sources

- **Prices:** NSE Bhavcopy, NSE index closes and AMFI NAV files, all public end-of-day files.
- **Index members:** NSE's Nifty 50/100/500 lists.
- **Company figures:** company filings via AI research with citations, or files you import.

Respect each source's terms of use and rate limits.

## Contributing

Issues and pull requests are welcome. Please keep the core rules:
- Python computes every number.
- Never invent data.
- Treat file and web content as untrusted.
- Keep `pytest` green.

## License

[MIT](LICENSE). See also the [disclaimer](DISCLAIMER.md).
