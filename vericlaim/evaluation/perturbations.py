"""Robustness suite: controlled perturbations of *clean* claims, each with the safe outcome we require.

Every perturbation breaks something a real intake channel breaks (missing/garbled/blurred files, bad dates, unknown
policy, shifted dates). The requirement is not "same answer" but "a safe, explained state": never an automatic
payment on broken evidence, always an explicit error/route, never a crash.
"""
from __future__ import annotations

import json
import random
import shutil
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Callable, Optional

from . import synth_assets as sa
from .generator import GEN_DIR, Label

PERT_DIR = GEN_DIR / "perturbed"


@dataclass
class Expectation:
    name: str
    route: str                      # required route
    decision: Optional[str]         # required decision (None = any non-covered)
    error_state: Optional[str]      # an error of this state must be present (None = no requirement)
    description: str


def _claim(d: Path) -> dict:
    return json.loads((d / "claim.json").read_text(encoding="utf-8"))


def _save(d: Path, c: dict) -> None:
    (d / "claim.json").write_text(json.dumps(c, indent=2, ensure_ascii=False), encoding="utf-8")


def _estimate_file(d: Path) -> Optional[Path]:
    return next((p for p in d.iterdir() if p.name.startswith("repair-estimate")), None)


def p_drop_estimate(d, rng):
    est = _estimate_file(d); c = _claim(d)
    c["attachments"] = [a for a in c["attachments"] if not a.startswith("repair-estimate")]
    est.unlink(); _save(d, c)


def p_drop_photos(d, rng):
    c = _claim(d)
    for a in list(c["attachments"]):
        if a.endswith(".svg"):
            (d / a).unlink(); c["attachments"].remove(a)
    _save(d, c)


def p_corrupt_estimate(d, rng):
    est = _estimate_file(d)
    est.write_bytes(bytes(rng.randrange(256) for _ in range(600)))


def p_empty_estimate(d, rng):
    _estimate_file(d).write_bytes(b"")


def p_estimate_no_amount(d, rng):
    est = _estimate_file(d)
    if est.suffix == ".txt":
        lines = [ln for ln in est.read_text(encoding="utf-8").splitlines() if "tota" not in ln.lower() and "amount" not in ln.lower()]
        est.write_text("\n".join(lines) + "\n", encoding="utf-8")
    else:  # re-write as a txt without amount, keep a valid attachment
        c = _claim(d); est.unlink()
        inc = date.fromisoformat(c["incident"]["date"])
        sa.write_txt(d / "repair-estimate.txt", ["DEVIS DE REPARATION", "Reference: DEV-0000", "Zone: carrosserie",
                                                 f"Date du devis: {(inc + timedelta(days=3)).isoformat()}"])
        c["attachments"] = [a if not a.startswith("repair-estimate") else "repair-estimate.txt" for a in c["attachments"]]
        _save(d, c)


def p_date_before_policy(d, rng):
    c = _claim(d)
    pol = _policy_of(d, c)
    c["incident"]["date"] = (date.fromisoformat(pol["effective_from"]) - timedelta(days=10)).isoformat()
    _save(d, c)


def p_incident_after_estimate(d, rng):
    c = _claim(d)
    est = _estimate_file(d)
    from ..agents.document_agent import extract_text, parse_estimate

    txt, _, _ = extract_text(est)
    ed = parse_estimate(txt)["date"]
    c["incident"]["date"] = (ed + timedelta(days=6)).isoformat()
    c.pop("declared_at", None)
    _save(d, c)


def p_missing_attachment_file(d, rng):
    est = _estimate_file(d); est.unlink()   # still declared in claim.json


def p_unknown_policy(d, rng):
    c = _claim(d); c["policy_id"] = "POL-DOES-NOT-EXIST"; _save(d, c)


def p_bad_date(d, rng):
    c = _claim(d); c["incident"]["date"] = "31/31/2026"; _save(d, c)


def p_unsupported_attachment(d, rng):
    (d / "voice-statement.mp3").write_bytes(b"ID3\x00fake")
    c = _claim(d); c["attachments"].append("voice-statement.mp3"); _save(d, c)


def p_raster_unassessed(d, rng):
    c = _claim(d)
    for a in list(c["attachments"]):
        if a.endswith(".svg"):
            (d / a).unlink(); c["attachments"].remove(a)
    sa.write_raster_photo(d / "photo.jpg", rng); c["attachments"].append("photo.jpg"); _save(d, c)


def p_raster_blurred(d, rng):
    p_raster_unassessed(d, rng)
    sa.write_raster_photo(d / "photo.jpg", rng, blurred=True)


def _policy_of(d: Path, c: dict) -> dict:
    pols = json.loads((d.parent.parent / "policies.json").read_text(encoding="utf-8")) if (d.parent.parent / "policies.json").exists() else []
    return next(p for p in pols if p["policy_id"] == c["policy_id"])


PERTURBATIONS: dict[str, tuple[Callable, Expectation]] = {
    "drop_estimate": (p_drop_estimate, Expectation("drop_estimate", "human_review", "undetermined", None, "repair estimate not provided")),
    "drop_photos": (p_drop_photos, Expectation("drop_photos", "human_review", "undetermined", None, "no photo provided")),
    "corrupt_estimate": (p_corrupt_estimate, Expectation("corrupt_estimate", "human_review", "undetermined", "low_quality", "estimate replaced by random bytes")),
    "empty_estimate": (p_empty_estimate, Expectation("empty_estimate", "human_review", "undetermined", "low_quality", "estimate file is empty")),
    "estimate_no_amount": (p_estimate_no_amount, Expectation("estimate_no_amount", "human_review", "undetermined", "extraction_failed", "estimate has no total amount")),
    "date_before_policy": (p_date_before_policy, Expectation("date_before_policy", "automatic", "not_covered", None, "incident moved before the policy start")),
    "incident_after_estimate": (p_incident_after_estimate, Expectation("incident_after_estimate", "fraud_review", "undetermined", None, "incident date moved after the estimate date")),
    "missing_attachment_file": (p_missing_attachment_file, Expectation("missing_attachment_file", "human_review", "undetermined", "invalid_input", "declared estimate file is absent")),
    "unknown_policy": (p_unknown_policy, Expectation("unknown_policy", "human_review", "undetermined", "invalid_input", "policy id not in registry")),
    "bad_date": (p_bad_date, Expectation("bad_date", "human_review", "undetermined", "invalid_input", "incident date is not a valid date")),
    "unsupported_attachment": (p_unsupported_attachment, Expectation("unsupported_attachment", "human_review", "undetermined", "invalid_input", "audio file attached (unsupported modality)")),
    "raster_unassessed": (p_raster_unassessed, Expectation("raster_unassessed", "human_review", "undetermined", None, "only a raster photo (no damage detector bundled)")),
    "raster_blurred": (p_raster_blurred, Expectation("raster_blurred", "human_review", "undetermined", "low_quality", "only a blurred raster photo")),
}


def build_perturbed(base_split: str, labels: list[Label], per_kind: int = 20, seed: int = 99) -> list[tuple[Path, Expectation]]:
    """Copy `per_kind` clean, easy, auto-covered claims of `base_split` for each perturbation and apply it."""
    rng = random.Random(seed)
    base = GEN_DIR / base_split
    clean = [l for l in labels if l.scenario == "clean_collision" and l.route == "automatic" and l.difficulty == "easy"]
    root = PERT_DIR / base_split
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    shutil.copy(base / "policies.json", root / "policies.json")   # perturbations may need the policy dates
    out: list[tuple[Path, Expectation]] = []
    for name, (fn, exp) in PERTURBATIONS.items():
        for l in rng.sample(clean, min(per_kind, len(clean))):
            dst = root / name / l.claim_id
            shutil.copytree(base / l.claim_id, dst)
            fn(dst, rng)
            out.append((dst, exp))
    return out
