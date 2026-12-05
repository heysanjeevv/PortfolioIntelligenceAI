# Disclaimer

**Please read this before using Portfolio Intelligence AI.**

## Not investment advice

Portfolio Intelligence AI is open-source software for **education, research and personal decision support**. It is
**not** investment advice, a research report, a recommendation or an offer to buy or sell any security.

- The authors and contributors are **not registered with SEBI** as Investment Advisers (IA Regulations, 2013) or
  Research Analysts (RA Regulations, 2014), and are not stockbrokers, portfolio managers or distributors.
- Labels in the app such as "passes all checks", "accumulate", "trim", "exit candidate", "bear / base / bull" or a
  quantity of shares are **outputs of a published rule set** applied to the data on your computer. They are not
  personal recommendations and do not take into account your full financial situation.
- **Talk to a SEBI-registered investment adviser** before acting on anything you see in the app.

## Data can be wrong

- **Prices** are end-of-day files published by NSE and AMFI. They can be delayed, incomplete or later corrected.
  The app has no live prices.
- **Company financials** may be collected by an AI model from public web pages. AI can misread or misattribute
  figures. Such data is labelled "AI-collected, not checked" and its confidence is capped until you check it
  against the company's annual report.
- **Screener.in exports and other files you import** are only as accurate as their source. Some fields, such as
  capex and cost of goods, are derived; the importer documents how.
- Missing data is never filled in by guessing, but a check that cannot run is still a gap in the analysis.

## Models have limits

- Valuation models (reverse DCF, bear / base / bull, P/E and P/B methods) depend on stated assumptions: a 12%
  cost of capital, 25% tax, 5% long-run growth and others. Different reasonable assumptions give different
  answers.
- Forensic scores (Altman Z'', Piotroski F, Beneish M) are screening tools with known false positives and false
  negatives. A red flag is a reason to read the annual report, not proof of wrongdoing.
- The one-year look-back is not a forecast and is too short to judge a strategy. The scoring has **not** been
  backtested over a full market cycle (see [docs/METHODOLOGY.md](docs/METHODOLOGY.md#9-validation-honestly)).
- **Past performance does not guarantee future results.** Investments in securities are subject to market risks.
  You can lose money, including all of your capital.

## Tax figures are estimates

Indian capital-gains tax and transaction costs are estimated from versioned rules. Surcharge, rebate under section
87A, loss set-off and grandfathering are not modelled. Check with a chartered accountant.

## Your data and your responsibility

- The app runs on your computer. It never asks for broker passwords and never places orders.
- Uploaded holdings are encrypted locally and deleted within 24 hours.
- AI features send prompts to Anthropic through **your own** Claude Code login. You are responsible for what you
  share and for complying with Anthropic's terms and your plan's limits.
- Data from NSE, AMFI, Screener.in and other sites is subject to their terms of use. Use it for personal, non-commercial
  purposes and respect their rate limits.

## No warranty

The software is provided **"as is", without warranty of any kind**, as set out in the [LICENSE](LICENSE). The
authors are not liable for any loss or damage arising from its use. By using it you accept full responsibility for
your investment decisions.
