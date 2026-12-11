"""Citation + invariant validator (the guard-rail around *any* arbiter, rule-based or LLM).

Three levels, applied to every rationale step of a :class:`DecisionDraft`:

* **L1 existence**  - every cited id is an evidence id present in the EvidenceStore or a clause id present in
  the contract index; every step cites at least one id; the draft cites at least one evidence id.
* **L2 provenance** - a clause may only be cited if the clause agent retrieved it into the store
  (`ev-clause-<id>`): the arbiter never reads the contract file itself.
* **L3 support**    - each step's machine-checkable `assertions` hold on the cited evidence's attributes
  (e.g. "the estimate is 1850 EUR" must match `ev-pdf-estimate-amount.amount_eur`).

Invariants additionally forbid decisions the store cannot justify (e.g. `covered` without an eligible
`ev-eligibility`, automatic routing with errors on the store, a fraud route without risk evidence).
A draft with any issue is **rejected**; the orchestrator never emits it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from .rag.contract import ContractIndex
from .schemas import Assertion, DecisionDraft, ErrorState, EvidenceStore, slug

CLAUSE_ID_RE = re.compile(r"^[A-Z]+-\d+$")


@dataclass(frozen=True)
class Issue:
    level: str   # L1 | L2 | L3 | INV
    message: str

    def __str__(self) -> str:
        return f"[{self.level}] {self.message}"


def clause_evidence_id(clause_id: str) -> str:
    return f"ev-clause-{slug(clause_id)}"


def resolve_cite(cite: str, store: EvidenceStore, index: ContractIndex) -> tuple[bool, str | None]:
    """Return (exists, evidence_id_backing_it). Clause ids resolve to their clause evidence."""
    if CLAUSE_ID_RE.match(cite):
        if cite not in index.ids():
            return False, None
        ev = clause_evidence_id(cite)
        return True, ev if store.has(ev) else None
    return store.has(cite), cite if store.has(cite) else None


def _check(a: Assertion, store: EvidenceStore) -> str | None:
    ev = store.get(a.evidence_id)
    if ev is None:
        return f"assertion refers to unknown evidence {a.evidence_id}"
    present = a.attribute in ev.attributes
    got: Any = ev.attributes.get(a.attribute)
    if a.op == "exists":
        ok = present
    elif not present:
        return f"{a.evidence_id} has no attribute {a.attribute!r}"
    elif a.op == "==":
        ok = abs(float(got) - float(a.value)) < 0.01 if isinstance(got, (int, float)) and isinstance(a.value, (int, float)) and not isinstance(got, bool) else got == a.value
    elif a.op == "is_true":
        ok = got is True
    elif a.op == "is_false":
        ok = got is False
    elif a.op == ">=":
        ok = float(got) >= float(a.value)
    elif a.op == "<=":
        ok = float(got) <= float(a.value)
    elif a.op == "in":
        ok = (a.value in got) if isinstance(got, (list, tuple, set)) else (got in a.value)
    else:  # pragma: no cover
        return f"unknown operator {a.op}"
    return None if ok else f"{a.evidence_id}.{a.attribute} is {got!r}, the step asserts {a.op} {a.value!r}"


def validate_draft(draft: DecisionDraft, store: EvidenceStore, index: ContractIndex) -> list[Issue]:
    issues: list[Issue] = []
    cited_evidence: set[str] = set()
    if not draft.rationale:
        issues.append(Issue("L1", "the decision has no rationale steps"))
    for step in draft.rationale:
        if not step.cites:
            issues.append(Issue("L1", f"step {step.step!r} cites nothing"))
        for cite in step.cites:
            exists, backing = resolve_cite(cite, store, index)
            if not exists:
                issues.append(Issue("L1", f"step {step.step!r} cites {cite!r}, which does not exist"))
            elif CLAUSE_ID_RE.match(cite) and backing is None:
                issues.append(Issue("L2", f"step {step.step!r} cites clause {cite} that was not retrieved into the EvidenceStore"))
            elif backing:
                cited_evidence.add(backing)
        for a in step.assertions:
            if a.evidence_id not in step.cites and clause_evidence_id(a.evidence_id) not in step.cites:
                issues.append(Issue("L3", f"step {step.step!r} asserts on {a.evidence_id} without citing it"))
            problem = _check(a, store)
            if problem:
                issues.append(Issue("L3", f"step {step.step!r}: {problem}"))
    if draft.rationale and not any(not e.startswith("ev-clause-") for e in cited_evidence):
        issues.append(Issue("L1", "the decision cites no claim evidence (only clauses or nothing)"))
    issues += check_invariants(draft, store)
    return issues


def check_invariants(draft: DecisionDraft, store: EvidenceStore) -> list[Issue]:
    out: list[Issue] = []
    elig = store.get("ev-eligibility")
    if draft.decision == "covered":
        if not elig or elig.attributes.get("eligible") is not True:
            out.append(Issue("INV", "decision 'covered' requires ev-eligibility.eligible == True"))
        if draft.route != "automatic" and draft.route != "human_review":
            out.append(Issue("INV", "a 'covered' decision can only be automatic or human_review"))
        if draft.eligible_amount_eur is None:
            out.append(Issue("INV", "decision 'covered' requires an eligible amount"))
    if draft.decision == "not_covered" and (not elig or elig.attributes.get("eligible") is not False):
        out.append(Issue("INV", "decision 'not_covered' requires ev-eligibility.eligible == False"))
    if draft.route == "automatic":
        if draft.decision == "undetermined":
            out.append(Issue("INV", "an undetermined decision cannot be routed automatically"))
        bad = [e for e in store.errors if e.degrades_evidence]
        if bad and draft.decision == "covered":  # money would move on degraded evidence
            out.append(Issue("INV", f"automatic payment forbidden while the store carries {bad[0].state.value}"))
        if draft.decision == "covered" and store.fraud.risk_level != "low":
            out.append(Issue("INV", f"automatic coverage requires fraud risk 'low' (got {store.fraud.risk_level})"))
    if draft.route == "fraud_review" and not (store.fraud.risk_level == "high" or store.consistency.material_issue_ids):
        out.append(Issue("INV", "fraud_review route requires high fraud risk or a material contradiction"))
    if draft.route != "automatic" and not draft.review_reasons:
        out.append(Issue("INV", "a non-automatic route must state review_reasons"))
    return out
