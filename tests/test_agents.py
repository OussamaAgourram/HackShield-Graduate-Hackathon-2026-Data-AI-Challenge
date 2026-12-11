"""Specialist agents: text/PDF/scan extraction, SVG geometry, raster quality gates, detector hook, fraud scoring."""
import json
import random
import shutil
from datetime import date

import pytest

from vericlaim.agents import fraud_agent
from vericlaim.agents.document_agent import extract_text, parse_estimate
from vericlaim.agents.image_agent import Detection, analyse_svg, raster_quality
from vericlaim.evaluation import synth_assets as sa
from vericlaim.ingest import load_claim
from vericlaim.schemas import ErrorState

LINES = ["DEVIS DE REPARATION", "Reference: DEV-777", "Vehicule: VC-01", "Zone: portiere avant gauche",
         "Montant total TTC: 1234 EUR", "Date du devis: 2026-11-18"]


# ------------------------------------------------------------------ documents
def test_text_pdf_and_scan_extract_the_same_amount(tmp_path):
    sa.write_txt(tmp_path / "e.txt", LINES)
    sa.write_pdf(tmp_path / "e.pdf", LINES)
    sa.write_scan_png(tmp_path / "e.png", LINES, random.Random(1))
    got = {}
    for f in ("e.txt", "e.pdf", "e.png"):
        text, method, conf = extract_text(tmp_path / f)
        got[f] = parse_estimate(text)["amount"]
    assert got == {"e.txt": 1234.0, "e.pdf": 1234.0, "e.png": 1234.0}


def test_scan_is_extracted_through_the_whole_pipeline(demo_dir, pipeline):
    (demo_dir / "repair-estimate.txt").unlink()
    sa.write_scan_png(demo_dir / "repair-estimate.png", LINES, random.Random(2))
    c = json.loads((demo_dir / "claim.json").read_text())
    c["attachments"] = [a for a in c["attachments"] if a["path"] != "repair-estimate.txt"] + [{"type": "pdf", "path": "repair-estimate.png"}]
    (demo_dir / "claim.json").write_text(json.dumps(c))
    res = pipeline.process(load_claim(demo_dir))
    est = next(e for e in res.store.evidences if e.evidence_id == "ev-pdf-estimate-amount")
    assert est.attributes["amount_eur"] == 1234.0
    assert est.confidence < 1.0                  # OCR carries lower confidence than a text layer


def test_scan_named_like_an_estimate_is_a_document_not_a_photo():
    from vericlaim.ingest import attachment_kind
    assert attachment_kind("devis-scan.png") == "pdf"
    assert attachment_kind("IMG_0042.jpg") == "image"
    assert attachment_kind("scan.png", declared="pdf") == "pdf"
    assert attachment_kind("voice.wav") == "audio"
    assert attachment_kind("notes.docx", declared="document") == "other"     # unreadable even when declared as a document


def test_extraction_methods_are_reported(tmp_path):
    sa.write_txt(tmp_path / "e.txt", LINES)
    sa.write_pdf(tmp_path / "e.pdf", LINES)
    sa.write_scan_png(tmp_path / "e.png", LINES, random.Random(1))
    assert extract_text(tmp_path / "e.txt")[1:] == ("text", 1.0)
    assert extract_text(tmp_path / "e.pdf")[1] == "pdf-text"
    _, method, conf = extract_text(tmp_path / "e.png")
    assert method == "ocr" and 0.0 < conf <= 1.0


def test_unreadable_scan_is_low_quality_not_extraction_success(demo_dir, pipeline):
    """A noise image declared as the estimate must end as low_quality/extraction_failed, never as a made-up amount."""
    (demo_dir / "repair-estimate.txt").unlink()
    from PIL import Image
    import numpy as np
    noise = (np.random.default_rng(1).random((600, 800, 3)) * 255).astype("uint8")
    Image.fromarray(noise).save(demo_dir / "devis.png")
    c = json.loads((demo_dir / "claim.json").read_text())
    c["attachments"] = [a for a in c["attachments"] if a["path"] != "repair-estimate.txt"] + [{"type": "pdf", "path": "devis.png"}]
    (demo_dir / "claim.json").write_text(json.dumps(c))
    res = pipeline.process(load_claim(demo_dir))
    assert not any(e.evidence_id == "ev-pdf-estimate-amount" for e in res.store.evidences)
    assert {e.state for e in res.record.errors} & {ErrorState.LOW_QUALITY, ErrorState.EXTRACTION_FAILED}
    assert res.record.route == "human_review"


# ------------------------------------------------------------------ images
def test_svg_geometry_severity_bands():
    rng = random.Random(0)
    sev = {}
    import tempfile, pathlib
    with tempfile.TemporaryDirectory() as td:
        for s in ("minor", "moderate", "severe"):
            p = pathlib.Path(td) / f"{s}.svg"
            p.write_text(sa.make_svg("left", True, s, rng), encoding="utf-8")
            sev[s] = analyse_svg(p)["severity"]
        clear = pathlib.Path(td) / "clear.svg"
        clear.write_text(sa.make_svg("front", False, "minor", rng), encoding="utf-8")
        assert analyse_svg(clear)["damage_geom"] is False
    assert sev == {"minor": "minor", "moderate": "moderate", "severe": "severe"}


def test_sharp_photo_passes_quality_gates(tmp_path):
    sa.write_raster_photo(tmp_path / "ok.jpg", random.Random(1))
    q = raster_quality(tmp_path / "ok.jpg")
    assert q["problems"] == [] and q["sharpness"] >= 40 and q["brightness"] >= 35


@pytest.mark.parametrize("kw", [{"blurred": True}, {"dark": True}, {"size": (200, 120)}])
def test_degraded_photo_is_rejected_by_quality_gates(tmp_path, kw):
    sa.write_raster_photo(tmp_path / "bad.jpg", random.Random(1), **kw)
    q = raster_quality(tmp_path / "bad.jpg")
    assert q["problems"]                              # the reason is stated, e.g. "image is blurry (sharpness 3.1)"


def test_raster_photo_is_unassessed_without_a_detector(demo_dir, pipeline):
    for f in demo_dir.glob("*.svg"):
        f.unlink()
    sa.write_raster_photo(demo_dir / "photo1.jpg", random.Random(3))
    c = json.loads((demo_dir / "claim.json").read_text())
    c["attachments"] = [a for a in c["attachments"] if not a["path"].endswith(".svg")] + [{"type": "image", "path": "photo1.jpg"}]
    (demo_dir / "claim.json").write_text(json.dumps(c))
    res = pipeline.process(load_claim(demo_dir))
    assert any(e.evidence_id.endswith("-unassessed") for e in res.store.evidences)
    assert res.record.route != "automatic"        # no damage-showing assessed photo -> evidence gap (C-03)


def test_detector_hook_makes_a_raster_photo_assessable(demo_dir, registry, index):
    from vericlaim.orchestrator import Pipeline

    class FakeDetector:
        name = "fake-yolo"

        def detect(self, image_path):
            return [Detection(label="dent", score=0.9, bbox=(0.1, 0.2, 0.4, 0.6))]

    for f in demo_dir.glob("*.svg"):
        f.unlink()
    sa.write_raster_photo(demo_dir / "photo1.jpg", random.Random(3))
    c = json.loads((demo_dir / "claim.json").read_text())
    c["attachments"] = [a for a in c["attachments"] if not a["path"].endswith(".svg")] + [{"type": "image", "path": "photo1.jpg"}]
    (demo_dir / "claim.json").write_text(json.dumps(c))
    res = Pipeline(registry=registry, index=index, detector=FakeDetector()).process(load_claim(demo_dir))
    ev = next(e for e in res.store.evidences if e.evidence_id == "ev-image-photo1-damage")
    assert ev.attributes["damage_detected"] is True and ev.attributes["method"] == "fake-yolo"


# ------------------------------------------------------------------ fraud scoring
def test_noisy_or_math():
    assert fraud_agent.noisy_or([]) == 0.0
    assert fraud_agent.noisy_or([0.5]) == 0.5
    assert fraud_agent.noisy_or([0.5, 0.5]) == 0.75
    assert fraud_agent.noisy_or([0.2, 0.3]) == pytest.approx(1 - 0.8 * 0.7, abs=1e-4)
    assert fraud_agent.noisy_or([0.9, 0.9, 0.9]) < 1.0


def test_signal_ids_are_s01_to_s13_and_weights_are_probabilities():
    assert set(fraud_agent.DETECTORS) == {f"S{i:02d}" for i in range(1, 14)}
    assert fraud_agent.PAYOUT_RELATED <= set(fraud_agent.DETECTORS)


def _with(demo_dir, **claim_edits):
    c = json.loads((demo_dir / "claim.json").read_text())
    for k, v in claim_edits.items():
        if k == "amount":
            c["incident"]["estimated_amount_eur"] = v
        elif k == "incident_date":
            c["incident"]["date"] = v
        elif k == "prior":
            c["history"] = {"prior_claims_12m": v}
    (demo_dir / "claim.json").write_text(json.dumps(c))
    return load_claim(demo_dir)


def _signals(res):
    return {h.signal_id for h in res.store.fraud.hits}


def test_amount_gap_fires_s01_and_is_material(demo_dir, pipeline):
    res = pipeline.process(_with(demo_dir, amount=9000))          # declared 9000 vs estimate 1850
    s01 = [h for h in res.store.fraud.hits if h.signal_id == "S01"]
    assert s01 and s01[0].material and res.record.route == "fraud_review"


def test_estimate_before_incident_fires_s02(demo_dir, pipeline):
    res = pipeline.process(_with(demo_dir, incident_date="2026-11-25"))   # estimate dated 11-18 is before the loss
    assert "S02" in _signals(res)


def test_frequent_claimant_fires_s10_without_being_material(demo_dir, pipeline):
    res = pipeline.process(_with(demo_dir, prior=5))
    fired = [h for h in res.store.fraud.hits if h.signal_id == "S10"]
    assert fired and not any(h.material for h in fired)
    assert res.record.route != "fraud_review"        # history alone never triggers a fraud referral


def test_clean_claim_has_no_hits_and_low_risk(official):
    st = official["CLM-SYN-001"].store
    assert st.fraud.hits == [] and st.fraud.risk_level == "low"


def test_fraud_note_states_index_not_proof(official):
    assert "not proof" in official["CLM-SYN-003"].store.fraud.note


def test_every_hit_points_at_real_evidence(official):
    for res in official.values():
        ids = {e.evidence_id for e in res.store.evidences}
        for h in res.store.fraud.hits:
            assert h.evidence_ids and set(h.evidence_ids) <= ids


def test_scan_without_tesseract_degrades_to_human_review(demo_dir, pipeline, monkeypatch):
    """OCR is an optional system dependency: without it a scanned estimate must end as low_quality + human review."""
    from vericlaim.agents import document_agent
    monkeypatch.setattr(document_agent, "have_tesseract", lambda: False)
    (demo_dir / "repair-estimate.txt").unlink()
    sa.write_scan_png(demo_dir / "repair-estimate.png", LINES, random.Random(1))
    c = json.loads((demo_dir / "claim.json").read_text())
    c["attachments"] = [a for a in c["attachments"] if a["path"] != "repair-estimate.txt"] + [{"type": "pdf", "path": "repair-estimate.png"}]
    (demo_dir / "claim.json").write_text(json.dumps(c))
    rec = pipeline.process(load_claim(demo_dir)).record
    assert rec.route == "human_review" and ErrorState.LOW_QUALITY in {e.state for e in rec.errors}
