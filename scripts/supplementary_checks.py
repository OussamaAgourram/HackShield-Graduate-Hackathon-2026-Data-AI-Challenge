"""Post-freeze supplementary measurements on the TEST split (read-only: nothing here changes the pipeline or its settings).

Adds the operational metrics RESULTS_EXPECTATIONS.md asks for that run_eval does not cover:
  * schema errors (EvidenceStore contract + DecisionRecord schema) over all test claims
  * regenerated / rejected arbiter outputs (rule arbiter: counted from the trace; LLM path is covered by unit tests)
  * per-stage failure rate (stage status in the trace)
  * "do the citations support the conclusion": an independent, semantic check written separately from the validator's L3.
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

import jsonschema

from vericlaim.config import REPO_ROOT
from vericlaim.evaluation.run_eval import run_split

OUT = REPO_ROOT / "results" / "evaluation" / "supplementary.json"
EV_SCHEMA = json.loads((REPO_ROOT / "contracts" / "evidence-store.schema.json").read_text())
REC_SCHEMA = json.loads((REPO_ROOT / "contracts" / "decision-record.schema.json").read_text())


def supports(res) -> tuple[bool, str]:
    r, st = res.record, res.store
    cites = set(r.citations)
    elig = st.get("ev-eligibility")
    ded = st.get("ev-policy-deductible")
    est = st.get("ev-pdf-estimate-amount")
    if r.decision == "covered":
        if not (elig and elig.attributes.get("eligible") is True):
            return False, "covered but eligibility is not True"
        if not {"ev-eligibility", "ev-pdf-estimate-amount", "ev-policy-deductible"} <= cites or not {"C-01", "C-05"} <= cites:
            return False, "covered but the amount / deductible / clauses are not all cited"
        want = max(0.0, est.attributes["amount_eur"] - ded.attributes["deductible_eur"])
        if r.eligible_amount_eur is None or abs(r.eligible_amount_eur - want) > 0.01:
            return False, "eligible amount != estimate - deductible"
        return True, ""
    if r.decision == "not_covered":
        if not (elig and elig.attributes.get("eligible") is False) or "ev-eligibility" not in cites:
            return False, "not_covered without a cited False eligibility"
        if not (cites & {"C-01", "C-02"}):
            return False, "not_covered without a cited exclusion / coverage clause"
        return True, ""
    # undetermined: must say why (a clause + a concrete reason) and cite the evidence behind that reason
    if not r.review_reasons:
        return False, "undetermined without a reason"
    if not r.clause_citations:
        # legitimate only as an explicit abstention: the contract has no clause for this peril, and the record says so
        if elig and elig.attributes.get("eligible") is None and any("not addressed by any clause" in x for x in r.review_reasons) \
                and {"ev-eligibility", "ev-form-incident-type"} <= cites:
            return True, "abstention"
        return False, "undetermined without a clause and not an explicit abstention"
    if r.route == "fraud_review":
        material = [h for h in st.fraud.hits if h.material] or st.fraud.hits
        if not material:
            return False, "fraud_review without any fired signal"
        if not all(set(h.evidence_ids) <= cites for h in material):
            return False, "fraud_review: evidence behind a fired signal is not cited"
    return True, ""


def main() -> None:
    labels, rows, results = run_split("test", keep=True)
    n = len(results)
    ev_bad = rec_bad = 0
    stage_status: Counter = Counter()
    arbiter_attempts = Counter()
    sup_ok, sup_fail, abstentions = 0, Counter(), 0
    for cid, res in results.items():
        try:
            jsonschema.validate(res.store.to_contract_dict(), EV_SCHEMA)
        except jsonschema.ValidationError:
            ev_bad += 1
        try:
            jsonschema.validate(json.loads(res.record.to_json()), REC_SCHEMA)
        except jsonschema.ValidationError:
            rec_bad += 1
        for t in res.record.trace:
            stage_status[(t.name, t.status)] += 1
        arbiter_attempts["citation_invalid"] += any(e.state.value == "citation_invalid" for e in res.record.errors)
        ok, why = supports(res)
        sup_ok += ok
        if not ok:
            sup_fail[why] += 1
        elif why == "abstention":
            abstentions += 1
    failed = {f"{a}": c for (a, s), c in stage_status.items() if s == "failed"}
    out = {
        "n_test_claims": n,
        "evidence_store_schema_errors": ev_bad, "decision_record_schema_errors": rec_bad,
        "arbiter_outputs_rejected_or_regenerated": arbiter_attempts["citation_invalid"],
        "stage_failures": failed, "stage_failure_rate": sum(failed.values()) / (n * len({a for a, _ in stage_status})),
        "stage_status_counts": {f"{a}:{s}": c for (a, s), c in sorted(stage_status.items())},
        "citations_support_conclusion": {"rate": sup_ok / n, "n_ok": sup_ok, "of_which_explicit_abstentions": abstentions, "failures": dict(sup_fail)},
    }
    OUT.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "stage_status_counts"}, indent=1))


if __name__ == "__main__":
    main()
