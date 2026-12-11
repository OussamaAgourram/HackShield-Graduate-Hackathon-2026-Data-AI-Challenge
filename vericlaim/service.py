"""Service layer shared by the API / UI: claim catalogue, claim materialisation, live perturbations."""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from .config import DATA_DIR, DEFAULT_SETTINGS
from .evaluation.generator import GEN_DIR
from .evaluation.perturbations import PERTURBATIONS
from .ingest import PolicyRegistry, load_claim, load_claims
from .orchestrator import Pipeline, Result
from .schemas import Claim


def catalogue() -> dict[str, dict]:
    """claim_id -> {source, path, description}. Official cases first, then a few generated ones if present."""
    cat: dict[str, dict] = {}
    for c in load_claims(DATA_DIR / "synthetic-dataset" / "claims.json"):
        cat[c.claim_id] = {"source": "official", "path": str(DATA_DIR / "synthetic-dataset" / "claims.json"), "description": c.description}
    demo = load_claim(DATA_DIR / "sample-claim")
    cat[demo.claim_id] = {"source": "starter-demo", "path": str(DATA_DIR / "sample-claim"), "description": demo.description}
    lab = GEN_DIR / "test" / "labels.json"
    if lab.exists():
        seen: set[str] = set()
        for l in json.loads(lab.read_text()):
            if l["scenario"] not in seen:                       # one example per scenario
                seen.add(l["scenario"])
                cat[l["claim_id"]] = {"source": f"generated/test ({l['scenario']})", "path": str(GEN_DIR / "test" / l["claim_id"]), "description": l["scenario"]}
    return cat


def registry() -> PolicyRegistry:
    reg = PolicyRegistry.from_files()
    for split in ("dev", "test"):
        p = GEN_DIR / split / "policies.json"
        if p.exists():
            from .schemas import PolicyRecord

            for x in json.loads(p.read_text()):
                reg.add(PolicyRecord.model_validate(x))
    return reg


def load_by_id(claim_id: str) -> Claim:
    entry = catalogue().get(claim_id)
    if not entry:
        raise KeyError(claim_id)
    p = Path(entry["path"])
    for c in (load_claims(p) if p.is_file() else [load_claim(p)]):
        if c.claim_id == claim_id:
            return c
    raise KeyError(claim_id)


def materialise(claim: Claim, dest: Path) -> Path:
    """Copy a claim and its attachments into dest/<claim_id>/ in the flat layout (so a perturbation can edit it)."""
    d = dest / claim.claim_id
    d.mkdir(parents=True, exist_ok=True)
    names = []
    for a in claim.attachments:
        if a.exists:
            shutil.copy(a.resolved_path, d / Path(a.path).name)
            names.append(Path(a.path).name)
    inc = {"date": claim.incident_date, "description": claim.description}
    if claim.incident_type:
        inc["type"] = claim.incident_type
    flat = {"claim_id": claim.claim_id, "policy_id": claim.policy_id, "incident": inc, "estimated_amount_eur": claim.estimated_amount_eur,
            "attachments": names}
    if claim.declared_at:
        flat["declared_at"] = claim.declared_at
    if claim.prior_claims_12m is not None:
        flat["history"] = {"prior_claims_12m": claim.prior_claims_12m}
    (d / "claim.json").write_text(json.dumps(flat, indent=2), encoding="utf-8")
    return d


def process(claim_id: str, perturbation: Optional[str] = None) -> Result:
    claim = load_by_id(claim_id)
    pipe = Pipeline(registry=registry())
    if not perturbation:
        return pipe.process(claim)
    if perturbation not in PERTURBATIONS:
        raise ValueError(f"unknown perturbation {perturbation!r}")
    import random

    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        pol = {p.policy_id: p.model_dump() for p in [pipe.registry.get(claim.policy_id)] if p}
        (root / "policies.json").write_text(json.dumps(list(pol.values())), encoding="utf-8")
        d = materialise(claim, root / "case")
        try:
            PERTURBATIONS[perturbation][0](d, random.Random(7))
        except (StopIteration, AttributeError, FileNotFoundError, KeyError, ValueError, TypeError) as e:
            raise ValueError(f"perturbation {perturbation!r} is not applicable to this claim ({type(e).__name__})") from e
        return pipe.process(load_claim(d))
