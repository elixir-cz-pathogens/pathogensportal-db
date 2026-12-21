"""Mapa ohnisek nákaz zvířat (compute_outbreaks.py).

Testuje se to, co se při psaní modulu skutečně rozbilo:
  - čísla ohnisek ADIS zlomená přes konec řádku a slepená bez čárky,
  - typ nákazy s pomlčkou uvnitř závorky (HPAI(NON-P)), který propadl vzorem,
  - řádek tabulky SVS kratší než hlavička (chybějící sloupec s pásmem),
  - obec, která se jmenuje stejně jako jiná v jiném kraji,
  - záznam bez dohledatelného místa — ten se musí vynechat, ne odhadnout.
"""

import pytest

import compute_outbreaks as co


# ── ADIS ─────────────────────────────────────────────────────────────────────

def test_adis_code_split_across_lines():
    """'CZ-' na konci řádku a zbytek na dalším je jedno číslo, ne dvě."""
    text = "CZ-BT-2026-00003, CZ- BT-2026-00004, CZ-BT- 2026-00005"
    assert co.adis_codes(text) == ["CZ-BT-2026-00003", "CZ-BT-2026-00004", "CZ-BT-2026-00005"]


def test_adis_codes_without_comma_between_rows():
    """Poslední číslo v řádku čárku nemá a nesmí se slepit s prvním na dalším."""
    text = "CZ-HPAI(NON-P)-2026-00056, CZ-HPAI(NON-P)-2026-00057 CZ-ND.NON-P-2026-00001,"
    assert co.adis_codes(text) == ["CZ-HPAI(NON-P)-2026-00056",
                                   "CZ-HPAI(NON-P)-2026-00057",
                                   "CZ-ND.NON-P-2026-00001"]


@pytest.mark.parametrize("code, typ", [
    ("CZ-HPAI(P)-2026-00009", "HPAI(P)"),
    ("CZ-HPAI(NON-P)-2026-00057", "HPAI(NON-P)"),   # pomlčka uvnitř typu
    ("CZ-ND.NON-P-2026-00068", "ND.NON-P"),         # tečka i pomlčka
    ("CZ-BT-2026-00001", "BT"),
])
def test_adis_type_from_code(code, typ):
    assert co.ADIS_CODE.match(code)["type"] == typ


def test_adis_known_types_map_to_pathogens():
    assert co.ADIS_TYPES["HPAI(NON-P)"][0] == "h5n1"
    assert co.ADIS_TYPES["ND.NON-P"][0] == "apmv1"
    assert "BT" not in co.ADIS_TYPES      # katarální horečka ovcí do panelu nepatří


# ── Tabulky SVS ──────────────────────────────────────────────────────────────

def test_short_row_is_padded_not_shifted():
    """Chybějící poslední buňka se doplní, ostatní sloupce zůstanou na místě."""
    html = """<table>
      <tr><th>Datum potvrzení AI</th><th>Referenční číslo</th><th>Subtyp HPAI</th>
          <th>Kraj/okres</th><th>Ochranné pásmo a pásmo dozoru</th></tr>
      <tr><td>1. 2. 2026</td><td>HPAI-1/2026</td><td>H5N1</td><td>Vysočina/Jihlava (Rantířov)</td></tr>
    </table>"""
    r = co.TableReader()
    r.feed(html)
    header = r.tables[0][0]
    row = (r.tables[0][1] + [""] * len(header))[:len(header)]
    assert len(row) == len(header)
    assert row[co.col(header, "kraj")] == "Vysočina/Jihlava (Rantířov)"
    assert row[-1] == ""


@pytest.mark.parametrize("text, expected", [
    ("Středočeský/Nymburk (Opolany)", ("CZ020", "Nymburk", "Opolany")),
    ("Jihomoravský kraj/Brno-venkov (Veverské Knínice)", ("CZ064", "Brno-venkov", "Veverské Knínice")),
    ("Plzeňský/Plzeň – jih (Klikařov)", ("CZ032", "Plzeň-jih", "Klikařov")),
])
def test_parse_place(text, expected):
    region, okres, names = co.parse_place(text)
    assert (region, okres, names[0]) == expected


@pytest.mark.parametrize("text, cat, species", [
    ("Komerční chov nosnic pro produkci násadových vajec (8 257 ks)", "commercial", "kur domácí"),
    ("Malochov ptáků v zajetí (6 ks)", "backyard", None),
    ("Komerční chov výkrmových krůt (12764 ks)", "commercial", "krocan"),
    ("Zoologická zahrada", "captive", None),
])
def test_holding(text, cat, species):
    assert co.holding(text) == (cat, species)


@pytest.mark.parametrize("text, n", [
    ("Malochov drůbeže (21 ks)", 21),
    ("Komerční chov drůbeže (8 257 ks)", 8257),
    ("2x labuť velká", 2),
    ("malochov ptáků v zajetí", None),       # počet neuveden
])
def test_birds(text, n):
    assert co.birds(text) == n


@pytest.mark.parametrize("text, species", [
    ("labuť velká (1 ks)", "labuť velká"),
    ("labuť velká, kachna divoká", "labuť velká"),      # bere se první jmenovaný
    ("2x labuť velká", "labuť velká"),
    ("hromadný úhyn racků", "racek"),
    ("labuť velká – nalezeno celkem 10", "labuť velká"),
])
def test_wild_species(text, species):
    assert co.wild_species(text) == species


def test_parse_date():
    assert co.parse_date("15. 11. 2024") == "2024-11-15"
    assert co.parse_date("28.12.2025") == "2025-12-28"
    assert co.parse_date("UKONČENO") is None


# ── Umístění do obce ─────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def gz():
    return co.Gazetteer(co.CURATED / "obce_cz.csv")


def test_gazetteer_has_every_region(gz):
    """Číselník musí mít kraj u každé obce, jinak by body vypadly z filtru."""
    missing = [o["name"] for lst in gz.by_name.values() for o in lst if not o["region"]]
    assert missing == []


def test_place_found_in_its_own_region(gz):
    hit, precision = gz.find(["Rantířov"], "Jihlava", "CZ063")
    assert precision == "obec"
    assert hit["region"] == "CZ063"
    assert 15.4 < hit["lon"] < 15.7 and 49.3 < hit["lat"] < 49.6


def test_same_name_in_another_region_is_not_taken(gz):
    """'Březno' je ve více krajích; kraj ze zdroje rozhoduje."""
    a, _ = gz.find(["Březno"], None, "CZ020")
    b, _ = gz.find(["Březno"], None, "CZ042")
    assert a["region"] == "CZ020" and b["region"] == "CZ042"
    assert a["code"] != b["code"]


def test_falls_back_to_district_town(gz):
    """Místo, které není obec (rybník), skončí v okresním městě a přizná to."""
    hit, precision = gz.find(["Zlivický rybník"], "Písek", "CZ031")
    assert precision == "okres"
    assert hit["name"] == "Písek"


def test_unknown_place_is_dropped(gz):
    """Bez okresu i bez obce se nic neodhaduje."""
    assert gz.find(["Równe, vojvodství Opolské"], None, None) == (None, None)
