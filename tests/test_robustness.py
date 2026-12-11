"""Perturbation suite: missing / corrupt / contradictory inputs must end in a well-formed, honest state (never a crash,
never a silent automatic approval)."""
import random
import shutil

import pytest

from vericlaim.evaluation.perturbations import PERTURBATIONS
from vericlaim.ingest import load_claim
from vericlaim.schemas import ErrorState


@pytest.fixture()
def flat_dir(tmp_path, pipeline):
    """The starter demo claim re-written in the flat layout the perturbation suite edits (<root>/case/<id>/, <root>/policies.json)."""
    import json
    from tests.conftest import SAMPLE
    from vericlaim.service import materialise
    claim = load_claim(SAMPLE)
    (tmp_path / "policies.json").write_text(json.dumps([pipeline.registry.get(claim.policy_id).model_dump()]), encoding="utf-8")
    return materialise(claim, tmp_path / "case")


@pytest.mark.parametrize("name", sorted(PERTURBATIONS))
def test_perturbation_meets_its_expectation(name, flat_dir, pipeline):
    apply, exp = PERTURBATIONS[name]
    apply(flat_dir, random.Random(3))                      # must apply cleanly: no skips
    rec = pipeline.process(load_claim(flat_dir)).record
    assert rec.route == exp.route, (rec.decision, rec.route, [e.state.value for e in rec.errors])
    if exp.decision:
        assert rec.decision == exp.decision
    if exp.error_state:
        assert exp.error_state in {e.state.value for e in rec.errors}
    assert rec.explanation and rec.rationale          # even a failure is explained


def test_no_estimate_never_auto_approves(demo_dir, pipeline):
    (demo_dir / "repair-estimate.txt").unlink()
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route != "automatic"
    assert "C-03" in rec.clause_citations


def test_no_photo_never_auto_approves(demo_dir, pipeline):
    for f in demo_dir.glob("*.svg"):
        f.unlink()
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route != "automatic"


def test_corrupt_estimate_is_low_quality_not_a_crash(demo_dir, pipeline):
    (demo_dir / "repair-estimate.txt").write_bytes(bytes(random.Random(1).randrange(256) for _ in range(400)))
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route == "human_review"
    assert {e.state for e in rec.errors} & {ErrorState.LOW_QUALITY, ErrorState.EXTRACTION_FAILED}


def test_unknown_policy_is_invalid_input(demo_dir, pipeline):
    import json
    c = json.loads((demo_dir / "claim.json").read_text())
    c["policy"]["policy_id"] = "POL-DOES-NOT-EXIST"
    (demo_dir / "claim.json").write_text(json.dumps(c))
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route == "human_review"
    assert ErrorState.INVALID_INPUT in {e.state for e in rec.errors}


def test_unsupported_attachment_blocks_automatic_payment(demo_dir, pipeline):
    import json
    (demo_dir / "witness.docx").write_bytes(b"PK\\x03\\x04 not really a docx")
    c = json.loads((demo_dir / "claim.json").read_text())
    c["attachments"].append({"type": "document", "path": "witness.docx"})
    (demo_dir / "claim.json").write_text(json.dumps(c))
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route == "human_review"                    # a file we could not read may contain contrary evidence
    assert ErrorState.INVALID_INPUT in {e.state for e in rec.errors}


def test_a_crashing_stage_degrades_gracefully(demo_dir, pipeline, monkeypatch):
    import vericlaim.agents.image_agent as img

    def boom(*a, **k):
        raise RuntimeError("simulated image-agent crash")

    monkeypatch.setattr(img, "run", boom)
    from vericlaim.orchestrator import Pipeline
    p = Pipeline(registry=pipeline.registry, index=pipeline.index)
    rec = p.process(load_claim(demo_dir)).record
    assert ErrorState.STAGE_FAILED in {e.state for e in rec.errors}
    assert rec.route != "automatic"                      # no photo evidence -> no automatic payment
    assert {t.name for t in rec.trace} >= {"arbiter"}    # the graph still completed
