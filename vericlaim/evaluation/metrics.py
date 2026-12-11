"""Metrics (pure functions; no sklearn needed)."""
from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from typing import Iterable, Optional

ROUTES = ["automatic", "human_review", "fraud_review"]
DECISIONS = ["covered", "not_covered", "undetermined"]


def confusion(pairs: Iterable[tuple[str, str]], labels: list[str]) -> dict:
    m = {a: {b: 0 for b in labels} for a in labels}
    for t, p in pairs:
        m[t][p] += 1
    return m


def prf(tp: int, fp: int, fn: int) -> dict:
    p = tp / (tp + fp) if tp + fp else None
    r = tp / (tp + fn) if tp + fn else None
    f = 2 * p * r / (p + r) if p and r else (0.0 if p is not None and r is not None else None)
    return {"precision": p, "recall": r, "f1": f, "tp": tp, "fp": fp, "fn": fn}


def roc_auc(scores: list[float], y: list[int]) -> Optional[float]:
    """Mann-Whitney AUC with tie correction."""
    pos = [s for s, t in zip(scores, y) if t]
    neg = [s for s, t in zip(scores, y) if not t]
    if not pos or not neg:
        return None
    gt = sum(1 for p in pos for n in neg if p > n)
    eq = sum(1 for p in pos for n in neg if p == n)
    return (gt + 0.5 * eq) / (len(pos) * len(neg))


def percentile(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    if not xs:
        return 0.0
    k = (len(xs) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def summarise(rows: list[dict]) -> dict:
    """rows: one dict per claim with label_* and pred_* fields (see run_eval.row_of)."""
    n = len(rows)
    out: dict = {"n": n}
    out["decision_accuracy"] = sum(r["label_decision"] == r["pred_decision"] for r in rows) / n
    out["route_accuracy"] = sum(r["label_route"] == r["pred_route"] for r in rows) / n
    out["joint_accuracy"] = sum(r["label_decision"] == r["pred_decision"] and r["label_route"] == r["pred_route"] for r in rows) / n
    out["route_confusion"] = confusion([(r["label_route"], r["pred_route"]) for r in rows], ROUTES)
    out["decision_confusion"] = confusion([(r["label_decision"], r["pred_decision"]) for r in rows], DECISIONS)

    auto = [r for r in rows if r["pred_route"] == "automatic"]
    out["automation_rate"] = len(auto) / n
    out["human_review_rate"] = sum(r["pred_route"] == "human_review" for r in rows) / n
    out["fraud_review_rate"] = sum(r["pred_route"] == "fraud_review" for r in rows) / n
    out["non_automatic_rate"] = 1 - out["automation_rate"]
    out["auto_precision"] = (sum(r["label_route"] == "automatic" and r["label_decision"] == r["pred_decision"] for r in auto) / len(auto)) if auto else None
    # dangerous errors
    out["false_auto_accept"] = sum(1 for r in auto if r["pred_decision"] == "covered" and not (r["label_decision"] == "covered" and r["label_route"] == "automatic"))
    out["false_auto_decline"] = sum(1 for r in auto if r["pred_decision"] == "not_covered" and r["label_decision"] != "not_covered")
    out["missed_review"] = sum(1 for r in auto if r["label_route"] != "automatic")          # should have gone to a human
    out["unnecessary_review"] = sum(1 for r in rows if r["pred_route"] != "automatic" and r["label_route"] == "automatic")
    out["unnecessary_review_rate_on_automatable"] = out["unnecessary_review"] / max(1, sum(r["label_route"] == "automatic" for r in rows))

    # fraud
    y = [int(r["is_fraud"]) for r in rows]
    strict = [int(r["pred_route"] == "fraud_review") for r in rows]
    flagged = [int(r["pred_route"] != "automatic") for r in rows]
    def cm(pred):
        tp = sum(1 for a, b in zip(y, pred) if a and b); fp = sum(1 for a, b in zip(y, pred) if not a and b)
        fn = sum(1 for a, b in zip(y, pred) if a and not b); tn = sum(1 for a, b in zip(y, pred) if not a and not b)
        return {**prf(tp, fp, fn), "tn": tn}
    out["fraud_strict"] = cm(strict)       # route == fraud_review
    out["fraud_flagged_any_review"] = cm(flagged)   # any non-automatic route
    out["fraud_auc"] = roc_auc([r["fraud_score"] for r in rows], y)
    easy = [r for r in rows if r["is_fraud"] and r["difficulty"] == "easy"]
    hard = [r for r in rows if r["is_fraud"] and r["difficulty"] == "hard"]
    out["fraud_recall_easy"] = (sum(r["pred_route"] == "fraud_review" for r in easy) / len(easy)) if easy else None
    out["fraud_recall_hard"] = (sum(r["pred_route"] == "fraud_review" for r in hard) / len(hard)) if hard else None
    leg = [r["fraud_score"] for r in rows if not r["is_fraud"]]
    fr = [r["fraud_score"] for r in rows if r["is_fraud"]]
    out["score_stats"] = {"legit_mean": statistics.mean(leg) if leg else None, "fraud_mean": statistics.mean(fr) if fr else None,
                          "legit_p95": percentile(leg, 0.95) if leg else None, "fraud_median": statistics.median(fr) if fr else None}

    # traceability
    out["citation_exist_rate"] = sum(r["cites_all_exist"] for r in rows) / n
    out["decisions_without_citation"] = sum(not r["has_citation"] for r in rows)
    req = [r for r in rows if r["required_clauses"]]
    out["required_clause_recall"] = (sum(all(c in r["clause_citations"] for c in r["required_clauses"]) for r in req) / len(req)) if req else None

    # eligible amount
    amt = [r for r in rows if r["label_decision"] == "covered" and r["label_route"] == "automatic" and r["pred_decision"] == "covered"]
    out["amount_exact_match"] = (sum(abs((r["pred_amount"] or 0) - (r["label_amount"] or 0)) < 0.01 for r in amt) / len(amt)) if amt else None

    # latency
    lat = [r["total_ms"] for r in rows]
    out["latency_ms"] = {"mean": statistics.mean(lat), "median": statistics.median(lat), "p95": percentile(lat, 0.95), "max": max(lat)}
    # errors
    ec: Counter = Counter()
    for r in rows:
        for s in set(r["error_states"]):
            ec[s] += 1
    out["error_state_counts"] = dict(ec)
    per = defaultdict(lambda: [0, 0])
    for r in rows:
        per[r["scenario"]][0] += 1
        per[r["scenario"]][1] += r["label_route"] == r["pred_route"] and r["label_decision"] == r["pred_decision"]
    out["per_scenario_joint_accuracy"] = {k: {"n": v[0], "accuracy": v[1] / v[0]} for k, v in sorted(per.items())}
    return out
