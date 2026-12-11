"""Command line interface: ``python -m vericlaim <command>`` (or the ``vericlaim`` script)."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import DATA_DIR, REPO_ROOT
from .ingest import load_claim, load_claims
from .orchestrator import Pipeline, Result, save_result
from .schemas import DecisionRecord, EvidenceStore

OFFICIAL = [DATA_DIR / "synthetic-dataset" / "claims.json", DATA_DIR / "sample-claim"]


def card(r: DecisionRecord, verbose: bool = True) -> str:
    bar = "=" * 78
    lines = [bar, f" {r.claim_id}   decision={r.decision.upper()}   route={r.route.upper()}   status={r.status}", bar,
             f" fraud score : {r.fraud_score:.2f}  (risk: {r.fraud_risk})   confidence: {r.confidence:.2f}"]
    if r.eligible_amount_eur is not None:
        lines.append(f" eligible    : {r.eligible_amount_eur:,.2f} EUR" + (f"  (deductible {r.deductible_eur:,.0f} EUR)" if r.deductible_eur else ""))
    lines.append(f" citations   : {', '.join(r.citations)}")
    if r.fraud_signals:
        lines.append(" signals     :")
        lines += [f"   - {s}" for s in r.fraud_signals]
    if r.review_reasons:
        lines.append(" review      : " + " | ".join(r.review_reasons))
    errs = [e for e in r.errors if e.state.value != "needs_human_review"]
    if errs:
        lines.append(" errors      :")
        lines += [f"   - {e.state.value} @ {e.stage}: {e.detail}" for e in errs]
    if verbose:
        lines += ["", " explanation :", _wrap(r.explanation, 78, "   ")]
        lines += ["", f" latency     : {r.total_ms:.0f} ms   " + "  ".join(f"{t.name}={t.ms:.0f}ms" for t in r.trace if t.status != "skipped")]
    return "\n".join(lines)


def _wrap(text: str, width: int, indent: str) -> str:
    import textwrap

    return textwrap.fill(text, width=width, initial_indent=indent, subsequent_indent=indent)


def _claims_from(path: str):
    p = Path(path)
    return load_claims(p) if p.is_file() or (p / "claim.json").exists() else [load_claim(p)]


def cmd_run(a: argparse.Namespace) -> int:
    pipe = Pipeline()
    out = Path(a.out) if a.out else None
    for claim in _claims_from(a.path):
        res = pipe.process(claim)
        print(res.record.to_json() if a.json else card(res.record))
        if out:
            save_result(res, out)
    return 0


def cmd_demo(a: argparse.Namespace) -> int:
    pipe = Pipeline()
    out = REPO_ROOT / "results" / "official"
    rows = []
    for src in OFFICIAL:
        for claim in _claims_from(str(src)):
            res = pipe.process(claim)
            save_result(res, out)
            print(card(res.record, verbose=a.verbose))
            rows.append(res.record)
    ex = next((r for r in rows if r.claim_id == "CLM-SYN-001"), None)
    if ex:
        (REPO_ROOT / "results" / "example-decision.json").write_text(ex.to_json(), encoding="utf-8")
    print("\nSummary")
    print(f"{'claim':14s} {'decision':13s} {'route':13s} {'fraud':>5s} {'risk':8s} citations")
    for r in rows:
        print(f"{r.claim_id:14s} {r.decision:13s} {r.route:13s} {r.fraud_score:5.2f} {r.fraud_risk:8s} {', '.join(r.clause_citations)}")
    print(f"\nWritten to {out}")
    return 0


def cmd_blind(a: argparse.Namespace) -> int:
    """Re-run ONLY the arbiter + validator from a saved EvidenceStore JSON (no raw claim files needed)."""
    from .agents.arbiter import RuleArbiter
    from .rag.contract import ContractIndex
    from .validator import validate_draft

    store = EvidenceStore.load(Path(a.store))
    index = ContractIndex.from_file()
    draft = RuleArbiter().decide(store)
    issues = validate_draft(draft, store, index)
    print(json.dumps({"claim_id": store.claim_id, "decision": draft.decision, "route": draft.route,
                      "eligible_amount_eur": draft.eligible_amount_eur, "validator_issues": [str(i) for i in issues],
                      "explanation": " ".join(s.text for s in draft.rationale)}, indent=2))
    return 1 if issues else 0


def cmd_eval(a: argparse.Namespace) -> int:
    from .evaluation.run_eval import main as eval_main

    return eval_main(["--splits", *a.splits] + (["--regenerate"] if a.regenerate else []))


def cmd_serve(a: argparse.Namespace) -> int:  # pragma: no cover
    import uvicorn

    uvicorn.run("vericlaim.api:app", host=a.host, port=a.port, reload=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="vericlaim", description="Explainable auto-insurance claim triage")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="process a claim folder / claim.json / dataset claims.json")
    r.add_argument("path"); r.add_argument("--out", help="directory for decision + evidence store JSON"); r.add_argument("--json", action="store_true")
    r.set_defaults(fn=cmd_run)
    d = sub.add_parser("demo", help="process the 4 official synthetic cases + the starter demo claim")
    d.add_argument("-v", "--verbose", action="store_true"); d.set_defaults(fn=cmd_demo)
    b = sub.add_parser("blind-check", help="run only the arbiter on a saved EvidenceStore (proves it needs no raw files)")
    b.add_argument("store"); b.set_defaults(fn=cmd_blind)
    e = sub.add_parser("eval", help="generate the dev/test splits and compute metrics")
    e.add_argument("--splits", nargs="+", default=["dev", "test"]); e.add_argument("--regenerate", action="store_true"); e.set_defaults(fn=cmd_eval)
    s = sub.add_parser("serve", help="start the demo web app (needs the 'api' extra)")
    s.add_argument("--host", default="127.0.0.1"); s.add_argument("--port", type=int, default=8000); s.set_defaults(fn=cmd_serve)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
