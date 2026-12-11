"""Small bilingual (EN/FR) lexicon + parsing helpers shared by the agents.

Everything here is deterministic and unit-tested. The goal is *explicit, auditable* rules, not
coverage of all natural language: unknown phrasing falls through to "unknown" and, downstream,
to human review.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


def norm(text: str) -> str:
    """Lowercase, strip accents, collapse whitespace."""
    t = unicodedata.normalize("NFKD", text or "")
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", t.lower()).strip()


# --------------------------------------------------------------------------- dates
_MONTHS = {
    "january": 1, "janvier": 1, "february": 2, "fevrier": 2, "march": 3, "mars": 3, "april": 4, "avril": 4,
    "may": 5, "mai": 5, "june": 6, "juin": 6, "july": 7, "juillet": 7, "august": 8, "aout": 8,
    "september": 9, "septembre": 9, "october": 10, "octobre": 10, "november": 11, "novembre": 11,
    "december": 12, "decembre": 12,
}


def parse_date(s: Optional[str]) -> Optional[date]:
    """Parse ISO, d/m/Y (day first: FR/MA locale), d-m-Y, d.m.Y and 'd Month Y'. None if unparseable."""
    if not s or not isinstance(s, str):
        return None
    t = norm(s)
    m = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return _safe_date(int(m[1]), int(m[2]), int(m[3]))
    m = re.search(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})", t)
    if m:
        return _safe_date(int(m[3]), int(m[2]), int(m[1]))  # day first
    m = re.search(r"(\d{1,2})\s+([a-z]+)\s+(\d{4})", t)
    if m and m[2] in _MONTHS:
        return _safe_date(int(m[3]), _MONTHS[m[2]], int(m[1]))
    return None


def _safe_date(y: int, mth: int, d: int) -> Optional[date]:
    try:
        return date(y, mth, d)
    except ValueError:
        return None


def parse_datetime_date(s: Optional[str]) -> Optional[date]:
    """Date part of an ISO datetime (declared_at)."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        return parse_date(s)


# --------------------------------------------------------------------------- amounts
_AMOUNT_RE = re.compile(
    r"(?P<num>\d{1,3}(?:[  .,]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)\s*(?P<cur>eur|euros?|€|mad|dh|dhs)?",
    re.I,
)


def parse_amount(s: str) -> Optional[float]:
    """Parse '1 850,00', '1,850.00', '1850', '1.850,5' -> float. None if not a number."""
    s = s.strip().replace(" ", " ")
    m = _AMOUNT_RE.search(s)
    if not m:
        return None
    raw = m.group("num")
    # decide decimal separator: the last of , or . followed by 1-2 digits at the end
    dec = re.search(r"[.,](\d{1,2})$", raw)
    if dec and not re.search(r"[.,]\d{3}$", raw):
        int_part = re.sub(r"[ .,]", "", raw[: dec.start()])
        return float(f"{int_part}.{dec.group(1)}")
    return float(re.sub(r"[ .,]", "", raw))


# --------------------------------------------------------------------------- incident type
_NEGATED_COLLISION = re.compile(
    r"\b(without|no|not|never|sans|pas de|aucune?)\s+(an?\s+|the\s+|de\s+|d')?"
    r"(collision|impact|accident|choc|accrochage|shock)\b"
)

TYPE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "collision": (
        "collision", "impact", "crash", "hit", "struck", "rear-end", "rear end", "bumped", "side-swipe", "sideswipe",
        "choc", "accrochage", "percute", "heurte", "emboutit", "tamponne", "manoeuvre", "parking", "parked car was hit",
        "lateral", "front impact", "accident",
    ),
    "mechanical_failure": (
        "mechanical", "engine failure", "engine fail", "breakdown", "broke down", "gearbox", "transmission failure",
        "turbo", "overheat", "panne", "moteur", "boite de vitesse", "defaillance mecanique", "wear and tear", "usure",
        "battery failure", "clutch",
    ),
    "theft": ("theft", "stolen", "burglary", "break-in", "break in", "vol ", "vole", "cambriolage", "effraction"),
    "glass": ("windshield", "windscreen", "glass", "pare-brise", "vitre", "bris de glace"),
    "fire": ("fire", "burnt", "burned", "incendie", "brule"),
    "vandalism": ("vandal", "keyed", "graffiti", "deliberate damage"),
    "natural_event": ("hail", "flood", "storm", "grele", "inondation", "tempete"),
}

_TYPE_ALIASES = {
    "collision": "collision", "collision_damage": "collision", "accident": "collision", "dommages collision": "collision",
    "mechanical_failure": "mechanical_failure", "mechanical": "mechanical_failure", "breakdown": "mechanical_failure",
    "panne": "mechanical_failure", "theft": "theft", "vol": "theft", "glass": "glass", "bris de glace": "glass",
    "fire": "fire", "incendie": "fire", "vandalism": "vandalism", "natural_event": "natural_event",
}


def canonical_type(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    t = norm(raw).replace(" ", "_")
    return _TYPE_ALIASES.get(t) or _TYPE_ALIASES.get(norm(raw))


def infer_type(description: str) -> tuple[Optional[str], list[str]]:
    """Infer the incident type from free text. Negated collision mentions are ignored
    ("engine failure without a collision" is NOT a collision). Returns (type|None, matched keywords).
    Several distinct types matched -> (None, matches) i.e. ambiguous."""
    t = _NEGATED_COLLISION.sub(" ", norm(description))
    hits: dict[str, list[str]] = {}
    for typ, kws in TYPE_KEYWORDS.items():
        found = [k for k in kws if re.search(rf"(?<![a-z]){re.escape(k.strip())}", t)]
        if found:
            hits[typ] = found
    if len(hits) == 1:
        typ = next(iter(hits))
        return typ, hits[typ]
    if len(hits) > 1:
        # mechanical wording dominates a bare generic "accident/impact" word only if it is explicit
        flat = [k for v in hits.values() for k in v]
        return None, flat
    return None, []


def map_coverage_label(label: Optional[str]) -> Optional[str]:
    """Map free-text coverage labels (FR/EN) to canonical coverage keys used in policies.json."""
    if not label:
        return None
    t = norm(label)
    if "collision" in t:
        return "collision_damage"
    if "vol" == t or "theft" in t:
        return "theft"
    if "glass" in t or "vitre" in t or "bris" in t:
        return "glass"
    if "third" in t or "responsabilite" in t or "liability" in t or "tiers" in t:
        return "third_party_liability"
    return t.replace(" ", "_")


# --------------------------------------------------------------------------- zones
SIDE_TOKENS = {
    "left": ("left", "gauche", "driver side"),
    "right": ("right", "droite", "droit", "passenger side"),
    "front": ("front", "avant", "frontal"),
    "rear": ("rear", "back", "arriere", "arriere"),
    "lateral": ("lateral", "laterale", "side impact", "cote", "side-swipe", "sideswipe"),
}
LATERAL_PARTS = ("door", "portiere", "porte", "fender", "wing", "aile", "mirror", "retroviseur", "sill", "wheel", "roue", "jante")
END_PARTS = ("bumper", "pare-chocs", "parechocs", "pare chocs", "hood", "capot", "trunk", "coffre", "boot", "windshield",
             "pare-brise", "headlight", "phare", "tailgate", "hayon", "grille", "taillight", "feu arriere", "feux")


PART_EN = {"portiere": "door", "porte": "door", "aile": "fender", "wing": "fender", "pare-chocs": "bumper",
           "parechocs": "bumper", "pare chocs": "bumper", "capot": "hood", "coffre": "trunk", "boot": "trunk",
           "retroviseur": "mirror", "pare-brise": "windshield", "phare": "headlight", "roue": "wheel", "jante": "wheel",
           "hayon": "tailgate", "feux": "lights", "feu arriere": "taillight"}


def english_parts(parts: set[str]) -> list[str]:
    return sorted({PART_EN.get(p, p) for p in parts})


@dataclass
class Zone:
    sides: set[str] = field(default_factory=set)   # subset of {left,right,front,rear}
    parts: set[str] = field(default_factory=set)
    lateral_unspecified: bool = False                # "lateral" with no left/right

    @property
    def known(self) -> bool:
        return bool(self.sides) or self.lateral_unspecified

    def expanded(self) -> set[str]:
        s = set(self.sides)
        if self.lateral_unspecified:
            s |= {"left", "right"}
        return s


def _has(t: str, tokens: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<![a-z]){re.escape(tok)}(?![a-z])", t) for tok in tokens)


def parse_zone(text: str) -> Zone:
    """Extract impact side(s) from free text.

    Doors/fenders/mirrors are *lateral* parts: "front left door" -> side=left (front is only the
    position along the car). Bumpers/hood/trunk etc. are *end* parts: "front bumper" -> side=front.
    """
    t = norm(text)
    z = Zone()
    left, right = _has(t, SIDE_TOKENS["left"]), _has(t, SIDE_TOKENS["right"])
    front, rear = _has(t, SIDE_TOKENS["front"]), _has(t, SIDE_TOKENS["rear"])
    lateral_word = _has(t, SIDE_TOKENS["lateral"])
    lateral_part = any(re.search(rf"(?<![a-z]){re.escape(p)}", t) for p in LATERAL_PARTS)
    end_part = any(re.search(rf"(?<![a-z]){re.escape(p)}", t) for p in END_PARTS)
    z.parts = {p for p in (*LATERAL_PARTS, *END_PARTS) if re.search(rf"(?<![a-z]){re.escape(p)}", t)}
    if left:
        z.sides.add("left")
    if right:
        z.sides.add("right")
    if (lateral_word or lateral_part) and not (left or right):
        z.lateral_unspecified = True
    # front/rear only count as an impact side when no lateral qualifier explains them
    if front and (end_part or not (left or right or lateral_word or lateral_part)):
        z.sides.add("front")
    if rear and (end_part or not (left or right or lateral_word or lateral_part)):
        z.sides.add("rear")
    return z


def zones_compatible(a: Zone, b: Zone) -> Optional[bool]:
    """True/False if both zones are known, None when either is unknown."""
    if not (a.known and b.known):
        return None
    return bool(a.expanded() & b.expanded())


# --------------------------------------------------------------------------- severity / narrative cues
MAJOR_WORDS = ("major", "severe", "serious", "total loss", "write-off", "written off", "wrecked", "extensive",
               "important", "grave", "epave", "importants", "lourds", "heavy damage", "destroyed", "detruit")
NARRATIVE_CUES = {
    "overnight": ("overnight", "during the night", "la nuit", "nocturne"),
    "unwitnessed": ("no witness", "unwitnessed", "sans temoin", "hit and run", "hit-and-run", "delit de fuite", "unknown third party", "tiers inconnu"),
    "alleged": ("alleged", "allegedly", "pretendu", "pretendument", "supposedly"),
}


def has_major_wording(text: str) -> bool:
    t = norm(text)
    return any(re.search(rf"(?<![a-z]){re.escape(w)}(?![a-z])", t) for w in MAJOR_WORDS)


def narrative_cues(text: str) -> list[str]:
    t = norm(text)
    return [name for name, kws in NARRATIVE_CUES.items() if any(re.search(rf"(?<![a-z]){re.escape(k)}", t) for k in kws)]


NO_DAMAGE_PHRASES = ("aucun dommage", "sans dommage", "no damage", "no visible damage", "intact", "undamaged", "aucun degat",
                     "no notable damage", "pas de dommage", "carrosserie intacte")
DAMAGE_PHRASES = ("dommage", "damage", "degat", "dent", "scratch", "rayure", "cabossage", "choc", "impact", "bosse", "crack", "fissure")


def mentions_no_damage(text: str) -> bool:
    t = norm(text)
    return any(p in t for p in NO_DAMAGE_PHRASES)


def mentions_damage(text: str) -> bool:
    t = norm(text)
    return any(p in t for p in DAMAGE_PHRASES)
