"""The arbiter must decide from the EvidenceStore alone: no raw file, claim form or policy record needed."""
import json
import shutil

from vericlaim.agents.arbiter import RuleArbiter
from vericlaim.cli import main as cli_main
from vericlaim.ingest import load_claim
from vericlaim.orchestrator import Pipeline, save_result
from vericlaim.schemas import EvidenceStore
from vericlaim.validator import validate_draft


def test_arbiter_from_serialised_store_matches_pipeline(official, index, tmp_path):
    for cid, res in official.items():
        p = tmp_path / f"{cid}.json"
        res.store.save(p)
        reloaded = EvidenceStore.load(p)                      # raw files are not involved at all
        d = RuleArbiter().decide(reloaded)
        assert (d.decision, d.route) == (res.record.decision, res.record.route), cid
        assert validate_draft(d, reloaded, index) == []


def test_deleting_every_raw_file_does_not_change_the_blind_decision(demo_dir, pipeline, index, tmp_path):
    res = pipeline.process(load_claim(demo_dir))
    store_path = tmp_path / "store.json"
    res.store.save(store_path)
    shutil.rmtree(demo_dir)                                   # photos, estimate, claim.json: all gone
    assert not demo_dir.exists()
    d = RuleArbiter().decide(EvidenceStore.load(store_path))
    assert (d.decision, d.route) == ("covered", "automatic")


def test_cli_blind_check(official, tmp_path, capsys):
    p = tmp_path / "s.json"
    official["CLM-SYN-003"].store.save(p)
    rc = cli_main(["blind-check", str(p)])
    out = capsys.readouterr().out
    assert rc in (0, None)
    assert "fraud_review" in out
