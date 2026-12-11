"""Eligibility agent (contract reasoner, structured part).

Reads *only* evidences already in the store (form + policy) and writes one derived evidence,
``ev-eligibility``, stating whether the declared event is eligible for the policy's coverage:

* ``eligible = False`` - a definitive contractual reason (excluded type, outside period, cover absent);
* ``eligible = True``  - collision inside the policy period with collision cover active;
* ``eligible = None``  - cannot be decided (unknown/conflicting type, no clause in the contract for this peril).

The contract provided with the challenge contains clauses for collision, mechanical failure, evidence,
fraud review and deductible only. Perils such as theft or glass therefore resolve to ``None`` (abstain)
even when the policy lists them: we do not invent contract terms.
"""
from __future__ import annotations

from datetime import date

from ..lexicon import parse_date
from ..schemas import Evidence, EvidenceStore


def run(store: EvidenceStore) -> None:
    itype_ev = store.get("ev-form-incident-type")
    date_ev = store.get("ev-form-incident-date")
    period_ev = store.get("ev-policy-period")
    cov_ev = store.get("ev-policy-coverage")
    if not (itype_ev and date_ev and period_ev and cov_ev):
        return  # invalid input: the arbiter will see the validation evidence / errors instead

    itype = itype_ev.attributes.get("incident_type")
    inc = parse_date(date_ev.attributes["incident_date"])
    start, end = parse_date(period_ev.attributes["effective_from"]), parse_date(period_ev.attributes["effective_to"])
    in_period = bool(inc and start and end and start <= inc <= end)
    has_collision = bool(cov_ev.attributes.get("has_collision_damage"))
    reasons: list[str] = []
    exclusion = None
    eligible: bool | None

    if itype is None:
        eligible = None
        reasons.append("the incident type could not be determined reliably")
    elif itype == "mechanical_failure":
        eligible, exclusion = False, "mechanical_failure"
        reasons.append("mechanical failure without an insured collision is excluded from collision_damage coverage")
    elif itype == "collision":
        if not in_period:
            eligible = False
            reasons.append(f"the incident date {inc} is outside the policy period {start} to {end}")
        elif not has_collision:
            eligible = False
            reasons.append("the policy does not include collision_damage coverage")
        else:
            eligible = True
            reasons.append("collision inside the policy period with collision_damage coverage active")
    else:
        eligible = None
        reasons.append(f"incident type '{itype}' is not addressed by any clause of the contract provided")

    conf = min(e.confidence for e in (itype_ev, date_ev, period_ev, cov_ev))
    store.add(Evidence(
        evidence_id="ev-eligibility", source_type="contract", source_ref="derived:form+policy",
        claim=("Eligibility: " + {True: "eligible", False: "not eligible", None: "undetermined"}[eligible] + " - " + "; ".join(reasons) + "."),
        confidence=round(conf, 2),
        attributes={"incident_type": itype, "in_policy_period": in_period, "collision_cover_active": has_collision,
                    "exclusion": exclusion, "eligible": eligible, "reasons": reasons},
    ))
