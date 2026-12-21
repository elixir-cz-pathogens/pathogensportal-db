"""
EU ADIS — veřejné přehledy hlášených ohnisek nákaz zvířat.

Zdroj:  Animal Disease Information System, Evropská komise / DG SANTE.
        Kanál, kterým členské státy povinně hlásí ohniska; za ČR do něj hlásí
        tatáž SVS, jejíž tabulky čte svs_outbreaks.py.
        https://food.ec.europa.eu/animals/animal-diseases/animal-disease-information-system-adis_en
Licence: CC BY 4.0 — právní doložka Komise (https://commission.europa.eu/legal-notice_en):
        „content owned by the EU … is licensed under the Creative Commons
        Attribution 4.0 International (CC BY 4.0) licence … reuse is allowed,
        provided appropriate credit is given and changes are indicated.“
        Samotná PDF vlastní doložku nenesou (ověřeno 21. 12. 2026).
Výstup: data/adis/adis_year.pdf   roční přehled (od 1. 1. do dne vytvoření)
        data/adis/adis_week.pdf   týdenní přehled
        data/adis/adis_stav.json  kdy a odkud se stáhly

K čemu to je: ADIS slouží jen jako KONTROLA počtů a čerstvosti proti tabulkám
SVS. Veřejně nemá souřadnice ani obec a čísla ohnisek v něm nejsou přiřazená
k okresům (jsou to dva nezávislé seznamy v jedné buňce tabulky), takže z něj
nevzniká žádný bod na mapě. Viz compute_outbreaks.py.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import requests

BASE = "https://webgate.ec.europa.eu/tracesnt/adis/public/notification/"
REPORTS = {"adis_year.pdf": "outbreaks-current-year-report",
           "adis_week.pdf": "outbreaks-weekly-report"}
MIN_BYTES = 100_000
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; pathogensportal-db)"}


def download(output_dir: Path) -> list[str]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written, state = [], {}
    for name, report in REPORTS.items():
        resp = requests.get(BASE + report, headers=HEADERS, timeout=180)
        resp.raise_for_status()
        if not resp.content.startswith(b"%PDF") or len(resp.content) < MIN_BYTES:
            raise ValueError(f"{name}: odpověď není PDF nebo je příliš krátká ({len(resp.content)} B)")
        path = output_dir / name
        path.write_bytes(resp.content)
        written.append(str(path))
        state[name] = {"url": BASE + report, "bytes": len(resp.content)}

    state_path = output_dir / "adis_stav.json"
    state_path.write_text(json.dumps(
        {"fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "reports": state},
        ensure_ascii=False, indent=1), encoding="utf-8")
    written.append(str(state_path))
    print(f"  [eu_adis] {len(REPORTS)} přehledy → {output_dir}")
    return written


if __name__ == "__main__":
    download(Path(__file__).resolve().parents[2] / "data" / "adis")
