"""
Scrapery WHO FluNet/FluID a ECDC ERVISS — bez sítě, s podstrčenou HTTP odpovědí.

Hlídají to, co se u cizího zdroje rozbije potichu: změnu sloupců, prázdný filtr
na ČR a zdroj, který přestal přibývat. Čísla samotná netestujeme (mění se).
"""

import io
from datetime import date, timedelta

import pandas as pd
import pytest

from scrapers import ecdc_erviss, who_flu


class _Resp:
    def __init__(self, text: str):
        self.content = text.encode("utf-8")

    def raise_for_status(self):
        pass


def _serve(monkeypatch, module, by_url_part: dict[str, str]):
    def fake_get(url, **kwargs):
        for part, text in by_url_part.items():
            if part in url:
                return _Resp(text)
        raise AssertionError(f"nečekaná URL {url}")
    monkeypatch.setattr(module.requests, "get", fake_get)


def _monday(days_ago: int) -> date:
    d = date.today() - timedelta(days=days_ago)
    return d - timedelta(days=d.weekday())


def _flunet_csv(week_start: date, drop: str | None = None) -> str:
    y, w, _ = week_start.isocalendar()
    cols = ["COUNTRY_CODE"] + list(who_flu.FLUNET_COLS)
    row = {"COUNTRY_CODE": "CZE", "ISO_YEAR": y, "ISO_WEEK": w,
           "ISO_WEEKSTARTDATE": f"{week_start}T00:00:00", "ORIGIN_SOURCE": "NONSENTINEL",
           "SPEC_PROCESSED_NB": 2822, "INF_A": 472, "INF_B": 286, "INF_ALL": 758,
           "AH1N12009": 39, "AH3": 8, "ANOTSUBTYPED": 425, "RSV": ""}
    if drop:
        cols.remove(drop)
    return ",".join(cols) + "\n" + ",".join(str(row[c]) for c in cols) + "\n"


def _fluid_csv(week_start: date) -> str:
    y, w, _ = week_start.isocalendar()
    cols = ["COUNTRY_CODE"] + list(who_flu.FLUID_COLS)
    row = {"COUNTRY_CODE": "CZE", "ISO_YEAR": y, "ISO_WEEK": w,
           "ISO_WEEKSTARTDATE": f"{week_start}T00:00:00", "AGEGROUP_CODE": "All",
           "ILI_CASE": 448, "ILI_POP_COV": 8837792, "ARI_CASE": 35830, "ARI_POP_COV": 8837792}
    return ",".join(cols) + "\n" + ",".join(str(row[c]) for c in cols) + "\n"


def test_who_flu_writes_both_files(monkeypatch, tmp_path):
    _serve(monkeypatch, who_flu, {"VIW_FNT": _flunet_csv(_monday(7)),
                                  "VIW_FID_EPI": _fluid_csv(_monday(7))})
    files = who_flu.download(tmp_path)

    flunet = pd.read_csv(files[0])
    assert list(flunet.columns) == list(who_flu.FLUNET_COLS.values())
    assert flunet.loc[0, "vysetreno"] == 2822 and flunet.loc[0, "inf_celkem"] == 758
    # prázdná buňka = nehlášeno; nula by z RSV udělala "žádný záchyt"
    assert pd.isna(flunet.loc[0, "rsv"])

    fluid = pd.read_csv(files[1])
    assert fluid.loc[0, "ili_pripady"] == 448 and fluid.loc[0, "vek"] == "All"


def test_who_flu_fails_on_missing_column(monkeypatch, tmp_path):
    _serve(monkeypatch, who_flu, {"VIW_FNT": _flunet_csv(_monday(7), drop="SPEC_PROCESSED_NB")})
    with pytest.raises(ValueError, match="SPEC_PROCESSED_NB"):
        who_flu.download(tmp_path)


def test_who_flu_fails_on_stale_source(monkeypatch, tmp_path):
    stale = _monday(who_flu.MAX_AGE_DAYS["VIW_FNT"] + 14)
    _serve(monkeypatch, who_flu, {"VIW_FNT": _flunet_csv(stale)})
    with pytest.raises(ValueError, match="přestal přibývat"):
        who_flu.download(tmp_path)


def _yearweek(d: date) -> str:
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def _erviss(monkeypatch, rates: str, lab: str | None = None):
    lab = lab or ("survtype,countryname,yearweek,pathogen,pathogentype,pathogensubtype,indicator,age,value\n"
                  f"non-sentinel,Czechia,{_yearweek(_monday(7))},Influenza,Influenza,total,tests,total,304\n")
    _serve(monkeypatch, ecdc_erviss, {"ILIARIRates": rates, "nonSentinel": lab})


def test_erviss_filters_czechia_and_renames_indicator(monkeypatch, tmp_path):
    yw = _yearweek(_monday(7))
    _erviss(monkeypatch,
            "survtype,countryname,yearweek,indicator,age,value\n"
            f"primary care syndromic,Austria,{yw},ILIconsultationrate,total,857.6\n"
            f"primary care syndromic,Czechia,{yw},ILIconsultationrate,total,5.1\n")
    files = ecdc_erviss.download(tmp_path)

    rates = pd.read_csv(files[0])
    assert len(rates) == 1
    assert rates.loc[0, "ukazatel"] == "ILI" and rates.loc[0, "mira_na_100k"] == 5.1


def test_erviss_fails_when_czechia_missing(monkeypatch, tmp_path):
    _erviss(monkeypatch,
            "survtype,countryname,yearweek,indicator,age,value\n"
            f"primary care syndromic,Austria,{_yearweek(_monday(7))},ILIconsultationrate,total,857.6\n")
    with pytest.raises(ValueError, match="Czechia"):
        ecdc_erviss.download(tmp_path)


def test_erviss_fails_on_unknown_indicator(monkeypatch, tmp_path):
    _erviss(monkeypatch,
            "survtype,countryname,yearweek,indicator,age,value\n"
            f"primary care syndromic,Czechia,{_yearweek(_monday(7))},SARIrate,total,1.0\n")
    with pytest.raises(ValueError, match="SARIrate"):
        ecdc_erviss.download(tmp_path)


# --- zdvojené řádky (ECDC 18. 12. 2026) ---

LAB_HEAD = "survtype,countryname,yearweek,pathogen,pathogentype,pathogensubtype,indicator,age,value\n"


def _lab_row(yw: str, value: int, pathogen: str = "SARS-CoV-2", indicator: str = "tests") -> str:
    return f"non-sentinel,Czechia,{yw},{pathogen},{pathogen},,{indicator},total,{value}\n"


def _write_snapshot(dest, name: str, rows: str):
    dest.mkdir(parents=True, exist_ok=True)
    df = pd.read_csv(io.StringIO(LAB_HEAD + rows)).drop(columns="survtype")
    df.to_csv(dest / f"{name}_nonSentinelTestsDetections.csv.gz", index=False, compression="gzip")


def test_erviss_drops_exact_duplicate_rows(monkeypatch, tmp_path):
    yw = _yearweek(_monday(7))
    row = f"primary care syndromic,Czechia,{yw},ILIconsultationrate,total,5.1\n"
    _erviss(monkeypatch, "survtype,countryname,yearweek,indicator,age,value\n" + row + row)
    rates = pd.read_csv(ecdc_erviss.download(tmp_path)[0])
    assert len(rates) == 1


def test_erviss_conflicting_duplicates_keep_value_not_in_previous_release(monkeypatch, tmp_path):
    old_w, new_w = _yearweek(_monday(14)), _yearweek(_monday(7))
    # předchozí vydání: poslední týden old_w s 1180 testy
    _write_snapshot(tmp_path / "erviss_snapshots", "2026-01-01", _lab_row(old_w, 1180))
    # nové vydání: old_w dvakrát (stará 1180 i nová 1612, v libovolném pořadí), new_w jednou,
    # pathogensubtype prázdný (NaN) — klíč s NaN se musí párovat taky
    lab = LAB_HEAD + _lab_row(old_w, 1612) + _lab_row(old_w, 1180) + _lab_row(new_w, 900)
    _erviss(monkeypatch, "survtype,countryname,yearweek,indicator,age,value\n"
            f"primary care syndromic,Czechia,{new_w},ILIconsultationrate,total,5.1\n", lab)
    got = pd.read_csv(ecdc_erviss.download(tmp_path)[1])
    assert dict(zip(got["tyden_iso"], got["hodnota"])) == {old_w: 1612, new_w: 900}


def test_erviss_conflicting_duplicates_without_previous_release_fail(monkeypatch, tmp_path):
    w = _yearweek(_monday(7))
    _erviss(monkeypatch, "survtype,countryname,yearweek,indicator,age,value\n"
            f"primary care syndromic,Czechia,{w},ILIconsultationrate,total,5.1\n",
            LAB_HEAD + _lab_row(w, 1612) + _lab_row(w, 1180))
    with pytest.raises(ValueError, match="předchozí vydání"):
        ecdc_erviss.download(tmp_path)


def test_erviss_conflict_not_decidable_from_previous_release_fails(monkeypatch, tmp_path):
    old_w, new_w = _yearweek(_monday(14)), _yearweek(_monday(7))
    _write_snapshot(tmp_path / "erviss_snapshots", "2026-01-01", _lab_row(old_w, 999))
    _erviss(monkeypatch, "survtype,countryname,yearweek,indicator,age,value\n"
            f"primary care syndromic,Czechia,{new_w},ILIconsultationrate,total,5.1\n",
            LAB_HEAD + _lab_row(old_w, 1612) + _lab_row(old_w, 1180) + _lab_row(new_w, 900))
    with pytest.raises(ValueError, match="nejde určit"):
        ecdc_erviss.download(tmp_path)


def test_snapshot_mirror_repairs_stored_duplicated_snapshot(monkeypatch, tmp_path):
    from scrapers import ecdc_erviss_snapshots as snaps
    w48, w49, w50 = "2026-W48", "2026-W49", "2026-W50"
    dest = tmp_path / "ecdc" / "erviss_snapshots"
    _write_snapshot(dest, "2026-12-11", _lab_row(w48, 1261) + _lab_row(w49, 1180))
    _write_snapshot(dest, "2026-12-18", _lab_row(w48, 1261) + _lab_row(w48, 1261)
                    + _lab_row(w49, 1180) + _lab_row(w49, 1612) + _lab_row(w50, 900))
    monkeypatch.setattr(snaps.requests, "get", lambda *a, **k: pytest.fail("snapshot je čerstvý"))

    snaps.download(tmp_path / "ecdc", today=date(2026, 12, 19))

    got = pd.read_csv(dest / "2026-12-18_nonSentinelTestsDetections.csv.gz")
    assert dict(zip(got["yearweek"], got["value"])) == {w48: 1261, w49: 1612, w50: 900}
    older = pd.read_csv(dest / "2026-12-11_nonSentinelTestsDetections.csv.gz")
    assert dict(zip(older["yearweek"], older["value"])) == {w48: 1261, w49: 1180}
