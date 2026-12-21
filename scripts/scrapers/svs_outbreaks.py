"""
SVS — ohniska ptačí chřipky a Newcastleské choroby v ČR.

Zdroj:  Státní veterinární správa, dvě stránky s tabulkami ohnisek po letech:
        https://svs.gov.cz/zdravi-zvirat/ptaci-chripka-influenza-drubeze/ptaci-chripka-v-cr/
        https://svs.gov.cz/zdravi-zvirat/newcastleska-choroba/newcastleska-choroba-nakazova-situace-v-cr/
Licence: stránky ani tabulky licenci neuvádějí a v NKOD datová sada není —
        viz sources.yaml (`licence.open` proto zůstává false).
Výstup: data/svs/svs_hpai.html, data/svs/svs_nd.html  stránky tak, jak přišly
        data/svs/svs_stav.json                        kdy a odkud se stáhly

Scraper jen stahuje; tabulky čte compute_outbreaks.py. Důvod je ten obvyklý:
stránky SVS mění tvar tabulky mezi roky (sloupec „Případ č.“ přibyl v roce 2025,
starší roky mají „Kategorie a množství drůbeže“ místo „Typ chovu“), takže se
vyplatí mít surovou stránku uloženou a parsování měnit bez nového stahování.

Pozor na čerstvost: tabulky SVS se proti evropskému hlášení ADIS zpožďují
i o týdny (v prosinci 2026 končila tabulka ptačí chřipky květnem, zatímco ADIS
už hlásil prosincové ohnisko). Panel to čtenáři říká sám, viz compute_outbreaks.py.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import requests

PAGES = {
    "svs_hpai.html": "https://svs.gov.cz/zdravi-zvirat/ptaci-chripka-influenza-drubeze/ptaci-chripka-v-cr/",
    "svs_nd.html": "https://svs.gov.cz/zdravi-zvirat/newcastleska-choroba/newcastleska-choroba-nakazova-situace-v-cr/",
}
# Stránka má kolem 180–260 kB; výrazně menší odpověď je chybová stránka nebo
# přesměrování na rozcestník, ne tabulka ohnisek.
MIN_BYTES = 50_000
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; pathogensportal-db)"}


def download(output_dir: Path) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written, state = [], {}
    for name, url in PAGES.items():
        resp = requests.get(url, headers=HEADERS, timeout=120)
        resp.raise_for_status()
        if len(resp.content) < MIN_BYTES:
            raise ValueError(f"{name}: odpověď má jen {len(resp.content)} B — stránka se změnila?")
        if "svs-maps" not in resp.text and "<table" not in resp.text:
            raise ValueError(f"{name}: ve stránce není žádná tabulka")
        path = output_dir / name
        path.write_bytes(resp.content)
        written.append(str(path))
        state[name] = {"url": url, "bytes": len(resp.content)}

    state_path = output_dir / "svs_stav.json"
    state_path.write_text(json.dumps(
        {"fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "pages": state},
        ensure_ascii=False, indent=1), encoding="utf-8")
    written.append(str(state_path))
    print(f"  [svs_outbreaks] {len(PAGES)} stránky → {output_dir}")
    return written


if __name__ == "__main__":
    download(Path(__file__).resolve().parents[2] / "data" / "svs")
