"""FastAPI demo app: ``python -m vericlaim serve`` then open http://127.0.0.1:8000"""
from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import service
from .agents.arbiter import RuleArbiter
from .evaluation.perturbations import PERTURBATIONS
from .ingest import load_claim
from .orchestrator import Pipeline
from .rag.contract import ContractIndex
from .schemas import EvidenceStore
from .validator import validate_draft

app = FastAPI(title="VeriClaim", version="0.1.0", description="Explainable, traceable auto-insurance claim triage (prototype, synthetic data only)")
WEB = Path(__file__).parent / "web"


class ProcessRequest(BaseModel):
    claim_id: str
    perturbation: Optional[str] = None


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB / "index.html")


@app.get("/api/claims")
def claims() -> list[dict]:
    return [{"claim_id": k, **{kk: v for kk, v in e.items() if kk != "path"}} for k, e in service.catalogue().items()]


@app.get("/api/perturbations")
def perturbations() -> list[dict]:
    return [{"name": n, "description": exp.description} for n, (_, exp) in PERTURBATIONS.items()]


@app.get("/api/clauses")
def clauses() -> list[dict]:
    return [{"clause_id": c.clause_id, "title": c.title, "text": c.text} for c in ContractIndex.from_file().clauses]


@app.post("/api/process")
def process(req: ProcessRequest) -> dict:
    try:
        res = service.process(req.claim_id, req.perturbation)
    except KeyError:
        raise HTTPException(404, f"unknown claim {req.claim_id!r}")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"record": json.loads(res.record.to_json()), "store": res.store.to_contract_dict()}


@app.post("/api/upload")
async def upload(claim: UploadFile = File(..., description="claim.json"), files: list[UploadFile] = File(default=[])) -> dict:
    """Receive a claim file (claim.json + attachments) and process it. Files are written to a temp dir and deleted."""
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)
        (d / "claim.json").write_bytes(await claim.read())
        for f in files:
            name = Path(f.filename or "attachment").name            # strip any path component
            (d / name).write_bytes(await f.read())
        res = Pipeline(registry=service.registry()).process(load_claim(d))
    return {"record": json.loads(res.record.to_json()), "store": res.store.to_contract_dict()}


@app.post("/api/blind-check")
def blind_check(store: dict) -> dict:
    """Run ONLY the arbiter + validator on an EvidenceStore payload: proves the decision needs no raw file."""
    try:
        st = EvidenceStore.model_validate(store)
    except Exception as e:
        raise HTTPException(422, f"invalid EvidenceStore: {str(e)[:300]}")
    draft = RuleArbiter().decide(st)
    issues = validate_draft(draft, st, ContractIndex.from_file())
    return {"decision": draft.decision, "route": draft.route, "eligible_amount_eur": draft.eligible_amount_eur,
            "validator_issues": [str(i) for i in issues], "explanation": " ".join(s.text for s in draft.rationale)}
