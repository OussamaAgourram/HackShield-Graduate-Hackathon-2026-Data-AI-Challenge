"""Document agent: extracts the repair-estimate fields (amount, date, zone, reference).

Inputs it can read: ``.txt``, ``.pdf`` (text layer, falling back to OCR when the PDF is scanned)
and scanned ``.png/.jpg`` (OCR via the ``tesseract`` binary when present).

Failure modes are explicit states, never silent:
* unreadable / garbled / empty            -> ``low_quality``
* readable but no amount (or no fields)   -> ``extraction_failed`` (partial evidences are kept)
"""
from __future__ import annotations

import io
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from ..lexicon import norm, parse_amount, parse_date, parse_zone
from ..schemas import Attachment, Claim, ErrorState, Evidence, EvidenceStore

import logging

logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # corrupt PDFs are an expected input: we report them ourselves

STAGE = "document_agent"

_AMOUNT_LABELS = (
    r"montant\s+total(?:\s+ttc)?", r"total\s+ttc", r"total\s+amount(?:\s+incl\.?\s*vat)?", r"grand\s+total",
    r"total\s+a\s+payer", r"amount\s+due", r"total\s+estimate", r"total",
)
_DATE_LABELS = (r"date\s+du\s+devis", r"date\s+de\s+devis", r"estimate\s+date", r"quote\s+date", r"date")
_NUM = r"([0-9][0-9  .,]*[0-9]|[0-9])"


def _read_text_file(p: Path) -> str:
    raw = p.read_bytes()
    for enc in ("utf-8", "utf-8-sig", "latin-1"):
        try:
            txt = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:  # pragma: no cover
        return ""
    return txt


def _printable_ratio(text: str) -> float:
    if not text:
        return 0.0
    ok = sum(1 for c in text if c.isprintable() or c in "\n\r\t")
    return ok / len(text)


def have_tesseract() -> bool:
    return shutil.which("tesseract") is not None


def ocr_image(img) -> tuple[str, float]:
    """OCR a PIL image with the tesseract binary. Returns (text, mean word confidence in 0..1)."""
    if not have_tesseract():
        return "", 0.0
    with tempfile.TemporaryDirectory() as td:
        f = Path(td) / "page.png"
        img.convert("L").save(f)
        r = subprocess.run(["tesseract", str(f), "stdout", "--psm", "6", "tsv"], capture_output=True, text=True, timeout=60)
    lines: dict[tuple, list[str]] = {}
    confs: list[float] = []
    for row in r.stdout.splitlines()[1:]:
        parts = row.split("\t")
        if len(parts) < 12 or not parts[11].strip():
            continue
        try:
            conf = float(parts[10])
        except ValueError:
            continue
        if conf < 0:
            continue
        confs.append(conf)
        lines.setdefault((parts[2], parts[3], parts[4]), []).append(parts[11])
    text = "\n".join(" ".join(words) for words in lines.values())
    return text, (sum(confs) / len(confs) / 100.0 if confs else 0.0)


ENABLE_CACHE = False   # opt-in (evaluation ablations re-read identical files); keyed by path + mtime + size
_CACHE: dict = {}


def extract_text(path: Path) -> tuple[str, str, float]:
    """Return (text, method, ocr_confidence). method in {text, pdf-text, ocr, pdf-ocr, none}."""
    if ENABLE_CACHE:
        st = path.stat()
        key = (str(path), st.st_mtime_ns, st.st_size)
        if key not in _CACHE:
            _CACHE[key] = _extract_text(path)
        return _CACHE[key]
    return _extract_text(path)


def _extract_text(path: Path) -> tuple[str, str, float]:
    ext = path.suffix.lower()
    if ext == ".txt":
        return _read_text_file(path), "text", 1.0
    if ext == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            txt = "\n".join((pg.extract_text() or "") for pg in reader.pages)
        except Exception:
            txt = ""
        if len(txt.strip()) >= 15:
            return txt, "pdf-text", 1.0
        # scanned PDF: render first page and OCR it
        try:
            import pdfplumber

            with pdfplumber.open(str(path)) as pdf:
                img = pdf.pages[0].to_image(resolution=200).original
            t, c = ocr_image(img)
            return t, "pdf-ocr", c
        except Exception:
            return "", "none", 0.0
    if ext in (".png", ".jpg", ".jpeg"):
        try:
            from PIL import Image

            t, c = ocr_image(Image.open(path))
            return t, "ocr", c
        except Exception:
            return "", "none", 0.0
    return "", "none", 0.0


def parse_estimate(text: str) -> dict:
    """Pure function (unit-tested): text -> {amount, amount_conf, date, date_conf, zone, ref, vehicle}."""
    out: dict = {"amount": None, "amount_conf": 0.0, "amount_ambiguous": False, "date": None, "date_conf": 0.0,
                 "zone": None, "ref": None, "vehicle": None, "amount_label": None}
    flat = text.replace("\r", "")
    lines = [ln.strip() for ln in flat.split("\n") if ln.strip()]
    nl = [norm(ln) for ln in lines]

    # --- amount: labelled lines first (most specific label first)
    labelled: list[tuple[int, float, str]] = []
    for i, line in enumerate(nl):
        for rank, lab in enumerate(_AMOUNT_LABELS):
            if "ht" in line.split() and "ttc" not in line:  # excl. VAT line
                continue
            m = re.search(rf"\b{lab}\b\s*(?:\(?[a-z. ]*\)?)?\s*[:\-]?\s*(?:eur\s*|€\s*)?{_NUM}", line)
            if m:
                val = parse_amount(m.group(1))
                if val is not None:
                    labelled.append((rank, val, lines[i]))
                    break
    if labelled:
        best_rank = min(r for r, _, _ in labelled)
        vals = {v for r, v, _ in labelled if r == best_rank}
        out["amount_label"] = next(l for r, v, l in labelled if r == best_rank)
        if len(vals) == 1:
            out["amount"], out["amount_conf"] = vals.pop(), 0.99
        else:
            out["amount"], out["amount_conf"], out["amount_ambiguous"] = max(vals), 0.6, True
    else:
        cur = [parse_amount(m.group(0)) for m in re.finditer(rf"{_NUM}\s*(?:eur|euros?|€|mad|dh)\b", norm(flat))]
        cur = [c for c in cur if c is not None]
        if len(set(cur)) == 1:
            out["amount"], out["amount_conf"] = cur[0], 0.8
        elif cur:
            out["amount"], out["amount_conf"], out["amount_ambiguous"] = max(cur), 0.5, True

    # --- date (labelled, else first parseable)
    for i, line in enumerate(nl):
        for lab in _DATE_LABELS:
            m = re.search(rf"\b{lab}\b\s*[:\-]?\s*(.+)$", line)
            if m and parse_date(m.group(1)):
                out["date"], out["date_conf"] = parse_date(m.group(1)), 0.99
                break
        if out["date"]:
            break
    if not out["date"]:
        d = parse_date(norm(flat))
        if d:
            out["date"], out["date_conf"] = d, 0.7

    for ln in lines:
        low = norm(ln)
        if out["zone"] is None and re.match(r"(zone|zones|damaged area|area)\s*[:\-]", low):
            out["zone"] = ln.split(":", 1)[1].strip() if ":" in ln else ln
        if out["ref"] is None and re.match(r"(reference|ref|quote no|devis n)\b", low):
            out["ref"] = ln.split(":", 1)[1].strip() if ":" in ln else ln
        if out["vehicle"] is None and re.match(r"(vehicule|vehicle)\s*[:\-]", low):
            out["vehicle"] = ln.split(":", 1)[1].strip() if ":" in ln else ln
    return out


def run(claim: Claim, store: EvidenceStore) -> None:
    docs = [a for a in claim.attachments if a.type == "pdf" and a.exists]
    for idx, att in enumerate(docs, start=1):
        _process(att, idx, store)


def _process(att: Attachment, idx: int, store: EvidenceStore) -> None:
    path = Path(att.resolved_path or att.path)
    suffix = "" if idx == 1 else f"-{idx}"
    base = f"ev-pdf-estimate{suffix}"
    try:
        text, method, ocr_conf = extract_text(path)
    except Exception as e:  # defensive: a corrupt file must never crash the graph
        store.add_error(ErrorState.EXTRACTION_FAILED, STAGE, f"{att.path}: unreadable ({type(e).__name__}: {e})", att.path)
        return
    printable = _printable_ratio(text)
    if len(text.strip()) < 15 or printable < 0.85 or (method.endswith("ocr") and ocr_conf < 0.45):
        reason = "empty/unreadable content" if len(text.strip()) < 15 else (
            "garbled content" if printable < 0.85 else f"OCR confidence too low ({ocr_conf:.2f})")
        if method in ("none",) and path.suffix.lower() in (".png", ".jpg", ".jpeg", ".pdf") and not have_tesseract():
            reason += "; OCR engine (tesseract) not available"
        store.add_error(ErrorState.LOW_QUALITY, STAGE, f"{att.path}: {reason}", att.path)
        return

    f = parse_estimate(text)
    ocr_penalty = 1.0 if method in ("text", "pdf-text") else max(0.5, min(0.9, ocr_conf))
    if f["amount"] is not None:
        c = round(f["amount_conf"] * ocr_penalty, 2)
        store.add(Evidence(
            evidence_id=f"{base}-amount", source_type="pdf", source_ref=f"{att.path}#{(f['amount_label'] or 'amount')[:40]}",
            claim=f"The repair estimate indicates a total amount of {f['amount']:g} EUR.", confidence=c,
            attributes={"amount_eur": float(f["amount"]), "ambiguous": f["amount_ambiguous"], "method": method},
        ))
    else:
        store.add_error(ErrorState.EXTRACTION_FAILED, STAGE, f"{att.path}: no total amount found in the document", att.path)
    if f["date"] is not None:
        store.add(Evidence(
            evidence_id=f"{base}-date", source_type="pdf", source_ref=f"{att.path}#date",
            claim=f"The repair estimate is dated {f['date'].isoformat()}.", confidence=round(f["date_conf"] * ocr_penalty, 2),
            attributes={"estimate_date": f["date"].isoformat(), "method": method},
        ))
    if f["zone"]:
        z = parse_zone(f["zone"])
        store.add(Evidence(
            evidence_id=f"{base}-zone", source_type="pdf", source_ref=f"{att.path}#zone",
            claim=f"The repair estimate covers the zone: {f['zone']}.", confidence=round(0.95 * ocr_penalty, 2),
            attributes={"zone_text": f["zone"], "sides": sorted(z.expanded()), "method": method},
        ))
    if f["ref"]:
        store.add(Evidence(
            evidence_id=f"{base}-ref", source_type="pdf", source_ref=f"{att.path}#reference",
            claim=f"The repair estimate reference is {f['ref']}.", confidence=round(0.95 * ocr_penalty, 2),
            attributes={"reference": f["ref"], "vehicle": f["vehicle"]},
        ))
