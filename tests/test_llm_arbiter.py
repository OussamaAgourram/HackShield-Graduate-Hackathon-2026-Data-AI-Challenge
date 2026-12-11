"""LLM backend under deterministic guard-rails, exercised with scripted fake transports (no network)."""
import json

import pytest

from vericlaim.agents.arbiter import InvalidArbiterOutput, LLMArbiter, RuleArbiter
from vericlaim.orchestrator import Pipeline
from vericlaim.schemas import ErrorState


def _good_json(store):
    return RuleArbiter().decide(store).model_dump_json()


def _bad_cite_json(store):
    d = RuleArbiter().decide(store).model_dump()
    d["rationale"].append({"step": "x", "text": "invented", "cites": ["ev-hallucinated"], "assertions": []})
    return json.dumps(d)


class Scripted:
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, system, user):
        self.calls.append(user)
        r = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return r(user) if callable(r) else r


def _pipe(registry, index, fake):
    return Pipeline(registry=registry, index=index, arbiter=LLMArbiter(fake))


def test_valid_llm_answer_is_accepted(official, registry, index):
    store = official["CLM-SYN-001"].store
    fake = Scripted([_good_json(store)])
    from vericlaim.ingest import load_claims
    from tests.conftest import SYN
    c = next(c for c in load_claims(SYN / "claims.json") if c.claim_id == "CLM-SYN-001")
    r = _pipe(registry, index, fake).process(c).record
    assert (r.decision, r.route) == ("covered", "automatic")
    assert len(fake.calls) == 1


def test_hallucinated_citation_triggers_retry_with_feedback(official, registry, index):
    from vericlaim.ingest import load_claims
    from tests.conftest import SYN
    c = next(c for c in load_claims(SYN / "claims.json") if c.claim_id == "CLM-SYN-001")
    store = official["CLM-SYN-001"].store
    fake = Scripted([_bad_cite_json(store), _good_json(store)])
    r = _pipe(registry, index, fake).process(c).record
    assert (r.decision, r.route) == ("covered", "automatic")
    assert len(fake.calls) == 2
    assert "REJECTED by the validator" in fake.calls[1] and "ev-hallucinated" in fake.calls[1]


def test_persistent_garbage_is_rejected_and_sent_to_a_human(registry, index):
    from vericlaim.ingest import load_claims
    from tests.conftest import SYN
    c = next(c for c in load_claims(SYN / "claims.json") if c.claim_id == "CLM-SYN-001")
    fake = Scripted(["I think this claim looks fine :)"])
    r = _pipe(registry, index, fake).process(c).record
    assert r.route == "human_review" and r.decision == "undetermined"
    assert any(e.state == ErrorState.CITATION_INVALID for e in r.errors)
    assert len(fake.calls) == index_attempts()


def index_attempts():
    from vericlaim.config import DEFAULT_SETTINGS
    return DEFAULT_SETTINGS.llm_max_attempts


def test_llm_cannot_override_a_hard_invariant(official, registry, index):
    """An LLM that 'approves' a claim the evidence says is ineligible is overruled by the invariants."""
    from vericlaim.ingest import load_claims
    from tests.conftest import SYN
    c = next(c for c in load_claims(SYN / "claims.json") if c.claim_id == "CLM-SYN-004")   # excluded peril
    store = official["CLM-SYN-004"].store
    d = RuleArbiter().decide(store).model_dump()
    d.update(decision="covered", route="automatic", eligible_amount_eur=1000.0, review_reasons=[])
    fake = Scripted([json.dumps(d)])
    r = _pipe(registry, index, fake).process(c).record
    assert r.decision != "covered"
    assert r.route != "automatic" or r.decision == "not_covered"


def test_markdown_fenced_json_is_tolerated(official):
    store = official["CLM-SYN-001"].store
    arb = LLMArbiter(lambda s, u: "```json\n" + _good_json(store) + "\n```")
    assert arb.decide(store).decision == "covered"


def test_non_json_raises_invalid_output(official):
    arb = LLMArbiter(lambda s, u: "not json")
    with pytest.raises(InvalidArbiterOutput):
        arb.decide(official["CLM-SYN-001"].store)


def test_prompt_is_exactly_the_serialised_store(official):
    """Blindness: the user prompt is the EvidenceStore JSON and nothing else (no raw file, no claim form)."""
    seen = {}
    store = official["CLM-SYN-001"].store

    def fake(system, user):
        seen["u"] = user
        return _good_json(store)

    LLMArbiter(fake).decide(store)
    assert seen["u"] == "EvidenceStore:\n" + json.dumps(store.to_contract_dict(), ensure_ascii=False)
