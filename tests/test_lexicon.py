"""Parsers and the bilingual FR/EN lexicon: the layer every extractor depends on."""
from datetime import date

import pytest

from vericlaim import lexicon as L
from vericlaim.agents.document_agent import parse_estimate


@pytest.mark.parametrize("text,expected", [
    ("Panne moteur sur autoroute, aucun choc", "mechanical_failure"),
    ("Engine failure, no collision", "mechanical_failure"),
    ("Collision avec un autre véhicule", "collision"),
    ("Rear-ended at a red light", "collision"),
    ("Choc latéral gauche lors d'une manœuvre de stationnement", "collision"),
    ("Mon pare-brise a été brisé par une pierre", "glass"),
    ("Tree fell on car in a storm", "natural_event"),
    ("Vandalism overnight", "vandalism"),
    ("Mon véhicule a été volé", "theft"),
])
def test_infer_type(text, expected):
    assert L.infer_type(text)[0] == expected


def test_negation_is_respected():
    # "sans collision" / "no collision" must not be read as a collision
    assert L.infer_type("Engine failure, no collision")[0] != "collision"
    assert L.infer_type("Panne moteur, aucun choc")[0] != "collision"


def test_ambiguous_text_stays_unknown_rather_than_guessing():
    assert L.infer_type("Accident sans collision, panne de batterie")[0] is None
    assert L.infer_type("")[0] is None


@pytest.mark.parametrize("s,expected", [
    ("12/03/2026", date(2026, 3, 12)),          # day-first
    ("2026-03-12", date(2026, 3, 12)),
    ("17 novembre 2026", date(2026, 11, 17)),
    ("garbage", None), ("", None), (None, None), ("31/02/2026", None),
])
def test_parse_date(s, expected):
    assert L.parse_date(s) == expected


@pytest.mark.parametrize("s,expected", [
    ("1 250,50 €", 1250.5), ("1,250.50", 1250.5), ("EUR 980.00", 980.0), ("1.850,00 €", 1850.0), ("1850", 1850.0),
    ("abc", None), ("", None),
])
def test_parse_amount(s, expected):
    assert L.parse_amount(s) == expected


def test_accent_stripping():
    assert L.norm("Été à Côté") == "ete a cote"


def test_zones_fr_and_en():
    z = L.parse_zone("aile avant gauche et portière avant gauche")
    assert "left" in z.sides and z.parts
    z = L.parse_zone("left front door and fender")
    assert "left" in z.sides and {"door", "fender"} <= z.parts
    assert L.parse_zone("pare-chocs avant").sides == {"front"}
    assert not L.parse_zone("carrosserie").sides                      # unspecified stays unspecified


def test_zone_compatibility_is_directional():
    left_door, front_bumper = L.parse_zone("porte gauche"), L.parse_zone("pare-chocs avant")
    assert L.zones_compatible(left_door, left_door)
    assert not L.zones_compatible(left_door, front_bumper)


def test_damage_wording():
    assert L.has_major_wording("total loss, vehicle destroyed")
    assert not L.has_major_wording("small scratch")
    assert L.mentions_damage("léger rayure")
    assert L.mentions_no_damage("aucun dommage")


def test_estimate_parser_starter_format():
    d = parse_estimate(open("data/sample-claim/repair-estimate.txt", encoding="utf-8").read())
    assert d["amount"] == 1850.0 and d["date"] == date(2026, 11, 18) and d["ref"] == "DEV-001"
    assert "aile" in d["zone"] and not d["amount_ambiguous"]


def test_estimate_parser_english_and_french_variants():
    assert parse_estimate("Estimate\nTotal: EUR 980.00\nDate: 2026-03-04\nfront bumper")["amount"] == 980.0
    d = parse_estimate("DEVIS\nMontant TTC: 1 250,50 EUR\nDate du devis: 12/03/2026\nPorte avant gauche")
    assert d["amount"] == 1250.5 and d["date"] == date(2026, 3, 12)


def test_estimate_parser_prefers_total_over_line_items():
    d = parse_estimate("Main d'oeuvre: 200 EUR\nPieces: 650 EUR\nMontant total TTC: 850 EUR\nDate du devis: 2026-05-01")
    assert d["amount"] == 850.0


def test_estimate_parser_without_amount():
    assert parse_estimate("Zone: aile\nDate du devis: 2026-05-01")["amount"] is None
