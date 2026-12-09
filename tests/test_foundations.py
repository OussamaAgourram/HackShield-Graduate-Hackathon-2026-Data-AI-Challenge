"""Part 1 - foundations: settings, data contracts and the extra policy record.

These tests need only the starter kit plus part 1. They check that our data models
respect the organisers' contracts (contracts/evidence-store.schema.json and the
output example in RESULTS_EXPECTATIONS.md) and reject malformed data.
"""
import json
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest
from pydantic import ValidationError

from vericlaim import config
from vericlaim.config import DEFAULT_SETTINGS
from vericlaim.schemas import DecisionRecord, ErrorState, Evidence, EvidenceStore, PolicyRecord

ROOT = config.REPO_ROOT


def read_json(path: Path):
    # explicit UTF-8: the starter data contains French accents (Windows defaults to another encoding)
    return json.loads(Path(path).read_text(encoding="utf-8"))


def test_every_configured_path_exists():
    for path in (config.CONTRACT_SCHEMA_PATH, config.DECISION_SCHEMA_PATH, config.DEFAULT_CONTRACT_PATH,
                 *config.DEFAULT_POLICY_FILES):
        assert path.exists(), f"missing: {path}"


def test_settings_cannot_be_changed_by_accident():
    with pytest.raises(FrozenInstanceError):
        DEFAULT_SETTINGS.fraud_high = 0.1  # type: ignore[misc]


def test_error_states_cover_the_architecture_document():
    required = {"invalid_input", "low_quality", "extraction_failed", "citation_invalid", "needs_human_review"}
    assert required <= {s.value for s in ErrorState}


def test_organisers_example_store_loads_and_passes_their_schema():
    example = read_json(ROOT / "data" / "sample-claim" / "expected-evidence-store.json")
    store = EvidenceStore.model_validate(example)
    assert len(store.evidences) == len(example["evidences"])
    assert store.validate_contract() == []


def test_store_we_build_passes_their_schema():
    store = EvidenceStore(claim_id="CLM-TEST")
    store.add(Evidence(evidence_id="ev-form-incident-date", source_type="form",
                       claim="The declared incident date is 2026-11-17.", confidence=1.0,
                       attributes={"incident_date": "2026-11-17"}))
    store.add_error(ErrorState.LOW_QUALITY, "image_agent", "photo too dark", "photo1.jpg")
    assert store.validate_contract() == []
    assert store.errors[0].degrades_evidence  # an unusable photo must block automatic payment


@pytest.mark.parametrize("kwargs", [
    {"evidence_id": "photo1"},          # ids must look like ev-...
    {"evidence_id": "ev-Upper"},        # lowercase only
    {"confidence": 1.5},                # confidence is between 0 and 1
    {"confidence": -0.1},
    {"source_type": "email"},           # only the modalities of the contract
])
def test_malformed_evidence_is_rejected(kwargs):
    fields = dict(evidence_id="ev-ok", source_type="form", claim="x", confidence=0.5) | kwargs
    with pytest.raises(ValidationError):
        Evidence(**fields)


def test_duplicate_evidence_id_is_rejected():
    store = EvidenceStore(claim_id="CLM-TEST")
    ev = Evidence(evidence_id="ev-a", source_type="form", claim="x", confidence=1.0)
    store.add(ev)
    with pytest.raises(ValueError):
        store.add(ev)


def test_decision_schema_file_matches_the_code():
    on_disk = read_json(config.DECISION_SCHEMA_PATH)
    in_code = DecisionRecord.model_json_schema()
    for header in ("$schema", "title"):  # labels added to the file only
        on_disk.pop(header, None)
        in_code.pop(header, None)
    assert on_disk == in_code, "regenerate contracts/decision-record.schema.json from DecisionRecord"


def test_decision_record_has_every_field_of_the_organisers_example():
    example_fields = {"claim_id", "decision", "route", "fraud_score", "fraud_signals", "eligible_amount_eur",
                      "citations", "confidence", "needs_human_review", "explanation"}
    assert example_fields <= set(DecisionRecord.model_fields)


def test_policy_files_load_and_include_the_demo_policy():
    ids = [PolicyRecord.model_validate(r).policy_id for p in config.DEFAULT_POLICY_FILES for r in read_json(p)]
    assert "POL-SYN-001" in ids          # referenced by data/sample-claim/claim.json
    assert len(ids) == len(set(ids))     # no policy defined twice
