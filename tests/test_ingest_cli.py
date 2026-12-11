"""Intake validation and the command line."""
import json

import pytest

from vericlaim.cli import main as cli_main
from vericlaim.ingest import claim_from_dict, is_blocking, load_claim, validate_claim
from vericlaim.schemas import ErrorState
from tests.conftest import SAMPLE, SYN


def test_nested_and_flat_claim_formats_are_equivalent(demo_dir):
    nested = load_claim(SAMPLE)
    flat = {"claim_id": nested.claim_id, "policy_id": nested.policy_id,
            "incident": {"date": nested.incident_date, "description": nested.description}, "estimated_amount_eur": nested.estimated_amount_eur,
            "attachments": ["repair-estimate.txt"]}
    c = claim_from_dict(flat, SAMPLE)
    assert (c.claim_id, c.policy_id, c.incident_date, c.estimated_amount_eur) == (nested.claim_id, nested.policy_id, nested.incident_date, nested.estimated_amount_eur)


@pytest.mark.parametrize("edit,fragment", [
    (lambda c: c["incident"].update(date="not-a-date"), "not a valid date"),
    (lambda c: c["incident"].update(estimated_amount_eur=-5), "negative"),
    (lambda c: c["policy"].update(policy_id="POL-NOPE"), "unknown policy"),
    (lambda c: c.update(domain="home"), "unsupported domain"),
])
def test_claim_level_problems_block_processing(demo_dir, registry, edit, fragment):
    c = json.loads((demo_dir / "claim.json").read_text())
    edit(c)
    (demo_dir / "claim.json").write_text(json.dumps(c))
    errs = validate_claim(load_claim(demo_dir), registry)
    assert is_blocking(errs) and any(fragment in e.detail for e in errs)
    assert all(e.state == ErrorState.INVALID_INPUT for e in errs)


def test_missing_attachment_is_reported_but_not_blocking(demo_dir, registry):
    (demo_dir / "damage-rear-view.svg").unlink()
    errs = validate_claim(load_claim(demo_dir), registry)
    assert errs and not is_blocking(errs)


def test_blocking_claim_ends_in_human_review_with_explanation(demo_dir, pipeline):
    c = json.loads((demo_dir / "claim.json").read_text())
    c["incident"]["date"] = "31/31/2026"
    (demo_dir / "claim.json").write_text(json.dumps(c))
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route == "human_review" and rec.decision == "undetermined" and rec.explanation


def test_cli_run_writes_decision_and_store(tmp_path, capsys):
    rc = cli_main(["run", str(SAMPLE), "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert rc in (0, None) and "CLM-DEMO-001" in out
    assert (tmp_path / "CLM-DEMO-001.decision.json").exists() and (tmp_path / "CLM-DEMO-001.evidence-store.json").exists()


def test_cli_run_on_the_supplied_dataset(tmp_path, capsys):
    cli_main(["run", str(SYN / "claims.json"), "--out", str(tmp_path)])
    capsys.readouterr()
    got = {p.name.split(".")[0]: json.loads(p.read_text())["route"] for p in tmp_path.glob("*.decision.json")}
    assert got == {"CLM-SYN-001": "automatic", "CLM-SYN-002": "human_review", "CLM-SYN-003": "fraud_review", "CLM-SYN-004": "automatic"}
