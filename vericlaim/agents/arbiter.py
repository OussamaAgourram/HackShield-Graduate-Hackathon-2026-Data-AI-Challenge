"""Arbiters. They receive **only the EvidenceStore** (+ settings): never the claim file, never raw pieces.

* :class:`RuleArbiter` - deterministic, default. Ordered rules; every sentence carries citations and
  machine-checkable assertions so the validator can verify that the cited evidence *supports* it.
* :class:`LLMArbiter`  - optional probabilistic backend. It is given the serialised store only, must answer with
  a JSON ``DecisionDraft``, and its output goes through the same validator: invalid output is regenerated with
  the validator's feedback up to ``max_attempts`` times, then rejected -> ``citation_invalid`` + human review.
  The LLM transport is injected (`complete(system, user) -> str`), so tests run offline with a scripted fake.
"""
from __future__ import annotations

import json
from typing import Callable, Optional, Protocol

from pydantic import ValidationError

from ..config import DEFAULT_SETTINGS, Settings
from ..schemas import Assertion, DecisionDraft, ErrorState, EvidenceStore, RationaleStep


class ArbiterBackend(Protocol):
    name: str

    def decide(self, store: EvidenceStore, feedback: Optional[list[str]] = None) -> DecisionDraft: ...


def _a(eid: str, attr: str, op: str = "==", value=None) -> Assertion:
    return Assertion(evidence_id=eid, attribute=attr, op=op, value=value)  # type: ignore[arg-type]


def _fmt(x: float) -> str:
    return f"{x:,.2f}".rstrip("0").rstrip(".") if x != int(x) else f"{int(x)}"


class RuleArbiter:
    name = "rule-arbiter"

    def __init__(self, settings: Settings = DEFAULT_SETTINGS):
        self.s = settings

    # -- helpers --------------------------------------------------------------------------
    @staticmethod
    def _clause(store: EvidenceStore, clause_id: str) -> Optional[str]:
        eid = "ev-clause-" + clause_id.lower()
        return eid if store.has(eid) else None

    def _confidence(self, store: EvidenceStore, draft_cites: list[str]) -> float:
        confs = [store.get(c).confidence for c in draft_cites if store.has(c)]  # type: ignore[union-attr]
        return min(confs) if confs else 0.0

    # -- main -----------------------------------------------------------------------------
    def decide(self, store: EvidenceStore, feedback: Optional[list[str]] = None) -> DecisionDraft:
        s = self.s
        # 0. invalid input ------------------------------------------------------------------
        if store.has("ev-form-validation"):
            errs = store.attr("ev-form-validation", "errors", [])
            return DecisionDraft(
                decision="undetermined", route="human_review",
                review_reasons=["invalid_input: " + "; ".join(errs)],
                rationale=[RationaleStep(step="validation", text="The claim file is invalid and cannot be assessed automatically: " + "; ".join(errs) + ".",
                                         cites=["ev-form-validation"], assertions=[_a("ev-form-validation", "valid", "is_false")])],
            )
        elig = store.get("ev-eligibility")
        if elig is None:
            anchor = next((e.evidence_id for e in store.evidences), None)
            return DecisionDraft(
                decision="undetermined", route="human_review",
                review_reasons=["eligibility could not be established (a processing stage failed or produced nothing)"],
                rationale=[RationaleStep(step="no-eligibility", text="Eligibility could not be established from the available evidence.", cites=[anchor] if anchor else [])],
            )
        a = elig.attributes
        fraud, cons = store.fraud, store.consistency

        # A. definitive contractual refusal ---------------------------------------------------
        if a.get("eligible") is False:
            cites = ["ev-eligibility", "ev-form-incident-type"]
            asserts = [_a("ev-eligibility", "eligible", "is_false")]
            if a.get("exclusion") == "mechanical_failure":
                cl = self._clause(store, "C-02")
                asserts.append(_a("ev-form-incident-type", "incident_type", "==", "mechanical_failure"))
            else:
                cl = self._clause(store, "C-01")
                cites += ["ev-form-incident-date", "ev-policy-period", "ev-policy-coverage"]
                if not a.get("in_policy_period"):
                    asserts.append(_a("ev-eligibility", "in_policy_period", "is_false"))
                else:
                    asserts.append(_a("ev-eligibility", "collision_cover_active", "is_false"))
            if cl is None:
                return self._abstain(store, elig, "no clause of the contract could be retrieved to justify the refusal")
            cites.append(cl)
            draft = DecisionDraft(
                decision="not_covered", route="automatic", eligible_amount_eur=0.0,
                rationale=[RationaleStep(step="exclusion", text="Not covered: " + "; ".join(a["reasons"]) + f" [{store.attr(cl, 'clause_id')}].", cites=cites, assertions=asserts)],
            )
            return self._gate_confidence(store, draft)

        # B. undetermined eligibility -----------------------------------------------------------
        if a.get("eligible") is None:
            return DecisionDraft(
                decision="undetermined", route="human_review",
                review_reasons=["undetermined: " + "; ".join(a["reasons"])],
                rationale=[RationaleStep(step="undetermined", text="The claim cannot be classified under the contract: " + "; ".join(a["reasons"]) + ".",
                                         cites=["ev-eligibility", "ev-form-incident-type"])],
            )

        # C. eligible (collision in period with cover) -------------------------------------------
        cov = self._clause(store, "C-01")
        images = [e.evidence_id for e in store.where("ev-image-", "image")]
        # C1. contradictions / high risk -> fraud review
        if fraud.risk_level == "high" or cons.material_issue_ids:
            hit_ids = []
            for h in fraud.hits:
                hit_ids += h.evidence_ids
            cites_fraud = _uniq(hit_ids) or ["ev-eligibility"]
            c04 = self._clause(store, "C-04")
            steps = []
            if cov:
                steps.append(RationaleStep(step="coverage-condition", text="Collision cover applies only when the reported damage is consistent with the declared event [C-01].",
                                           cites=[cov, "ev-eligibility"], assertions=[_a("ev-eligibility", "eligible", "is_true")]))
            steps.append(RationaleStep(
                step="contradictions",
                text="Material contradictions were detected: " + " | ".join(h.detail for h in fraud.hits if h.signal_id in ("S01", "S02", "S03", "S12", "S13", "S04", "S05", "S07")) +
                     (" [C-04]." if c04 else ".") + " This is a reason for verification, not proof of fraud.",
                cites=_uniq(cites_fraud + ([c04] if c04 else [])),
            ))
            return DecisionDraft(
                decision="undetermined", route="fraud_review",
                review_reasons=[f"fraud_review: score {fraud.score:.2f} ({fraud.risk_level}); signals " + ", ".join(h.signal_id for h in fraud.hits)],
                rationale=steps,
            )

        # C2. missing / insufficient evidence -> human review (C-03)
        if fraud.missing_evidence:
            c03 = self._clause(store, "C-03")
            cites = _uniq((images or ["ev-eligibility"]) + (["ev-form-declared-amount"] if store.has("ev-form-declared-amount") else []) + ([c03] if c03 else []))
            return DecisionDraft(
                decision="undetermined", route="human_review",
                review_reasons=["missing_evidence: " + "; ".join(fraud.missing_evidence)],
                rationale=[RationaleStep(
                    step="evidence-requirement",
                    text="Required evidence is missing: " + "; ".join(fraud.missing_evidence) + (" [C-03]. " if c03 else ". ")
                    + ("Observations: " + " | ".join(h.detail for h in fraud.hits) + ". " if fraud.hits else "")
                    + "Missing evidence does not prove fraud; it requires human review.",
                    cites=cites)],
            )

        # C3. residual reasons for a human to look (medium risk, ambiguity, degraded evidence, limits)
        reasons: list[str] = []
        degraded = [e for e in store.errors if e.degrades_evidence]
        if degraded:
            reasons.append("degraded_evidence: " + "; ".join(f"{e.state.value} ({e.detail})" for e in degraded))
        if fraud.risk_level == "medium":
            reasons.append(f"risk_indicators: score {fraud.score:.2f} (medium) from " + ", ".join(h.signal_id for h in fraud.hits))
        if cons.status != "consistent":
            reasons.append("ambiguity: " + "; ".join(cons.issues))
        est = store.get("ev-pdf-estimate-amount")
        dmg_img = next((e for e in store.where("ev-image-", "image") if e.attributes.get("damage_detected")), None)
        deductible = store.attr("ev-policy-deductible", "deductible_eur", 0.0)
        amount = est.attributes["amount_eur"] if est else 0.0
        eligible_amount = max(0.0, amount - deductible)
        if amount > s.auto_approve_limit_eur:
            reasons.append(f"authority_limit: estimate {_fmt(amount)} EUR exceeds the automatic limit of {_fmt(s.auto_approve_limit_eur)} EUR")
        c05 = self._clause(store, "C-05")
        if cov is None or c05 is None or est is None or dmg_img is None:
            reasons.append("no applicable clause or evidence could be retrieved for settlement")
        steps = []
        if cov and dmg_img:
            steps.append(RationaleStep(
                step="coverage", text=f"Collision on {store.attr('ev-form-incident-date', 'incident_date')} falls inside the policy period, collision cover is active and the photo shows damage [C-01].",
                cites=_uniq([cov, "ev-eligibility", "ev-form-incident-date", dmg_img.evidence_id]),
                assertions=[_a("ev-eligibility", "eligible", "is_true"), _a(dmg_img.evidence_id, "damage_detected", "is_true")]))
        if est and store.has("ev-form-declared-amount"):
            steps.append(RationaleStep(
                step="amount", text=f"The repair estimate ({_fmt(amount)} EUR) is consistent with the declared amount ({_fmt(store.attr('ev-form-declared-amount', 'amount_eur'))} EUR).",
                cites=["ev-pdf-estimate-amount", "ev-form-declared-amount"],
                assertions=[_a("ev-pdf-estimate-amount", "amount_eur", "==", amount)]))
        if est and c05:
            steps.append(RationaleStep(
                step="deductible", text=f"The policy deductible of {_fmt(deductible)} EUR is subtracted from the eligible repair amount: {_fmt(amount)} - {_fmt(deductible)} = {_fmt(eligible_amount)} EUR [C-05].",
                cites=["ev-policy-deductible", "ev-pdf-estimate-amount", c05],
                assertions=[_a("ev-policy-deductible", "deductible_eur", "==", deductible), _a("ev-pdf-estimate-amount", "amount_eur", "==", amount)]))
        if reasons:
            return DecisionDraft(decision="undetermined", route="human_review", review_reasons=reasons,
                                 rationale=steps or [RationaleStep(step="review", text="; ".join(reasons) + ".", cites=["ev-eligibility"])])
        draft = DecisionDraft(decision="covered", route="automatic", eligible_amount_eur=round(eligible_amount, 2),
                              deductible_eur=float(deductible), rationale=steps)
        return self._gate_confidence(store, draft)

    # -- shared gates --------------------------------------------------------------------------
    def _gate_confidence(self, store: EvidenceStore, draft: DecisionDraft) -> DecisionDraft:
        cites = [c for st in draft.rationale for c in st.cites]
        conf = self._confidence(store, cites)
        if draft.route == "automatic" and conf < self.s.min_confidence_auto:
            draft.route = "human_review"
            draft.review_reasons.append(f"low_confidence: weakest cited evidence has confidence {conf:.2f} < {self.s.min_confidence_auto:.2f}")
            if draft.decision == "covered":
                draft.decision = "undetermined"
                draft.eligible_amount_eur = None
        return draft

    def _abstain(self, store: EvidenceStore, elig, why: str) -> DecisionDraft:
        return DecisionDraft(decision="undetermined", route="human_review", review_reasons=[f"no_clause: {why}"],
                             rationale=[RationaleStep(step="no-clause", text=why + ".", cites=["ev-eligibility"])])


def _uniq(seq):
    seen, out = set(), []
    for x in seq:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


# =========================================================================== LLM backend (optional)
SYSTEM_PROMPT = """You are the arbiter of an auto-insurance claim triage system.
You see ONLY a JSON EvidenceStore (evidences, fraud, consistency, errors). You never see raw documents.
Return a single JSON object: {"decision": "covered|not_covered|undetermined", "route": "automatic|human_review|fraud_review",
"eligible_amount_eur": number|null, "deductible_eur": number|null, "review_reasons": [str],
"rationale": [{"step": str, "text": str, "cites": [evidence_id or clause id], "assertions": [{"evidence_id": str, "attribute": str, "op": "==|is_true|is_false|>=|<=|in|exists", "value": any}]}]}.
Rules: every rationale step MUST cite existing evidence ids (e.g. ev-form-incident-date) and may cite clause ids (e.g. C-01)
only if the matching ev-clause-* evidence is in the store. Never invent ids. A fraud signal is not proof of fraud.
When evidence is missing, contradictory or unreliable, choose route human_review or fraud_review. Output JSON only."""


class LLMArbiter:
    """Probabilistic backend under deterministic guard-rails (see module docstring)."""

    def __init__(self, complete: Callable[[str, str], str], name: str = "llm-arbiter"):
        self.complete, self.name = complete, name
        self.last_prompt_chars = 0

    def decide(self, store: EvidenceStore, feedback: Optional[list[str]] = None) -> DecisionDraft:
        user = "EvidenceStore:\n" + json.dumps(store.to_contract_dict(), ensure_ascii=False)
        if feedback:
            user += "\n\nYour previous answer was REJECTED by the validator:\n- " + "\n- ".join(feedback) + "\nFix these problems and answer again."
        self.last_prompt_chars = len(SYSTEM_PROMPT) + len(user)
        raw = self.complete(SYSTEM_PROMPT, user)
        txt = raw.strip()
        if txt.startswith("```"):
            txt = txt.strip("`").split("\n", 1)[-1].rsplit("```", 1)[0]
        try:
            return DecisionDraft.model_validate_json(txt)
        except (ValidationError, ValueError) as e:
            raise InvalidArbiterOutput(f"output is not a valid DecisionDraft: {str(e)[:300]}") from e


class InvalidArbiterOutput(Exception):
    pass


def litellm_complete(model: str) -> Callable[[str, str], str]:  # pragma: no cover - needs network + key
    """Transport using LiteLLM (pip install litellm; set LLM_API_KEY / provider env vars). Not exercised in CI."""
    import litellm

    def _call(system: str, user: str) -> str:
        r = litellm.completion(model=model, temperature=0, messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
        return r.choices[0].message.content

    return _call
