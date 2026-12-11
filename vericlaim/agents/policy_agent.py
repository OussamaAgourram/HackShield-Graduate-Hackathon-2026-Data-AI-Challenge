"""Policy agent: looks the policy up in the registry and writes contract-side facts as evidences.

The registry (policies.json) is a system of record, not a claimant-supplied piece, so the arbiter
may rely on these evidences. Declared values in the claim form that disagree with the registry are
recorded (``mismatch``) and surfaced by the consistency auditor; the registry wins.
"""
from __future__ import annotations

from ..ingest import PolicyRegistry
from ..lexicon import map_coverage_label
from ..schemas import Claim, Evidence, EvidenceStore


def run(claim: Claim, store: EvidenceStore, registry: PolicyRegistry) -> None:
    pol = registry.get(claim.policy_id)
    if pol is None:
        return  # validation already recorded invalid_input / unknown policy
    ref = f"policy-registry#{pol.policy_id}"
    store.add(Evidence(
        evidence_id="ev-policy-period", source_type="contract", source_ref=ref + "/period",
        claim=f"Policy {pol.policy_id} ({pol.product}) is effective from {pol.effective_from} to {pol.effective_to}.",
        confidence=1.0, attributes={"effective_from": pol.effective_from, "effective_to": pol.effective_to, "product": pol.product},
    ))
    store.add(Evidence(
        evidence_id="ev-policy-coverage", source_type="contract", source_ref=ref + "/coverage",
        claim=f"Policy {pol.policy_id} covers: {', '.join(pol.coverage) or 'nothing'}.",
        confidence=1.0, attributes={"coverage": list(pol.coverage), "has_collision_damage": "collision_damage" in pol.coverage},
    ))
    declared_ded = (claim.embedded_policy or {}).get("deductible_eur")
    declared_cov = map_coverage_label((claim.embedded_policy or {}).get("coverage"))
    mismatch = []
    if declared_ded is not None and float(declared_ded) != float(pol.deductible_eur):
        mismatch.append(f"declared deductible {declared_ded} != registry {pol.deductible_eur}")
    if declared_cov and declared_cov not in pol.coverage:
        mismatch.append(f"declared coverage {declared_cov} not in registry coverage")
    store.add(Evidence(
        evidence_id="ev-policy-deductible", source_type="contract", source_ref=ref + "/deductible",
        claim=f"The policy deductible is {pol.deductible_eur:g} EUR.",
        confidence=1.0, attributes={"deductible_eur": float(pol.deductible_eur), "mismatch": mismatch},
    ))
