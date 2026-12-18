"""
Sezónní prahy chřipky (MEM) nad českými řadami ILI a ARI → flu_mem.json.

Dva ukazatele, oba jako týdenní míra na 100 tis. z hlášení praktických lékařů:

  ILI  chřipce podobné onemocnění (náhlý začátek + horečka/schvácenost +
       respirační příznak) — úzká definice, blízko skutečné chřipce. Vlna ji
       zvedne ~15× nad podzimní klid, proto je hlavním ukazatelem intenzity.
  ARI  akutní respirační infekce (stačí respirační příznak) — všechno, co se
       točí: rhinoviry, RSV, covid i chřipka. Vlna ji zvedne jen ~2×, ale je to
       číslo, ve kterém tradičně mluví česká hygiena, takže ho čtenář zná.

Historii dává WHO FluID (souvisle od 2009/10), nejčerstvější týdny ECDC ERVISS —
tatáž řada hlášená dvěma cestami (ILI: 205 společných týdnů, největší rozdíl
1,4 %), jen ERVISS přibývá dřív. Proč míry od lékařů, a ne laboratorní záchyty:
záchytů je s rostoucím testováním řádově víc (2019 ~1 000 vyšetřených vzorků
ročně, 2024 ~64 500), takže práh z minulých sezón by dnes svítil trvale.

Výpočet samotný je v mem.py; tady je jen sestavení matice týden × sezóna,
výběr sezón a zápis výstupu.

δ je pevně na standardních 2,8 (default R balíku, používá ho ECDC — prahy jsou
tak srovnatelné s jinými zeměmi). Optimalizace přes leave-one-season-out tu je,
ale jen na vyžádání: s deseti sezónami je Youdenova křivka zubatá (0,90 při 2,8,
0,93 při 3,9, 0,85 při 4,0) a rozdíl je v šumu. Navíc δ=3,9 dává epidemie dlouhé
7–9 týdnů a práh o čtvrtinu výš, tedy pozdější hlášení začátku sezóny. Citlivost
na δ se do výstupu zapisuje vždy, ať je vidět, o co se rozhodnutí opírá.

Použití:
    python scripts/compute_mem.py
    python scripts/compute_mem.py --optimize-delta   # δ podle Youdenova indexu
    python scripts/compute_mem.py --delta 3.0

Proměnné prostředí: DATA_DIR, OUTPUT_DIR — stejný kontrakt jako generate_json.py.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

import chart_meta
import forecast
import last_checked
import mem
import trend

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR", str(ROOT / "data")))
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", str(ROOT / "site" / "static" / "data" / "charts")))

# Surveillance sezóna: ISO týden 40 až týden 20 následujícího roku (konvence ECDC).
SEASON_WEEKS = list(range(40, 53)) + list(range(1, 21))

# Sezóny, které do odhadu prahů nepatří. Klíč = rok, ve kterém sezóna začala.
EXCLUDED_SEASONS = {
    2009: "pandemie A(H1N1)pdm09 — vrchol už v listopadu, netypický průběh",
    2020: "covidová opatření — chřipka prakticky necirkulovala (vrchol ILI 13/100 tis.)",
    2021: "covidová opatření — potlačená a posunutá sezóna (vrchol ILI 24/100 tis.)",
    2025: "pokrytá populace ve FluID skočila z 5,4 na 8,5 mil. — změna hlásicího "
          "systému k ověření; do vyjasnění sezónu nepoužíváme",
}
EXCLUDED_SEASONS_EN = {
    2009: "A(H1N1)pdm09 pandemic — peak as early as November, atypical course",
    2020: "COVID-19 measures — influenza practically did not circulate (ILI peak 13/100k)",
    2021: "COVID-19 measures — suppressed and delayed season (ILI peak 24/100k)",
    2025: "population covered by FluID jumped from 5.4 to 8.5 million — change in the "
          "reporting system to be verified; season not used until clarified",
}

NO_EPIDEMIC = "sezóna bez epidemie — vrchol {peak:.0f} nedosáhl epidemického prahu {thr:.0f} " \
              "odhadnutého z ostatních sezón; nemá epidemické týdny, ze kterých by šla počítat intenzita"
NO_EPIDEMIC_EN = "season without an epidemic — peak {peak:.0f} did not reach the epidemic threshold " \
                 "{thr:.0f} estimated from the other seasons; no epidemic weeks to compute intensity from"

# Pod tímhle Youdenovým indexem (leave-one-season-out) epidemický práh sezónu od
# klidu spolehlivě neodliší a pásma intenzity by byla falešná přesnost. ILI má
# ~0,90; ARI ~0,42 — vlna se v ní ztrácí v celoročním pozadí jiných virů, takže
# se u ní na portálu ukazuje jen křivka s prahem, bez pásem.
MIN_YOUDEN_FOR_INTENSITY = 0.7

DELTA_GRID = np.round(np.arange(2.0, 4.01, 0.1), 1)   # rozsah doporučený autory metody


# Kvantily, které stačí na vykreslení vějíře (medián, 50% a 95% pás).
FAN_QUANTILES = (0.025, 0.25, 0.5, 0.75, 0.975)
FORECAST_LEADS = (0, 1, 2, 3)   # 0 = právě uplynulý týden bez konsolidovaných dat, 1–3 = výhled


def season_label(start_year: int) -> str:
    return f"{start_year}/{(start_year + 1) % 100:02d}"


INDICATORS = {
    "ili": {"label": "ILI na 100 tis. obyvatel", "label_en": "ILI per 100,000 population",
            "cases": "ili_pripady",
            "population": "ili_populace", "erviss": "ILI"},
    "ari": {"label": "ARI na 100 tis. obyvatel", "label_en": "ARI per 100,000 population",
            "cases": "ari_pripady",
            "population": "ari_populace", "erviss": "ARI"},
}


def load_series(indicator: str) -> pd.DataFrame:
    """Týdenní míra na 100 tis.: FluID, přepsaná/doplněná ERVISS tam, kde ERVISS týden má."""
    spec = INDICATORS[indicator]
    fluid = pd.read_csv(DATA_DIR / "who" / "who_fluid_cz.csv")
    fluid = fluid[(fluid["vek"] == "All") & (fluid[spec["population"]] > 0)]
    series = pd.DataFrame({
        "rok": fluid["rok"], "tyden": fluid["tyden"],
        "mira": fluid[spec["cases"]] / fluid[spec["population"]] * 1e5,
        "pripady": fluid[spec["cases"]].astype(float),
        "populace": fluid[spec["population"]].astype(float), "zdroj": "WHO FluID",
    })

    erviss_path = DATA_DIR / "ecdc" / "erviss_ili_ari_cz.csv"
    if erviss_path.exists():
        e = pd.read_csv(erviss_path)
        e = e[(e["ukazatel"] == spec["erviss"]) & (e["vek"] == "total")]
        erviss = pd.DataFrame({
            "rok": e["tyden_iso"].str[:4].astype(int), "tyden": e["tyden_iso"].str[6:].astype(int),
            "mira_erviss": e["mira_na_100k"].to_numpy(),
        })
        # Míra z ERVISS má přednost (je čerstvější), ale počty případů a pokrytou
        # populaci zná jen FluID — proto spojení, ne nahrazení řádků.
        series = series.merge(erviss, on=["rok", "tyden"], how="outer")
        from_erviss = series["mira_erviss"].notna()
        series.loc[from_erviss, "mira"] = series.loc[from_erviss, "mira_erviss"]
        series.loc[from_erviss, "zdroj"] = "ECDC ERVISS"
        series = series.drop(columns="mira_erviss")

    series["sezona"] = np.where(series["tyden"] >= 27, series["rok"], series["rok"] - 1)
    series = series.sort_values(["rok", "tyden"]).reset_index(drop=True)
    twice = series[series.duplicated(["rok", "tyden"], keep=False)]
    if not twice.empty:
        weeks = sorted({f"{r}-W{t:02d}" for r, t in zip(twice["rok"], twice["tyden"])})
        raise ValueError(f"{indicator}: {len(weeks)} týdnů je v řadě víckrát "
                         f"({', '.join(weeks[:3])}{', …' if len(weeks) > 3 else ''}) — "
                         "zdvojené řádky ve zdroji (WHO FluID nebo ERVISS), opravit u scraperu")
    # ERVISS dává jen míru. Počet případů (váha pro trend) se u těch týdnů dopočítá
    # z poslední známé pokryté populace — ta se týden od týdne mění o promile.
    series["populace"] = series["populace"].ffill()
    series["pripady"] = series["pripady"].fillna(series["mira"] * series["populace"] / 1e5)
    return series


def season_matrix(series: pd.DataFrame) -> pd.DataFrame:
    """
    Řádky = SEASON_WEEKS, sloupce = rok začátku sezóny. Týden 53 (jen některé
    roky) se zprůměruje s týdnem 52, aby měly všechny sezóny stejnou délku.
    """
    s = series.copy()
    s.loc[s["tyden"] == 53, "tyden"] = 52
    wide = s.groupby(["sezona", "tyden"])["mira"].mean().unstack("sezona")
    return wide.reindex(SEASON_WEEKS)


def seasons_without_epidemic(wide: pd.DataFrame, pool: list[int], delta: float) -> dict[int, dict]:
    """
    Sezóny, ve kterých epidemie vůbec neproběhla: vrchol pod epidemickým prahem
    spočítaným z ostatních sezón. MEM v každé sezóně nějaké „epidemické období“
    najde vždycky — i v ploché řadě — a jeho hodnoty pak jdou do prahů intenzity.
    Sezóna 2013/14 (vrchol ILI 33, 48 laboratorních záchytů za celou zimu; data
    jsou úplná a ARI normální, takže nejde o chybu hlášení) tak sama zvedla práh
    „vysoké“ intenzity z 288 na 344, nad všechno, co kdy bylo naměřeno.
    Pravidlo je obecné a rozhoduje se z dat, ne ručním seznamem; opakuje se,
    dokud se množina nemění (vyřazení jedné sezóny posune práh pro ostatní).
    Vrací {sezóna: {"cs": důvod, "en": reason}}.
    """
    dropped: dict[int, dict] = {}
    while True:
        kept = [y for y in pool if y not in dropped]
        found = None
        for y in kept:
            rest = [k for k in kept if k != y]
            if len(rest) < 2:
                return dropped
            thr = mem.fit(wide[rest].to_numpy(), [season_label(k) for k in rest],
                          delta, max_seasons=None).epidemic_threshold
            if wide[y].max() < thr:
                found = (y, {"cs": NO_EPIDEMIC.format(peak=wide[y].max(), thr=thr),
                             "en": NO_EPIDEMIC_EN.format(peak=wide[y].max(), thr=thr)})
                break
        if found is None:
            return dropped
        dropped[found[0]] = found[1]


def _confusion(matrix: np.ndarray, seasons: list[str], delta: float) -> tuple[int, int, int, int]:
    tp = fp = tn = fn = 0
    for j in range(matrix.shape[1]):
        rest = [k for k in range(matrix.shape[1]) if k != j]
        model = mem.fit(matrix[:, rest], [seasons[k] for k in rest], delta, max_seasons=None)
        x = mem.fill_inner_gaps(matrix[:, j])
        s, e = mem.epidemic_period(x, delta)
        truth = np.zeros(len(x), dtype=bool)
        truth[s:e + 1] = True
        alarm = x >= model.epidemic_threshold
        tp += int((alarm & truth).sum()); fn += int((~alarm & truth).sum())
        fp += int((alarm & ~truth).sum()); tn += int((~alarm & ~truth).sum())
    return tp, fp, tn, fn


def optimize_delta(matrix: np.ndarray, seasons: list[str]) -> tuple[float, list[dict]]:
    """
    Leave-one-season-out. Pro každé δ: prahy z ostatních sezón, na vynechané
    sezóně se týden po týdnu porovná „hodnota ≥ epidemický práh“ s epidemickým
    obdobím, které v ní MEM našla. Vyhrává δ s nejvyšším Youdenovým indexem
    (senzitivita + specificita − 1); při shodě to bližší defaultu 2,8.
    """
    results = []
    for delta in DELTA_GRID:
        try:
            counts = _confusion(matrix, seasons, float(delta))
        except ValueError:
            # Při malém δ u ploché řady (ARI: týden nese ~3 % sezóny i mimo vlnu) vyjde
            # „epidemie“ od prvního týdne a nezbudou pre-epidemické hodnoty — δ nepoužitelné.
            continue
        tp, fp, tn, fn = counts
        sens, spec = tp / (tp + fn), tn / (tn + fp)
        results.append({"delta": float(delta), "sensitivity": round(sens, 4),
                        "specificity": round(spec, 4), "youden": round(sens + spec - 1, 4)})
    best = max(results, key=lambda r: (r["youden"], -abs(r["delta"] - mem.DELTA)))
    return best["delta"], results


def trend_blocks(series: pd.DataFrame, wide_index: list[int]) -> dict:
    """
    Trend pro každý týden řady (klouzavé okno), aktuální stav, průběh po sezónách
    pro portál a zpětný test: jak často po dané kategorii míra další týden
    opravdu vzrostla. Sváteční týdny se do testu nepočítají (viz trend.HOLIDAY_WEEKS).
    """
    s = series.reset_index(drop=True)
    monday = pd.to_datetime([pd.Timestamp.fromisocalendar(int(r), int(w), 1)
                             for r, w in zip(s["rok"], s["tyden"])])
    results = []
    for i in range(len(s)):
        lo = i - trend.WINDOW + 1
        # okno musí být úplné a bez děr — trend přes chybějící týden by byl sklon odjinud
        complete = lo >= 0 and (monday[i] - monday[lo]).days == 7 * (trend.WINDOW - 1)
        results.append(trend.growth(s["pripady"].iloc[lo: i + 1], s["populace"].iloc[lo: i + 1])
                       if complete else None)
    s["trend"] = results
    s["holiday"] = [bool(set(s["tyden"].iloc[max(0, i - trend.WINDOW + 1): i + 1]) & set(trend.HOLIDAY_WEEKS))
                    for i in range(len(s))]

    def public(r: dict | None, holiday: bool) -> dict | None:
        if r is None:
            return None
        return {"category": r["category"], "p_growth": round(r["p_growth"], 2),
                "weekly_change": round(r["weekly_change"], 3),
                "doubling_weeks": None if r["doubling_weeks"] is None else round(r["doubling_weeks"], 1),
                "holiday_effect": holiday}

    # zpětný test: kategorie v týdnu t vs. míra v t+1 proti t
    s["next_up"] = s["mira"].shift(-1) > s["mira"]
    test = s[s["trend"].notna() & ~s["holiday"] & s["tyden"].isin(SEASON_WEEKS)
             & ~s["sezona"].isin(EXCLUDED_SEASONS)].iloc[:-1]
    backtest = {}
    for _, name in trend.CATEGORIES:
        g = test[test["trend"].map(lambda r: r["category"]) == name]
        if len(g):
            backtest[name] = {"n": int(len(g)), "next_week_up": round(float(g["next_up"].mean()), 2)}

    by_season: dict[str, list] = {}
    for year, g in s.groupby("sezona"):
        if year not in wide_index:
            continue
        per_week = {int(w): public(r, h) for w, r, h in zip(g["tyden"], g["trend"], g["holiday"])}
        by_season[season_label(int(year))] = [per_week.get(w) for w in SEASON_WEEKS]

    return {"window_weeks": trend.WINDOW, "current": public(s["trend"].iloc[-1], bool(s["holiday"].iloc[-1])),
            "by_season": by_season, "backtest": backtest}


def load_forecasts(indicator: str) -> pd.DataFrame | None:
    """
    Předpovědi RespiCast pro ČR. `lead` se počítá z dat, ne z `horizont`: hub
    číslování horizontů mezi sezónami změnil (−1…2 → 1…4), rozdíl mezi dnem kola
    a koncem cílového týdne ne.
    """
    path = DATA_DIR / "ecdc" / "respicast_cz.csv"
    if not path.exists():
        return None
    f = pd.read_csv(path, parse_dates=["kolo", "tyden_do"])
    f = f[f["ukazatel"] == INDICATORS[indicator]["erviss"]].copy()
    f["lead"] = np.ceil((f["tyden_do"] - f["kolo"]).dt.days / 7).astype(int)
    return f[f["lead"].isin(FORECAST_LEADS)]


def _iso_week(day: pd.Timestamp) -> str:
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def _round_block(rows: pd.DataFrame, threshold: float) -> dict:
    """Jedno kolo předpovědi → týdny s vějířem a pravděpodobností překročení prahu."""
    weeks = []
    for (week_end, lead), g in rows.groupby(["tyden_do", "lead"]):
        g = g.sort_values("kvantil")
        q = dict(zip(g["kvantil"].round(3), g["hodnota"]))
        weeks.append({
            "week": _iso_week(week_end), "lead": int(lead),
            **{f"q{int(round(k * 1000)):03d}": round(float(q[k]), 2) for k in FAN_QUANTILES},
            "p_epidemic": round(forecast.prob_at_least(g["kvantil"], g["hodnota"], threshold), 2),
        })
    return {"round": rows["kolo"].iloc[0].date().isoformat(), "weeks": weeks}


def forecast_blocks(indicator: str, series: pd.DataFrame, threshold: float) -> dict | None:
    """
    Poslední předpověď, všechna minulá kola (pro zpětné přehrání na portálu)
    a vyhodnocení: relativní WIS proti referenčnímu modelu hubu a pokrytí intervalů.

    Intervaly ensemble jsou pro ČR příliš úzké („95%“ pás zachytil 77–88 %
    případů). Konformní roztažení jsme zkoušeli a zavrhli: škála odhadnutá na
    jedné sezóně se na druhou nepřenáší (ILI 2,8× vs. 1,1×), protože ensemble
    se mezi sezónami sám zlepšil. Proto se předpověď ukazuje tak, jak je,
    a vedle ní její skutečná historická úspěšnost.
    """
    f = load_forecasts(indicator)
    if f is None or f.empty:
        return None

    truth = pd.Series(series["mira"].to_numpy(), index=[
        pd.Timestamp.fromisocalendar(int(r), int(t), 7) for r, t in zip(series["rok"], series["tyden"])])

    ens = f[f["model"] == "ensemble"]
    rounds = {k.date().isoformat(): _round_block(g, threshold) for k, g in ens.groupby("kolo")}
    # Kolo se na portálu páruje s posledním týdnem, který v té době měl data:
    # týden před prvním cílovým týdnem předpovědi.
    by_last_observed = {}
    for k, g in ens.groupby("kolo"):
        by_last_observed[_iso_week(g["tyden_do"].min() - pd.Timedelta(days=7))] = rounds[k.date().isoformat()]

    scored = []
    for (model, kolo, week_end, lead), g in f.groupby(["model", "kolo", "tyden_do", "lead"]):
        if week_end not in truth.index:
            continue
        y = float(truth[week_end])
        q = dict(zip(g["kvantil"].round(3), g["hodnota"]))
        scored.append({"model": model, "kolo": kolo, "week_end": week_end, "lead": lead,
                       "wis": forecast.weighted_interval_score(g["kvantil"], g["hodnota"], y),
                       "in50": q[0.25] <= y <= q[0.75], "in95": q[0.025] <= y <= q[0.975]})
    scored = pd.DataFrame(scored)
    paired = scored[scored["model"] == "ensemble"].merge(
        scored[scored["model"] == "baseline"], on=["kolo", "week_end", "lead"], suffixes=("", "_base"))
    paired["season"] = np.where(paired["week_end"].dt.month >= 7,
                                paired["week_end"].dt.year, paired["week_end"].dt.year - 1)

    def summary(g: pd.DataFrame) -> dict:
        return {"n": int(len(g)),
                "relative_wis": round(float(g["wis"].mean() / g["wis_base"].mean()), 2),
                "coverage_50": round(float(g["in50"].mean()), 2),
                "coverage_95": round(float(g["in95"].mean()), 2)}

    latest_round = max(rounds)
    return {
        "source": "ECDC RespiCast — ensemble hubu",
        "source_en": "ECDC RespiCast — hub ensemble",
        "latest": rounds[latest_round],
        "by_last_observed_week": by_last_observed,
        "evaluation": {
            "overall": summary(paired),
            "by_lead": {int(l): summary(g) for l, g in paired.groupby("lead")},
            "by_season": {season_label(int(s)): summary(g) for s, g in paired.groupby("season")},
            "note": "relative_wis < 1 = lepší než referenční model hubu (respicast-quantileBaseline)",
            "note_en": "relative_wis < 1 = better than the hub's reference model (respicast-quantileBaseline)",
        },
    }


def compute_indicator(indicator: str, delta: float, optimize: bool) -> dict:
    series = load_series(indicator)
    wide = season_matrix(series)
    current = int(series["sezona"].max())

    # Do prahů jen uzavřené, úplné a nevyřazené sezóny, ve kterých epidemie proběhla.
    pool = [y for y in wide.columns
            if y != current and y not in EXCLUDED_SEASONS and wide[y].notna().all()]
    no_epidemic = seasons_without_epidemic(wide, pool, delta)
    usable = [y for y in pool if y not in no_epidemic][-mem.MAX_SEASONS:]
    labels = [season_label(y) for y in usable]
    matrix = wide[usable].to_numpy()

    best_delta, grid = optimize_delta(matrix, labels)
    if optimize:
        delta = best_delta
    model = mem.fit(matrix, labels, delta)

    latest = series.iloc[-1]
    this_season = series[series["sezona"] == current]
    above = this_season[this_season["mira"] >= model.epidemic_threshold]
    # Pořadí týdne epidemie dává smysl jen tehdy, když je nad prahem i poslední týden.
    epidemic_week = None
    if len(above) and latest["mira"] >= model.epidemic_threshold:
        epidemic_week = int(len(this_season.loc[above.index[0]:]))

    validation = next((g for g in grid if g["delta"] == round(delta, 1)), None)
    return {
        "label": INDICATORS[indicator]["label"],
        "label_en": INDICATORS[indicator]["label_en"],
        "intensity_reliable": bool(validation and validation["youden"] >= MIN_YOUDEN_FOR_INTENSITY),
        "sources": sorted(series["zdroj"].unique()),
        "delta": delta,
        "n_values_per_season": model.n_values,
        "seasons_used": model.seasons,
        "seasons_excluded": {season_label(y): why
                             for y, why in sorted({**EXCLUDED_SEASONS,
                                                   **{k: v["cs"] for k, v in no_epidemic.items()}}.items())},
        "seasons_excluded_en": {season_label(y): why
                                for y, why in sorted({**EXCLUDED_SEASONS_EN,
                                                      **{k: v["en"] for k, v in no_epidemic.items()}}.items())},
        "thresholds": {
            "epidemic": round(model.epidemic_threshold, 2),
            "medium": round(model.intensity_thresholds[0], 2),
            "high": round(model.intensity_thresholds[1], 2),
            "very_high": round(model.intensity_thresholds[2], 2),
        },
        "epidemic_periods": {
            k: {"start_week": SEASON_WEEKS[s], "end_week": SEASON_WEEKS[e]}
            for k, (s, e) in model.periods.items()
        },
        "validation": validation,
        "delta_sensitivity": grid,
        "current": {
            "season": season_label(current),
            "week": f"{int(latest['rok'])}-W{int(latest['tyden']):02d}",
            "value": round(float(latest["mira"]), 2),
            "level": mem.classify(float(latest["mira"]), model),
            "epidemic_week": epidemic_week,
            "source": latest["zdroj"],
        },
        "trend": trend_blocks(series, [y for y in wide.columns if y >= usable[0]]),
        "forecast": forecast_blocks(indicator, series, model.epidemic_threshold),
        "history": {season_label(y): [None if pd.isna(v) else round(float(v), 2) for v in wide[y]]
                    for y in wide.columns if y >= usable[0]},
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--delta", type=float, default=mem.DELTA, help=f"default {mem.DELTA}")
    ap.add_argument("--optimize-delta", action="store_true",
                    help="zvolit δ leave-one-season-out podle Youdenova indexu")
    args = ap.parse_args()

    if not (DATA_DIR / "who" / "who_fluid_cz.csv").exists():
        print("  [flu_mem] chybí data/who/who_fluid_cz.csv — přeskakuji")
        return 0

    out = {
        "method": "Moving Epidemic Method (Vega et al. 2013, 2015)",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "season_weeks": SEASON_WEEKS,
        "indicators": {k: compute_indicator(k, args.delta, args.optimize_delta) for k in INDICATORS},
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    path = OUTPUT_DIR / "flu_mem.json"
    # Prahy MEM jsou v jednotce ILI/ARI na 100 000 — bez `meta` by si je stroj
    # mohl splést s počty případů, což jsou u intenzity chřipky dvě různá čísla.
    path.write_text(json.dumps(chart_meta.attach("flu_mem", out), ensure_ascii=False),
                    encoding="utf-8")
    last_checked.mark_chart("flu_mem")
    for key, ind in out["indicators"].items():
        t, c = ind["thresholds"], ind["current"]
        print(f"  [flu_mem] {key.upper()}: {len(ind['seasons_used'])} sezón, δ={ind['delta']}; "
              f"práh {t['epidemic']}, intenzita {t['medium']} / {t['high']} / {t['very_high']}; "
              f"{c['week']}: {c['value']} → {c['level']}")
    print(f"  [flu_mem] → {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
