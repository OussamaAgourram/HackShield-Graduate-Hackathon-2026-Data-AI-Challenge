"""The validator is the guard-rail that makes a (possibly LLM-written) decision trustworthy."""
import copy

import pytest

from vericlaim.agents.arbiter import RuleArbiter
from vericlaim.schemas import Assertion, ErrorState, PipelineError, RationaleStep
from vericlaim.validator import check_invariants, validate_draft


@pytest.fixture()
def good(official, index):
    store = official["CLM-SYN-001"].store
    draft = RuleArbiter().decide(store)
    assert validate_draft(draft, store, index) == []
    return store, draft


def _levels(issues):
    return {i.level for i in issues}


def test_rule_arbiter_output_is_always_valid(official, index):
    for res in official.values():
        d = RuleArbiter().decide(res.store)
        assert validate_draft(d, res.store, index) == [], res.record.claim_id


def test_l1_rejects_invented_evidence_id(good, index):
    store, draft = good
    d = copy.deepcopy(draft)
    d.rationale.append(RationaleStep(step="x", text="made up", cites=["ev-does-not-exist"]))
    assert "L1" in _levels(validate_draft(d, store, index))


def test_l2_rejects_clause_not_retrieved_into_the_store(good, index):
    store, draft = good
    d = copy.deepcopy(draft)
    d.rationale.append(RationaleStep(step="x", text="cites a real clause nobody retrieved", cites=["C-04"]))
    assert "C-04" not in {e.attributes.get("clause_id") for e in store.evidences}
    assert "L2" in _levels(validate_draft(d, store, index))


def test_l2_rejects_unknown_clause(good, index):
    store, draft = good
    d = copy.deepcopy(draft)
    d.rationale.append(RationaleStep(step="x", text="bad clause", cites=["C-99"]))
    assert _levels(validate_draft(d, store, index)) & {"L1", "L2"}


def test_l3_rejects_a_citation_that_does_not_support_the_sentence(good, index):
    store, draft = good
    est = next(e for e in store.evidences if e.evidence_id == "ev-pdf-estimate-amount")
    d = copy.deepcopy(draft)
    d.rationale.append(RationaleStep(step="x", text="amount is 5 EUR", cites=[est.evidence_id],
                                     assertions=[Assertion(evidence_id=est.evidence_id, attribute="amount_eur", op="==", value=5.0)]))
    assert "L3" in _levels(validate_draft(d, store, index))


def test_l3_accepts_a_true_assertion(good, index):
    store, draft = good
    est = next(e for e in store.evidences if e.evidence_id == "ev-pdf-estimate-amount")
    d = copy.deepcopy(draft)
    d.rationale.append(RationaleStep(step="x", text="amount as extracted", cites=[est.evidence_id],
                                     assertions=[Assertion(evidence_id=est.evidence_id, attribute="amount_eur", op="==", value=est.attributes["amount_eur"])]))
    assert validate_draft(d, store, index) == []


def test_invariant_covered_requires_eligibility(good):
    store, draft = good
    elig = next(e for e in store.evidences if e.evidence_id == "ev-eligibility")
    st = copy.deepcopy(store)
    next(e for e in st.evidences if e.evidence_id == "ev-eligibility").attributes["eligible"] = False
    assert any(i.level == "INV" for i in check_invariants(draft, st))


def test_invariant_no_automatic_payment_with_degraded_evidence(good):
    store, draft = good
    st = copy.deepcopy(store)
    st.errors.append(PipelineError(state=ErrorState.LOW_QUALITY, stage="document_agent", detail="blurred scan"))
    assert any(i.level == "INV" for i in check_invariants(draft, st))


def test_invariant_unprocessed_attachment_blocks_automatic_payment(good):
    store, draft = good
    st = copy.deepcopy(store)
    st.errors.append(PipelineError(state=ErrorState.INVALID_INPUT, stage="validate", detail="unsupported file", source_ref="notes.docx"))
    assert any(i.level == "INV" for i in check_invariants(draft, st))


def test_invariant_automatic_covered_requires_low_fraud_risk(good):
    store, draft = good
    st = copy.deepcopy(store)
    st.fraud.risk_level = "high"
    assert any(i.level == "INV" for i in check_invariants(draft, st))


def test_invariant_non_automatic_route_needs_a_reason(official):
    store = official["CLM-SYN-002"].store
    d = RuleArbiter().decide(store)
    d2 = copy.deepcopy(d)
    d2.review_reasons = []
    assert any(i.level == "INV" for i in check_invariants(d2, store))
