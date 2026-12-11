"""Synthetic claim assets: SVG damage views, repair estimates (txt / real PDF / scanned PNG), raster photos.

Everything is fictional. SVGs follow the style of the starter images (title/desc/text + a red semi-transparent
damage overlay) so that the same image agent reads them; the overlay *area* is driven by the requested severity.
"""
from __future__ import annotations

import math
import random
from datetime import date
from pathlib import Path

SIDE_FR = {"left": "gauche", "right": "droite"}

_BBOX_CACHE: dict[str, tuple] = {}
RATIO = {"minor": (0.008, 0.018), "moderate": (0.04, 0.10), "severe": (0.15, 0.28)}


def _vehicle_bbox(kind: str, svg_clear: str) -> tuple:
    """Vehicle bounding box exactly as the image agent measures it (so intended severity == measured band)."""
    if kind not in _BBOX_CACHE:
        import tempfile

        from ..agents.image_agent import analyse_svg

        with tempfile.TemporaryDirectory() as td:
            f = Path(td) / "t.svg"
            f.write_text(svg_clear, encoding="utf-8")
            _BBOX_CACHE[kind] = analyse_svg(f)["vehicle_bbox"]
    return _BBOX_CACHE[kind]


def _overlay_rect(rng: random.Random, severity: str, bbox, region):
    r = rng.uniform(*RATIO[severity])
    area = r * (bbox[2] - bbox[0]) * (bbox[3] - bbox[1])
    rx0, ry0, rx1, ry1 = region
    aspect = rng.uniform(1.0, 1.8)
    w = min(math.sqrt(area * aspect), rx1 - rx0)
    h = min(area / w, ry1 - ry0)
    w = area / h if h < ry1 - ry0 else w
    w = min(w, rx1 - rx0)
    x = rng.uniform(rx0, rx1 - w)
    y = rng.uniform(ry0, ry1 - h)
    return x, y, w, h


def make_svg(view: str, damaged: bool, severity: str, rng: random.Random, part: str = "portiere") -> str:
    """view in {left,right,front,rear}. Returns SVG text."""
    if view in ("left", "right"):
        side_fr = SIDE_FR[view]
        title = ("Illustration synthetique d'un dommage lateral" if damaged else "Vue laterale synthetique sans dommage notable")
        desc = (f"Vehicule vu de cote avec une zone rouge sur la {part} avant {side_fr}." if damaged
                else "Vehicule vu de cote avec une carrosserie intacte.")
        head = "DONNEE SYNTHETIQUE - DOMMAGE LATERAL" if damaged else "DONNEE SYNTHETIQUE - VUE LATERALE"
        sub = (f"Zone a analyser : {part} avant {side_fr}" if damaged else f"Carrosserie laterale {side_fr} : aucun dommage notable")
        body = ('<path d="M170 460 L260 300 Q290 250 370 245 L790 245 Q875 250 935 325 L1030 460 Z" fill="#f7f8f9" stroke="#243746" stroke-width="12"/>'
                '<path d="M365 260 L445 260 L445 395 L290 395 L300 325 Q315 270 365 260Z" fill="#a9c5d6" stroke="#243746" stroke-width="8"/>'
                '<path d="M465 260 L620 260 L620 395 L465 395 Z" fill="#a9c5d6" stroke="#243746" stroke-width="8"/>'
                '<path d="M640 260 L785 260 Q845 265 885 325 L915 395 L640 395 Z" fill="#a9c5d6" stroke="#243746" stroke-width="8"/>'
                '<circle cx="340" cy="470" r="72" fill="#243746"/><circle cx="340" cy="470" r="34" fill="#d9e1e6"/>'
                '<circle cx="865" cy="470" r="72" fill="#243746"/><circle cx="865" cy="470" r="34" fill="#d9e1e6"/>')
        region = (300, 270, 900, 440)
        bg, ground, ink = "#eef2f5", "#cbd5dc", "#243746"
    else:
        end_fr = "avant" if view == "front" else "arriere"
        title = (f"Illustration synthetique d'un dommage {end_fr}" if damaged else f"Vue {end_fr} synthetique sans dommage notable")
        what = "le pare-chocs" if view == "front" else "le pare-chocs arriere"
        desc = (f"Vehicule vu de {'face' if view == 'front' else 'l arriere'} avec une zone rouge sur {what}." if damaged
                else f"Vehicule vu de {'face' if view == 'front' else 'l arriere'} avec une carrosserie intacte.")
        head = f"DONNEE SYNTHETIQUE - {'DOMMAGE ' if damaged else 'VUE '}{end_fr.upper()}"
        sub = (f"Zone a analyser : pare-chocs {end_fr}" if damaged else f"Pare-chocs {end_fr} : aucun dommage notable")
        body = ('<path d="M250 470 L305 260 Q330 205 390 180 L810 180 Q870 205 895 260 L950 470 Z" fill="#f9fbfa" stroke="#29443d" stroke-width="12"/>'
                '<path d="M375 225 Q600 150 825 225 L780 350 L420 350 Z" fill="#a9ccd1" stroke="#29443d" stroke-width="9"/>'
                '<path d="M270 430 Q600 490 930 430 L950 505 Q600 570 250 505 Z" fill="#8eb2a7" stroke="#29443d" stroke-width="10"/>'
                '<circle cx="390" cy="395" r="28" fill="#243746"/><circle cx="810" cy="395" r="28" fill="#243746"/>')
        region = (290, 330, 910, 500)
        bg, ground, ink = "#edf4f1", "#c8d8d1", "#29443d"
    overlay = ""
    if damaged:
        kind = "side" if view in ("left", "right") else "end"
        if kind not in _BBOX_CACHE:
            _vehicle_bbox(kind, make_svg(view, False, "none", rng))
        bbox = _BBOX_CACHE[kind]
        x, y, w, h = _overlay_rect(rng, severity, bbox, region)
        overlay = (f'<path d="M{x:.0f} {y:.0f} L{x + w:.0f} {y:.0f} L{x + w:.0f} {y + h:.0f} L{x:.0f} {y + h:.0f} Z" fill="#dc4b4b" fill-opacity=".72" '
                   f'stroke="#a82222" stroke-width="10" stroke-dasharray="18 12"/>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="1200" height="700" viewBox="0 0 1200 700" role="img" aria-labelledby="title desc">\n'
            f'  <title id="title">{title}</title>\n  <desc id="desc">{desc}</desc>\n'
            f'  <rect width="1200" height="700" fill="{bg}"/>\n  <rect y="540" width="1200" height="160" fill="{ground}"/>\n'
            f'  {body}\n  {overlay}\n'
            f'  <text x="55" y="80" font-family="sans-serif" font-size="34" font-weight="700" fill="{ink}">{head}</text>\n'
            f'  <text x="55" y="125" font-family="sans-serif" font-size="24" fill="{ink}">{sub}</text>\n</svg>\n')


# --------------------------------------------------------------------------- repair estimates
def estimate_lines(ref: str, vehicle: str, zone: str, amount: float, d: date, style: str) -> list[str]:
    if style == "fr":
        a = f"{amount:.0f}" if amount == int(amount) else f"{amount:.2f}".replace(".", ",")
        return ["DOCUMENT SYNTHETIQUE - DEVIS DE REPARATION", f"Reference: {ref}", f"Vehicule: {vehicle}", f"Zone: {zone}",
                f"Montant total TTC: {a} EUR", f"Date du devis: {d.isoformat()}"]
    if style == "fr2":  # thousands separator, HT line, d/m/Y date
        ht = amount / 1.2
        return ["DEVIS DE REPARATION (document synthetique)", f"Devis n. {ref}", f"Vehicule: {vehicle}", f"Zone: {zone}",
                f"Total HT: {ht:,.2f} EUR".replace(",", " ").replace(".", ","), f"Total TTC: {amount:,.2f} EUR".replace(",", " ").replace(".", ","),
                f"Date: {d.strftime('%d/%m/%Y')}"]
    return ["SYNTHETIC REPAIR ESTIMATE", f"Reference: {ref}", f"Vehicle: {vehicle}", f"Damaged area: {zone}",
            f"Total amount: {amount:,.2f} EUR", f"Estimate date: {d.isoformat()}"]


def write_txt(path: Path, lines: list[str]) -> None:
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_pdf(path: Path, lines: list[str]) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    c.setFont("Helvetica-Bold", 14)
    c.drawString(60, y, lines[0])
    c.setFont("Helvetica", 12)
    for ln in lines[1:]:
        y -= 26
        c.drawString(60, y, ln)
    c.save()


def _font(size: int):
    from PIL import ImageFont

    try:
        import matplotlib

        return ImageFont.truetype(str(Path(matplotlib.get_data_path()) / "fonts" / "ttf" / "DejaVuSans.ttf"), size)
    except Exception:
        return ImageFont.load_default()


def write_scan_png(path: Path, lines: list[str], rng: random.Random) -> None:
    """Simulate a phone scan: white page, slight rotation, grain."""
    import numpy as np
    from PIL import Image, ImageDraw

    img = Image.new("L", (1100, 120 + 62 * len(lines)), 255)
    dr = ImageDraw.Draw(img)
    y = 50
    for i, ln in enumerate(lines):
        dr.text((60, y), ln, fill=20, font=_font(34 if i == 0 else 30))
        y += 62
    img = img.rotate(rng.uniform(-1.2, 1.2), expand=True, fillcolor=255, resample=Image.BICUBIC)
    a = np.asarray(img, dtype="float64") + np.random.default_rng(rng.randint(0, 2**31)).normal(0, 5, (img.size[1], img.size[0]))
    Image.fromarray(np.clip(a, 0, 255).astype("uint8")).save(path)


# --------------------------------------------------------------------------- raster photos
def write_raster_photo(path: Path, rng: random.Random, blurred: bool = False, exif_date: str | None = None,
                       size: tuple[int, int] = (1200, 800), dark: bool = False) -> None:
    """A synthetic 'photo' (textured background + car-like shapes). Only used to exercise the raster path:
    NO damage detector is bundled, so such a photo is reported as 'not assessed'."""
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    nrng = np.random.default_rng(rng.randint(0, 2**31))
    base = nrng.normal(120 if not dark else 12, 45 if not dark else 5, (size[1], size[0]))
    img = Image.fromarray(np.clip(base, 0, 255).astype("uint8")).convert("RGB")
    dr = ImageDraw.Draw(img)
    dr.rounded_rectangle((200, 300, 1000, 560), radius=40, fill=(180, 190, 200) if not dark else (20, 22, 25))
    dr.ellipse((300, 500, 420, 620), fill=(20, 20, 20))
    dr.ellipse((780, 500, 900, 620), fill=(20, 20, 20))
    if blurred:
        img = img.filter(ImageFilter.GaussianBlur(radius=9))
    exif = None
    if exif_date:
        exif = Image.Exif()
        exif[306] = exif_date.replace("-", ":") + " 10:15:00"
        exif_ifd = exif.get_ifd(0x8769)
        exif_ifd[36867] = exif_date.replace("-", ":") + " 10:15:00"
    if path.suffix.lower() in (".jpg", ".jpeg"):
        img.save(path, quality=92, exif=exif) if exif else img.save(path, quality=92)
    else:
        img.save(path, exif=exif) if exif else img.save(path)
