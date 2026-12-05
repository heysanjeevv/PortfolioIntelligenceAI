# Architecture and gap analysis

## Phase 1: existing project audit (gap analysis)

The V4 spec says "upgrade the existing V3 project". No V3 Portfolio Intelligence codebase existed on this machine. Two related projects were found:

- **EquityLens**: NSE research tooling. Its public NSE Bhavcopy end-of-day closes and symbol list (2,640 symbols, 26 Oct – 3 Dec 2026) were exported into `data/reference/`. No code was copied.
- **MarketTerminal**: not used.

So V4 was built as a new project. The table shows which features the spec treats as "existing V3" and what this project has for each.

| V3 feature assumed by the spec | Status here |
|---|---|
| 12 specialist research agents | Replaced by 7 deterministic analysts (`pia/research/analysts.py`). No LLM agents |
| Backtesting and walk-forward validation | **Not built** |
| Event and news intelligence | **Not built** |
| Licensed market and fundamentals data | **Not configured.** Local files only |
| Portfolio builder | Built new (Mode A) |
| Portfolio Doctor | Built new (Mode B): this slice |

## Principles enforced in code

1. **Deterministic numbers.** Every price, quantity, weight, tax and cost figure comes from Python (`pia/engines`). The optional Claude vision backend only *reads* screenshots, and its output goes through the same validation and user confirmation as OCR output.
2. **Nothing is invented.** A missing value stays `None`. Conclusions that need it become RESEARCH REQUIRED.
3. **Unverified holdings are never sized.** `sizing.UnverifiedInput` is raised when quantity or average price is unconfirmed, or when the price is missing.
4. **P&L is never a reason.** The auditor rejects any action whose only rationale is price or P&L (`auditor.audit_action`), and P&L is not an input to health scores.
5. **Risk capacity governs.** Expected-return shortfalls produce an `expectation_note`, never a riskier allocation.
6. **Proposals only.** The journal accepts proposed, approved, rejected or deferred. There is no "executed" state and no broker code.

## Data flow (Portfolio Doctor)

```
upload ─► SecureFileStore (Fernet, TTL) ─► classify / preprocess ─► OCR backend | CSV | Excel | PDF text
       ─► parsers (table, cards, structured rows) ─► ExtractedHolding (value+confidence+source per field)
       ─► validate: symbol/fund resolution, cross-checks, P&L sign, derivation, duplicates, accounts
       ─► confirmation table + questions  ──(user edits/confirms)──►  Holding(verified=True)
       ─► run_doctor:
            PriceChain (EOD ▸ upload ▸ manual, staleness, conflicts)
            research_stock × 7 analysts ─► scores, evidence, contradictions, thesis, fair value
            PortfolioContext ─► look-through, concentration, correlation, health scores
            classify (8 actions) ─► sizing quantities ─► tax/cost comparison
            audit_action (independent recomputation; can reject/modify) ─► check_constraints
            restructure (current vs proposed)
       ─► report JSON ─► UI / print-to-PDF ─► Journal (proposals as "proposed")
```

## Modules

| Module | Responsibility |
|---|---|
| `extraction/normalize.py` | Number parsing (₹, lakh/crore grouping, parentheses, Cr/L/K), header synonyms, PII redaction, account fingerprints, dates |
| `extraction/ocr.py` | Image preprocessing, layout classification, OCR backends (static, Tesseract, Claude vision) |
| `extraction/parsers.py` | CSV, Excel, PDF text, OCR line tables, mobile card layouts, structured vision rows |
| `extraction/validate.py` | Symbol and fund master resolution, cross-checks, derivation, duplicate and account logic |
| `extraction/pipeline.py` | `ExtractionSession`: files to confirmation table to verified holdings |
| `engines/quant.py` | Return and risk mathematics, Monte Carlo |
| `engines/sizing.py` | Trim, exit and averaging quantities with step-by-step working |
| `engines/tax.py` | Versioned capital-gains rules, FIFO lots, cost schedule, exit-strategy comparison |
| `engines/corporate_actions.py` | Split and bonus adjustment; detection of unadjusted uploads |
| `research/data.py` | Price providers with failover; fundamentals and fund-disclosure stores |
| `research/analysts.py` | Seven analysts, evidence, contradictions, thesis health, valuation |
| `doctor/audit.py` | Positions, look-through, concentration, correlation, health scores |
| `doctor/actions.py` | Classification, averaging checklist, watchlist triggers |
| `doctor/auditor.py` | Independent reviewer of each action and of the plan |
| `doctor/restructure.py` | Proposed portfolio and before/after comparison |
| `builder/*` | Mode A: risk capacity, IPS, goals, allocation, selection, alternatives |
| `security/filestore.py` | Encrypted, per-user, expiring storage |
| `journal/journal.py` | Proposals, decisions, accountability, monitoring alerts |
| `api/app.py` | FastAPI on 127.0.0.1, serves `web/` |

## Extending to other markets

Market-specific parts are isolated:
- Tax rules (`TAX_RULES` keyed by residency and date).
- Cost schedule (`cost_schedule`).
- Symbol masters (`data/reference/*symbols.csv`).
- Price providers (anything with `name` and `quote()`).
- Market-cap buckets (`market_cap_bucket`).

Adding a market means adding those pieces. No engine changes are needed.
