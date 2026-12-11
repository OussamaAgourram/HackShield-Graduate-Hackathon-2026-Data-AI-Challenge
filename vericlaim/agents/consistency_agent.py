"""Consistency auditor: cross-modal contradictions over the *whole* EvidenceStore.

Status:
* ``inconsistent`` - at least one *material* contradiction (a fired material fraud signal);
* ``ambiguous``    - softer contradictions or unreliable evidence (type conflict, text/geometry disagreement,
                     declared-vs-registry policy mismatch, low-confidence key evidence);
* ``consistent``   - nothing found.

It adds checks that are not fraud signals (they say nothing about intent), so a store can be
``ambiguous`` with a low fraud score.
"""
from __future__ import annotations

from ..schemas import EvidenceStore

CONTRADICTION_SIGNALS = {"S01", "S02", "S03", "S04", "S05", "S07", "S12", "S13"}
KEY_EVIDENCE_MIN_CONF = 0.6


def run(store: EvidenceStore) -> None:
    issues: list[str] = []
    material: list[str] = []
    for h in store.fraud.hits:
        # a gap <= amount_tol_moderate between a claimant's own guess and a garage estimate is normal estimation
        # error: it still adds a little to the score but is not treated as a contradiction.
        if h.name == "amount_mismatch_weak":
            continue
        if h.signal_id in CONTRADICTION_SIGNALS:
            issues.append(f"{h.signal_id}: {h.detail}")
            if h.material:
                material.append(h.signal_id)

    if (e := store.get("ev-form-incident-type")) and e.attributes.get("source") == "conflict":
        issues.append(f"incident type: {e.claim}")
    if (e := store.get("ev-policy-deductible")) and e.attributes.get("mismatch"):
        issues.append("policy: " + "; ".join(e.attributes["mismatch"]))
    for e in store.where("ev-image-", "image"):
        if e.attributes.get("assessed") and e.attributes.get("text_geometry_agree") is False:
            issues.append(f"image {e.evidence_id}: text and geometry disagree about damage")
    for e in store.where("ev-pdf-estimate", "pdf"):
        if e.attributes.get("ambiguous"):
            issues.append(f"{e.evidence_id}: several conflicting totals found in the estimate")
    for key in ("ev-form-incident-date", "ev-pdf-estimate-amount", "ev-pdf-estimate-date"):
        e = store.get(key)
        if e and e.confidence < KEY_EVIDENCE_MIN_CONF and not e.attributes.get("ambiguous"):
            issues.append(f"{key}: low extraction confidence ({e.confidence:.2f})")

    c = store.consistency
    c.issues = issues
    c.material_issue_ids = material
    c.status = "inconsistent" if material else ("ambiguous" if issues else "consistent")
