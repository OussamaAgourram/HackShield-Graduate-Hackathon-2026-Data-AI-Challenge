"""Image agent: turns damage photos into structured evidences (source_type = image).

Three paths, each honest about what it can and cannot assess:

1. **SVG (synthetic starter images)** - parsed as XML. Two *independent* readings are combined:
   (a) geometry: red semi-transparent damage overlays are located and their area relative to the vehicle
       bounding box gives a severity band; (b) metadata: <title>/<desc>/<text> give the viewed zone and a
       textual damage statement. If (a) and (b) disagree the evidence gets low confidence.
2. **Raster (PNG/JPEG)** - quality gates (resolution, sharpness = variance of Laplacian, brightness),
   EXIF capture-date extraction, then an optional pluggable :class:`DamageDetector`
   (e.g. a YOLO model trained on VehiDE). **No detector is bundled**: without one, the image is reported as
   ``assessed = False`` and can never count as damage evidence.
3. Anything unreadable -> ``low_quality`` + an ``-unusable`` evidence (so the reason is citable).
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional, Protocol

from ..config import DEFAULT_SETTINGS, Settings
from ..lexicon import english_parts, mentions_damage, mentions_no_damage, parse_zone
from ..schemas import Attachment, Claim, ErrorState, Evidence, EvidenceStore, slug

STAGE = "image_agent"


# --------------------------------------------------------------------------- detector hook
@dataclass
class Detection:
    label: str
    score: float
    bbox: tuple[float, float, float, float]  # normalised x0, y0, x1, y1 in 0..1


class DamageDetector(Protocol):
    name: str

    def detect(self, image_path: Path) -> list[Detection]: ...


# --------------------------------------------------------------------------- SVG geometry helpers
_NUM = r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?"
_NAMED = {"red": (255, 0, 0), "crimson": (220, 20, 60), "firebrick": (178, 34, 34), "tomato": (255, 99, 71)}
_ARITY = {"m": 2, "l": 2, "t": 2, "h": 1, "v": 1, "c": 6, "s": 4, "q": 4, "a": 7, "z": 0}


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def path_bbox(d: str) -> Optional[tuple[float, float, float, float]]:
    """Bounding box (x0,y0,x1,y1) of an SVG path (control points included; absolute + relative commands)."""
    toks = re.findall(rf"[MmLlHhVvCcSsQqTtAaZz]|{_NUM}", d)
    pts: list[tuple[float, float]] = []
    cx = cy = sx = sy = 0.0
    i, cmd = 0, ""
    while i < len(toks):
        if re.fullmatch(r"[A-Za-z]", toks[i]):
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                cx, cy = sx, sy
                continue
        if not cmd:
            return None
        n = _ARITY[cmd.lower()]
        if n == 0 or i + n > len(toks):
            break
        a = [float(x) for x in toks[i:i + n]]
        i += n
        rel = cmd.islower()
        c = cmd.lower()
        if c == "h":
            cx = cx + a[0] if rel else a[0]
            pts.append((cx, cy))
        elif c == "v":
            cy = cy + a[0] if rel else a[0]
            pts.append((cx, cy))
        elif c == "a":
            cx, cy = (cx + a[5], cy + a[6]) if rel else (a[5], a[6])
            pts.append((cx, cy))
        else:
            coords = list(zip(a[0::2], a[1::2]))
            for (x, y) in coords:
                pts.append((cx + x, cy + y) if rel else (x, y))
            cx, cy = pts[-1]
            if c == "m":
                sx, sy = cx, cy
                cmd = "l" if rel else "L"  # subsequent pairs are implicit lineto
    if not pts:
        return None
    xs, ys = zip(*pts)
    return min(xs), min(ys), max(xs), max(ys)


def _shape_bbox(el: ET.Element) -> Optional[tuple[float, float, float, float]]:
    t = _local(el.tag)
    g = el.attrib.get
    try:
        if t == "path":
            return path_bbox(g("d", ""))
        if t == "rect":
            x, y, w, h = (float(g(k, 0)) for k in ("x", "y", "width", "height"))
            return x, y, x + w, y + h
        if t == "circle":
            cx, cy, r = (float(g(k, 0)) for k in ("cx", "cy", "r"))
            return cx - r, cy - r, cx + r, cy + r
        if t == "ellipse":
            cx, cy, rx, ry = (float(g(k, 0)) for k in ("cx", "cy", "rx", "ry"))
            return cx - rx, cy - ry, cx + rx, cy + ry
        if t in ("polygon", "polyline"):
            nums = [float(x) for x in re.findall(_NUM, g("points", ""))]
            xs, ys = nums[0::2], nums[1::2]
            return (min(xs), min(ys), max(xs), max(ys)) if xs and len(xs) == len(ys) else None
    except ValueError:
        return None
    return None


def _style(el: ET.Element) -> dict[str, str]:
    st = dict(el.attrib)
    for part in el.attrib.get("style", "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            st[k.strip()] = v.strip()
    return st


def _rgb(color: str) -> Optional[tuple[int, int, int]]:
    c = (color or "").strip().lower()
    if c in _NAMED:
        return _NAMED[c]
    m = re.fullmatch(r"#([0-9a-f]{3})", c)
    if m:
        return tuple(int(ch * 2, 16) for ch in m[1])  # type: ignore[return-value]
    m = re.fullmatch(r"#([0-9a-f]{6})", c)
    if m:
        h = m[1]
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    m = re.fullmatch(r"rgb\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)", c)
    if m:
        return int(m[1]), int(m[2]), int(m[3])
    return None


def _is_damage_red(st: dict[str, str]) -> bool:
    rgb = _rgb(st.get("fill", ""))
    if rgb is None:
        return False
    r, g, b = rgb
    opacity = float(st.get("fill-opacity", st.get("opacity", 1)) or 1)
    return r >= 170 and g <= 120 and b <= 120 and opacity >= 0.3


def analyse_svg(path: Path, settings: Settings = DEFAULT_SETTINGS) -> dict:
    """Parse an SVG into {text, damage_geom, area_ratio, severity, canvas, n_overlays}. Raises ET.ParseError."""
    root = ET.parse(path).getroot()
    vb = root.attrib.get("viewBox")
    if vb:
        _, _, cw, ch = (float(x) for x in re.findall(_NUM, vb)[:4])
    else:
        cw, ch = float(re.findall(_NUM, root.attrib.get("width", "1000"))[0]), float(re.findall(_NUM, root.attrib.get("height", "700"))[0])
    text = " . ".join(t.strip() for t in root.itertext() if t and t.strip())
    overlays, body = [], []
    for el in root.iter():
        bb = _shape_bbox(el)
        if bb is None:
            continue
        x0, y0, x1, y1 = bb
        if (x1 - x0) >= 0.9 * cw or (y1 - y0) >= 0.9 * ch:  # canvas / ground backgrounds
            continue
        (overlays if _is_damage_red(_style(el)) else body).append(bb)
    if body:
        vx0, vy0 = min(b[0] for b in body), min(b[1] for b in body)
        vx1, vy1 = max(b[2] for b in body), max(b[3] for b in body)
        v_area = max((vx1 - vx0) * (vy1 - vy0), 1.0)
        vbox = (vx0, vy0, vx1, vy1)
    else:
        v_area = max(cw * ch * 0.3, 1.0)
        vbox = (0.0, 0.0, cw, ch)
    # union area of overlay boxes (rasterised on a coarse grid to avoid double counting)
    d_area = _union_area(overlays)
    ratio = min(d_area / v_area, 1.0)
    if not overlays or ratio < 0.002:
        sev = "none"
    elif ratio < settings.severity_minor_max:
        sev = "minor"
    elif ratio < settings.severity_moderate_max:
        sev = "moderate"
    else:
        sev = "severe"
    return {"text": text, "damage_geom": bool(overlays) and ratio >= 0.002, "area_ratio": round(ratio, 4),
            "severity": sev, "canvas": (cw, ch), "n_overlays": len(overlays), "vehicle_bbox": vbox}


def _union_area(boxes: list[tuple[float, float, float, float]]) -> float:
    if not boxes:
        return 0.0
    xs = sorted({b[0] for b in boxes} | {b[2] for b in boxes})
    total = 0.0
    for xa, xb in zip(xs, xs[1:]):
        spans = sorted((b[1], b[3]) for b in boxes if b[0] <= xa and b[2] >= xb)
        cur_end, covered = None, 0.0
        for s, e in spans:
            if cur_end is None or s > cur_end:
                covered += e - s
                cur_end = e
            elif e > cur_end:
                covered += e - cur_end
                cur_end = e
        total += covered * (xb - xa)
    return total


# --------------------------------------------------------------------------- raster helpers
def raster_quality(path: Path, settings: Settings = DEFAULT_SETTINGS) -> dict:
    """Quality metrics for a raster photo. Raises on unreadable files."""
    import numpy as np
    from PIL import Image, ImageOps

    with Image.open(path) as im:
        im.load()
        exif = im.getexif()
        exif_date = None
        raw = None
        try:
            raw = exif.get_ifd(0x8769).get(36867) or exif.get(306)
        except Exception:
            raw = exif.get(306)
        if raw:
            try:
                exif_date = datetime.strptime(str(raw)[:19], "%Y:%m:%d %H:%M:%S").date().isoformat()
            except ValueError:
                exif_date = None
        w, h = im.size
        g = ImageOps.exif_transpose(im).convert("L")
        scale = 800 / max(g.size)
        if scale < 1:
            g = g.resize((max(1, int(g.size[0] * scale)), max(1, int(g.size[1] * scale))))
        a = np.asarray(g, dtype="float64")
    sharp = float(np.var(4 * a[1:-1, 1:-1] - a[:-2, 1:-1] - a[2:, 1:-1] - a[1:-1, :-2] - a[1:-1, 2:])) if min(a.shape) > 2 else 0.0
    bright = float(a.mean())
    problems = []
    if min(w, h) < settings.min_image_side_px:
        problems.append(f"resolution too low ({w}x{h})")
    if sharp < settings.min_sharpness:
        problems.append(f"image is blurry (sharpness {sharp:.1f})")
    if bright < settings.min_brightness:
        problems.append(f"image is too dark (brightness {bright:.0f})")
    return {"width": w, "height": h, "sharpness": round(sharp, 1), "brightness": round(bright, 1),
            "exif_date": exif_date, "problems": problems}


# --------------------------------------------------------------------------- evidence building
def _eid(stem: str, suffix: str, taken: set[str]) -> str:
    s = re.sub(r"^damage[-_ ]", "", stem.lower())
    base = f"ev-image-{slug(s)}-{suffix}"
    eid, n = base, 2
    while eid in taken:
        eid, n = f"{base}-{n}", n + 1
    taken.add(eid)
    return eid


def _zone_phrase(sides: list[str], parts: list[str]) -> str:
    s = " / ".join(sides) if sides else "unspecified zone"
    p = f" ({', '.join(sorted(parts))})" if parts else ""
    return f"{s}{p}"


def analyse_attachment(att: Attachment, store: EvidenceStore, taken: set[str], settings: Settings,
                       detector: Optional[DamageDetector]) -> None:
    path = Path(att.resolved_path or att.path)
    stem, ext = path.stem, path.suffix.lower()
    ref = att.path

    def unusable(reason: str) -> None:
        store.add_error(ErrorState.LOW_QUALITY, STAGE, f"{att.path}: {reason}", ref)
        store.add(Evidence(
            evidence_id=_eid(stem, "unusable", taken), source_type="image", source_ref=ref,
            claim=f"The image {att.path} is unusable: {reason}.", confidence=0.9,
            attributes={"assessed": False, "usable": False, "damage_detected": None, "reason": reason, "zone_sides": []},
        ))

    if ext == ".svg":
        try:
            info = analyse_svg(path, settings)
        except (ET.ParseError, ValueError, IndexError, OSError) as e:
            return unusable(f"SVG could not be parsed ({type(e).__name__})")
        text = info["text"]
        zone = parse_zone(text)
        text_damage = mentions_damage(text) and not mentions_no_damage(text)
        geom = info["damage_geom"]
        agree = text_damage == geom
        sides = sorted(zone.expanded())
        parts = english_parts(zone.parts)
        if geom:
            conf = 0.9 if agree else 0.5
            claim = f"The image shows {info['severity']} damage on the {_zone_phrase(sides, parts)}."
            suffix = "damage"
        else:
            conf = 0.88 if agree else 0.5
            claim = f"The image shows no notable damage on the {_zone_phrase(sides, parts)} of the vehicle."
            suffix = "clear"
        if not agree:
            claim += " Note: the image text and its geometry disagree."
        store.add(Evidence(
            evidence_id=_eid(stem, suffix, taken), source_type="image", source_ref=ref, claim=claim, confidence=conf,
            attributes={"assessed": True, "usable": True, "damage_detected": geom, "severity": info["severity"],
                        "damage_area_ratio": info["area_ratio"], "zone_sides": sides, "zone_parts": parts,
                        "text_geometry_agree": agree, "method": "svg-geometry+metadata", "exif_date": None},
        ))
        return

    if ext in (".png", ".jpg", ".jpeg"):
        try:
            q = raster_quality(path, settings)
        except Exception as e:
            return unusable(f"image could not be decoded ({type(e).__name__})")
        if q["problems"]:
            store.add_error(ErrorState.LOW_QUALITY, STAGE, f"{att.path}: " + "; ".join(q["problems"]), ref)
            store.add(Evidence(
                evidence_id=_eid(stem, "unusable", taken), source_type="image", source_ref=ref,
                claim=f"The photo {att.path} is too poor to assess: {'; '.join(q['problems'])}.", confidence=0.9,
                attributes={"assessed": False, "usable": False, "damage_detected": None, "zone_sides": [], **q},
            ))
            return
        if detector is None:
            store.add(Evidence(
                evidence_id=_eid(stem, "unassessed", taken), source_type="image", source_ref=ref,
                claim=f"The photo {att.path} is of acceptable quality but damage was not assessed (no damage detector configured).",
                confidence=0.3,
                attributes={"assessed": False, "usable": True, "damage_detected": None, "zone_sides": [], "method": "none", **q},
            ))
            return
        dets = detector.detect(path)
        area = min(1.0, sum(max(0.0, (d.bbox[2] - d.bbox[0]) * (d.bbox[3] - d.bbox[1])) for d in dets))
        sev = "none" if not dets else ("minor" if area < settings.severity_minor_max else "moderate" if area < settings.severity_moderate_max else "severe")
        score = max((d.score for d in dets), default=0.0)
        store.add(Evidence(
            evidence_id=_eid(stem, "damage" if dets else "clear", taken), source_type="image", source_ref=ref,
            claim=(f"The detector ({detector.name}) found {len(dets)} damage region(s), severity {sev}." if dets
                   else f"The detector ({detector.name}) found no damage."),
            confidence=round(min(0.95, 0.5 + 0.45 * score) if dets else 0.7, 2),
            attributes={"assessed": True, "usable": True, "damage_detected": bool(dets), "severity": sev,
                        "damage_area_ratio": round(area, 4), "zone_sides": [], "labels": sorted({d.label for d in dets}),
                        "method": detector.name, **q},
        ))
        return

    store.add_error(ErrorState.INVALID_INPUT, STAGE, f"unsupported image type {ext!r}: {att.path}", ref)


def run(claim: Claim, store: EvidenceStore, settings: Settings = DEFAULT_SETTINGS,
        detector: Optional[DamageDetector] = None) -> None:
    taken = set(store.ids())
    for att in claim.attachments:
        if att.type == "image" and att.exists:
            analyse_attachment(att, store, taken, settings, detector)
