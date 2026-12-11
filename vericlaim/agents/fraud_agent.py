"""Fraud aggregator: explainable risk signals -> a prioritisation score.

Design (kept deliberately simple and auditable):

* A registry of **named signals**; each reads only EvidenceStore evidences and, when it fires, returns a
  :class:`SignalHit` that cites the evidence ids it relies on.
* ``score = 1 - prod(1 - w_i)`` over fired signals (noisy-OR): independent weak signals add up, one strong
  signal can reach "high" alone, and the score is bounded in [0, 1]. Weights are **expert-judgement priors**,
  not learned parameters and not calibrated probabilities; they were sanity-checked (not fitted) on the *dev*
  split only. See docs/EVALUATION_PROTOCOL.md.
* ``payout_related`` signals describe the evidence used to justify a payment (amount, estimate, photo, zone).
  When the claim is already declined on contract grounds no money moves, so those signals are *not evaluated*
  (recorded under ``fraud.skipped`` with the reason). This is a deliberate, documented design choice.
* The score is **never** an accusation: output always carries the note that it is a triage index.
* ``risk_level`` is ``unknown`` when the evidence needed to judge the claim is missing and the score is not
  already high: absence of evidence is not evidence of honesty.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Optional

from ..config import DEFAULT_SETTINGS, Settings
from ..lexicon import parse_date
from ..schemas import Evidence, EvidenceStore, SignalHit

SEVERITY_RANK = {"none": 0, "minor": 1, "moderate": 2, "severe": 3}


@dataclass
class Ctx:
    store: EvidenceStore
    s: Settings
    incident: Optional[date] = None
    declared_amount: Optional[float] = None
    declared_at: Optional[date] = None
    est_amount: Optional[float] = None
    est_amount_ambiguous: bool = False
    est_date: Optional[date] = None
    est_sides: set = field(default_factory=set)
    claimed_sides: set = field(default_factory=set)
    claimed_known: bool = False
    major_wording: bool = False
    cues: list = field(default_factory=list)
    prior_claims: Optional[int] = None
    policy_start: Optional[date] = None
    images: list = field(default_factory=list)       # assessed + usable image evidences
    usable_images: list = field(default_factory=list)  # usable photos, assessed or not (EXIF checks need no detector)
    eligible: Optional[bool] = None
    have_eligibility: bool = False

    @classmethod
    def build(cls, store: EvidenceStore, s: Settings) -> "Ctx":
        g = store.get
        c = cls(store=store, s=s)
        if (e := g("ev-form-incident-date")):
            c.incident = parse_date(e.attributes.get("incident_date"))
        if (e := g("ev-form-declared-amount")):
            c.declared_amount = e.attributes.get("amount_eur")
        if (e := g("ev-form-declared-at")):
            c.declared_at = parse_date(e.attributes.get("declared_date"))
        if (e := g("ev-pdf-estimate-amount")):
            c.est_amount = e.attributes.get("amount_eur")
            c.est_amount_ambiguous = bool(e.attributes.get("ambiguous"))
        if (e := g("ev-pdf-estimate-date")):
            c.est_date = parse_date(e.attributes.get("estimate_date"))
        if (e := g("ev-pdf-estimate-zone")):
            c.est_sides = set(e.attributes.get("sides", []))
        if (e := g("ev-form-description")):
            c.claimed_sides = set(e.attributes.get("claimed_sides", []))
            c.claimed_known = bool(e.attributes.get("claimed_side_known"))
            c.major_wording = bool(e.attributes.get("major_wording"))
            c.cues = list(e.attributes.get("narrative_cues", []))
        if (e := g("ev-form-history")):
            c.prior_claims = e.attributes.get("prior_claims_12m")
        if (e := g("ev-policy-period")):
            c.policy_start = parse_date(e.attributes.get("effective_from"))
        c.usable_images = [e for e in store.where("ev-image-", "image") if e.attributes.get("usable")]
        c.images = [e for e in c.usable_images if e.attributes.get("assessed")]
        if (e := g("ev-eligibility")):
            c.have_eligibility = True
            c.eligible = e.attributes.get("eligible")
        return c


Result = tuple[Optional[SignalHit], Optional[str]]  # (hit, skip reason)


# --------------------------------------------------------------------------- detectors
def s01_amount_mismatch(c: Ctx) -> Result:
    if c.declared_amount is None or c.est_amount is None:
        return None, "needs both the declared amount and the repair-estimate amount"
    if c.est_amount_ambiguous:
        return None, "repair-estimate amount is ambiguous"
    if c.est_amount <= 0:
        return None, "repair-estimate amount is not positive"
    r = abs(c.declared_amount - c.est_amount) / c.est_amount
    ids = ["ev-form-declared-amount", "ev-pdf-estimate-amount"]
    detail = f"declared {c.declared_amount:g} EUR vs estimate {c.est_amount:g} EUR ({r:.0%} gap)"
    if r > c.s.amount_tol_strong:
        return SignalHit(signal_id="S01", name="amount_mismatch_strong", weight=0.50, material=True, payout_related=True, detail=detail, evidence_ids=ids), None
    if r > c.s.amount_tol_moderate:
        return SignalHit(signal_id="S01", name="amount_mismatch_moderate", weight=0.25, payout_related=True, detail=detail, evidence_ids=ids), None
    if r > c.s.amount_tol_weak:
        return SignalHit(signal_id="S01", name="amount_mismatch_weak", weight=0.08, payout_related=True, detail=detail, evidence_ids=ids), None
    return None, None


def s02_estimate_predates_incident(c: Ctx) -> Result:
    if c.incident is None or c.est_date is None:
        return None, "needs the incident date and the estimate date"
    if c.est_date < c.incident:
        days = (c.incident - c.est_date).days
        return SignalHit(signal_id="S02", name="estimate_predates_incident", weight=0.45, material=True, payout_related=True,
                         detail=f"repair estimate dated {c.est_date} is {days} day(s) before the declared incident {c.incident}",
                         evidence_ids=["ev-pdf-estimate-date", "ev-form-incident-date"]), None
    return None, None


def s03_incident_after_declaration(c: Ctx) -> Result:
    if c.incident is None or c.declared_at is None:
        return None, "needs the incident date and the declaration date"
    if c.incident > c.declared_at:
        return SignalHit(signal_id="S03", name="incident_after_declaration", weight=0.50, material=True,
                         detail=f"incident date {c.incident} is after the declaration date {c.declared_at}",
                         evidence_ids=["ev-form-incident-date", "ev-form-declared-at"]), None
    return None, None


def s04_narrative_severity_mismatch(c: Ctx) -> Result:
    if not c.major_wording:
        return None, None
    if not c.images:
        return None, "no assessed image to compare the narrative severity with"
    worst = max((SEVERITY_RANK.get(e.attributes.get("severity", "none"), 0) for e in c.images), default=0)
    if worst < SEVERITY_RANK["severe"]:
        sev = [k for k, v in SEVERITY_RANK.items() if v == worst][0]
        return SignalHit(signal_id="S04", name="narrative_severity_mismatch", weight=0.20, payout_related=True,
                         detail=f"description speaks of major damage but the photos show at most {sev} damage",
                         evidence_ids=["ev-form-description"] + [e.evidence_id for e in c.images]), None
    return None, None


def s05_damage_not_corroborated(c: Ctx) -> Result:
    if not c.claimed_known:
        return None, "the description does not name an impact zone"
    viewed = [e for e in c.images if set(e.attributes.get("zone_sides", [])) & c.claimed_sides]
    if not viewed:
        return None, "no photo covers the claimed zone"
    if any(e.attributes.get("damage_detected") for e in viewed):
        return None, None
    sides = "/".join(sorted(c.claimed_sides))
    return SignalHit(signal_id="S05", name="damage_not_corroborated", weight=0.30, payout_related=True,
                     detail=f"claimed impact zone ({sides}) is photographed but shows no damage",
                     evidence_ids=["ev-form-description"] + [e.evidence_id for e in viewed]), None


def s06_high_amount_unsupported(c: Ctx) -> Result:
    if c.declared_amount is None:
        return None, "no declared amount"
    if c.est_amount is None and c.declared_amount > c.s.high_amount_no_estimate_eur:
        return SignalHit(signal_id="S06", name="high_amount_unsupported", weight=0.10, payout_related=True,
                         detail=f"declared amount {c.declared_amount:g} EUR exceeds {c.s.high_amount_no_estimate_eur:g} EUR with no repair estimate",
                         evidence_ids=["ev-form-declared-amount"]), None
    return None, None


def s07_damage_zone_mismatch(c: Ctx) -> Result:
    if not c.claimed_known:
        return None, "the description does not name an impact zone"
    other = [e for e in c.images if e.attributes.get("damage_detected") and e.attributes.get("zone_sides")
             and not (set(e.attributes["zone_sides"]) & c.claimed_sides)]
    if other:
        seen = sorted({s for e in other for s in e.attributes["zone_sides"]})
        return SignalHit(signal_id="S07", name="damage_zone_mismatch", weight=0.30, payout_related=True,
                         detail=f"photos show damage on {'/'.join(seen)} while the claim describes {'/'.join(sorted(c.claimed_sides))}",
                         evidence_ids=["ev-form-description"] + [e.evidence_id for e in other]), None
    return None, None


def s08_new_policy_early_claim(c: Ctx) -> Result:
    if c.incident is None or c.policy_start is None:
        return None, "needs the incident date and the policy start date"
    days = (c.incident - c.policy_start).days
    if 0 <= days <= c.s.new_policy_days:
        return SignalHit(signal_id="S08", name="new_policy_early_claim", weight=0.20,
                         detail=f"incident occurred {days} day(s) after the policy start {c.policy_start}",
                         evidence_ids=["ev-form-incident-date", "ev-policy-period"]), None
    return None, None


def s09_late_reporting(c: Ctx) -> Result:
    if c.incident is None or c.declared_at is None:
        return None, "needs the incident date and the declaration date"
    lag = (c.declared_at - c.incident).days
    if lag > c.s.late_report_days:
        return SignalHit(signal_id="S09", name="late_reporting", weight=0.10,
                         detail=f"claim declared {lag} days after the incident",
                         evidence_ids=["ev-form-incident-date", "ev-form-declared-at"]), None
    return None, None


def s10_frequent_claimant(c: Ctx) -> Result:
    if c.prior_claims is None:
        return None, "no claim history provided"
    if c.prior_claims >= c.s.frequent_claimant_threshold:
        return SignalHit(signal_id="S10", name="frequent_claimant", weight=0.25,
                         detail=f"{c.prior_claims} prior claims in the last 12 months", evidence_ids=["ev-form-history"]), None
    return None, None


def s11_narrative_cues(c: Ctx) -> Result:
    cues = [x for x in c.cues if x in ("overnight", "unwitnessed", "alleged")]
    if cues:
        w = min(0.16, 0.08 + 0.04 * (len(cues) - 1))
        return SignalHit(signal_id="S11", name="unwitnessed_incident_cues", weight=round(w, 2),
                         detail=f"narrative contains soft cues: {', '.join(cues)}", evidence_ids=["ev-form-description"]), None
    return None, None


def s12_photo_predates_incident(c: Ctx) -> Result:
    dated = [e for e in c.usable_images if e.attributes.get("exif_date")]
    if c.incident is None or not dated:
        return None, "needs a photo with an EXIF capture date"
    early = [e for e in dated if parse_date(e.attributes["exif_date"]) < c.incident]
    if early:
        return SignalHit(signal_id="S12", name="photo_predates_incident", weight=0.45, material=True, payout_related=True,
                         detail=f"photo capture date {early[0].attributes['exif_date']} is before the incident {c.incident}",
                         evidence_ids=[e.evidence_id for e in early] + ["ev-form-incident-date"]), None
    return None, None


def s13_estimate_zone_mismatch(c: Ctx) -> Result:
    if not (c.est_sides and c.claimed_known):
        return None, "needs the estimate zone and the claimed zone"
    if not (c.est_sides & c.claimed_sides):
        return SignalHit(signal_id="S13", name="estimate_zone_mismatch", weight=0.20, payout_related=True,
                         detail=f"estimate covers {'/'.join(sorted(c.est_sides))} but the claim describes {'/'.join(sorted(c.claimed_sides))}",
                         evidence_ids=["ev-pdf-estimate-zone", "ev-form-description"]), None
    return None, None


DETECTORS: dict[str, Callable[[Ctx], Result]] = {
    "S01": s01_amount_mismatch, "S02": s02_estimate_predates_incident, "S03": s03_incident_after_declaration,
    "S04": s04_narrative_severity_mismatch, "S05": s05_damage_not_corroborated, "S06": s06_high_amount_unsupported,
    "S07": s07_damage_zone_mismatch, "S08": s08_new_policy_early_claim, "S09": s09_late_reporting,
    "S10": s10_frequent_claimant, "S11": s11_narrative_cues, "S12": s12_photo_predates_incident,
    "S13": s13_estimate_zone_mismatch,
}
PAYOUT_RELATED = {"S01", "S02", "S04", "S05", "S06", "S07", "S12", "S13"}


def noisy_or(weights: list[float]) -> float:
    p = 1.0
    for w in weights:
        p *= 1.0 - w
    return round(1.0 - p, 4)


def missing_evidence(c: Ctx) -> tuple[list[str], int]:
    """(missing items, number required) for the decision at hand."""
    if not c.have_eligibility:
        return ["a valid, assessable claim file"], 1
    if c.eligible is False:
        return [], 0
    if c.eligible is None:
        return ["a reliable incident type covered by a clause of the contract"], 1
    miss = []
    if not any(e.attributes.get("damage_detected") for e in c.images):
        miss.append("a usable photo showing the claimed damage")
    if c.est_amount is None:
        miss.append("a readable repair estimate")
    return miss, 2


def run(store: EvidenceStore, settings: Settings = DEFAULT_SETTINGS, disabled: frozenset[str] = frozenset()) -> None:
    c = Ctx.build(store, settings)
    hits: list[SignalHit] = []
    skipped: list[str] = []
    excluded = c.have_eligibility and c.eligible is False
    for sid, fn in DETECTORS.items():
        if sid in disabled:
            skipped.append(f"{sid}: disabled (ablation)")
            continue
        if excluded and sid in PAYOUT_RELATED:
            skipped.append(f"{sid}: not evaluated - claim declined on contract grounds, no payout at stake")
            continue
        hit, why = fn(c)
        if hit:
            hits.append(hit)
        elif why:
            skipped.append(f"{sid}: not evaluated - {why}")
    score = noisy_or([h.weight for h in hits])
    missing, n_req = missing_evidence(c)
    sufficiency = 1.0 if n_req == 0 else round(1 - len(missing) / n_req, 2)
    if score >= settings.fraud_high:
        level = "high"
    elif missing:
        level = "unknown"
    elif score >= settings.fraud_medium:
        level = "medium"
    else:
        level = "low"
    f = store.fraud
    f.score, f.hits, f.skipped = score, hits, skipped
    f.signals = [h.as_text() for h in hits]
    f.risk_level, f.evidence_sufficiency, f.missing_evidence = level, sufficiency, missing
