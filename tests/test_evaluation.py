"""The evaluation harness must itself be trustworthy: deterministic data, correct metrics, no dev/test leakage."""
import json
from collections import Counter

import pytest

from vericlaim.evaluation import metrics as M
from vericlaim.evaluation.generator import SCENARIOS, SPLIT_SEEDS, generate_split


def test_splits_use_different_seeds():
    assert SPLIT_SEEDS["dev"] != SPLIT_SEEDS["test"]


def test_generation_is_reproducible_and_complete(tmp_path):
    a = generate_split("dev", n=40, root=tmp_path / "a")
    b = generate_split("dev", n=40, root=tmp_path / "b")
    assert [x.__dict__ for x in a] == [x.__dict__ for x in b]
    ids = {x.claim_id for x in a}
    assert len(ids) == 40
    for cid in ids:                                         # every claim is materialised with its own claim.json
        assert (tmp_path / "a" / "dev" / cid / "claim.json").exists()
    assert {x.scenario for x in a} <= set(SCENARIOS)


def test_scenario_mix_roughly_follows_weights(tmp_path):
    labels = generate_split("dev", n=200, root=tmp_path)
    counts = Counter(l.scenario for l in labels)
    top = max(SCENARIOS, key=SCENARIOS.get)
    assert counts.most_common(1)[0][0] == top


def test_labels_are_internally_consistent(tmp_path):
    for l in generate_split("dev", n=80, root=tmp_path):
        if l.route == "automatic":
            assert l.decision in ("covered", "not_covered")
        if l.is_fraud:
            assert l.route in ("fraud_review", "human_review")
        if l.decision == "covered":
            assert l.eligible_amount_eur is not None


def test_dev_and_test_claims_do_not_overlap(tmp_path):
    d = {x.claim_id for x in generate_split("dev", n=30, root=tmp_path)}
    t = {x.claim_id for x in generate_split("test", n=30, root=tmp_path)}
    assert not d & t


def test_roc_auc_known_values():
    assert M.roc_auc([0.9, 0.8, 0.2, 0.1], [1, 1, 0, 0]) == 1.0
    assert M.roc_auc([0.1, 0.2, 0.8, 0.9], [1, 1, 0, 0]) == 0.0
    assert M.roc_auc([0.5, 0.5, 0.5, 0.5], [1, 0, 1, 0]) == pytest.approx(0.5)
    assert M.roc_auc([0.3, 0.4], [1, 1]) is None            # undefined with one class


def test_prf_known_values():
    r = M.prf(tp=8, fp=2, fn=2)
    assert r["precision"] == pytest.approx(0.8) and r["recall"] == pytest.approx(0.8) and r["f1"] == pytest.approx(0.8)
    z = M.prf(0, 0, 0)                                      # nothing to find, nothing predicted: undefined, not "0" or "1"
    assert z["precision"] is None and z["recall"] is None


def test_percentile_and_confusion():
    assert M.percentile([1, 2, 3, 4, 5], 0.5) == 3          # q is a fraction in [0, 1]
    assert M.percentile([5], 0.95) == 5
    assert M.percentile([], 0.95) == 0.0
    assert M.percentile([0, 10], 0.95) == pytest.approx(9.5)
    cm = M.confusion([("a", "a"), ("a", "b"), ("b", "b")], ["a", "b"])
    assert json.dumps(cm)                                    # serialisable
    assert cm["a"]["a"] == 1 and cm["a"]["b"] == 1 and cm["b"]["b"] == 1
