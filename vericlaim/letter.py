"""Draft decision letter (template based, deterministic).

Safety rules baked in:
* the letter to the claimant NEVER uses the word "fraud" nor accuses anyone - a fraud-review route is
  worded as "additional verification";
* every refusal states the contract clause relied on and the right to ask for a human re-examination;
* the letter is a *draft* for an adjuster, from a fictional insurer.
"""
from __future__ import annotations

from .rag.contract import ContractIndex
from .schemas import DecisionDraft, EvidenceStore

INSURER = "VeriClaim Mutual (fictional insurer - prototype)"


def _clauses(draft: DecisionDraft, store: EvidenceStore) -> list[str]:
    out, seen = [], set()
    for st in draft.rationale:
        for c in st.cites:
            cid = store.attr(c, "clause_id") if c.startswith("ev-clause-") else (c if c[:2].isupper() and "-" in c and not c.startswith("ev-") else None)
            if cid and cid not in seen:
                seen.add(cid)
                out.append(cid)
    return out


def render(claim_id: str, draft: DecisionDraft, store: EvidenceStore, index: ContractIndex) -> str:
    cl = _clauses(draft, store)
    clause_lines = "\n".join(f"  - Clause {c} ({index.get(c).title})" for c in cl if index.get(c)) or "  - (no clause cited)"
    head = f"{INSURER}\nRe: claim {claim_id}\nDRAFT - to be reviewed by a claims adjuster before sending\n\nDear policyholder,\n\n"
    foot = "\nSincerely,\nClaims Department\n"
    if draft.decision == "covered":
        ded = draft.deductible_eur or 0
        amt = draft.eligible_amount_eur or 0
        est = amt + ded
        body = (f"We have reviewed your claim and accepted it under your collision damage cover.\n"
                f"Repair estimate: {est:,.2f} EUR\nDeductible: {ded:,.2f} EUR\nAmount payable: {amt:,.2f} EUR\n\n"
                f"This decision relies on:\n{clause_lines}\n")
    elif draft.decision == "not_covered":
        reasons = " ".join(st.text for st in draft.rationale)
        body = (f"We have reviewed your claim and regret that it cannot be covered.\nReason: {reasons}\n\n"
                f"This decision relies on:\n{clause_lines}\n\n"
                "If you disagree, you may ask for your file to be re-examined by a claims adjuster and provide additional documents.\n")
    elif draft.route == "fraud_review":
        body = ("Your claim requires additional verification before we can reach a decision. "
                "A claims adjuster will contact you to confirm some details of your file. No decision has been taken yet.\n\n"
                f"Contract references:\n{clause_lines}\n")
    else:
        missing = store.fraud.missing_evidence
        asked = ("Please send us: " + "; ".join(missing) + ".\n") if missing else ""
        body = ("Your claim has been transferred to a claims adjuster for manual review; no decision has been taken yet.\n"
                f"{asked}\nContract references:\n{clause_lines}\n")
    return head + body + foot
