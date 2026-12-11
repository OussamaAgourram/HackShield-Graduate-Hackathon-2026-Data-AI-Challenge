"""The 4 supplied synthetic claims must reproduce `expected-results.json`; the demo claim must be an automatic approval."""
import json

import pytest
from jsonschema import validate

from vericlaim.config import REPO_ROOT

IDS = ["CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004"]


@pytest.mark.parametrize("cid", IDS)
def test_matches_expected(official, expected, cid):
    r, e = official[cid].record, expected[cid]
    assert r.decision == e["coverage_decision"]
    assert r.route == e["route"]
    assert r.fraud_risk == e["fraud_risk"]
    assert set(e["required_citations"]) <= set(r.clause_citations)


@pytest.mark.parametrize("cid", IDS + ["CLM-DEMO-001"])
def test_every_decision_is_explained_and_traceable(official, cid):
    r = official[cid].record
    store_ids = {e.evidence_id for e in official[cid].store.evidences}
    assert r.explanation.strip() and r.rationale
    assert r.letter.strip()
    for step in r.rationale:
        assert step.cites, f"rationale step {step.step!r} cites nothing"
    # every non-clause citation is a real evidence id of the store
    assert all(c in store_ids or c in r.clause_citations for c in r.citations)
    assert 0.0 <= r.confidence <= 1.0 and 0.0 <= r.fraud_score <= 1.0


def test_covered_claim_amount(official):
    r = official["CLM-SYN-001"].record
    assert r.decision == "covered" and r.route == "automatic"
    assert [e for e in r.errors if e.state.value != "needs_human_review"] == []
    # payable = estimate - deductible, never negative
    assert r.eligible_amount_eur is not None and r.deductible_eur is not None
    assert r.eligible_amount_eur >= 0
    est = next(e for e in official["CLM-SYN-001"].store.evidences if e.evidence_id == "ev-pdf-estimate-amount")
    assert r.eligible_amount_eur == pytest.approx(max(0.0, est.attributes["amount_eur"] - r.deductible_eur))


def test_missing_document_is_a_gap_not_a_guess(official):
    r = official["CLM-SYN-002"].record
    assert r.decision == "undetermined" and r.route == "human_review"
    assert r.fraud_risk == "unknown"           # not "low": absence of evidence is not evidence of absence
    assert "C-03" in r.clause_citations
    assert r.needs_human_review


def test_contradictions_are_cited(official):
    r = official["CLM-SYN-003"].record
    assert r.fraud_risk == "high" and r.route == "fraud_review"
    assert {"C-01", "C-04"} <= set(r.clause_citations)
    assert r.fraud_signals                       # human-readable signal list
    assert "additional verification" in r.letter.lower()
    assert "accus" not in r.letter.lower()       # the letter must never accuse the policyholder


def test_exclusion_is_final_without_fraud_scoring_the_payout(official):
    r = official["CLM-SYN-004"].record
    assert r.decision == "not_covered" and r.route == "automatic"
    assert "C-02" in r.clause_citations


def test_demo_claim_reproduces_starter_evidence_ids(official):
    ids = {e.evidence_id for e in official["CLM-DEMO-001"].store.evidences}
    assert {"ev-image-left-side-damage", "ev-image-front-bumper-clear", "ev-image-rear-view-clear",
            "ev-pdf-estimate-amount", "ev-form-incident-date", "ev-policy-period"} <= ids
    r = official["CLM-DEMO-001"].record
    assert (r.decision, r.route) == ("covered", "automatic")


@pytest.mark.parametrize("cid", IDS + ["CLM-DEMO-001"])
def test_store_and_record_validate_against_json_schemas(official, cid):
    res = official[cid]
    validate(res.store.to_contract_dict(), json.loads((REPO_ROOT / "contracts" / "evidence-store.schema.json").read_text()))
    validate(json.loads(res.record.to_json()), json.loads((REPO_ROOT / "contracts" / "decision-record.schema.json").read_text()))
    assert res.store.validate_contract() == []


def test_pipeline_is_deterministic(pipeline, official):
    from vericlaim.ingest import load_claims
    from tests.conftest import SYN
    again = {c.claim_id: pipeline.process(c).record for c in load_claims(SYN / "claims.json")}
    for cid, rec in again.items():
        old = official[cid].record
        assert (rec.decision, rec.route, rec.fraud_score, rec.citations) == (old.decision, old.route, old.fraud_score, old.citations)
