"""Command line for Portfolio Intelligence AI, built to be driven from a Claude Code session.

    python -m pia.cli status
    python -m pia.cli sync
    python -m pia.cli doctor samples/demo_holdings.csv --age 35 --horizon 10 --risk moderate --confirm-all
    python -m pia.cli build --initial 500000 --monthly 20000 --age 32 --horizon 10 --income 120000 --expenses 60000
    python -m pia.cli import-fundamentals /path/to/RELIANCE.json --symbol RELIANCE
    python -m pia.cli agents            # list the agent team
    python -m pia.cli agents run market # run one agent now
    python -m pia.cli insights
    python -m pia.cli stock INFY        # verdict, forensic checks, reverse DCF, scenarios, kill criteria
    python -m pia.cli import-screener ~/Downloads/Infosys.xlsx --symbol INFY
    python -m pia.cli journal [--add INFY TCS]
    python -m pia.cli report INFY
    python -m pia.cli serve

All numbers are computed by the Python engine. Nothing is ever bought or sold.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

from .research.data import DATA_DIR

REPORTS = DATA_DIR / "reports"


def _rs(v) -> str:
    from .builder.expectations import rs
    return rs(v) if v is not None else "-"


def _profile(a):
    from .models import InvestorProfile
    if a.profile:
        d = json.loads(Path(a.profile).read_text())
    else:
        d = {}
    for k, attr in (("age", "age"), ("horizon_years", "horizon"), ("risk_tolerance", "risk"), ("monthly_income", "income"),
                    ("monthly_expenses", "expenses"), ("target_return_pct", "target"), ("monthly_investment", "monthly"),
                    ("emergency_fund_months", "emergency_months"), ("tax_slab_pct", "tax_slab")):
        v = getattr(a, attr, None)
        if v is not None:
            d[k] = v
    names = set(InvestorProfile.__dataclass_fields__)
    return InvestorProfile(**{k: v for k, v in d.items() if k in names})


def _save(kind: str, rep: dict) -> Path:
    REPORTS.mkdir(parents=True, exist_ok=True)
    p = REPORTS / f"{kind}-{datetime.now():%Y%m%d-%H%M%S}.json"
    p.write_text(json.dumps(rep, indent=1, default=str))
    return p


def _out(a, rep: dict, text: str) -> None:
    if a.json:
        print(json.dumps(rep, indent=1, default=str))
    else:
        print(text)


# ------------------------------------------------------------------ commands
def cmd_status(a):
    from .ai import claude_code
    from .agents import store
    from .market.sync import MarketSync
    m = MarketSync().status()
    pf = store.load_portfolio()
    ai = claude_code.status()
    rep = {"market": m, "ai": ai, "monitoring": store.settings(), "saved_portfolio": bool(pf)}
    _out(a, rep, "\n".join([
        f"Market data : last NSE session {m.get('last_session')} ({'current' if m.get('fresh') else 'stale'}), "
        f"{m.get('sessions')} sessions, AMFI NAV {m.get('nav_date')}",
        f"Claude Code : {'found' if ai['available'] else 'NOT found'} ({ai['how']})",
        f"Monitoring  : {'on' if rep['monitoring']['enabled'] else 'off'} · saved portfolio: {'yes' if pf else 'no'}",
        "Live intraday prices: not available (needs a broker API); end-of-day NSE/AMFI data is used."]))


def cmd_sync(a):
    from .market.sync import MarketSync
    res = MarketSync().run(include_nav=not a.no_nav)
    _out(a, res, f"Fetched {len(res.get('fetched_sessions', []))} session(s). "
                 f"{'Errors: ' + '; '.join(res['errors']) if res.get('errors') else 'No errors.'}")


def cmd_doctor(a):
    from .doctor.run import run_doctor
    from .extraction.pipeline import ExtractionSession
    s = ExtractionSession()
    for f in a.files:
        p = Path(f)
        rep = s.add_file(p.name, p.read_bytes(), cloud_ocr=a.claude_ocr)
        print(f"read {p.name}: {rep.rows_found} row(s) via {rep.engine or rep.kind}", file=sys.stderr)
        for w in rep.warnings:
            print(f"  ! {w}", file=sys.stderr)
    table = s.confirmation_table()
    pending = [h for h in table["holdings"] if not h.get("duplicate_of") and h["critical_unresolved"]]
    if pending and not a.confirm_all:
        print("These values need checking before any quantity can be proposed:")
        for h in pending:
            print(f"  - {h['fields'].get('name', {}).get('value')}: {', '.join(h['critical_unresolved'])}")
        for q in table["questions"][:10]:
            print(f"  ? {q['text']}")
        print("Check them against your broker statement, then re-run with --confirm-all.")
        sys.exit(2)
    if a.confirm_all:
        s.apply_edits([{"id": h["id"], "action": "confirm"} for h in table["holdings"] if not h.get("duplicate_of")])
    holdings = s.confirm()
    prof = _profile(a)
    other = {k: v for k, v in (("debt", a.other_debt), ("gold", a.other_gold)) if v}
    rep = run_doctor(holdings, prof, cash=a.cash or 0, other_assets=other)
    path = _save("doctor", rep)
    if a.monitor:
        from .agents import store
        pf = store.save_portfolio([store.holding_to_dict(h) for h in holdings],
                                  {k: getattr(prof, k) for k in prof.__dataclass_fields__ if k != "risk_capacity"},
                                  a.cash or 0, other)
        store.reanalyse(pf)
    sm = rep["summary"]
    lines = [f"Portfolio value {_rs(sm['current_market_value'])} · invested {_rs(sm['total_invested'])} · "
             f"P&L {_rs(sm['unrealised_pnl'])} · data confidence {sm['data_confidence']:.0f}/100",
             f"Risk level used: {rep['risk_profile']['governing']}"]
    if rep.get("expectation_check"):
        lines.append(f"Expectation check: {rep['expectation_check']['headline']}")
    lines.append("")
    for x in rep["actions"]:
        q = x.get("quantity") or {}
        chg = (f"{'-' if q.get('direction') == 'sell' else '+'}{int(q['suggested_qty'])}" if q.get("direction") in ("buy", "sell") else "")
        lines.append(f"  {x['symbol']:<12} {x['classification']:<24} {chg:>7}  {(x['reasons'] or [''])[0][:90]}")
    lines += ["", f"Full report: {path}"]
    if a.monitor:
        lines.append("Saved for monitoring (encrypted). Turn it on with: python -m pia.cli monitor --on")
    lines.append("Proposals only. Nothing is bought or sold.")
    _out(a, rep, "\n".join(lines))


def cmd_build(a):
    from .builder.build import build_portfolio
    prof = _profile(a)
    prof.monthly_investment = a.monthly or 0
    if a.goal_amount:
        prof.goals = [{"name": a.goal or "Goal", "amount": a.goal_amount, "years": a.goal_years or prof.horizon_years}]
    rep = build_portfolio(prof, a.initial or 0, a.monthly or 0)
    path = _save("build", rep)
    lines = [f"Risk level used: {rep['investor_profile']['risk']['governing']}"]
    if rep.get("expectation_check"):
        lines.append(f"Expectation check: {rep['expectation_check']['headline']}")
    lines.append("")
    for sec in rep.get("plan_sections", []):
        amt = f"({_rs(sec['amount_now'])} kept separately)" if sec["kind"] == "set_aside" else _rs(sec["amount_now"])
        lines.append(f"{sec['title']}: {amt} now, {_rs(sec['monthly'])}/month")
        for c in (sec.get("picks") or sec.get("candidates") or [])[:3]:
            price = c.get("price") or c.get("nav") or c.get("amount")
            lines.append(f"    - {c['name'][:60]} ({c.get('type', 'stock')}) {_rs(price) if price else ''}")
    lines += ["", f"Full plan: {path}", "Proposals only. Nothing is bought or sold."]
    _out(a, rep, "\n".join(lines))


def cmd_import_fundamentals(a):
    """Validate a fundamentals JSON (e.g. written by Claude Code after web research) and save it with provenance."""
    from .ai.research import save_fundamentals
    from .research.data import LocalEODProvider
    d = json.loads(Path(a.file).read_text())
    sym = (a.symbol or d.get("symbol") or "").upper()
    if not sym:
        sys.exit("give --symbol")
    h = LocalEODProvider().history(sym)
    res = save_fundamentals(d, sym, d.get("name", ""), h[-1][1] if h else None,
                            method="AI research in a Claude Code session (public web sources)")
    _out(a, res, (f"Saved {sym}: {res['years']} years, {res['sources']} sources." if res["saved"] else f"NOT saved {sym}.")
         + ("\nChecks: " + "; ".join(res["issues"]) if res["issues"] else ""))
    if not res["saved"]:
        sys.exit(1)


def cmd_agents(a):
    from .agents import scheduler
    if a.action == "run":
        if not a.key:
            sys.exit("agents run <key>")
        res = scheduler.run_agent(a.key)
        _out(a, res, json.dumps(res, indent=1, default=str))
        return
    st = scheduler.agent_status()
    _out(a, st, "\n".join(f"{x['key']:<14} {x['title']:<28} {'Claude' if x['ai'] else 'Python':<7} "
                          f"every {x['every_hours']}h  status={x['status']}" for x in st))


def cmd_monitor(a):
    from .agents import store
    if a.on or a.off:
        if a.on and not store.load_portfolio():
            sys.exit("Save a portfolio first: pia.cli doctor <files> ... --monitor")
        store.update_settings({"enabled": bool(a.on)})
    if a.language:
        store.update_settings({"language": a.language})
    s = store.settings()
    _out(a, s, f"Monitoring {'on' if s['enabled'] else 'off'} · brief language {s['language']}. "
               "Agents run while the app (python -m pia.cli serve) is open.")


def cmd_insights(a):
    from .agents import store
    rows = store.insights(limit=a.limit, symbol=a.symbol)
    _out(a, rows, "\n".join(f"{datetime.fromtimestamp(r['created']):%d %b %H:%M} [{r['severity']:<5}] {r['agent']:<13} "
                            f"{r['symbol'] or '-':<10} {r['title']}" + (f"\n{'':>34}{r['url']}" if r["url"] else "")
                            for r in rows) or "No findings yet.")


def cmd_stock(a):
    """One company: verdict, plain-language points and the deeper checks."""
    from .research.explain import stock_profile
    p = stock_profile(a.symbol)
    lines = [f"{p['name']} ({p['symbol']}) · {p.get('tier') or ''} · {p.get('industry') or ''}",
             f"Verdict: {p['research'].get('label', 'not researched')}", p.get("summary", "")]
    for title, key in (("The business", "fundamental_points"), ("Deeper checks", "deep_points"), ("Share price", "price_points")):
        if p.get(key):
            lines.append(f"\n{title}:")
            lines += [f"  [{x['tone']:<4}] {x['topic']}: {x['text']}" for x in p[key]]
    kc = (p.get("deep") or {}).get("kill_criteria") or {}
    if kc.get("criteria"):
        lines.append("\nKill criteria:")
        lines += [f"  {c['status']:<8} {c['text']}" for c in kc["criteria"]]
    lines += [f"\nNote: {c}" for c in p.get("contradictions", [])]
    _out(a, p, "\n".join(lines))


def cmd_report(a):
    """The plain-language research report, as text (or JSON with --json)."""
    from .research.report import build_report
    r = build_report(a.symbol)
    bl, pr = r["bottom_line"], r.get("price") or {}
    lines = [f"{r['name']} ({r['symbol']}) · equity research report in plain language · built {r['generated']}",
             f"Price ₹{pr.get('close', 0):,.2f} on {pr.get('date', '—')}" if pr else "No NSE price on file",
             f"\nBOTTOM LINE: {bl['title']}", f"  {bl['text']}", "\nIN ONE MINUTE:"]
    lines += [f"  - {x['text']}" for x in r["one_minute"]]
    if r["changes"].get("since"):
        lines.append(f"\nWHAT CHANGED SINCE {r['changes']['since']}:")
        lines += [f"  - {t}" for t in r["changes"]["items"]] or [f"  {r['changes']['text']}"]
    if r["scorecard"]:
        lines.append("\nSCORECARD:")
        lines += [f"  {s['label']:<28} {s['score']:>3}/100  {s['word']}" for s in r["scorecard"]]
    v = r["valuation"]
    for k in ("assumes", "weighted_text", "pe_text"):
        if v.get(k):
            lines.append(f"\n{v[k]}")
    if r["risks"]:
        lines.append("\nWHAT COULD GO WRONG:")
        lines += [f"  - {x['text']}" + (" (from AI research)" if x["source"] == "ai" else "") for x in r["risks"]]
    lines.append("\nNot investment advice. Rebuilt from the latest data each time it runs.")
    _out(a, r, "\n".join(lines))


def cmd_import_screener(a):
    from .research.screener_import import import_screener
    try:
        res = import_screener(a.symbol, Path(a.file).read_bytes())
    except ValueError as exc:
        sys.exit(f"Not imported: {exc}")
    _out(a, res, f"Imported {res['years']} years for {res['symbol']} ({res['name']})."
         + ("\nChecks: " + "; ".join(res["issues"]) if res["issues"] else ""))


def cmd_journal(a):
    from .research import journal
    if a.add:
        added = journal.add([{"symbol": s} for s in a.add], source="CLI")
        _out(a, added, "Added: " + (", ".join(e["symbol"] for e in added) or "nothing (needs researched data and an NSE price)"))
        return
    rv = journal.review()
    s = rv["summary"]
    pc = lambda x: "-" if x is None else f"{x * 100:+.1f}%"  # noqa: E731
    rows = [f"{e['added']}  {e['symbol']:<12} return {pc(e['return']):>7}  Nifty {pc(e['nifty_return']):>7}  "
            f"diff {pc(e['excess']):>7}  thesis {e['thesis']['status']}" for e in rv["entries"]]
    _out(a, rv, "\n".join(rows + ["", s["note"]]) if rows else "No journal entries yet. " + s["note"])


def cmd_serve(a):
    from .api.app import main
    main()


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="pia", description="Portfolio Intelligence AI (decision support, no trading)")
    ap.add_argument("--json", action="store_true", help="print JSON instead of text")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def profile_args(p):
        p.add_argument("--profile", help="JSON file with investor profile fields")
        p.add_argument("--age", type=int); p.add_argument("--horizon", type=float, help="years")
        p.add_argument("--risk", choices=["conservative", "moderate", "aggressive"])
        p.add_argument("--income", type=float, help="Rs per month"); p.add_argument("--expenses", type=float, help="Rs per month")
        p.add_argument("--target", type=float, help="expected return, % per year")
        p.add_argument("--emergency-months", dest="emergency_months", type=float)
        p.add_argument("--tax-slab", dest="tax_slab", type=float)
        p.add_argument("--monthly", type=float, help="Rs per month you will invest")

    sub.add_parser("status").set_defaults(fn=cmd_status)
    p = sub.add_parser("sync"); p.add_argument("--no-nav", action="store_true"); p.set_defaults(fn=cmd_sync)
    p = sub.add_parser("doctor"); p.add_argument("files", nargs="+"); profile_args(p)
    p.add_argument("--cash", type=float); p.add_argument("--other-debt", dest="other_debt", type=float)
    p.add_argument("--other-gold", dest="other_gold", type=float)
    p.add_argument("--confirm-all", action="store_true", help="you checked every value against your statement")
    p.add_argument("--claude-ocr", action="store_true", help="read screenshots with Claude (your Claude Code login)")
    p.add_argument("--monitor", action="store_true", help="save (encrypted) for the agent team")
    p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("build"); profile_args(p); p.add_argument("--initial", type=float)
    p.add_argument("--goal"); p.add_argument("--goal-amount", dest="goal_amount", type=float)
    p.add_argument("--goal-years", dest="goal_years", type=float); p.set_defaults(fn=cmd_build)
    p = sub.add_parser("import-fundamentals"); p.add_argument("file"); p.add_argument("--symbol")
    p.set_defaults(fn=cmd_import_fundamentals)
    p = sub.add_parser("agents"); p.add_argument("action", nargs="?", choices=["list", "run"], default="list")
    p.add_argument("key", nargs="?"); p.set_defaults(fn=cmd_agents)
    p = sub.add_parser("monitor"); p.add_argument("--on", action="store_true"); p.add_argument("--off", action="store_true")
    p.add_argument("--language", choices=["English", "Hindi", "Hinglish"]); p.set_defaults(fn=cmd_monitor)
    p = sub.add_parser("insights"); p.add_argument("--limit", type=int, default=30); p.add_argument("--symbol")
    p.set_defaults(fn=cmd_insights)
    p = sub.add_parser("stock", help="one company: verdict, plain-language points, forensic, valuation, kill criteria")
    p.add_argument("symbol"); p.set_defaults(fn=cmd_stock)
    p = sub.add_parser("report", help="full plain-language research report for one company")
    p.add_argument("symbol")
    p.set_defaults(fn=cmd_report)
    p = sub.add_parser("import-screener", help="import a Screener.in 'Export to Excel' file for one company")
    p.add_argument("file"); p.add_argument("--symbol", required=True); p.set_defaults(fn=cmd_import_screener)
    p = sub.add_parser("journal", help="pick journal: ideas tracked against Nifty 50")
    p.add_argument("--add", nargs="+", metavar="SYMBOL"); p.set_defaults(fn=cmd_journal)
    sub.add_parser("serve").set_defaults(fn=cmd_serve)
    return ap


def main(argv=None):
    a = parser().parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
