"""HTTP layer: the same decisions through the API, safe upload handling, blind check."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from vericlaim.api import app
from tests.conftest import SAMPLE

client = TestClient(app)


def test_index_page_and_catalogue():
    assert client.get("/").status_code == 200
    ids = {c["claim_id"] for c in client.get("/api/claims").json()}
    assert {"CLM-SYN-001", "CLM-SYN-002", "CLM-SYN-003", "CLM-SYN-004", "CLM-DEMO-001"} <= ids
    assert len(client.get("/api/clauses").json()) == 5
    assert client.get("/api/perturbations").json()


@pytest.mark.parametrize("cid,route", [("CLM-SYN-001", "automatic"), ("CLM-SYN-002", "human_review"),
                                       ("CLM-SYN-003", "fraud_review"), ("CLM-SYN-004", "automatic")])
def test_process_official_claims(cid, route):
    j = client.post("/api/process", json={"claim_id": cid}).json()
    assert j["record"]["route"] == route and j["store"]["evidences"]


def test_unknown_claim_and_unknown_perturbation():
    assert client.post("/api/process", json={"claim_id": "NOPE"}).status_code == 404
    assert client.post("/api/process", json={"claim_id": "CLM-DEMO-001", "perturbation": "nope"}).status_code == 400


def test_live_perturbation_changes_the_outcome_safely():
    j = client.post("/api/process", json={"claim_id": "CLM-DEMO-001", "perturbation": "drop_estimate"}).json()
    assert j["record"]["route"] == "human_review" and "C-03" in j["record"]["clause_citations"]


def test_blind_check_endpoint_agrees_with_pipeline():
    j = client.post("/api/process", json={"claim_id": "CLM-SYN-003"}).json()
    b = client.post("/api/blind-check", json=j["store"]).json()
    assert (b["decision"], b["route"]) == (j["record"]["decision"], j["record"]["route"]) and b["validator_issues"] == []
    assert client.post("/api/blind-check", json={"bad": 1}).status_code == 422


def _upload_files(extra=()):
    files = [("claim", ("claim.json", (SAMPLE / "claim.json").read_bytes(), "application/json"))]
    for n in ["damage-left-side.svg", "damage-front-bumper.svg", "damage-rear-view.svg", "repair-estimate.txt"]:
        files.append(("files", (n, (SAMPLE / n).read_bytes(), "application/octet-stream")))
    return files + list(extra)


def test_upload_a_claim_file():
    r = client.post("/api/upload", files=_upload_files()).json()["record"]
    assert (r["claim_id"], r["decision"], r["route"]) == ("CLM-DEMO-001", "covered", "automatic")


def test_upload_path_traversal_is_neutralised(tmp_path):
    marker = Path("/tmp/vericlaim-traversal-marker.txt")
    marker.unlink(missing_ok=True)
    client.post("/api/upload", files=_upload_files([("files", ("../../../../../../tmp/vericlaim-traversal-marker.txt", b"x", "text/plain"))]))
    assert not marker.exists()


def test_upload_rejects_garbage_claim_json_gracefully():
    r = client.post("/api/upload", files=[("claim", ("claim.json", b"{not json", "application/json"))])
    assert r.status_code in (200, 400, 422)
    if r.status_code == 200:
        assert r.json()["record"]["route"] == "human_review"
