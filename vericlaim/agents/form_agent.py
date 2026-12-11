"""Form agent: turns the structured claim form into evidences (source_type = form).

Reads only the normalised :class:`Claim` (never other raw pieces) and writes typed evidences.
"""
from __future__ import annotations

from ..lexicon import (canonical_type, has_major_wording, infer_type, narrative_cues, parse_date,
                       parse_datetime_date, parse_zone)
from ..schemas import Claim, Evidence, EvidenceStore, PipelineError


def run(claim: Claim, store: EvidenceStore, validation_errors: list[PipelineError]) -> None:
    ref = "claim.json"
    blocking = [e for e in validation_errors if e.source_ref in ("claim", "policy")]
    if blocking:
        store.add(Evidence(
            evidence_id="ev-form-validation", source_type="form", source_ref=ref,
            claim="The claim file failed validation: " + "; ".join(e.detail for e in blocking) + ".",
            confidence=1.0, attributes={"valid": False, "errors": [e.detail for e in blocking]},
        ))

    inc = parse_date(claim.incident_date)
    if inc:
        store.add(Evidence(
            evidence_id="ev-form-incident-date", source_type="form", source_ref=f"{ref}#/incident/date",
            claim=f"The declared incident date is {inc.isoformat()}.", confidence=1.0,
            attributes={"incident_date": inc.isoformat()},
        ))

    # --- incident type: declared value, else inferred from the description (negation-aware)
    declared = canonical_type(claim.incident_type)
    inferred, kws = infer_type(claim.description)
    if declared and inferred and declared != inferred:
        itype, conf, source = None, 0.5, "conflict"
        text = (f"The declared incident type ({declared}) conflicts with the description, which suggests {inferred}.")
    elif declared:
        itype, conf, source = declared, 1.0, "declared"
        text = f"The declared incident type is {declared}."
    elif inferred:
        itype, conf, source = inferred, 0.8, "inferred"
        text = f"The incident type was inferred from the description as {inferred} (keywords: {', '.join(kws[:3])})."
    else:
        itype, conf, source = None, 0.4, "unknown"
        text = "The incident type could not be determined from the form."
    if claim.incident_type and not declared and not inferred:
        text = f"The declared incident type {claim.incident_type!r} is not recognised."
    store.add(Evidence(
        evidence_id="ev-form-incident-type", source_type="form", source_ref=f"{ref}#/incident/type",
        claim=text, confidence=conf,
        attributes={"incident_type": itype, "declared": declared, "inferred": inferred, "source": source},
    ))

    zone = parse_zone(claim.description)
    cues = narrative_cues(claim.description)
    store.add(Evidence(
        evidence_id="ev-form-description", source_type="form", source_ref=f"{ref}#/incident/description",
        claim=f"The claimant describes the incident as: {claim.description.strip()!r}.", confidence=1.0,
        attributes={
            "text": claim.description.strip(),
            "claimed_sides": sorted(zone.expanded()), "claimed_side_known": zone.known,
            "major_wording": has_major_wording(claim.description), "narrative_cues": cues,
        },
    ))

    if claim.estimated_amount_eur is not None:
        store.add(Evidence(
            evidence_id="ev-form-declared-amount", source_type="form", source_ref=f"{ref}#/estimated_amount_eur",
            claim=f"The claimant declares an estimated damage amount of {claim.estimated_amount_eur:g} EUR.",
            confidence=1.0, attributes={"amount_eur": float(claim.estimated_amount_eur)},
        ))
    declared_day = parse_datetime_date(claim.declared_at)
    if declared_day:
        store.add(Evidence(
            evidence_id="ev-form-declared-at", source_type="form", source_ref=f"{ref}#/declared_at",
            claim=f"The claim was declared on {declared_day.isoformat()}.", confidence=1.0,
            attributes={"declared_date": declared_day.isoformat()},
        ))
    if claim.prior_claims_12m is not None:
        store.add(Evidence(
            evidence_id="ev-form-history", source_type="form", source_ref=f"{ref}#/history",
            claim=f"The claimant has {claim.prior_claims_12m} prior claim(s) in the last 12 months.", confidence=1.0,
            attributes={"prior_claims_12m": int(claim.prior_claims_12m)},
        ))
    if claim.policy_id:
        store.add(Evidence(
            evidence_id="ev-form-policy-id", source_type="form", source_ref=f"{ref}#/policy_id",
            claim=f"The claim references policy {claim.policy_id}.", confidence=1.0,
            attributes={"policy_id": claim.policy_id},
        ))
