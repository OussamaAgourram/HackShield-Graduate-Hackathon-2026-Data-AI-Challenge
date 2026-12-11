"""Shared fixtures. Everything runs offline; no model download, no network."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from vericlaim.config import DATA_DIR
from vericlaim.ingest import PolicyRegistry, load_claim, load_claims
from vericlaim.orchestrator import Pipeline
from vericlaim.rag.contract import ContractIndex

SYN = DATA_DIR / "synthetic-dataset"
SAMPLE = DATA_DIR / "sample-claim"


@pytest.fixture(scope="session")
def registry() -> PolicyRegistry:
    return PolicyRegistry.from_files()


@pytest.fixture(scope="session")
def index() -> ContractIndex:
    return ContractIndex.from_file()


@pytest.fixture(scope="session")
def pipeline(registry, index) -> Pipeline:
    return Pipeline(registry=registry, index=index)


@pytest.fixture(scope="session")
def official(pipeline):
    """claim_id -> Result for the 4 supplied synthetic claims + the starter demo claim."""
    out = {c.claim_id: pipeline.process(c) for c in load_claims(SYN / "claims.json")}
    demo = load_claim(SAMPLE)
    out[demo.claim_id] = pipeline.process(demo)
    return out


@pytest.fixture(scope="session")
def expected() -> dict:
    return {e["claim_id"]: e for e in json.loads((SYN / "expected-results.json").read_text())}


@pytest.fixture()
def demo_dir(tmp_path) -> Path:
    """A writable copy of the starter demo claim (flat layout) that tests can mutate."""
    d = tmp_path / "CLM-DEMO-001"
    shutil.copytree(SAMPLE, d)
    return d
