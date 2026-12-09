"""Typed data contracts shared by every stage of the pipeline.

The EvidenceStore is the only interface between the specialist agents and the arbiter.
Its JSON form must validate against contracts/evidence-store.schema.json (checked in tests
and by `EvidenceStore.validate_contract`). We extend the contract only with *additional*
properties, never by changing the required ones.
"""
from __future__ import annotations

import json
import re
from enum import Enum
from pathlib import Path
from typing import Any, Iterable, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .config import CONTRACT_SCHEMA_PATH

EVIDENCE_ID_RE = re.compile(r"^ev-[a-z0-9-]+$")


class ErrorState(str, Enum):
    """Explicit, observable failure states (ARCHITECTURE.md)."""

    INVALID_INPUT = "invalid_input"
    LOW_QUALITY = "low_quality"
    EXTRACTION_FAILED = "extraction_failed"
    CITATION_INVALID = "citation_invalid"
    NEEDS_HUMAN_REVIEW = "needs_human_review"
    STAGE_FAILED = "stage_failed"  # an agent crashed; the graph still ran to the end


class PipelineError(BaseModel):
    state: ErrorState
    stage: str
    detail: str
    source_ref: Optional[str] = None

    @property
    def degrades_evidence(self) -> bool:
        """True when a piece of the file could not be used (so money must not move automatically)."""
        if self.state in (ErrorState.LOW_QUALITY, ErrorState.EXTRACTION_FAILED, ErrorState.STAGE_FAILED):
            return True
        # attachment-level invalid input (missing / unsupported file); claim-level ones are handled by validation
        return self.state == ErrorState.INVALID_INPUT and self.source_ref not in (None, "claim", "policy")


# --------------------------------------------------------------------------- claim input
class Attachment(BaseModel):
    type: str  # image | pdf | audio | other
    path: str  # as declared in the claim
    resolved_path: Optional[str] = None  # absolute path, filled by ingest
    exists: bool = False


class Claim(BaseModel):
    """Normalised claim file. Dates stay raw strings: parsing problems are *validation* errors."""

    model_config = ConfigDict(extra="ignore")

    claim_id: str = ""
    domain: str = "auto"
    declared_at: Optional[str] = None
    incident_date: Optional[str] = None
    incident_type: Optional[str] = None
    description: str = ""
    location: Optional[str] = None
    estimated_amount_eur: Optional[float] = None
    policy_id: Optional[str] = None
    embedded_policy: Optional[dict] = None
    attachments: list[Attachment] = Field(default_factory=list)
    reported_by: Optional[str] = None
    prior_claims_12m: Optional[int] = None
    base_dir: Optional[str] = None
    raw_problems: list[str] = Field(default_factory=list)  # problems found while normalising


class PolicyRecord(BaseModel):
    policy_id: str
    product: str = ""
    effective_from: str
    effective_to: str
    coverage: list[str] = Field(default_factory=list)
    deductible_eur: float = 0.0


# --------------------------------------------------------------------------- EvidenceStore
class Evidence(BaseModel):
    evidence_id: str
    source_type: Literal["form", "image", "pdf", "audio", "contract"]
    source_ref: str = ""
    claim: str
    confidence: float = Field(ge=0.0, le=1.0)
    attributes: dict[str, Any] = Field(default_factory=dict)

    @field_validator("evidence_id")
    @classmethod
    def _valid_id(cls, v: str) -> str:
        if not EVIDENCE_ID_RE.match(v):
            raise ValueError(f"evidence_id {v!r} must match {EVIDENCE_ID_RE.pattern}")
        return v


class SignalHit(BaseModel):
    signal_id: str
    name: str
    weight: float
    material: bool = False
    payout_related: bool = False
    detail: str
    evidence_ids: list[str] = Field(default_factory=list)

    def as_text(self) -> str:
        refs = ", ".join(self.evidence_ids)
        return f"{self.signal_id} {self.name} (w={self.weight:.2f}): {self.detail} [{refs}]"


class Fraud(BaseModel):
    """`score` and `signals` are the contract fields; the rest is our (additive) detail."""

    score: float = Field(default=0.0, ge=0.0, le=1.0)
    signals: list[str] = Field(default_factory=list)
    risk_level: Literal["low", "medium", "high", "unknown"] = "unknown"
    evidence_sufficiency: float = 0.0
    missing_evidence: list[str] = Field(default_factory=list)
    hits: list[SignalHit] = Field(default_factory=list)
    skipped: list[str] = Field(default_factory=list)  # signals not evaluated, with reason
    note: str = "Fraud score is a prioritisation index for human reviewers, not proof of fraud."


class Consistency(BaseModel):
    status: Literal["consistent", "ambiguous", "inconsistent"] = "consistent"
    issues: list[str] = Field(default_factory=list)
    material_issue_ids: list[str] = Field(default_factory=list)  # signal ids of material contradictions


class EvidenceStore(BaseModel):
    claim_id: str
    domain: Literal["auto"] = "auto"
    evidences: list[Evidence] = Field(default_factory=list)
    fraud: Fraud = Field(default_factory=Fraud)
    consistency: Consistency = Field(default_factory=Consistency)
    errors: list[PipelineError] = Field(default_factory=list)  # additive extension

    # -- write API (used by agents) ------------------------------------------------------
    def add(self, ev: Evidence) -> Evidence:
        if self.has(ev.evidence_id):
            raise ValueError(f"duplicate evidence_id {ev.evidence_id}")
        self.evidences.append(ev)
        return ev

    def add_error(self, state: ErrorState, stage: str, detail: str, source_ref: str | None = None) -> None:
        self.errors.append(PipelineError(state=state, stage=stage, detail=detail, source_ref=source_ref))

    # -- read API (used by the arbiter) --------------------------------------------------
    def has(self, evidence_id: str) -> bool:
        return any(e.evidence_id == evidence_id for e in self.evidences)

    def get(self, evidence_id: str) -> Optional[Evidence]:
        for e in self.evidences:
            if e.evidence_id == evidence_id:
                return e
        return None

    def ids(self) -> set[str]:
        return {e.evidence_id for e in self.evidences}

    def where(self, prefix: str = "", source_type: str | None = None) -> list[Evidence]:
        return [
            e
            for e in self.evidences
            if e.evidence_id.startswith(prefix) and (source_type is None or e.source_type == source_type)
        ]

    def attr(self, evidence_id: str, key: str, default: Any = None) -> Any:
        ev = self.get(evidence_id)
        return default if ev is None else ev.attributes.get(key, default)

    # -- (de)serialisation ---------------------------------------------------------------
    def to_contract_dict(self) -> dict:
        """JSON-able dict: contract fields + additive extensions."""
        d = self.model_dump(mode="json")
        d["fraud"]["signals"] = list(self.fraud.signals)
        return d

    def validate_contract(self, schema_path: Path = CONTRACT_SCHEMA_PATH) -> list[str]:
        """Return a list of JSON-Schema violations (empty list = valid)."""
        import jsonschema

        schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(schema)
        return [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in validator.iter_errors(self.to_contract_dict())]

    def save(self, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(self.to_contract_dict(), indent=2, ensure_ascii=False), encoding="utf-8")

    @classmethod
    def load(cls, path: Path) -> "EvidenceStore":
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))


# --------------------------------------------------------------------------- decision output
class RationaleStep(BaseModel):
    """One sentence of the arbiter's reasoning.

    `cites` must exist in the EvidenceStore (evidence ids) or in the clause index (clause ids).
    `assertions` let the validator check that a cited evidence actually *supports* the sentence:
    each assertion is (evidence_id, attribute, op, value).
    """

    step: str
    text: str
    cites: list[str] = Field(default_factory=list)
    assertions: list["Assertion"] = Field(default_factory=list)


class Assertion(BaseModel):
    evidence_id: str
    attribute: str
    op: Literal["==", "is_true", "is_false", ">=", "<=", "in", "exists"] = "=="
    value: Any = None


RationaleStep.model_rebuild()


class DecisionDraft(BaseModel):
    """What an arbiter backend must return (rule-based or LLM)."""

    decision: Literal["covered", "not_covered", "undetermined"]
    route: Literal["automatic", "human_review", "fraud_review"]
    eligible_amount_eur: Optional[float] = None
    deductible_eur: Optional[float] = None
    review_reasons: list[str] = Field(default_factory=list)
    rationale: list[RationaleStep] = Field(default_factory=list)


class StageTrace(BaseModel):
    name: str
    status: Literal["ok", "degraded", "failed", "skipped"] = "ok"
    ms: float = 0.0
    detail: str = ""


class DecisionRecord(BaseModel):
    """Final output. Field names follow RESULTS_EXPECTATIONS.md; extras are additive."""

    claim_id: str
    decision: Literal["covered", "not_covered", "undetermined"]
    route: Literal["automatic", "human_review", "fraud_review"]
    status: Literal["ok", "invalid_input", "degraded"] = "ok"
    fraud_score: float
    fraud_risk: Literal["low", "medium", "high", "unknown"]
    fraud_signals: list[str] = Field(default_factory=list)
    eligible_amount_eur: Optional[float] = None
    deductible_eur: Optional[float] = None
    citations: list[str] = Field(default_factory=list)
    clause_citations: list[str] = Field(default_factory=list)
    confidence: float
    needs_human_review: bool
    review_reasons: list[str] = Field(default_factory=list)
    explanation: str
    rationale: list[RationaleStep] = Field(default_factory=list)
    errors: list[PipelineError] = Field(default_factory=list)
    letter: str = ""
    trace: list[StageTrace] = Field(default_factory=list)
    total_ms: float = 0.0

    def to_json(self, **kw: Any) -> str:
        return self.model_dump_json(indent=2, **kw)


def dedupe(seq: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for s in seq:
        if s not in seen:
            seen.add(s)
            out.append(s)
    return out


def slug(text: str) -> str:
    """Lowercase [a-z0-9-] slug suitable for evidence ids."""
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s or "x"
