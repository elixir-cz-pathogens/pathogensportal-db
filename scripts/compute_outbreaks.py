"""
Ohniska nákaz zvířat → outbreak_map.json (panel „Nákazy zvířat“).

Vstupy (scrapery svs_outbreaks.py a eu_adis.py):
  data/svs/svs_hpai.html, svs_nd.html, svs_stav.json
  data/adis/adis_year.pdf, adis_week.pdf, adis_stav.json
  curated/obce_cz.csv — těžiště obcí a jejich kraj (Eurostat GISCO, LAU 2021)

Výstup: outbreak_map.json — jeden záznam na ohnisko nebo nález u volně žijících
ptáků (ptačí chřipka od 2020, Newcastleská choroba s místem od 2025) plus blok
`adis` s kontrolními počty.

Proměnné prostředí: DATA_DIR, OUTPUT_DIR — stejný kontrakt jako generate_json.py.

CO SE TU DĚJE S POLOHOU
Tabulky SVS souřadnice neuvádějí, jen kraj, okres a obec v závorce. Bod proto
leží v TĚŽIŠTI OBCE, ne na místě chovu. Když obec dohledat nejde (rybník, část
obce, text místo názvu), bod jde do okresního města a nese `precision: "okres"`.
Záznam bez dohledatelného místa se vynechá — hádat se nebude.

Přesnější polohu SVS publikuje jinde (nařízení s mimořádnými veterinárními
opatřeními uvádějí GPS ohniska), ale ta se sem nepřebírá: u malochovů je přesný
bod fakticky adresou domácnosti, a střed obce stačí na to, k čemu mapa je.

CO SE NEDĚLÁ Z ADIS
ADIS slouží jen ke kontrole počtů a čerstvosti. Veřejně nemá souřadnice ani
obec a čísla ohnisek v něm nejsou přiřazená k okresům — v buňce tabulky jsou
jako dva nezávislé seznamy. Dvojice „číslo ohniska ↔ okres“ by byla dohad,
takže z ADIS nevzniká ani jeden bod na mapě.

CO TENTO MODUL NEDĚLÁ
Pracovní mapy národní referenční laboratoře (přesné GPS, sezóna 2025/26) sem
nepatří: jsou to jejich rozpracovaná data a automat by je zveřejňoval každou
obnovou. Zpracovávají se zatím ručně mimo tento repozitář.
"""

import csv
import json
import math
import os
import re
import sys
import unicodedata
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

import pdfplumber

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chart_meta  # noqa: E402
import last_checked  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT / "data")))
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", str(ROOT / "site" / "static" / "data" / "charts")))
CURATED = ROOT / "curated"

CHART = "outbreak_map"

PATHOGENS = [
    {"id": "h5n1", "label": {"cs": "Ptačí chřipka (HPAI H5N1)", "en": "Avian influenza (HPAI H5N1)"}},
    {"id": "apmv1", "label": {"cs": "Newcastleská choroba (APMV-1)", "en": "Newcastle disease (APMV-1)"}},
]

# Kategorie chovu. Odpovídají epidemiologickým jednotkám, se kterými pracuje
# evropská referenční laboratoř (Farm / Backyard / Wild birds / Captive birds),
# aby šla naše data s evropskými porovnat.
CATEGORIES = [
    {"id": "commercial", "label": {"cs": "komerční chov", "en": "commercial farm"}, "color": "series-8"},
    {"id": "backyard", "label": {"cs": "drobný chov", "en": "backyard flock"}, "color": "series-4"},
    {"id": "wild", "label": {"cs": "volně žijící ptáci", "en": "wild birds"}, "color": "series-1"},
    {"id": "captive", "label": {"cs": "ptáci v zajetí", "en": "captive birds"}, "color": "series-7"},
    {"id": "unknown", "label": {"cs": "neuvedeno", "en": "not stated"}, "color": "series-rest"},
]

REGIONS = {
    "CZ010": {"cs": "Praha", "en": "Prague"},
    "CZ020": {"cs": "Středočeský", "en": "Central Bohemia"},
    "CZ031": {"cs": "Jihočeský", "en": "South Bohemia"},
    "CZ032": {"cs": "Plzeňský", "en": "Plzeň"},
    "CZ041": {"cs": "Karlovarský", "en": "Karlovy Vary"},
    "CZ042": {"cs": "Ústecký", "en": "Ústí nad Labem"},
    "CZ051": {"cs": "Liberecký", "en": "Liberec"},
    "CZ052": {"cs": "Královéhradecký", "en": "Hradec Králové"},
    "CZ053": {"cs": "Pardubický", "en": "Pardubice"},
    "CZ063": {"cs": "Vysočina", "en": "Vysočina"},
    "CZ064": {"cs": "Jihomoravský", "en": "South Moravia"},
    "CZ071": {"cs": "Olomoucký", "en": "Olomouc"},
    "CZ072": {"cs": "Zlínský", "en": "Zlín"},
    "CZ080": {"cs": "Moravskoslezský", "en": "Moravia-Silesia"},
}
KRAJE = {
    "praha": "CZ010", "hl. m. praha": "CZ010", "hlavní město praha": "CZ010", "středočeský": "CZ020",
    "jihočeský": "CZ031", "plzeňský": "CZ032", "karlovarský": "CZ041", "ústecký": "CZ042",
    "liberecký": "CZ051", "královéhradecký": "CZ052", "pardubický": "CZ053", "vysočina": "CZ063",
    "kraj vysočina": "CZ063", "jihomoravský": "CZ064", "olomoucký": "CZ071", "zlínský": "CZ072",
    "moravskoslezský": "CZ080",
}
SPECIES_EN = {
    "kur domácí": "chicken", "holub": "pigeon", "krocan": "turkey", "kachna": "duck",
    "kachna divoká": "mallard", "kachna pižmová": "muscovy duck", "husa": "goose",
    "husa velká": "greylag goose", "husa divoká": "wild goose", "labuť velká": "mute swan",
    "labuť": "swan", "racek": "gull", "racek chechtavý": "black-headed gull",
    "volavka": "heron", "volavka popelavá": "grey heron", "volavka bílá": "great egret",
    "bažant": "pheasant", "sokol stěhovavý": "peregrine falcon", "orel mořský": "white-tailed eagle",
    "čáp bílý": "white stork", "hrdlička zahradní": "collared dove", "káně lesní": "common buzzard",
}


# ── Pomůcky ──────────────────────────────────────────────────────────────────

def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s.lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def clean(v) -> str:
    return re.sub(r"\s+", " ", str(v)).replace("\xa0", " ").strip()


# ── Tabulky SVS ──────────────────────────────────────────────────────────────

class TableReader(HTMLParser):
    """Každá <table> na stránce jako seznam řádků a v nich textů buněk.

    Vnořené tabulky se na těchto stránkách nevyskytují; buňka si bere text
    všeho uvnitř (odkazy, <strong>) se smrštěnými mezerami. colspan a rowspan
    se záměrně ignorují — tabulky ohnisek je nepoužívají a dohadovat by se
    tiše rozházely sloupce.
    """

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            self.tables.append([])
        elif self._depth and tag == "tr":
            self._row = []
        elif self._depth and tag in ("td", "th"):
            self._cell = []
        elif self._depth and tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag == "table" and self._depth:
            self._depth -= 1
        elif tag == "tr" and self._row is not None:
            self.tables[-1].append(self._row)
            self._row = None
        elif tag in ("td", "th") and self._cell is not None:
            if self._row is None:
                self._row = []
            self._row.append(clean("".join(self._cell)))
            self._cell = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def tables(path: Path):
    r = TableReader()
    r.feed(path.read_text(encoding="utf-8", errors="replace"))
    for rows in r.tables:
        if len(rows) < 2:
            continue
        header = rows[0]
        # Řádek s méně buňkami se doplní: chybějící poslední sloupec (pásmo se
        # ještě nezřídilo) je běžný a nesmí posunout ostatní.
        yield header, [(row + [""] * len(header))[:len(header)] for row in rows[1:]]


def col(header: list[str], *keys):
    for i, h in enumerate(header):
        if any(k in h.lower() for k in keys):
            return i
    return None


def parse_date(s: str):
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", s)
    return f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}" if m else None


def parse_place(s: str):
    """'Středočeský/Nymburk (Opolany)' → (kraj, okres, [kandidáti na obec])."""
    s = re.sub(r"\s*[–-]\s*(?=jih|sever|venkov|východ|západ|město)", "-", s)
    paren = re.findall(r"\(([^)]*)\)", s)
    bare = re.sub(r"\([^)]*\)", "", s)
    parts = [p.strip() for p in bare.split("/") if p.strip()]
    kraj = re.sub(r"\s*kraj$", "", parts[0]).strip().lower() if parts else ""
    okres = parts[1] if len(parts) > 1 else None
    names = []
    for p in paren:
        names += [p.strip(), p.split(",")[0].strip(), re.split(r"\s+-\s+|\s+–\s+", p)[0].strip()]
    names += parts[2:]
    if okres:
        names.append(okres)   # obec shodná s okresem (Kladno) — až po upřesnění
    return KRAJE.get(kraj), okres, [n for n in names if n]


def birds(s: str):
    m = re.search(r"\((\d[\d\s\u00a0.]*)\s*ks", s) or re.search(r"(\d+)\s*x", s)
    digits = re.sub(r"\D", "", m.group(1)) if m else ""
    return int(digits) if digits else None


def holding(s: str):
    t = s.lower()
    if "zoo" in t or "zoologick" in t or "záchrann" in t:
        cat = "captive"
    elif "komerční" in t or "velkochov" in t:
        cat = "commercial"
    else:
        cat = "backyard"
    sp = None
    for key, name in (("krůt", "krocan"), ("kach", "kachna"), ("hus", "husa"), ("nosnic", "kur domácí"),
                      ("brojler", "kur domácí"), ("slepic", "kur domácí"), ("kuř", "kur domácí"),
                      ("holub", "holub"), ("bažant", "bažant")):
        if key in t:
            sp = name
            break
    return cat, sp


def wild_species(s: str):
    """První jmenovaný druh: 'labuť velká, kachna divoká' → 'labuť velká'."""
    s = re.sub(r"\(.*?\)", "", s)
    s = re.split(r"\s[–-]\s|,|;|\ba\b", s)[0]
    s = re.sub(r"hromadný úhyn racků", "racek", s, flags=re.I)
    s = re.sub(r"\b\d+\s*x\s*", "", s)
    s = re.sub(r"\s+", " ", s).strip(" ,;").lower()
    return s or None


class Gazetteer:
    """Obce a jejich těžiště z curated/obce_cz.csv (Eurostat GISCO, LAU 2021)."""

    def __init__(self, path: Path):
        self.by_name: dict[str, list[dict]] = {}
        with path.open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                o = {"code": r["kod"], "name": r["nazev"], "lon": float(r["lon"]),
                     "lat": float(r["lat"]), "region": r["kraj"] or None}
                self.by_name.setdefault(norm(o["name"]), []).append(o)

    def seat(self, okres: str, region: str | None):
        """Okresní město: 'Brno-venkov' → Brno, 'Praha-východ' → Praha."""
        base = re.split(r"-(venkov|východ|západ|jih|sever|město)$", okres.strip())[0]
        c = self.by_name.get(norm(base), [])
        c = [o for o in c if region is None or o["region"] == region] or c
        return max(c, key=lambda o: o["code"]) if c else None

    def find(self, names: list[str], okres: str | None, region: str | None):
        seat = self.seat(okres, region) if okres else None
        for n in names:
            c = self.by_name.get(norm(n), [])
            if region:
                c = [o for o in c if o["region"] == region]
            if not c:
                continue
            if len(c) > 1 and seat:
                c.sort(key=lambda o: math.hypot(o["lon"] - seat["lon"], o["lat"] - seat["lat"]))
            return c[0], "obec"
        # 'Frýdek' → Frýdek-Místek: jediná obec, jejíž název tím začíná.
        for n in names:
            k = norm(n)
            c = [o for key, lst in self.by_name.items() if key.startswith(k + " ") for o in lst
                 if region is None or o["region"] == region]
            if len(c) == 1:
                return c[0], "obec"
        if seat:
            return seat, "okres"
        return None, None


def read_svs(gz: Gazetteer) -> tuple[list[dict], list[str]]:
    """Záznamy z obou stránek SVS a seznam míst, která se nepodařilo umístit."""
    out, misses, seen, table_no = [], [], set(), [0]

    def add(pathogen: str, header: list[str], row: list[str], wild: bool):
        g = lambda *k: (row[col(header, *k)] if col(header, *k) is not None else "")  # noqa: E731
        date = parse_date(g("datum"))
        ref = g("referenční") or g("pořadí", "případ")
        if not date:
            return
        place = g("kraj")
        if col(header, "lokalita") is not None:   # ND 2025: kraj a lokalita zvlášť
            place = f"{place}/ ({g('lokalita')})"
        region, okres, names = parse_place(place)
        hit, precision = gz.find(names, okres, region)
        if not hit:
            misses.append(f"{pathogen} {ref}: {place}")
            return
        text = g("typ chovu", "kategorie")
        if wild:
            cat, sp, n = "wild", wild_species(g("druh")), birds(g("druh"))
            text = ""      # u volně žijících ptáků není chov, počet jde do n_birds
        else:
            (cat, sp), n = holding(text), birds(text)

        rid = ref if "/" in ref or "-" in ref else f"{ref}/{date[:4]}"
        # Do roku 2023 číslovala každá tabulka (chovy, volně žijící, zájmové
        # chovy) od jedničky, takže „2021/1“ jsou tři různá ohniska. Tabulku
        # pojmenujeme, nic si nevymýšlíme.
        if (pathogen, rid) in seen:
            rid = f"{rid} ({'volně žijící' if wild else 'chov'})"
        if (pathogen, rid) in seen:
            rid = f"{rid} [tab. {table_no[0]}]"
        seen.add((pathogen, rid))

        rec = {"id": rid, "pathogen": pathogen, "date": date, "year": int(date[:4]),
               "date_precision": "day", "category": cat, "species": sp,
               "species_en": SPECIES_EN.get(sp, sp) if sp else None,
               "subtype": g("subtyp") if pathogen == "h5n1" else None,
               "lat": hit["lat"], "lon": hit["lon"], "region": hit["region"],
               "place": hit["name"], "district": okres or None, "precision": precision,
               "n_samples": 1, "n_birds": n, "holding": text or None, "source": "svs"}
        out.append({k: v for k, v in rec.items() if v is not None})

    for name, pathogen in (("svs_hpai.html", "h5n1"), ("svs_nd.html", "apmv1")):
        path = DATA_DIR / "svs" / name
        for header, rows in tables(path):
            if any("lpai" in h.lower() for h in header):
                continue      # nízkopatogenní influenza je jiná nákaza
            if pathogen == "apmv1" and col(header, "datum") is None:
                continue      # ND 2012–2021: jen rok a kraj, bez data a místa
            table_no[0] += 1
            wild = col(header, "druh") is not None
            for row in rows:
                add(pathogen, header, row, wild)

    out.sort(key=lambda r: (r["pathogen"], r["date"], r["id"]))
    return out, misses


# ── Přehledy ADIS ────────────────────────────────────────────────────────────

# Typ nákazy je uvnitř samotného čísla ohniska (CZ-HPAI(P)-…, CZ-ND.NON-P-…).
# Skupiny se proto staví z čísel, ne z nadpisů tabulky: nadpis se láme přes
# řádky a ztrácí slova, číslo ne.
ADIS_CODE = re.compile(r"^CZ-(?P<type>[A-Z0-9().\-]+)-(?P<year>\d{4})-(?P<seq>\d{4,})$")
ADIS_TYPES = {
    "HPAI(P)": ("h5n1", {"cs": "ptačí chřipka v drůbeži", "en": "avian influenza in poultry"}),
    "HPAI(NON-P)": ("h5n1", {"cs": "ptačí chřipka mimo drůbež", "en": "avian influenza in non-poultry"}),
    "ND.P": ("apmv1", {"cs": "Newcastleská choroba v drůbeži", "en": "Newcastle disease in poultry"}),
    "ND.NON-P": ("apmv1", {"cs": "Newcastleská choroba mimo drůbež", "en": "Newcastle disease in non-poultry"}),
}
# Hranice sloupců tabulky „Summary of diseases … by species and administrative
# division“ v bodech (šířka stránky 595): země | čísla ohnisek | druh | okres.
ADIS_COL_COUNTRY, ADIS_COL_REF = 118, 355


def adis_codes(text: str) -> list[str]:
    """Čísla ohnisek ze spojeného textu sloupce.

    Číslo zlomené přes konec řádku končí pomlčkou („CZ-“ / „BT-2026-00004“),
    pomlčka s mezerou se proto nejdřív zavře. Hledá se vzorem, ne dělením podle
    čárek: poslední číslo v řádku čárku nemá a slepilo by se s prvním na dalším.
    """
    return re.findall(r"CZ-[A-Z0-9().\-]+-\d{4}-\d{4,}", re.sub(r"-\s+", "-", text))


def read_adis_report(path: Path) -> dict:
    period = created = ""
    column: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            text = page.extract_text() or ""
            if not period:
                m = re.search(r"Reporting period:\s*(\d{2}/\d{2}/\d{4})\s*-\s*(\d{2}/\d{2}/\d{4})", text)
                if m:
                    period = f"{m.group(1)}–{m.group(2)}"
            if not created:
                m = re.search(r"created on (\d{2}/\d{2}/\d{4})", text)
                if m:
                    created = m.group(1)
            if "CZ-" not in text:
                continue
            rows: dict[int, list] = {}
            for w in page.extract_words():
                rows.setdefault(round(w["top"]), []).append(w)
            for top in sorted(rows):
                cells = [w["text"] for w in sorted(rows[top], key=lambda w: w["x0"])
                         if ADIS_COL_COUNTRY <= w["x0"] < ADIS_COL_REF]
                if cells:
                    column.append(" ".join(cells))

    groups: dict[str, list[str]] = {}
    for code in sorted(set(adis_codes(" ".join(column)))):
        groups.setdefault(ADIS_CODE.match(code)["type"], []).append(code)

    def iso(d: str) -> str:
        return f"{d[6:10]}-{d[3:5]}-{d[0:2]}" if d else ""

    out = []
    for t, codes in sorted(groups.items()):
        if t not in ADIS_TYPES:
            continue          # jiná nákaza (katarální horečka ovcí…) — panel ji nemá
        pid, label = ADIS_TYPES[t]
        out.append({"pathogen": pid, "type": t, "label": label,
                    "n": len(codes), "first": codes[0], "last": codes[-1]})
    parts = period.split("–")
    return {"period": period, "period_start": iso(parts[0]), "period_end": iso(parts[-1]),
            "created": iso(created), "groups": out}


def read_adis() -> dict | None:
    year_path, week_path = DATA_DIR / "adis" / "adis_year.pdf", DATA_DIR / "adis" / "adis_week.pdf"
    if not (year_path.exists() and week_path.exists()):
        print("  [outbreak_map] přehledy ADIS nejsou stažené — kontrolní blok vynechán")
        return None
    return {
        "source": "EU ADIS (European Commission, DG SANTE)",
        "licence": "CC BY 4.0",
        "url": "https://food.ec.europa.eu/animals/animal-diseases/animal-disease-information-system-adis_en",
        "year": read_adis_report(year_path),
        "week": read_adis_report(week_path),
        "limits": {
            "cs": "ADIS veřejně neuvádí souřadnice, obec ani přiřazení okresu k ohnisku; jsou to jen počty a čísla ohnisek.",
            "en": "ADIS publishes no coordinates, municipality or district per outbreak; these are counts and outbreak references only.",
        },
    }


# ── Sestavení a zápis ────────────────────────────────────────────────────────

def build() -> dict | None:
    svs_state = DATA_DIR / "svs" / "svs_stav.json"
    if not svs_state.exists():
        print("  [outbreak_map] data/svs chybí — přeskakuji")
        return None
    fetched = json.loads(svs_state.read_text(encoding="utf-8")).get("fetched_at")

    gz = Gazetteer(CURATED / "obce_cz.csv")
    records, misses = read_svs(gz)
    if not records:
        print("  [outbreak_map] ze stránek SVS nevyšel ani jeden záznam — nechávám JSON, jak je")
        return None
    for m in misses:
        print(f"  [outbreak_map] bez dohledatelného místa, vynecháno: {m}")

    by_precision: dict[str, int] = {}
    for r in records:
        by_precision[r["precision"]] = by_precision.get(r["precision"], 0) + 1

    return {
        "generated_at": _now(),
        "fetched_at": fetched,
        "title": {"cs": "Ohniska a nálezy na mapě", "en": "Outbreaks and findings on the map"},
        "pathogens": PATHOGENS,
        "categories": CATEGORIES,
        "regions": REGIONS,
        "sources": [{
            "id": "svs",
            "label": {"cs": "Veřejné tabulky SVS", "en": "Public tables of the SVA"},
            "note": {"cs": "Poloha = střed obce, případně okresního města.",
                     "en": "Position = centre of the municipality, or of the district town."},
            "url": "https://svs.gov.cz/zdravi-zvirat/ptaci-chripka-influenza-drubeze/ptaci-chripka-v-cr/",
        }],
        "records": records,
        "adis": read_adis(),
        "counts": {"records": len(records), "by_precision": by_precision, "unplaced": len(misses)},
    }


def is_stale(path: Path, obj: dict) -> bool:
    """True, když hotový JSON vznikl ze stejného stažení jako `obj`."""
    if not obj.get("fetched_at") or not path.exists():
        return False
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("fetched_at") == obj["fetched_at"]
    except (OSError, ValueError):
        return False


def save(obj: dict, force: bool = False):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / f"{CHART}.json"
    last_checked.mark_chart(CHART)
    if not force and is_stale(path, obj):
        print(f"  [{CHART}] vstup se od {obj['fetched_at']} nezměnil — nechávám, jak je (--force přepíše)")
        return
    path.write_text(json.dumps(chart_meta.attach(CHART, obj), ensure_ascii=False), encoding="utf-8")
    c = obj["counts"]
    print(f"  [{CHART}] {c['records']} záznamů {c['by_precision']}, "
          f"nemístěno {c['unplaced']} → {path}")


def main() -> int:
    obj = build()
    if obj:
        save(obj, force="--force" in sys.argv[1:])
    return 0


if __name__ == "__main__":
    sys.exit(main())
