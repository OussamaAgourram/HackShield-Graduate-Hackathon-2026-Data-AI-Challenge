"""Clause agent (contract reasoner, retrieval part).

For every *finding* present in the EvidenceStore it formulates a natural-language intent, retrieves the
best clause with the hybrid index and writes it as a contract evidence ``ev-clause-<id>``. The arbiter can
therefore cite clauses through evidence ids, and the clause text travels inside the store (the arbiter never
opens the contract file). A clause is accepted only if its similarity passes a threshold; otherwise no clause
evidence is written and the arbiter must abstain ("no applicable clause").
"""
from __future__ import annotations

from ..config import DEFAULT_SETTINGS, Settings
from ..rag.contract import ContractIndex
from ..schemas import Evidence, EvidenceStore, slug

INTENTS = {
    "coverage": "collision damage is covered when the incident occurs between the policy effective dates and the reported damage is consistent with the declared event",
    "exclusion_mechanical": "mechanical failure without an insured collision is excluded from collision damage coverage",
    "evidence_gap": "the claimant must provide a description of the incident and reasonable evidence of the damage; missing evidence requires human review",
    "contradiction": "material contradictions between the declared date, the damage description, the repair estimate and history require a fraud review",
    "deductible": "the deductible stated in the policy is subtracted from the eligible repair amount when a covered claim is accepted",
}


def _add_clause(store: EvidenceStore, index: ContractIndex, intent_key: str, settings: Settings) -> None:
    hits = index.search(INTENTS[intent_key], k=2)
    if not hits or hits[0].similarity < settings.min_clause_similarity:
        return
    top = hits[0]
    eid = f"ev-clause-{slug(top.clause.clause_id)}"
    if store.has(eid):
        store.get(eid).attributes["intents"].append(intent_key)  # type: ignore[union-attr]
        return
    margin = top.similarity - (hits[1].similarity if len(hits) > 1 else 0.0)
    store.add(Evidence(
        evidence_id=eid, source_type="contract", source_ref=f"contract#{top.clause.clause_id}",
        claim=f"Clause {top.clause.clause_id} ({top.clause.title}): {top.clause.text}",
        confidence=round(min(0.99, 0.6 + 0.4 * min(1.0, top.similarity / 0.5)), 2),
        attributes={"clause_id": top.clause.clause_id, "title": top.clause.title, "intents": [intent_key],
                    "similarity": round(top.similarity, 3), "margin": round(margin, 3), "text": top.clause.text},
    ))


def run(store: EvidenceStore, index: ContractIndex, settings: Settings = DEFAULT_SETTINGS) -> None:
    elig = store.get("ev-eligibility")
    if elig is None:
        return
    a = elig.attributes
    itype = a.get("incident_type")
    if itype == "collision":
        _add_clause(store, index, "coverage", settings)
    if a.get("exclusion") == "mechanical_failure":
        _add_clause(store, index, "exclusion_mechanical", settings)
    if store.fraud.missing_evidence and a.get("eligible") is True:
        _add_clause(store, index, "evidence_gap", settings)
    if store.fraud.hits or store.consistency.issues:
        _add_clause(store, index, "contradiction", settings)
    if a.get("eligible") is True:
        _add_clause(store, index, "deductible", settings)
