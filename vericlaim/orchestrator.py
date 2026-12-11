"""Deterministic orchestrator: the coordinator is *code*, not a language model.

Static graph::

    validate -> form -> policy -+-> document  -+-> eligibility -> fraud -> consistency -> clauses
                                +-> image     -+                                              |
                                                                  arbiter (blind) <-----------+
                                                                     |  (validator, retry, reject)
                                                                  letter -> DecisionRecord

* Each stage is wrapped: an exception becomes a ``stage_failed`` error on the store and the graph still runs
  to the end (the arbiter then sees a degraded store and must route to a human).
* ``document`` and ``image`` agents run in parallel on private scratch stores that are merged in a fixed order.
* The arbiter receives the EvidenceStore only. Its draft is validated (citations + invariants); an invalid draft is
  regenerated with feedback (LLM backends) and finally rejected -> ``citation_invalid`` + human review.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .agents import (clause_agent, consistency_agent, document_agent, eligibility_agent, form_agent, fraud_agent,
                     image_agent, policy_agent)
from .agents.arbiter import ArbiterBackend, InvalidArbiterOutput, RuleArbiter
from .agents.image_agent import DamageDetector
from .config import DEFAULT_CONTRACT_PATH, DEFAULT_SETTINGS, Settings
from .ingest import PolicyRegistry, is_blocking, validate_claim
from .letter import render as render_letter
from .rag.contract import ContractIndex
from .schemas import (Claim, DecisionDraft, DecisionRecord, ErrorState, EvidenceStore, RationaleStep, StageTrace, dedupe)
from .validator import validate_draft


@dataclass
class Result:
    record: DecisionRecord
    store: EvidenceStore


class Pipeline:
    def __init__(self, registry: Optional[PolicyRegistry] = None, index: Optional[ContractIndex] = None,
                 settings: Settings = DEFAULT_SETTINGS, arbiter: Optional[ArbiterBackend] = None,
                 detector: Optional[DamageDetector] = None, disabled_signals: frozenset[str] = frozenset(),
                 parallel: bool = True, contract_path: Path = DEFAULT_CONTRACT_PATH):
        self.registry = registry or PolicyRegistry.from_files()
        self.index = index or ContractIndex.from_file(contract_path)
        self.settings = settings
        self.arbiter: ArbiterBackend = arbiter or RuleArbiter(settings)
        self.detector = detector
        self.disabled = disabled_signals
        self.parallel = parallel

    # ------------------------------------------------------------------------------------------
    def process(self, claim: Claim) -> Result:
        t_start = time.perf_counter()
        store = EvidenceStore(claim_id=claim.claim_id or "UNKNOWN")
        trace: list[StageTrace] = []

        def stage(name: str, fn: Callable[[], object], target: EvidenceStore = store) -> object:
            t0 = time.perf_counter()
            before = len(target.errors)
            status, detail, out = "ok", "", None
            try:
                out = fn()
                if len(target.errors) > before:
                    status, detail = "degraded", "; ".join(f"{e.state.value}" for e in target.errors[before:])
            except Exception as e:  # a crashing agent must not kill the run
                target.add_error(ErrorState.STAGE_FAILED, name, f"{type(e).__name__}: {e}")
                status, detail = "failed", f"{type(e).__name__}: {e}"
            trace.append(StageTrace(name=name, status=status, ms=round((time.perf_counter() - t0) * 1000, 2), detail=detail))
            return out

        # 1. validate ---------------------------------------------------------------------------
        errs = stage("validate", lambda: validate_claim(claim, self.registry)) or []
        store.errors.extend(errs)  # type: ignore[arg-type]
        blocking = is_blocking(errs)  # type: ignore[arg-type]

        # 2. form + policy (cheap, sequential) ---------------------------------------------------
        stage("form_agent", lambda: form_agent.run(claim, store, errs))  # type: ignore[arg-type]
        if not blocking:
            stage("policy_agent", lambda: policy_agent.run(claim, store, self.registry))

            # 3. document + image agents in parallel on scratch stores ---------------------------
            doc_s, img_s = EvidenceStore(claim_id=store.claim_id), EvidenceStore(claim_id=store.claim_id)
            jobs = [("document_agent", lambda: document_agent.run(claim, doc_s), doc_s),
                    ("image_agent", lambda: image_agent.run(claim, img_s, self.settings, self.detector), img_s)]
            if self.parallel:
                with ThreadPoolExecutor(max_workers=2) as ex:
                    futs = [ex.submit(stage, n, f, s) for n, f, s in jobs]
                    [f.result() for f in futs]
            else:
                for n, f, s in jobs:
                    stage(n, f, s)
            for scratch in (doc_s, img_s):  # fixed merge order -> deterministic ids and output
                for ev in scratch.evidences:
                    store.add(ev)
                store.errors.extend(scratch.errors)

            # 4. contract-side reasoning, risk, audit -------------------------------------------
            stage("eligibility_agent", lambda: eligibility_agent.run(store))
            stage("fraud_aggregator", lambda: fraud_agent.run(store, self.settings, self.disabled))
            stage("consistency_auditor", lambda: consistency_agent.run(store))
            stage("clause_agent", lambda: clause_agent.run(store, self.index, self.settings))
        else:
            for name in ("policy_agent", "document_agent", "image_agent", "eligibility_agent", "fraud_aggregator",
                         "consistency_auditor", "clause_agent"):
                trace.append(StageTrace(name=name, status="skipped", detail="claim failed validation"))
            store.fraud.risk_level, store.fraud.missing_evidence = "unknown", ["a valid, assessable claim file"]

        # 5. blind arbiter + validator ------------------------------------------------------------
        draft = stage("arbiter", lambda: self._arbitrate(store))
        if not isinstance(draft, DecisionDraft):  # arbiter crashed
            draft = self._fallback(store, "the arbiter failed to produce a decision")

        # 6. letter + record -----------------------------------------------------------------------
        letter = str(stage("letter", lambda: render_letter(store.claim_id, draft, store, self.index)) or "")  # type: ignore[arg-type]
        record = self._record(store, draft, letter, trace, blocking, (time.perf_counter() - t_start) * 1000)
        return Result(record=record, store=store)

    # ------------------------------------------------------------------------------------------
    def _arbitrate(self, store: EvidenceStore) -> DecisionDraft:
        attempts = 1 if isinstance(self.arbiter, RuleArbiter) else self.settings.llm_max_attempts
        feedback: Optional[list[str]] = None
        for attempt in range(1, attempts + 1):
            try:
                draft = self.arbiter.decide(store, feedback)
            except InvalidArbiterOutput as e:
                feedback = [str(e)]
                continue
            issues = validate_draft(draft, store, self.index)
            if not issues:
                return draft
            feedback = [str(i) for i in issues]
        store.add_error(ErrorState.CITATION_INVALID, "validator",
                        f"arbiter output rejected after {attempts} attempt(s): " + " | ".join((feedback or [])[:4]))
        return self._fallback(store, "the arbiter output was rejected by the citation validator")

    @staticmethod
    def _fallback(store: EvidenceStore, why: str) -> DecisionDraft:
        anchor = next((e.evidence_id for e in store.evidences), None)
        return DecisionDraft(decision="undetermined", route="human_review", review_reasons=[f"system: {why}"],
                             rationale=[RationaleStep(step="fallback", text=why[0].upper() + why[1:] + "; a human must decide.",
                                                      cites=[anchor] if anchor else [])])

    # ------------------------------------------------------------------------------------------
    def _record(self, store: EvidenceStore, draft: DecisionDraft, letter: str, trace: list[StageTrace],
                blocking: bool, total_ms: float) -> DecisionRecord:
        ev_cites: list[str] = []
        clause_ids: list[str] = []
        for st in draft.rationale:
            for c in st.cites:
                if c.startswith("ev-clause-"):
                    cid = store.attr(c, "clause_id")
                    if cid:
                        clause_ids.append(cid)
                elif c.startswith("ev-"):
                    ev_cites.append(c)
                else:
                    clause_ids.append(c)
        ev_cites, clause_ids = dedupe(ev_cites), dedupe(clause_ids)
        confs = [store.get(c).confidence for c in ev_cites if store.has(c)]  # type: ignore[union-attr]
        confs += [store.get("ev-clause-" + c.lower()).confidence for c in clause_ids if store.has("ev-clause-" + c.lower())]  # type: ignore[union-attr]
        confidence = round(min(confs), 2) if confs else 0.0
        errors = list(store.errors)
        if draft.route != "automatic":
            errors.append(store_error(ErrorState.NEEDS_HUMAN_REVIEW, "arbiter", "; ".join(draft.review_reasons)))
        degraded = any(e.degrades_evidence or e.state == ErrorState.CITATION_INVALID for e in errors)
        status = "invalid_input" if blocking else ("degraded" if degraded else "ok")
        return DecisionRecord(
            claim_id=store.claim_id, decision=draft.decision, route=draft.route, status=status,
            fraud_score=round(store.fraud.score, 2), fraud_risk=store.fraud.risk_level, fraud_signals=list(store.fraud.signals),
            eligible_amount_eur=draft.eligible_amount_eur, deductible_eur=draft.deductible_eur,
            citations=ev_cites + clause_ids, clause_citations=clause_ids, confidence=confidence,
            needs_human_review=draft.route != "automatic", review_reasons=draft.review_reasons,
            explanation=" ".join(st.text for st in draft.rationale), rationale=draft.rationale, errors=errors,
            letter=letter, trace=trace, total_ms=round(total_ms, 2),
        )


def store_error(state: ErrorState, stage: str, detail: str):
    from .schemas import PipelineError

    return PipelineError(state=state, stage=stage, detail=detail)


def save_result(result: Result, out_dir: Path) -> tuple[Path, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    dec = out_dir / f"{result.record.claim_id}.decision.json"
    sto = out_dir / f"{result.record.claim_id}.evidence-store.json"
    dec.write_text(result.record.to_json(), encoding="utf-8")
    result.store.save(sto)
    return dec, sto
