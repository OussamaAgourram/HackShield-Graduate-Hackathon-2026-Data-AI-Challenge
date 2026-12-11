"""Claim reception and validation.

Two input layouts exist in the starter kit and both are supported:

* ``data/sample-claim/claim.json``      - nested ``incident`` / ``policy`` / typed attachments (FR);
* ``data/synthetic-dataset/claims.json`` - list of flat claims, policy referenced by id.

`load_claims` / `load_claim` normalise them into :class:`Claim`. `validate_claim` returns a list of
:class:`PipelineError`; a claim-level `invalid_input` means the claim cannot be assessed at all,
whereas attachment-level problems only degrade the evidence available.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Iterable, Optional

from .config import (DEFAULT_POLICY_FILES, SUPPORTED_DOC_EXT, SUPPORTED_IMAGE_EXT, UNSUPPORTED_BUT_KNOWN_EXT)
from .lexicon import parse_date, parse_datetime_date
from .schemas import Attachment, Claim, ErrorState, PipelineError, PolicyRecord


# --------------------------------------------------------------------------- policies
class PolicyRegistry:
    def __init__(self, records: Iterable[PolicyRecord] = ()):
        self._by_id = {r.policy_id: r for r in records}

    @classmethod
    def from_files(cls, files: Iterable[Path] = DEFAULT_POLICY_FILES) -> "PolicyRegistry":
        recs: list[PolicyRecord] = []
        for f in files:
            f = Path(f)
            if f.exists():
                recs += [PolicyRecord.model_validate(x) for x in json.loads(f.read_text(encoding="utf-8"))]
        return cls(recs)

    def get(self, policy_id: Optional[str]) -> Optional[PolicyRecord]:
        return self._by_id.get(policy_id or "")

    def add(self, rec: PolicyRecord) -> None:
        self._by_id[rec.policy_id] = rec

    def __len__(self) -> int:
        return len(self._by_id)


# --------------------------------------------------------------------------- attachments
_DOC_NAME_RE = re.compile(r"(estimate|devis|quote|quotation|invoice|facture|estimation)", re.I)


def attachment_kind(path: str, declared: Optional[str] = None) -> str:
    """Classify by extension, with one disambiguation: a raster file is a *scanned document* (not a damage photo)
    when the claim declares it as pdf/document or its file name says estimate/quote/invoice. Anything else raster
    stays a photo; a mis-named scan therefore fails safe (photo 'not assessed' -> human review)."""
    ext = Path(path).suffix.lower()
    if ext in {".png", ".jpg", ".jpeg"} and (str(declared or "").lower() in ("pdf", "document", "doc") or _DOC_NAME_RE.search(Path(path).stem)):
        return "pdf"
    if ext in SUPPORTED_IMAGE_EXT:
        return "image"
    if ext in SUPPORTED_DOC_EXT:
        return "pdf"
    if ext in UNSUPPORTED_BUT_KNOWN_EXT:
        return "audio"
    # Unknown extension: whatever the claim form *declares*, we cannot read it. Flag it (attachment-level invalid_input)
    # instead of silently ignoring a file that may contain evidence against the claim.
    return "other"


def _norm_attachments(raw: Any, base: Path) -> list[Attachment]:
    out: list[Attachment] = []
    for item in raw or []:
        if isinstance(item, str):
            p, declared = item, None
        elif isinstance(item, dict) and "path" in item:
            p, declared = str(item["path"]), item.get("type")
        else:
            continue
        resolved = (base / p).resolve()
        out.append(Attachment(type=attachment_kind(p, declared), path=p, resolved_path=str(resolved), exists=resolved.is_file()))
    return out


# --------------------------------------------------------------------------- loading
def claim_from_dict(d: dict, base: Path) -> Claim:
    """Normalise either layout into a Claim. Never raises on missing fields (validation does)."""
    problems: list[str] = []
    inc = d.get("incident") or {}
    if not isinstance(inc, dict):
        problems.append("`incident` must be an object")
        inc = {}
    pol = d.get("policy") if isinstance(d.get("policy"), dict) else None
    amount = d.get("estimated_amount_eur", inc.get("estimated_amount_eur"))
    try:
        amount_f = None if amount is None else float(amount)
    except (TypeError, ValueError):
        problems.append(f"estimated amount {amount!r} is not a number")
        amount_f = None
    history = d.get("history") or {}
    prior = d.get("prior_claims_12m", history.get("prior_claims_12m") if isinstance(history, dict) else None)
    return Claim(
        claim_id=str(d.get("claim_id") or ""),
        domain=str(d.get("domain") or "auto"),
        declared_at=d.get("declared_at"),
        incident_date=inc.get("date"),
        incident_type=inc.get("type"),
        description=str(inc.get("description") or ""),
        location=inc.get("location"),
        estimated_amount_eur=amount_f,
        policy_id=d.get("policy_id") or (pol or {}).get("policy_id"),
        embedded_policy=pol,
        attachments=_norm_attachments(d.get("attachments"), base),
        reported_by=d.get("reported_by"),
        prior_claims_12m=prior if isinstance(prior, int) else None,
        base_dir=str(base),
        raw_problems=problems,
    )


def load_claim(path: Path) -> Claim:
    """Load one claim from a folder containing claim.json, or from a claim .json file."""
    p = Path(path)
    f = p / "claim.json" if p.is_dir() else p
    if not f.exists():
        return Claim(claim_id=p.name, raw_problems=[f"claim file not found: {f}"], base_dir=str(p))
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as e:
        return Claim(claim_id=p.name, raw_problems=[f"claim file is not valid JSON: {e}"], base_dir=str(f.parent))
    if isinstance(data, list):
        if not data:
            return Claim(claim_id=p.name, raw_problems=["claim file contains an empty list"], base_dir=str(f.parent))
        data = data[0]
    if not isinstance(data, dict):
        return Claim(claim_id=p.name, raw_problems=["claim file root must be an object"], base_dir=str(f.parent))
    return claim_from_dict(data, f.parent)


def load_claims(path: Path) -> list[Claim]:
    """Load every claim of a dataset file (list of claims) or a single claim file/folder."""
    p = Path(path)
    f = p / "claim.json" if p.is_dir() else p
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return [load_claim(p)]
        if isinstance(data, list):
            return [claim_from_dict(x, f.parent) for x in data if isinstance(x, dict)]
    return [load_claim(p)]


# --------------------------------------------------------------------------- validation
def validate_claim(claim: Claim, registry: PolicyRegistry) -> list[PipelineError]:
    """Return validation errors. `invalid_input` errors with ``source_ref == 'claim'`` are blocking."""
    errs: list[PipelineError] = []

    def block(detail: str, ref: str = "claim") -> None:
        errs.append(PipelineError(state=ErrorState.INVALID_INPUT, stage="validate", detail=detail, source_ref=ref))

    for p in claim.raw_problems:
        block(p)
    if not claim.claim_id:
        block("missing claim_id")
    if claim.domain != "auto":
        block(f"unsupported domain {claim.domain!r}: this prototype handles only 'auto'")
    if not claim.description.strip():
        block("missing incident description")
    inc = parse_date(claim.incident_date)
    if not claim.incident_date:
        block("missing incident date")
    elif inc is None:
        block(f"incident date {claim.incident_date!r} is not a valid date")
    if claim.declared_at and parse_datetime_date(claim.declared_at) is None:
        block(f"declared_at {claim.declared_at!r} is not a valid date-time")
    if claim.estimated_amount_eur is not None and claim.estimated_amount_eur < 0:
        block("declared amount is negative")
    if not claim.policy_id:
        block("missing policy_id")
    elif registry.get(claim.policy_id) is None:
        block(f"unknown policy {claim.policy_id!r} (not in the policy registry)", ref="policy")

    for a in claim.attachments:
        if not a.exists:
            errs.append(PipelineError(state=ErrorState.INVALID_INPUT, stage="validate",
                                      detail=f"declared attachment not found: {a.path}", source_ref=a.path))
        elif a.type == "audio":
            errs.append(PipelineError(state=ErrorState.INVALID_INPUT, stage="validate",
                                      detail=f"unsupported modality (audio) ignored: {a.path}", source_ref=a.path))
        elif a.type == "other":
            errs.append(PipelineError(state=ErrorState.INVALID_INPUT, stage="validate",
                                      detail=f"unsupported file type {Path(a.path).suffix!r}: {a.path}", source_ref=a.path))
    return errs


def is_blocking(errors: Iterable[PipelineError]) -> bool:
    """A claim is un-assessable when a claim-level / policy-level invalid_input exists."""
    return any(e.state == ErrorState.INVALID_INPUT and e.stage == "validate" and e.source_ref in ("claim", "policy") for e in errors)
