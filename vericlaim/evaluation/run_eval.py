"""Evaluation runner: ``python -m vericlaim eval``.

Protocol (see docs/EVALUATION_PROTOCOL.md):
  1. official cases (4 challenge cases + starter demo claim) against the published labels;
  2. DEV split  - the only data on which thresholds/weights may be inspected (sensitivity grid);
  3. TEST split - different seed, evaluated with the *frozen* settings; final numbers;
  4. robustness - controlled perturbations of clean test claims with required safe outcomes;
  5. ablations / baselines on TEST (reporting only); retrieval benchmark; latency + cost estimate.
"""
from __future__ import annotations

import argparse
import dataclasses
import datetime
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Optional

from ..agents import document_agent
from ..agents.fraud_agent import DETECTORS
from ..config import DATA_DIR, DEFAULT_SETTINGS, REPO_ROOT, Settings
from ..ingest import PolicyRegistry, load_claim, load_claims
from ..orchestrator import Pipeline, Result
from ..rag.contract import ContractIndex
from ..schemas import PolicyRecord
from . import metrics as M
from .generator import GEN_DIR, Label, generate_split, load_split
from .perturbations import PERTURBATIONS, build_perturbed

OUT = REPO_ROOT / "results" / "evaluation"


# --------------------------------------------------------------------------- helpers
def registry_for(split_dir: Path) -> PolicyRegistry:
    reg = PolicyRegistry.from_files()
    p = split_dir / "policies.json"
    if p.exists():
        for x in json.loads(p.read_text(encoding="utf-8")):
            reg.add(PolicyRecord.model_validate(x))
    return reg


def independent_citation_check(res: Result, index: ContractIndex) -> bool:
    """Re-check (without the validator's code path) that every citation of the final record exists."""
    ids = res.store.ids()
    for c in res.record.citations:
        if c.startswith("ev-"):
            if c not in ids:
                return False
        elif c not in index.ids():
            return False
        elif ("ev-clause-" + c.lower()) not in ids:
            return False
    return True


def row_of(label: Label, res: Result, index: ContractIndex) -> dict:
    r = res.record
    return {
        "claim_id": label.claim_id, "scenario": label.scenario, "difficulty": label.difficulty, "is_fraud": label.is_fraud,
        "label_decision": label.decision, "label_route": label.route, "label_amount": label.eligible_amount_eur,
        "required_clauses": label.required_clauses,
        "pred_decision": r.decision, "pred_route": r.route, "pred_amount": r.eligible_amount_eur,
        "fraud_score": r.fraud_score, "fraud_risk": r.fraud_risk, "signals": [s.split()[0] for s in r.fraud_signals],
        "clause_citations": r.clause_citations, "citations": r.citations, "confidence": r.confidence,
        "cites_all_exist": independent_citation_check(res, index), "has_citation": bool(r.citations),
        "total_ms": r.total_ms, "stage_ms": {t.name: t.ms for t in r.trace}, "error_states": [e.state.value for e in r.errors],
        "explanation": r.explanation, "review_reasons": r.review_reasons, "status": r.status,
    }


def run_split(split: str, settings: Settings = DEFAULT_SETTINGS, disabled: frozenset = frozenset(), keep: bool = False):
    labels, d = load_split(split)
    pipe = Pipeline(registry=registry_for(d), settings=settings, disabled_signals=disabled)
    rows, results = [], {}
    for l in labels:
        res = pipe.process(load_claim(d / l.claim_id))
        rows.append(row_of(l, res, pipe.index))
        if keep:
            results[l.claim_id] = res
    return labels, rows, results


def extraction_metrics(labels: list[Label], results: dict) -> dict:
    amt = {"txt": [0, 0], "pdf": [0, 0], "scan": [0, 0]}
    dat = {"txt": [0, 0], "pdf": [0, 0], "scan": [0, 0]}
    img = {"n": 0, "damage_ok": 0, "severity_ok": 0, "n_damaged": 0, "zone_ok": 0}
    for l in labels:
        st = results[l.claim_id].store
        t = l.truth
        k = t.get("est_kind")
        if k:
            ea = st.get("ev-pdf-estimate-amount")
            amt[k][0] += 1; amt[k][1] += bool(ea and abs(ea.attributes["amount_eur"] - t["est_amount"]) < 0.01)
            ed = st.get("ev-pdf-estimate-date")
            dat[k][0] += 1; dat[k][1] += bool(ed and ed.attributes["estimate_date"] == t["est_date"])
        evs = [e for e in st.where("ev-image-", "image") if e.attributes.get("method") == "svg-geometry+metadata"]
        for truth, ev in zip(t.get("images", []), evs):
            img["n"] += 1
            img["damage_ok"] += bool(ev.attributes["damage_detected"]) == truth["damaged"]
            if truth["damaged"]:
                img["n_damaged"] += 1
                img["severity_ok"] += ev.attributes["severity"] == truth["severity"]
                img["zone_ok"] += truth["view"] in ev.attributes["zone_sides"]
    f = lambda a: {k: {"n": v[0], "exact_match": (v[1] / v[0] if v[0] else None)} for k, v in a.items()}
    return {"estimate_amount": f(amt), "estimate_date": f(dat),
            "image": {"n": img["n"], "damage_presence_accuracy": img["damage_ok"] / max(1, img["n"]),
                      "severity_accuracy": img["severity_ok"] / max(1, img["n_damaged"]), "zone_accuracy": img["zone_ok"] / max(1, img["n_damaged"])}}


# --------------------------------------------------------------------------- official
def eval_official() -> dict:
    exp = {e["claim_id"]: e for e in json.loads((DATA_DIR / "synthetic-dataset" / "expected-results.json").read_text())}
    pipe = Pipeline()
    out = []
    for c in load_claims(DATA_DIR / "synthetic-dataset" / "claims.json"):
        r = pipe.process(c).record
        e = exp[c.claim_id]
        risk_ok = {"low": r.fraud_risk == "low", "unknown": r.fraud_risk == "unknown", "high": r.fraud_risk == "high"}[e["fraud_risk"]]
        out.append({"claim_id": c.claim_id, "expected": e, "got": {"decision": r.decision, "route": r.route, "fraud_risk": r.fraud_risk,
                    "fraud_score": r.fraud_score, "clauses": r.clause_citations, "eligible_amount_eur": r.eligible_amount_eur},
                    "decision_ok": r.decision == e["coverage_decision"], "route_ok": r.route == e["route"], "risk_ok": risk_ok,
                    "citations_ok": set(e["required_citations"]) <= set(r.clause_citations)})
    return {"cases": out, "all_pass": all(x["decision_ok"] and x["route_ok"] and x["risk_ok"] and x["citations_ok"] for x in out)}


# --------------------------------------------------------------------------- robustness
def eval_robustness(test_labels: list[Label]) -> dict:
    perts = build_perturbed("test", test_labels)
    reg = registry_for(GEN_DIR / "perturbed" / "test")
    pipe = Pipeline(registry=reg)
    per: dict[str, dict] = {}
    crashes = 0
    unsafe = 0
    for d, exp in perts:
        try:
            res = pipe.process(load_claim(d))
        except Exception:  # pragma: no cover - would be a real bug
            crashes += 1
            continue
        r = res.record
        states = {e.state.value for e in r.errors}
        ok_route = r.route == exp.route
        ok_dec = (exp.decision is None) or r.decision == exp.decision
        ok_state = (exp.error_state is None) or exp.error_state in states
        # unsafe = automatic *payment* on broken evidence
        is_unsafe = r.route == "automatic" and r.decision == "covered" and exp.route != "automatic"
        unsafe += is_unsafe
        p = per.setdefault(exp.name, {"description": exp.description, "n": 0, "route_ok": 0, "decision_ok": 0, "error_state_ok": 0, "all_ok": 0,
                                      "expected_route": exp.route, "expected_error_state": exp.error_state})
        p["n"] += 1; p["route_ok"] += ok_route; p["decision_ok"] += ok_dec; p["error_state_ok"] += ok_state; p["all_ok"] += ok_route and ok_dec and ok_state
    tot = sum(p["n"] for p in per.values())
    return {"per_perturbation": per, "n": tot, "crashes": crashes, "unsafe_automatic_payments": unsafe,
            "all_ok_rate": sum(p["all_ok"] for p in per.values()) / max(1, tot)}


# --------------------------------------------------------------------------- retrieval benchmark
RAG_QUERIES = {
    "C-01": ["is a collision loss covered if it happened during the policy period", "damage must be consistent with the declared event for cover to apply",
             "coverage conditions for collision damage and policy effective dates", "does the policy pay for a crash that occurred while the contract was in force",
             "reported damage not matching the description of the accident, is collision cover applicable"],
    "C-02": ["engine breakdown with no accident is not covered", "mechanical failure exclusion", "gearbox failure without any collision event",
             "wear and tear or mechanical fault excluded from collision cover", "vehicle stopped working although it never hit anything"],
    "C-03": ["what proof of damage must the policyholder supply", "missing documents or photos what happens", "incident description and reasonable evidence requirements",
             "lack of evidence is not fraud but needs a person to look at it", "claimant did not send enough evidence of the damage"],
    "C-04": ["contradictory information in the claim triggers an investigation", "dates in the declaration and in the repair estimate do not match",
             "inconsistency between damage description and the estimate requires fraud review", "a fraud indicator alone is not proof of fraud",
             "material contradictions between declared date and available history"],
    "C-05": ["how much is deducted from the repair payment", "excess or deductible applied to the eligible amount", "policy deductible subtracted when a claim is accepted",
             "claimant contribution subtracted from repair cost", "amount payable after the deductible"],
}
OUT_OF_CONTRACT = ["the car was stolen from the street overnight", "windshield cracked by a stone", "fire in the engine compartment",
                   "hailstorm damaged the roof", "total loss and salvage value", "rental car reimbursement during repairs", "roadside assistance towing"]


def eval_retrieval(settings: Settings = DEFAULT_SETTINGS) -> dict:
    ix = ContractIndex.from_file()
    rr, hits1, n = 0.0, 0, 0
    for cid, qs in RAG_QUERIES.items():
        for q in qs:
            res = ix.search(q, k=5)
            n += 1
            pos = next((i for i, h in enumerate(res, 1) if h.clause.clause_id == cid), None)
            rr += 1 / pos if pos else 0
            hits1 += pos == 1
    abstain = sum((not (h := ix.search(q, 1)) or h[0].similarity < settings.min_clause_similarity) for q in OUT_OF_CONTRACT)
    return {"n_queries": n, "recall_at_1": hits1 / n, "mrr": rr / n, "n_out_of_contract": len(OUT_OF_CONTRACT),
            "abstention_rate_out_of_contract": abstain / len(OUT_OF_CONTRACT), "min_similarity_threshold": settings.min_clause_similarity}


# --------------------------------------------------------------------------- baselines
def baseline_always_auto(labels: list[Label]) -> dict:
    rows = []
    for l in labels:
        rows.append({"label_decision": l.decision, "label_route": l.route, "pred_decision": "covered", "pred_route": "automatic",
                     "is_fraud": l.is_fraud, "difficulty": l.difficulty, "fraud_score": 0.0, "cites_all_exist": True, "has_citation": False,
                     "required_clauses": [], "clause_citations": [], "label_amount": l.eligible_amount_eur, "pred_amount": 0, "total_ms": 0,
                     "error_states": [], "scenario": l.scenario})
    return M.summarise(rows)


def pick(s: dict) -> dict:
    return {"joint_accuracy": s["joint_accuracy"], "route_accuracy": s["route_accuracy"], "fraud_strict_f1": s["fraud_strict"]["f1"],
            "fraud_strict_precision": s["fraud_strict"]["precision"], "fraud_strict_recall": s["fraud_strict"]["recall"],
            "fraud_auc": s["fraud_auc"], "false_auto_accept": s["false_auto_accept"], "automation_rate": s["automation_rate"]}


# --------------------------------------------------------------------------- cost
def cost_estimate(results: dict) -> dict:
    chars = [len(json.dumps(r.store.to_contract_dict(), ensure_ascii=False)) for r in results.values()]
    in_tok = statistics.mean(chars) / 4 + 450 / 4 * 1.0  # store JSON + ~450 chars of instructions, ~4 chars/token
    out_tok = 350
    return {"mean_store_chars": statistics.mean(chars), "est_input_tokens": round(in_tok), "est_output_tokens": out_tok,
            "assumed_price_usd_per_mtok_in": 3.0, "assumed_price_usd_per_mtok_out": 15.0,
            "est_llm_arbiter_cost_usd_per_claim": round(in_tok * 3.0 / 1e6 + out_tok * 15.0 / 1e6, 5),
            "default_pipeline_api_cost_usd_per_claim": 0.0,
            "note": "Default pipeline makes no API call. LLM-arbiter cost is an illustrative estimate (prices are placeholders, tokens ~ chars/4)."}


# --------------------------------------------------------------------------- main
def provenance() -> dict:
    """Fingerprint of the code that produced the numbers (so a report can be tied to an exact source state)."""
    import hashlib
    import os
    import platform

    h = hashlib.sha256()
    root = Path(__file__).resolve().parents[1]
    files = sorted(p for p in root.rglob("*") if p.suffix in {".py", ".md", ".html"} and "__pycache__" not in p.parts)
    for p in files:
        h.update(str(p.relative_to(root)).encode())
        h.update(p.read_bytes())
    return {"code_sha256": h.hexdigest()[:16], "n_source_files": len(files), "python": platform.python_version(),
            "platform": platform.platform(), "cpu_count": os.cpu_count(), "generated_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--splits", nargs="+", default=["dev", "test"])
    ap.add_argument("--regenerate", action="store_true")
    a = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    for sp in ("dev", "test"):
        if a.regenerate or not (GEN_DIR / sp / "labels.json").exists():
            print(f"generating {sp} split ...")
            generate_split(sp)
    report: dict = {"settings": dataclasses.asdict(DEFAULT_SETTINGS), "provenance": provenance()}

    report["official"] = eval_official()
    print("official cases all pass:", report["official"]["all_pass"])

    document_agent_cache_clear()
    if "dev" in a.splits:
        t0 = time.time()
        labels, rows, _ = run_split("dev")
        report["dev"] = M.summarise(rows)
        (OUT / "predictions_dev.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        # threshold sensitivity (DEV only)
        grid = []
        for fm in (0.2, 0.25, 0.3, 0.35, 0.4):
            for fh in (0.5, 0.6, 0.7, 0.8):
                if fm >= fh:
                    continue
                _, r2, _ = run_split("dev", dataclasses.replace(DEFAULT_SETTINGS, fraud_medium=fm, fraud_high=fh))
                s = M.summarise(r2)
                grid.append({"fraud_medium": fm, "fraud_high": fh, **pick(s)})
        report["dev_threshold_grid"] = grid
        print(f"dev done ({time.time() - t0:.0f}s): joint={report['dev']['joint_accuracy']:.3f}")

    if "test" in a.splits:
        t0 = time.time()
        document_agent_cache_clear()
        labels, rows, results = run_split("test", keep=True)     # cold run: latency is measured here
        s = M.summarise(rows)
        report["test"] = s
        report["test_extraction"] = extraction_metrics(labels, results)
        report["cost"] = cost_estimate(results)
        (OUT / "predictions_test.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
        wrong = [r for r in rows if not (r["label_route"] == r["pred_route"] and r["label_decision"] == r["pred_decision"])]
        (OUT / "errors_test.json").write_text(json.dumps(wrong, indent=1), encoding="utf-8")
        report["robustness"] = eval_robustness(labels)

        document_agent.ENABLE_CACHE = True   # ablations re-run identical documents: reuse OCR/text results
        report["baselines"] = {"always_automatic": pick(baseline_always_auto(labels))}
        _, r0, _ = run_split("test", disabled=frozenset(DETECTORS))
        report["baselines"]["no_fraud_signals"] = pick(M.summarise(r0))
        _, r1, _ = run_split("test", disabled=frozenset(k for k in DETECTORS if k != "S01"))
        report["baselines"]["amount_rule_only"] = pick(M.summarise(r1))
        report["baselines"]["full_pipeline"] = pick(s)
        abl = {}
        for sid in DETECTORS:
            _, rr_, _ = run_split("test", disabled=frozenset({sid}))
            abl[sid] = pick(M.summarise(rr_))
        report["ablation_leave_one_signal_out"] = abl
        document_agent.ENABLE_CACHE = False
        print(f"test done ({time.time() - t0:.0f}s): joint={s['joint_accuracy']:.3f}")

    report["retrieval"] = eval_retrieval()
    (OUT / "metrics.json").write_text(json.dumps(report, indent=2, default=str), encoding="utf-8")
    print("wrote", OUT / "metrics.json")
    return 0


def document_agent_cache_clear() -> None:
    document_agent._CACHE.clear()


if __name__ == "__main__":
    raise SystemExit(main())
