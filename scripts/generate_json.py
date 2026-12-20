"""
Generuje JSON data soubory pro Chart.js grafy v Hugo.
Vstup:  data/mzcr/*.csv, data/ecdc/*.csv
Výstup: site/static/data/charts/*.json
"""

import json
import os
import sys
import pandas as pd
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chart_meta
import labels_en
import last_checked

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("DATA_DIR",  str(ROOT / "data")))
OUTPUT_DIR = Path(os.environ.get("OUTPUT_DIR", str(ROOT / "site" / "static" / "data" / "charts")))

COLORS = {
    "blue":   ("rgba(13,110,253,0.6)",  "rgb(13,110,253)"),
    "red":    ("rgba(220,53,69,0.6)",   "rgb(220,53,69)"),
    "orange": ("rgba(255,153,0,0.6)",   "rgb(255,153,0)"),
    "green":  ("rgba(25,135,84,0.6)",   "rgb(25,135,84)"),
    "purple": ("rgba(111,66,193,0.6)",  "rgb(111,66,193)"),
    "teal":   ("rgba(32,201,151,0.6)",  "rgb(32,201,151)"),
}


def ds(label, data, color="blue", chart_type="line", fill=False, code=None):
    bg, border = COLORS[color]
    return {
        "label": label,
        # `code` = identifikátor řady z číselníku (MKN-10); popisek je jen jméno
        # pro čtenáře a zdroj ho může přeformulovat. Který číselník to je, říká
        # `meta.series_code_system`. Chart.js neznámý klíč ignoruje.
        **({"code": code} if code else {}),
        "data": data,
        "backgroundColor": bg,
        "borderColor": border,
        "borderWidth": 2,
        "fill": fill,
        "tension": 0.3,
        "pointRadius": 1,
        "type": chart_type,
    }


def to_weekly(df: pd.DataFrame, date_col="datum") -> pd.DataFrame:
    df = df.copy()
    df[date_col] = pd.to_datetime(df[date_col])
    df["week"] = df[date_col].dt.to_period("W").dt.start_time
    return df


def complete_weeks(w: pd.DataFrame, days: pd.Series) -> pd.DataFrame:
    """Bez rozběhnutého posledního týdne: `days` = počet dní s daty v každém týdnu.

    Týden se čtyřmi dny vedle úplného vypadá jako pokles nebo vrchol, i když
    čísla rostou (12/2026: 4 688 případů za 4 dny proti 4 839 za celý týden)."""
    if len(w) and int(days.iloc[-1]) < 7:
        return w.iloc[:-1]
    return w


def save(name: str, obj: dict):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    # Ke grafu se přibalí blok `meta` (metrika, jednotka, zdroj, čerstvost,
    # upozornění) — viz chart_meta.py. Frontend ho ignoruje, čte ho MCP/AI vrstva.
    obj = chart_meta.attach(name, obj)
    # Vedle českých popisků anglické `*_en` (viz labels_en.py); chybějící
    # překlad graf nezastaví, jen se vypíše — test ho chytí dřív.
    obj, missing = labels_en.localize(obj)
    if missing:
        print(f"  [{name}] ⚠ bez anglického popisku: {missing}")
    path = OUTPUT_DIR / f"{name}.json"
    path.write_text(json.dumps(obj, ensure_ascii=False, default=str), encoding="utf-8")
    last_checked.mark_chart(name)
    print(f"  [{name}] → {path}")


# ── Přístup k Postgresu (volitelný) ──────────────────────────────────────────
# Postgres je bonus, ne podmínka: generátor musí umět doběhnout i tam, kde žádná
# databáze neběží (lokální vývoj, samostatně spuštěný kontejner). Stejný přístup
# jako pp-charts.js na frontendu — zkus DB, když není, spadni zpátky na soubory.
# SQL se používá tam, kde dává smysl (joiny napříč zdroji), ne plošně.

def _dsn() -> str:
    return (
        f"host={os.environ.get('DB_HOST', 'localhost')} "
        f"port={os.environ.get('DB_PORT', '5432')} "
        f"dbname={os.environ.get('POSTGRES_DB', 'pathogens')} "
        f"user={os.environ.get('POSTGRES_USER', 'portal')} "
        f"password={os.environ.get('POSTGRES_PASSWORD', 'portal_dev')} "
        f"connect_timeout={os.environ.get('DB_CONNECT_TIMEOUT', '3')}"
    )


def db_query(sql: str, params: tuple = ()) -> pd.DataFrame | None:
    """
    Vrátí DataFrame, nebo None když databáze není dostupná / je prázdná.
    None znamená "použij souborovou cestu", ne "chyba".
    """
    try:
        import psycopg
    except ImportError:
        return None
    try:
        # Ne pd.read_sql_query — ta s psycopg3 spojením vyžaduje SQLAlchemy.
        # Kurzor + DataFrame ručně je bez další závislosti.
        with psycopg.connect(_dsn()) as conn, conn.cursor() as cur:
            cur.execute(sql, params)
            rows = cur.fetchall()
            cols = [d.name for d in cur.description]
        df = pd.DataFrame(rows, columns=cols)
        return df if not df.empty else None
    except Exception as e:
        print(f"  [db] nedostupná ({type(e).__name__}) — použiju soubory")
        return None


# ── 1. Epidemiologická křivka — týdenní nové případy + úmrtí ─────────────────
def covid_cases_weekly():
    df = pd.read_csv(DATA_DIR / "mzcr" / "covid_pripady.csv")
    df = to_weekly(df)
    w = df.groupby("week").agg(
        dny=("datum", "nunique"),
        pripady=("prirustkovy_pocet_nakazenych", "sum"),
        umrti=("prirustkovy_pocet_umrti", "sum"),
    ).reset_index()
    w = complete_weeks(w, w["dny"])
    labels = w["week"].dt.strftime("%Y-%m-%d").tolist()
    save("covid_cases_weekly", {
        "labels": labels,
        "datasets": [
            ds("Nové případy (týden)", w["pripady"].tolist(), "blue", "bar"),
            ds("Úmrtí (týden)", w["umrti"].tolist(), "red", "line"),
        ],
    })


# ── 2. Hospitalizace — stav pacientů ─────────────────────────────────────────
def covid_hospitalization():
    df = pd.read_csv(DATA_DIR / "mzcr" / "covid_hospitalizace.csv")
    df["datum"] = pd.to_datetime(df["datum"])
    # Downsampling na tydenni maximum (je to pocet, ne sum)
    df["week"] = df["datum"].dt.to_period("W").dt.start_time
    w = df.groupby("week")[["pocet_hosp", "jip", "upv", "ecmo"]].max().reset_index()
    w = complete_weeks(w, df.groupby("week")["datum"].nunique().reset_index(drop=True))
    labels = w["week"].dt.strftime("%Y-%m-%d").tolist()
    save("covid_hospitalization", {
        "labels": labels,
        "datasets": [
            ds("Hospitalizovaní celkem", w["pocet_hosp"].tolist(), "blue", fill=True),
            ds("JIP", w["jip"].tolist(), "orange"),
            ds("UPV (plicní ventilace)", w["upv"].tolist(), "red"),
            ds("ECMO", w["ecmo"].tolist(), "purple"),
        ],
    })


# ── 3. Testování — pozitivita PCR a antigenních testů % ───────────────────────
def covid_testing():
    # Pozitivita zvlášť pro PCR a pro antigenní testy, každá s vlastním
    # jmenovatelem. Do 09/2026 se tu dělily VŠECHNY pozitivní záchyty
    # (`incidence_pozitivni`, převážně z antigenních testů) jen počtem PCR testů
    # — od 17. 8. 2026, kdy PCR testů spadlo na desítky týdně, z toho vycházelo
    # 70–240 % a graf to ořízl na 100 %.
    df = to_weekly(pd.read_csv(DATA_DIR / "mzcr" / "covid_testy.csv"))
    w = df.groupby("week").agg(
        dny=("datum", "nunique"),
        pcr=("pocet_PCR_testy", "sum"),
        pcr_pozit=("PCR_pozit_sympt", "sum"),
        pcr_asymp=("PCR_pozit_asymp", "sum"),
        ag=("pocet_AG_testy", "sum"),
        ag_pozit=("AG_pozit_symp", "sum"),
        ag_asymp=("AG_pozit_asymp_PCR_conf", "sum"),
    ).reset_index()
    # Rozběhnutý poslední týden (data jen za pár dní) by ukázal procento
    # z hrstky testů — pryč s ním.
    w = complete_weeks(w, w["dny"])
    w["pcr_pozit"] += w.pop("pcr_asymp")
    w["ag_pozit"] += w.pop("ag_asymp")

    series = [("PCR testy", "pcr_pozit", "pcr", "green"),
              ("Antigenní testy", "ag_pozit", "ag", "purple")]
    save("covid_testing", {
        "labels": w["week"].dt.strftime("%Y-%m-%d").tolist(),
        "unit": "% pozitivních testů",
        "min_tests": POSITIVITY_MIN_TESTS,
        "datasets": [ds(label, _percent(w[det], w[tests]), color) for label, det, tests, color in series],
        "tests": {label: _counts(w[tests]) for label, _, tests, _ in series},
        "detections": {label: _counts(w[det]) for label, det, _, _ in series},
    })


# ── 4. 7denní incidence na 100 000 ───────────────────────────────────────────
def covid_incidence():
    df = pd.read_csv(DATA_DIR / "mzcr" / "covid_incidence.csv")
    df["datum"] = pd.to_datetime(df["datum"])
    df = df.sort_values("datum")
    # Každý 7. bod (nechceme zbytecne husty graf)
    df7 = df.iloc[::7]
    labels = df7["datum"].dt.strftime("%Y-%m-%d").tolist()
    save("covid_incidence", {
        "labels": labels,
        "datasets": [
            ds("7denní incidence / 100 000", df7["incidence_7_100000"].tolist(), "teal"),
        ],
    })


# ── 5. Souhrnné statistiky (pro info karty) ───────────────────────────────────
def covid_summary():
    df = pd.read_csv(DATA_DIR / "mzcr" / "covid_pripady.csv")
    last = df.iloc[-1]
    save("covid_summary", {
        "celkem_nakazenych": int(last["kumulativni_pocet_nakazenych"]),
        "celkem_umrti":      int(last["kumulativni_pocet_umrti"]),
        "celkem_testu":      int(last["kumulativni_pocet_testu"]),
        "posledni_datum":    str(last["datum"]),
    })


# ─────────────────────────────────────────────────────────────────────────────
# SZÚ Influenza / respirační viry
# ─────────────────────────────────────────────────────────────────────────────

FLU_COLORS = {
    "Influenza A":           "blue",
    "Influenza A/H1N1pdm":  "blue",
    "Influenza A/H1":       "blue",
    "Influenza A/H3N2":     "teal",
    "Influenza B":          "red",
    "RSV":                  "orange",
    "Rhinovirus":           "green",
    "Coronavirus (sezónní)":"purple",
    "Adenovirus":           "orange",
    "Parainfluenza":        "teal",
    "Mycoplasma pneumoniae":"red",
    "Metapneumovirus":      "green",
}


def _load_influenza() -> pd.DataFrame:
    import glob
    files = sorted(glob.glob(str(DATA_DIR / "szu" / "szu_influenza_*.csv")))
    if not files:
        return pd.DataFrame()
    dfs = [pd.read_csv(f) for f in files]
    df = pd.concat(dfs, ignore_index=True)
    # Jen detekce virem (ne serologie/izolace)
    return df[df["kategorie"] == "Detekce viru"].copy()


# ── 6. Sezónní přehled — Influenza A + B celkem per sezóna ───────────────────
def flu_season_overview():
    df = _load_influenza()
    if df.empty:
        print("  [flu_season] žádná data, přeskakuji")
        return

    flu_viruses = [v for v in df["virus"].unique() if "Influenza" in v]
    flu_df = df[df["virus"].isin(flu_viruses)]

    # Normalizace: A + A/H1N1pdm + A/H3N2 → "Influenza A"; B → "Influenza B"
    def flu_group(v):
        if "B" in v:
            return "Influenza B"
        return "Influenza A (celkem)"

    flu_df = flu_df.copy()
    flu_df["flu_group"] = flu_df["virus"].apply(flu_group)
    by_season = flu_df.groupby(["sezona", "flu_group"])["pocet"].sum().unstack(fill_value=0)

    # Doplň chybějící sezóny (nulová chřipka v COVID roce 2020/21)
    all_seasons = sorted(df["sezona"].unique())
    by_season = by_season.reindex(all_seasons, fill_value=0)

    seasons = [s.replace("_", "/") for s in by_season.index.tolist()]
    a_data = by_season.get("Influenza A (celkem)", pd.Series(0, index=by_season.index)).tolist()
    b_data = by_season.get("Influenza B", pd.Series(0, index=by_season.index)).tolist()

    save("flu_season_overview", {
        "labels": seasons,
        "datasets": [
            ds("Influenza A (celkem)", a_data, "blue", "bar"),
            ds("Influenza B", b_data, "red", "bar"),
        ],
    })


# ── 7. Týdenní trend chřipky — ODSTRANĚNO ────────────────────────────────────
# Bývalý flu_weekly stál na omylu: SZÚ PDF nesou pro sezóny od 2013/14 jen
# kumulativní souhrn („týden 0“), skutečně týdenní řádky měla jediná sezóna
# 2012/13. Graf tak vždy vykreslil jediný bod „KT 0“ a tvářil se jako trend.
# Poctivá týdenní extrakce je možná — indexová stránka SZÚ hostuje PDF každého
# týdne běžící sezóny a diference kumulativ dají týdenní přírůstky — ale to je
# samostatná úloha (viz issue #46). Do té doby se soubor negeneruje.


# ── 8. Respirační viry — celkový přehled per sezóna ─────────────────────────
def flu_respiratory_all():
    df = _load_influenza()
    if df.empty:
        print("  [flu_resp] žádná data, přeskakuji")
        return

    TOP_VIRUSES = [
        "Influenza A/H3N2", "Influenza A/H1N1pdm", "Influenza B",
        "RSV", "Rhinovirus", "Adenovirus", "Parainfluenza",
        "Coronavirus (sezónní)", "Metapneumovirus", "Mycoplasma pneumoniae",
    ]
    color_cycle = ["blue", "red", "teal", "orange", "green", "purple",
                   "teal", "purple", "red", "orange"]

    mask = df["virus"].isin(TOP_VIRUSES)
    by_season_virus = df[mask].groupby(["sezona", "virus"])["pocet"].sum().unstack(fill_value=0)
    seasons = [s.replace("_", "/") for s in by_season_virus.index.tolist()]

    datasets = []
    for i, virus in enumerate(TOP_VIRUSES):
        if virus in by_season_virus.columns:
            color = color_cycle[i % len(color_cycle)]
            datasets.append(ds(virus, by_season_virus[virus].tolist(), color, "bar"))

    save("flu_respiratory_all", {
        "labels": seasons,
        "datasets": datasets,
    })


# ─────────────────────────────────────────────────────────────────────────────
# Regionální a týdenní chřipka — SZÚ týdenní PDF (szu_weekly scraper)
# ─────────────────────────────────────────────────────────────────────────────

REGION_SHORT = {
    "Praha + Středočeský kraj": "Praha + Stř. Čechy",
    "Jihomoravský kraj":        "Jihomoravský",
    "Jihočeský kraj":           "Jihočeský",
    "Karlovarský kraj":         "Karlovarský",
    "Královéhradecký kraj":     "Královéhradecký",
    "Liberecký kraj":           "Liberecký",
    "Moravskoslezský kraj":     "Moravskoslezský",
    "Olomoucký kraj":           "Olomoucký",
    "Pardubický kraj":          "Pardubický",
    "Plzeňský kraj":            "Plzeňský",
    "Ústecký kraj":             "Ústecký",
    "Vysočina":                 "Vysočina",
}


def _load_szu_weekly():
    path = DATA_DIR / "szu" / "szu_weekly_viry.csv"
    return pd.read_csv(path) if path.exists() else pd.DataFrame()


# ── 9a. Týdenní detekce — běžící sezóna ──────────────────────────────────────
def flu_weekly():
    df = _load_szu_weekly()
    if df.empty:
        print("  [flu_weekly] szu_weekly_viry.csv chybí — přeskakuji")
        return
    season = sorted(df["sezona"].unique())[-1]
    d = df[df["sezona"] == season].copy()
    d["kt"] = d["rok"].astype(str) + "-" + d["tyden"].astype(str).str.zfill(2)
    weeks = sorted(d["kt"].unique())
    labels = [f"KT {int(k[5:])}/{k[2:4]}" for k in weeks]

    def series(viruses):
        sub = d[d["virus"].isin(viruses)].groupby("kt")["pocet"].sum()
        return [int(sub.get(w, 0)) for w in weeks]

    save("flu_weekly", {
        "season": season.replace("_", "/"),
        "labels": labels,
        "datasets": [
            ds("Influenza A (celkem)", series(["Influenza A", "Influenza A/H1N1pdm",
                                               "Influenza A/H3N2", "Influenza A/H1"]), "blue"),
            ds("Influenza B", series(["Influenza B"]), "red"),
            ds("RSV", series(["RSV"]), "orange"),
            ds("SARS-CoV-2", series(["SARS-CoV-2"]), "purple"),
        ],
    })


# ── 9b. Regionální chřipka — týdenní průběh a sezónní součty ─────────────────
def _load_szu_kraje():
    path = DATA_DIR / "szu" / "szu_weekly_kraje.csv"
    if not path.exists():
        return pd.DataFrame()
    df = pd.read_csv(path)
    # Jeden řádek na kraj a týden. Scraper to hlídá (szu_weekly.merge_kraje), ale
    # CSV na disku může pocházet ze staršího běhu: zdvojený týden by týdenní graf
    # shodil a sezónní součet tiše nadsadil. Platí pozdější řádek.
    dup = df.duplicated(["rok", "tyden", "kraj"], keep="last")
    if dup.any():
        print(f"  [flu_regional] ⚠️ szu_weekly_kraje.csv: {int(dup.sum())} zdvojených "
              f"řádků (kraj a týden) — beru pozdější")
        df = df[~dup]
    return df


def flu_regional_weekly():
    df = _load_szu_kraje()
    if df.empty:
        print("  [flu_regional] szu_weekly_kraje.csv chybí — přeskakuji")
        return
    df["kraj"] = df["kraj"].map(REGION_SHORT).fillna(df["kraj"])
    df["kt"] = df["rok"].astype(str) + "-" + df["tyden"].astype(str).str.zfill(2)
    weeks = sorted(df["kt"].unique())
    labels = [f"KT {int(k[5:])}/{k[2:4]}" for k in weeks]

    top = df.groupby("kraj")["pozitivni"].sum().nlargest(6).index.tolist()
    colors = ["blue", "red", "teal", "orange", "green", "purple"]
    datasets = []
    for i, kraj in enumerate(top):
        sub = df[df["kraj"] == kraj].set_index("kt")["pozitivni"]
        datasets.append(ds(kraj, [int(sub.get(w, 0)) for w in weeks], colors[i]))
    save("flu_regional_weekly", {"labels": labels, "datasets": datasets})


def flu_regional_overview():
    df = _load_szu_kraje()
    if df.empty:
        print("  [flu_regional] szu_weekly_kraje.csv chybí — přeskakuji")
        return
    df["kraj"] = df["kraj"].map(REGION_SHORT).fillna(df["kraj"])
    agg = (df.groupby("kraj")[["pozitivni", "vysetreno"]].sum()
             .sort_values("pozitivni", ascending=False))
    save("flu_regional_overview", {
        "labels": agg.index.tolist(),
        "datasets": [
            ds("Pozitivní záchyty", agg["pozitivni"].astype(int).tolist(), "red", "bar"),
            ds("Vyšetřeno vzorků", agg["vysetreno"].astype(int).tolist(), "blue", "bar"),
        ],
    })


# ─────────────────────────────────────────────────────────────────────────────
# Pozitivita — podíl pozitivních vzorků (WHO FluNet, ECDC ERVISS)
# ─────────────────────────────────────────────────────────────────────────────
# Proč procenta, když počty záchytů už máme ze SZÚ: počet záchytů roste s tím,
# kolik se testuje (nonsentinel 2019/20 ~440 vyšetřených vzorků za sezónu,
# 2024/25 ~65 000), takže „letos víc chřipky“ z počtů nepoznáš. Podíl
# pozitivních mezi vyšetřenými objem testování vykrátí — proto je pozitivita
# standardní ukazatel virologické surveillance (ECDC, WHO).

FLUNET_FILE = DATA_DIR / "who" / "who_flunet_cz.csv"
ERVISS_LAB_FILE = DATA_DIR / "ecdc" / "erviss_nonsentinel_cz.csv"

# Jen NONSENTINEL: sentinel má 20–50 vzorků týdně a procenta z něj skáčou; sčítat
# oba systémy nejde (viz who_flu.py). Nonsentinel má jmenovatel srovnatelný až
# od 2021/22 — do 2019/20 šlo o stovky cíleně vybraných vzorků za sezónu
# (pozitivita ~50 %), sezóna 2020/21 jmenovatel nemá vůbec.
POSITIVITY_FIRST_SEASON = 2021
# Paleta portálu má osm slotů a devátou řadu sčítá do „Ostatní“ — součet procent
# by byl nesmysl. Šest sezón je i hranice čitelnosti překrývajících se křivek.
POSITIVITY_MAX_SEASONS = 6
# Pod tímhle počtem vyšetřených vzorků se procento neuvádí (1 z 12 = 8 % je šum).
POSITIVITY_MIN_TESTS = 30
# Surveillance sezóna: ISO týden 40 až týden 20 (stejná konvence jako compute_mem).
POSITIVITY_SEASON_WEEKS = list(range(40, 53)) + list(range(1, 21))


def _detections_with_zeros(detections: pd.Series, tests: pd.Series) -> pd.Series:
    """
    Doplní nuly tam, kde je zdroj vynechává. `detections` i `tests` jsou řazené
    chronologicky se stejným indexem.

    Od týdne 21/2025 hlásí FluNet i ERVISS týden bez záchytu tak, že počet
    vyšetřených uvedou, ale záchyty nechají prázdné (dřív tam byla nula). Prázdné
    pole uprostřed řady, za kterým následuje týden s hlášeným záchytem, je proto
    nula. Prázdná pole NA KONCI řady nulou být nemusí — poslední dva tři týdny
    mívají testy nahlášené dřív než výsledky — a zůstávají prázdná.
    """
    out = detections.astype("float64").copy()
    last = out.last_valid_index()
    if last is None:
        return out
    pos = out.index.get_loc(last)
    inner = out.index[:pos]
    fill = out.loc[inner].isna() & tests.loc[inner].notna()
    out.loc[fill[fill].index] = 0.0
    return out


def _percent(detections: pd.Series, tests: pd.Series) -> list:
    """Pozitivita v % na jedno desetinné místo; None, kde chybí čitatel nebo je málo vzorků."""
    out = []
    for d, n in zip(detections, tests):
        if pd.isna(d) or pd.isna(n) or n < POSITIVITY_MIN_TESTS:
            out.append(None)
        else:
            out.append(round(float(d) / float(n) * 100, 1))
    return out


def _counts(values: pd.Series) -> list:
    return [None if pd.isna(v) else int(v) for v in values]


# ── 10a. Pozitivita chřipky po týdnech sezóny — srovnání sezón ───────────────
def flu_positivity_seasons():
    if not FLUNET_FILE.exists():
        print("  [flu_positivity] who_flunet_cz.csv chybí — přeskakuji")
        return
    df = pd.read_csv(FLUNET_FILE)
    df = df[df["zdroj"] == "NONSENTINEL"].sort_values(["rok", "tyden"]).reset_index(drop=True)
    if df.empty:
        print("  [flu_positivity] žádné řádky NONSENTINEL — přeskakuji")
        return

    # Čitatel: inf_celkem; do 2025 ho zdroj u nulových týdnů nechával prázdný
    # a nuly psal jen do inf_a / inf_b — součet obou je tedy tatáž informace.
    detections = df["inf_celkem"].fillna(df["inf_a"] + df["inf_b"])
    df["zachyty"] = _detections_with_zeros(detections, df["vysetreno"])

    df["sezona"] = df["rok"].where(df["tyden"] >= 27, df["rok"] - 1)
    # Týden 53 mají jen některé roky; sčítá se s týdnem 52 (čitatel i jmenovatel),
    # ať mají všechny sezóny stejně dlouhou osu.
    df["tyden_osy"] = df["tyden"].where(df["tyden"] != 53, 52)
    weekly = (df[df["sezona"] >= POSITIVITY_FIRST_SEASON]
              .groupby(["sezona", "tyden_osy"])[["zachyty", "vysetreno"]]
              .sum(min_count=1))

    datasets, tests, found = [], {}, {}
    colors = list(COLORS)
    for season in sorted(weekly.index.get_level_values("sezona").unique()):
        rows = weekly.loc[season].reindex(POSITIVITY_SEASON_WEEKS)
        values = _percent(rows["zachyty"], rows["vysetreno"])
        if all(v is None for v in values):
            continue
        label = f"{season}/{(season + 1) % 100:02d}"
        datasets.append((label, values))
        tests[label] = _counts(rows["vysetreno"])
        found[label] = _counts(rows["zachyty"])
    datasets = datasets[-POSITIVITY_MAX_SEASONS:]
    if not datasets:
        print("  [flu_positivity] žádná sezóna s čitatelem i jmenovatelem — přeskakuji")
        return

    save("flu_positivity_seasons", {
        "labels": [str(w) for w in POSITIVITY_SEASON_WEEKS],
        "x_title": "Kalendářní týden",
        "unit": "% pozitivních vzorků",
        "min_tests": POSITIVITY_MIN_TESTS,
        "datasets": [ds(label, values, colors[i % len(colors)])
                     for i, (label, values) in enumerate(datasets)],
        "tests": {label: tests[label] for label, _ in datasets},
        "detections": {label: found[label] for label, _ in datasets},
    })
    label, values = datasets[-1]
    peak = max(v for v in values if v is not None)
    print(f"  [flu_positivity] {len(datasets)} sezón ({datasets[0][0]}–{label}); {label}: vrchol {peak} %")


# ── 10b. Týdenní pozitivita chřipky, RSV a SARS-CoV-2 — souvislá řada ───────
# ERVISS dává pro každý virus počet vyšetřených i záchytů (řádky `total`), každý
# s vlastním jmenovatelem. Dvě věci, kvůli kterým řada nezačíná rokem 2022:
#
#   - počet vzorků vyšetřených na RSV ERVISS za ČR uvádí jen v některých
#     obdobích (25–36/2022, 1–30/2024 a souvisle od 1/2025). Díru by graf
#     přemostil rovnou čarou přes celou zimu, proto se bere jen poslední
#     souvislé období, kde mají jmenovatel všechny řady;
#   - v týdnech 25–36/2022 uvádí ERVISS 4–29 záchytů chřipky týdně, FluNet za
#     tytéž týdny a tentýž počet vzorků 0–2 (od týdne 37/2022 se oba zdroje
#     shodují na kus). Těm dvanácti týdnům nevěříme; spodní mez je pojistka pro
#     případ, že by ERVISS jmenovatele RSV zpětně doplnil.
#
# SARS-CoV-2 má jmenovatel souvislý od 2022, ale do týdne 33/2026 šlo o celé
# plošné testování (tisíce až desetitisíce vzorků týdně). Od týdne 34/2026 ERVISS
# uvádí počet vyšetřených shodný s chřipkou a 0–1 záchyt týdně — ve stejném týdnu
# MZČR hlásí propad PCR testů na desítky týdně. Dvě různá měření nejsou jedna
# řada, proto se SARS-CoV-2 od zlomu neuvádí (viz methodology_changes.yaml,
# erviss-sars-cov-2-jmenovatel-2026-08).
ERVISS_POSITIVITY_SERIES = [          # popisek, typ, subtyp, barva, poslední srovnatelný týden
    ("Chřipka", "Influenza", "total", "blue", None),
    ("RSV", "RSV", "RSV", "orange", None),
    ("SARS-CoV-2", "SARS-CoV-2", "SARS-CoV-2", "red", "2026-W33"),
]
ERVISS_POSITIVITY_FROM = "2022-W37"


def flu_positivity_weekly():
    if not ERVISS_LAB_FILE.exists():
        print("  [flu_positivity] erviss_nonsentinel_cz.csv chybí — přeskakuji")
        return
    df = pd.read_csv(ERVISS_LAB_FILE)
    df = df[(df["vek"] == "total") & (df["tyden_iso"] >= ERVISS_POSITIVITY_FROM)]
    weeks = sorted(df.loc[df["ukazatel"] == "tests", "tyden_iso"].unique())   # "2026-W07" se řadí správně

    # Řada se zlomem (`until`) má za zlomem jiný jmenovatel — do „posledního
    # souvislého období“ se proto počítá jen do zlomu a za ním se neuvádí.
    # Virus, který ve zdroji chybí úplně, se vynechá; graf ostatních zůstane.
    wide, until = {}, {}
    for label, typ, subtyp, _, last in ERVISS_POSITIVITY_SERIES:
        rows = df[(df["typ"] == typ) & (df["subtyp"] == subtyp)]
        if rows.empty:
            print(f"  [flu_positivity] ERVISS nemá {label} — řada vynechána")
            continue
        w = (rows.pivot_table(index="tyden_iso", columns="ukazatel", values="hodnota", aggfunc="sum")
                 .reindex(index=weeks, columns=["detections", "tests"]))
        if last:
            w.loc[w.index > last] = float("nan")
        wide[label], until[label] = w, last

    # Poslední souvislé období, kde mají počet vyšetřených všechny řady.
    def has_tests(label, i):
        return pd.notna(wide[label]["tests"].iloc[i]) or (until[label] and weeks[i] > until[label])

    start = len(weeks)
    while start and all(has_tests(label, start - 1) for label in wide):
        start -= 1
    weeks = weeks[start:]

    series, tests, found = [], {}, {}
    for label, _, _, color, _ in ERVISS_POSITIVITY_SERIES:
        if label not in wide:
            continue
        w = wide[label].iloc[start:]
        detections = _detections_with_zeros(w["detections"], w["tests"])
        series.append((label, _percent(detections, w["tests"]), color))
        tests[label] = _counts(w["tests"])
        found[label] = _counts(detections)

    # Ocas, kde nemá výsledek žádná řada (testy už nahlášené, záchyty ještě ne), pryč.
    keep = len(weeks)
    while keep and all(values[keep - 1] is None for _, values, _ in series):
        keep -= 1
    if not keep:
        print("  [flu_positivity] ERVISS nemá žádný týden s čitatelem i jmenovatelem — přeskakuji")
        return

    mondays = [date.fromisocalendar(int(w[:4]), int(w[6:]), 1).isoformat() for w in weeks[:keep]]
    save("flu_positivity_weekly", {
        "labels": mondays,
        "unit": "% pozitivních vzorků",
        "min_tests": POSITIVITY_MIN_TESTS,
        "first_week": weeks[0],
        "last_week": weeks[keep - 1],
        "datasets": [ds(label, values[:keep], color) for label, values, color in series],
        "tests": {label: values[:keep] for label, values in tests.items()},
        "detections": {label: values[:keep] for label, values in found.items()},
    })
    print(f"  [flu_positivity] týdenní řada {weeks[0]} – {weeks[keep - 1]} ({keep} týdnů)")


# ─────────────────────────────────────────────────────────────────────────────
# COVID pacienti — věková a vakcinační analýza
# ─────────────────────────────────────────────────────────────────────────────

# ── 11. Případy a úmrtí podle věkové skupiny ─────────────────────────────────
# Zdroj: otevřená data MZČR (osoby.csv agregované scraperem, umrti.csv) —
# náhrada za dřívější nereprodukovatelnou covid.db. Chybějící věk (~0,5 %)
# se nezahazuje mlčky: počet jde do JSONu, ať ho stránka může uvést.

AGE_BINS = list(range(0, 90, 10))  # 0–9 … 80+

def _age_group(vek: float) -> str:
    if vek < 0:
        return "neznámý"
    lo = min(int(vek) // 10 * 10, 80)
    return "80+" if lo == 80 else f"{lo}–{lo + 9}"

AGE_LABELS = [f"{lo}–{lo + 9}" for lo in AGE_BINS[:-1]] + ["80+"]


def covid_by_age():
    osoby_path = DATA_DIR / "mzcr" / "covid_osoby_agg.csv"
    umrti_path = DATA_DIR / "mzcr" / "covid_umrti.csv"
    if not osoby_path.exists() or not umrti_path.exists():
        print("  [covid_age] chybí covid_osoby_agg.csv / covid_umrti.csv — přeskakuji")
        return

    osoby = pd.read_csv(osoby_path)
    osoby["skupina"] = osoby["vek"].apply(_age_group)
    cases = osoby.groupby("skupina")["pripady"].sum()
    unknown_cases = int(cases.get("neznámý", 0))

    umrti = pd.read_csv(umrti_path)
    umrti["skupina"] = umrti["vek"].fillna(-1).apply(_age_group)
    deaths = umrti.groupby("skupina").size()
    unknown_deaths = int(deaths.get("neznámý", 0))

    c = [int(cases.get(g, 0)) for g in AGE_LABELS]
    d = [int(deaths.get(g, 0)) for g in AGE_LABELS]
    print(f"  [covid_age] mimo graf: {unknown_cases:,} případů a {unknown_deaths} úmrtí bez věku")

    save("covid_by_age", {
        "labels": AGE_LABELS,
        "datasets": [
            ds("Případy", c, "blue", "bar"),
            ds("Úmrtí", d, "red", "bar"),
        ],
        "neznamy_vek_pripady": unknown_cases,
        "neznamy_vek_umrti": unknown_deaths,
    })

    # Smrtnost (CFR) podle věku — úmrtí / případy. Nahrazuje dřívější
    # hospitalizační míru: hospitalizace s věkem v otevřených datech nejsou.
    cfr = [round(d[i] / c[i] * 100, 2) if c[i] else None for i in range(len(AGE_LABELS))]
    save("covid_cfr_by_age", {
        "labels": AGE_LABELS,
        "datasets": [ds("Smrtnost (CFR %)", cfr, "red")],
    })


# ── 12. Případy a hospitalizace dle očkování ─────────────────────────────────
# Zdroj: ockovani-pozitivni.csv + ockovani-hospitalizace.csv (denní počty podle
# stavu očkování, od ledna 2021 — před začátkem očkování kategorie neexistovaly).

VAX_COLS = [
    ("bez_ockovani",         "Bez očkování"),
    ("nedokoncene_ockovani", "Nedokončené očkování"),
    ("dokoncene_ockovani",   "Dokončené očkování"),
    ("posilujici_davka",     "Posilující dávka"),
]


def covid_by_vaccination():
    poz_path = DATA_DIR / "mzcr" / "covid_vax_pozitivni.csv"
    hosp_path = DATA_DIR / "mzcr" / "covid_vax_hospitalizace.csv"
    if not poz_path.exists() or not hosp_path.exists():
        print("  [covid_vax] chybí covid_vax_*.csv — přeskakuji")
        return

    poz = pd.read_csv(poz_path)
    hosp = pd.read_csv(hosp_path)

    labels = [label for _, label in VAX_COLS]
    cases = [int(poz[f"pozitivni_{col}"].sum()) for col, _ in VAX_COLS]
    hospit = [int(hosp[f"hospitalizovani_{col}"].sum()) for col, _ in VAX_COLS]
    period = f"{poz.datum.min()} – {poz.datum.max()}"
    print(f"  [covid_vax] období {period}")

    save("covid_by_vaccination", {
        "labels": labels,
        "obdobi": period,
        "datasets": [
            ds("Případy", cases, "blue", "bar"),
            ds("Hospitalizace", hospit, "orange", "bar"),
        ],
    })
    save("covid_hosp_rate_by_vax", {
        "labels": labels,
        "obdobi": period,
        "datasets": [
            ds("Hospitalizační míra (%)",
               [round(h / c * 100, 2) if c else None for c, h in zip(cases, hospit)],
               "orange"),
        ],
    })


# ─────────────────────────────────────────────────────────────────────────────
# ISIN — Infekční nemoci (ÚZIS ČR, CC BY 4.0)
# ─────────────────────────────────────────────────────────────────────────────

ISIN_FILE = DATA_DIR / "isin" / "isin_infekcni_nemoci.csv"

# Mapping NUTS3 → human-readable short name (same order as SVG map)
NUTS3_NAMES = {
    "CZ010": "Praha",
    "CZ020": "Středočeský",
    "CZ031": "Jihočeský",
    "CZ032": "Plzeňský",
    "CZ041": "Karlovarský",
    "CZ042": "Ústecký",
    "CZ051": "Liberecký",
    "CZ052": "Královéhradecký",
    "CZ053": "Pardubický",
    "CZ063": "Vysočina",
    "CZ064": "Jihomoravský",
    "CZ071": "Olomoucký",
    "CZ072": "Zlínský",
    "CZ080": "Moravskoslezský",
}


def _load_isin() -> pd.DataFrame:
    if not ISIN_FILE.exists():
        return pd.DataFrame()
    df = pd.read_csv(ISIN_FILE, encoding="utf-8-sig")
    df.columns = df.columns.str.strip()
    return df


def _isin_codes(df: pd.DataFrame) -> dict:
    """
    Název diagnózy → kód MKN-10, jak je ISIN dává vedle sebe ve sloupcích
    `diagnoza_nazev` a `diagnoza`.

    Grafy seskupují podle názvu, protože ten se kreslí; kód se tím dřív ztratil.
    Název, který by ve zdroji patřil k víc kódům, se vynechá — řada bez kódu je
    lepší než řada se špatným.
    """
    if "diagnoza" not in df.columns:
        return {}
    pairs = df[["diagnoza_nazev", "diagnoza"]].dropna().drop_duplicates()
    counts = pairs["diagnoza_nazev"].value_counts()
    unique = pairs[pairs["diagnoza_nazev"].map(counts) == 1]
    return dict(zip(unique["diagnoza_nazev"], unique["diagnoza"].astype(str)))


POPULATION_FILE = DATA_DIR / "csu" / "population.csv"


def _load_population() -> pd.DataFrame:
    """Jmenovatele z ČSÚ (scripts/scrapers/csu_population.py). Prázdné = ještě nestaženo."""
    if not POPULATION_FILE.exists():
        return pd.DataFrame()
    return pd.read_csv(POPULATION_FILE)


# ── 13. Top 10 diagnóz — roční počty případů 2018–2025 ───────────────────────
def isin_top_diseases():
    df = _load_isin()
    if df.empty:
        print("  [isin_top] žádná data"); return

    # Top 10 diagnóz dle celkového počtu
    top = (df.groupby("diagnoza_nazev")["pocet_pripadu"]
             .sum()
             .sort_values(ascending=False)
             .head(10)
             .index.tolist())

    by_year = (df[df["diagnoza_nazev"].isin(top)]
               .groupby(["rok", "diagnoza_nazev"])["pocet_pripadu"]
               .sum()
               .unstack(fill_value=0))

    years = [str(y) for y in sorted(by_year.index.tolist())]
    color_cycle = ["blue", "red", "teal", "orange", "green", "purple",
                   "blue", "red", "teal", "orange"]
    codes = _isin_codes(df)
    datasets = []
    for i, diag in enumerate(top):
        if diag in by_year.columns:
            datasets.append(ds(diag, by_year[diag].tolist(),
                               color_cycle[i % len(color_cycle)], "bar", code=codes.get(diag)))

    save("isin_top_diseases", {"labels": years, "datasets": datasets})


# ── 14. Regionální mapa — počet případů per kraj (posledni dostupny rok) ─────
def isin_regional_map():
    df = _load_isin()
    if df.empty:
        print("  [isin_map] žádná data"); return

    last_year = int(df["rok"].max())
    by_region = (df[df["rok"] == last_year]
                 .groupby("kraj_kod")["pocet_pripadu"]
                 .sum()
                 .reset_index())

    # Build dict: NUTS3 code → count
    region_data = {}
    for _, row in by_region.iterrows():
        code = str(row["kraj_kod"]).strip()
        if code in NUTS3_NAMES:
            region_data[code] = int(row["pocet_pripadu"])

    save("isin_regional_map", {
        "year": last_year,
        "regions": region_data,
        "labels": NUTS3_NAMES,
    })


# ── 14b. Regionální mapa — incidence na 100 tis. obyvatel ────────────────────
def isin_regional_incidence():
    """
    Totéž co isin_regional_map, ale přepočtené na 100 tis. obyvatel.
    Bez tohohle je mapa hlavně mapou toho, kde bydlí víc lidí — Praha a Středočeský
    kraj mají nejvíc případů prostě proto, že jsou největší.
    """
    # Přednostně SQL: tohle je join dvou různých zdrojů (ISIN × ČSÚ), přesně ta
    # třída dotazu, kvůli které analytická vrstva vznikla.
    sql_df = db_query("""
        SELECT o.region_code,
               SUM(o.value)                                   AS pripadu,
               MAX(p.value)                                   AS obyvatel,
               EXTRACT(YEAR FROM o.period_start)::int         AS rok
        FROM observation o
        JOIN population p ON p.region_code = o.region_code
                         AND p.sex = 'total'
                         AND p.year = EXTRACT(YEAR FROM o.period_start)
        WHERE o.source_id = 'isin'
          AND o.snapshot_date = (SELECT MAX(snapshot_date) FROM observation WHERE source_id='isin')
          AND EXTRACT(YEAR FROM o.period_start) =
              (SELECT MAX(EXTRACT(YEAR FROM period_start)) FROM observation WHERE source_id='isin')
        GROUP BY o.region_code, rok
    """)
    if sql_df is not None:
        # float() schválně: Postgres NUMERIC přijde jako Decimal a json.dumps by
        # ho serializoval jako řetězec ("720.6"), ne číslo — frontend by dostal
        # jiný typ ze SQL cesty než ze souborové.
        regions = {
            str(r.region_code).strip(): round(float(r.pripadu) / float(r.obyvatel) * 100_000, 1)
            for r in sql_df.itertuples()
            if str(r.region_code).strip() in NUTS3_NAMES and r.obyvatel
        }
        if regions:
            year = int(sql_df["rok"].max())
            save("isin_regional_incidence", {
                "year": year, "population_year": year,
                "unit": "případů na 100 000 obyvatel",
                "regions": regions, "labels": NUTS3_NAMES,
            })
            print(f"  [isin_incidence] {len(regions)} krajů (zdroj: SQL)")
            return

    # Fallback: soubory
    df = _load_isin()
    pop = _load_population()
    if df.empty:
        print("  [isin_incidence] žádná data ISIN"); return
    if pop.empty:
        print("  [isin_incidence] chybí populační data (ČSÚ) — přeskakuji"); return

    last_year = int(df["rok"].max())

    # Populace za stejný rok; když ještě není zveřejněná, vezmi nejnovější dostupnou.
    pop_total = pop[pop["pohlavi"] == "Celkem"]
    pop_year = last_year if last_year in set(pop_total["rok"]) else int(pop_total["rok"].max())
    denom = pop_total[pop_total["rok"] == pop_year].set_index("kraj_kod")["pocet"]

    cases = (df[df["rok"] == last_year]
             .groupby("kraj_kod")["pocet_pripadu"]
             .sum())

    region_data = {}
    for code, n in cases.items():
        code = str(code).strip()
        if code in NUTS3_NAMES and code in denom.index:
            region_data[code] = round(n / denom[code] * 100_000, 1)

    if not region_data:
        print("  [isin_incidence] žádný kraj se nespároval s populací"); return

    save("isin_regional_incidence", {
        "year": last_year,
        "population_year": pop_year,
        "unit": "případů na 100 000 obyvatel",
        "regions": region_data,
        "labels": NUTS3_NAMES,
    })
    print(f"  [isin_incidence] {len(region_data)} krajů, populace za {pop_year}")


# ── 15. Sezónní trend — měsíční případy vybraných nemocí (2018–) ─────────────
def isin_monthly_trend():
    df = _load_isin()
    if df.empty:
        print("  [isin_monthly] žádná data"); return

    SELECTED = {
        "Plané neštovice [varicella]": "purple",
        "Jiné infekce způsobené salmonelami": "orange",
        "Dávivý kašel [pertussis]": "red",
        "Jiné spirochetové infekce": "green",
    }
    mask = df["diagnoza_nazev"].isin(SELECTED.keys())
    df2 = df[mask].copy()
    df2["ym"] = df2["rok"].astype(str) + "-" + df2["mesic"].astype(str).str.zfill(2)
    by_ym = (df2.groupby(["ym", "diagnoza_nazev"])["pocet_pripadu"]
               .sum()
               .unstack(fill_value=0))
    by_ym = by_ym.sort_index()

    labels = by_ym.index.tolist()
    color_map = SELECTED
    codes = _isin_codes(df)
    datasets = []
    for diag in SELECTED:
        if diag in by_ym.columns:
            datasets.append(ds(diag, by_ym[diag].tolist(),
                               color_map.get(diag, "blue"), code=codes.get(diag)))

    save("isin_monthly_trend", {"labels": labels, "datasets": datasets})


# ── 16. Věkové rozložení — případy dle věkové skupiny (celkem 2018–) ──────────
def isin_age_groups():
    df = _load_isin()
    if df.empty:
        print("  [isin_age] žádná data"); return

    # Sort by numeric vek_kod to get correct age order
    by_age = (df.groupby(["vek_kod", "vek_nazev"])["pocet_pripadu"]
                .sum()
                .reset_index()
                .sort_values("vek_kod"))

    save("isin_age_groups", {
        "labels": by_age["vek_nazev"].tolist(),
        "datasets": [ds("Počet případů (2018–)", by_age["pocet_pripadu"].tolist(), "blue", "bar")],
    })


# ── 17. Tematické skupiny nemocí (inspirováno švýcarským IDD) ────────────────
# Konkrétně pojmenované nemoci s veřejnozdravotním významem se řadí do skupin;
# zbytkové ICD "nezařazené jinde" kategorie padají do Ostatní. Chřipka se
# vynechává úplně — máme podrobnější SZÚ zdroj (flu_* funkce výš).

EXCLUDED_DISEASES = {
    "Chřipka způsobená identifikovaným sezónním chřipkovým virem",
}

DISEASE_GROUPS = {
    "childhood_airborne": {
        "title": "Časté dětské/vzdušné",
        "diseases": [
            "Plané neštovice [varicella]",
            "Pásový opar [herpes zoster]",
            "Spála [scarlatina]",
            "Příušnice [parotitis epidemica]",
            "Spalničky",
            # Do 11/2026 byly tyhle tři v „Ostatní“ — černý kašel tam v roce 2024
            # tvořil dvě třetiny součtu a nebyl nikde vidět.
            "Dávivý kašel [pertussis]",
            "Infekční mononukleóza",
            "Jiné virové infekce charakterizované postižením kůže a sliznic NJ",
        ],
    },
    "gastrointestinal": {
        "title": "Střevní/potravinové",
        "diseases": [
            "Jiné infekce způsobené salmonelami",
            "Střevní infekce viry a jinými určenými mikroorganismy",
            "Shigelóza",
            "Jiné bakteriální intoxikace – otravy, přenesené potravou",
            "Jiné bakteriální střevní infekce",
            "Jiná gastroenteritida a kolitida infekčního a NS původu",
        ],
    },
    "skin_contact": {
        "title": "Kožní/kontaktní",
        "diseases": [
            "Svrab [scabies]",
            "Růže – erysipel",
            "Zavšivení – pedikulóza [pediculosis], ftiriáza [phthiriasis]",
        ],
    },
    "vector_animal": {
        "title": "Klíšťaty/zvířaty přenášené",
        "diseases": [
            "Virová encefalitida přenášená klíšťaty",
            "Kousnutí nebo úder psem",
            "Kousnutí nebo úder jinými savci",
            "Jiné spirochetové infekce",
            "Tularemie",            # zoonóza; do 11/2026 mezi vzácnými závažnými
        ],
    },
    "hepatitis": {
        "title": "Hepatitidy",
        "diseases": [
            "Chronická virová hepatitida",
            "Akutní hepatitida A",
            "Akutní hepatitida B",
            "Jiná akutní virová hepatitida",
            "Neurčená virová hepatitida",
        ],
    },
    "sti": {
        "title": "Pohlavně přenosné",
        "diseases": [
            "Jiná chlamydiová onemocnění přenášená pohlavním stykem",
            "Trichomoniáza",
            "Jiné, převážně pohlavním stykem přenášené nemoci nezařazené jinde",
        ],
    },
    "rare_severe": {
        "title": "Vzácné závažné",
        "diseases": [
            "Záškrt [diphtheria]",
            "Opičí neštovice",
            "Meningokokové infekce",
            "Břišní tyfus a paratyfus",
            "Q horečka",
            "Brucelóza – vlnivá horečka",
            "Žlutá zimnice",
        ],
    },
}


def isin_disease_groups():
    df = _load_isin()
    if df.empty:
        print("  [isin_groups] žádná data"); return

    assigned = set(EXCLUDED_DISEASES)
    for group in DISEASE_GROUPS.values():
        assigned.update(group["diseases"])

    color_cycle = ["blue", "red", "teal", "orange", "green", "purple",
                   "blue", "red", "teal", "orange"]
    codes = _isin_codes(df)

    for key, group in DISEASE_GROUPS.items():
        diseases = group["diseases"]
        subset = df[df["diagnoza_nazev"].isin(diseases)]
        if subset.empty:
            print(f"  [isin_groups] {key}: žádná data"); continue

        by_year = (subset.groupby(["rok", "diagnoza_nazev"])["pocet_pripadu"]
                   .sum().unstack(fill_value=0))
        years = [str(y) for y in sorted(by_year.index.tolist())]

        datasets = []
        for i, diag in enumerate(diseases):
            if diag in by_year.columns:
                datasets.append(ds(diag, by_year[diag].tolist(),
                                   color_cycle[i % len(color_cycle)], "bar", code=codes.get(diag)))

        save(f"isin_group_{key}", {"labels": years, "datasets": datasets})
        print(f"  [isin_groups] {key}: {len(datasets)} nemocí, {subset['pocet_pripadu'].sum():,.0f} případů celkem")

    # Ostatní — vše nezařazené do žádné skupiny výš (a ne chřipka)
    other = df[~df["diagnoza_nazev"].isin(assigned)]
    if not other.empty:
        by_year_total = other.groupby("rok")["pocet_pripadu"].sum().sort_index()
        years = [str(y) for y in by_year_total.index.tolist()]
        save("isin_group_other", {
            "labels": years,
            "datasets": [ds("Ostatní diagnózy (souhrn)", by_year_total.tolist(), "blue", "bar")],
        })
        print(f"  [isin_groups] other: {len(other['diagnoza_nazev'].unique())} diagnóz, {other['pocet_pripadu'].sum():,.0f} případů celkem")


# ─────────────────────────────────────────────────────────────────────────────
#  REGISTRY ÚZIS MIMO ISIN — pohlavní nemoci (RPN) a tuberkulóza (RTBC)
# ─────────────────────────────────────────────────────────────────────────────
# Syfilis, kapavka a TBC mají vlastní povinné registry a v ISIN nejsou; bez nich
# by na portálu chyběly úplně (viz scrapers/uzis_registries.py).

STI_FILE = DATA_DIR / "uzis" / "uzis_pohlavni_nemoci.csv"
TBC_FILE = DATA_DIR / "uzis" / "uzis_tuberkuloza.csv"

# MKN-10 → řada v grafu. Čtyři kódy syfilis (vrozená, časná, pozdní, jiná) se
# sčítají: pro trend je podstatná nemoc, ne stadium, ve kterém byla zachycena.
STI_SERIES = {"A50": "Syfilis", "A51": "Syfilis", "A52": "Syfilis", "A53": "Syfilis",
              "A54": "Kapavka", "A55": "Venerický lymfogranulom"}
STI_MAIN = ["Syfilis", "Kapavka"]           # LGV jsou jednotky případů ročně
STI_AGE_ORDER = ["18 let a méně", "19–24 let", "25–34 let", "35–44 let",
                 "45–54 let", "55–64 let", "65 let a více"]
TBC_AGE_ORDER = ["18 let a méně", "19–64 let", "65 let a více"]
TBC_MAP_YEARS = 3    # mapa TBC = průměr posledních let; ~30 případů na kraj a rok je samý šum


def _national_population(sex: str = "Celkem") -> pd.Series:
    pop = _load_population()
    if pop.empty:
        return pd.Series(dtype=float)
    cz = pop[(pop["kraj_kod"] == "CZ") & (pop["pohlavi"] == sex)]
    return cz.set_index("rok")["pocet"]


def _per_100k(cases: pd.Series, population: pd.Series) -> pd.Series:
    """Incidence na 100 tis.; roky bez jmenovatele vypadnou, nedopočítávají se."""
    years = [y for y in cases.index if y in population.index]
    return (cases.loc[years] / population.loc[years] * 100_000).round(2)


def _regional_incidence(cases_by_region: pd.Series, year: int, per_year: int = 1) -> tuple[dict, int]:
    pop = _load_population()
    pop_total = pop[pop["pohlavi"] == "Celkem"]
    pop_year = year if year in set(pop_total["rok"]) else int(pop_total["rok"].max())
    denom = pop_total[pop_total["rok"] == pop_year].set_index("kraj_kod")["pocet"]
    regions = {str(code): round(n / per_year / denom[code] * 100_000, 1)
               for code, n in cases_by_region.items() if code in NUTS3_NAMES and code in denom.index}
    return regions, pop_year


# ── 18. Pohlavní nemoci — Registr pohlavních nemocí ──────────────────────────
def sti_registry():
    if not STI_FILE.exists():
        print("  [sti] chybí data/uzis/uzis_pohlavni_nemoci.csv — přeskakuji"); return
    df = pd.read_csv(STI_FILE, encoding="utf-8-sig")
    df["rada"] = df["diagnoza_kod"].map(STI_SERIES)
    df = df.dropna(subset=["rada"])
    last_year = int(df["rok"].max())

    by_year = df.groupby(["rok", "rada"])["pocet_pripadu"].sum().unstack(fill_value=0)
    save("sti_registry_trend", {
        "labels": [str(y) for y in by_year.index], "x_title": "Rok hlášení",
        "datasets": [ds(name, by_year[name].astype(int).tolist(), color)
                     for name, color in zip(["Syfilis", "Kapavka", "Venerický lymfogranulom"],
                                            ["blue", "orange", "teal"]) if name in by_year.columns],
    })

    population = _national_population()
    if population.empty:
        print("  [sti] chybí populace ČSÚ — incidence a mapa se přeskakují")
    else:
        incidence = {name: _per_100k(by_year[name], population) for name in STI_MAIN}
        years = incidence[STI_MAIN[0]].index
        save("sti_registry_incidence", {
            "labels": [str(y) for y in years], "x_title": "Rok hlášení", "unit": "na 100 000 obyvatel",
            "datasets": [ds(name, incidence[name].tolist(), color)
                         for name, color in zip(STI_MAIN, ["blue", "orange"])],
        })

        # Muži vs. ženy: každé pohlaví vlastním jmenovatelem, jinak by rozdíl v počtu
        # obyvatel (žen je o ~3 % víc) šel na účet nemoci.
        main = df[df["rada"].isin(STI_MAIN)]
        by_sex = main.groupby(["rok", "pohlavi"])["pocet_pripadu"].sum().unstack(fill_value=0)
        sexes = [("M", "Muži", "blue"), ("Z", "Ženy", "red")]
        rates = {label: _per_100k(by_sex[code], _national_population(label)) for code, label, _ in sexes}
        save("sti_registry_sex", {
            "labels": [str(y) for y in rates["Muži"].index], "x_title": "Rok hlášení",
            "unit": "na 100 000 mužů / žen",
            "datasets": [ds(label, rates[label].tolist(), color) for _, label, color in sexes],
        })

        # Kraj = prvních pět znaků kódu okresu (CZ0642 → CZ064). CZ099 jsou případy
        # bez okresu bydliště v ČR — do mapy nepatří, v celostátních součtech zůstávají.
        latest = main[main["rok"] == last_year].copy()
        latest["kraj_kod"] = latest["okres_kod"].str[:5]
        regions, pop_year = _regional_incidence(latest.groupby("kraj_kod")["pocet_pripadu"].sum(), last_year)
        save("sti_registry_map", {
            "year": last_year, "population_year": pop_year,
            "unit": "případů na 100 000 obyvatel", "regions": regions, "labels": NUTS3_NAMES,
        })

    recent = df[(df["rok"] > last_year - 5) & df["rada"].isin(STI_MAIN)]
    by_age = recent.groupby(["vek_nazev", "rada"])["pocet_pripadu"].sum().unstack(fill_value=0)
    by_age = by_age.reindex([a for a in STI_AGE_ORDER if a in by_age.index])
    save("sti_registry_age", {
        "labels": by_age.index.tolist(), "x_title": f"Věková skupina ({last_year - 4}–{last_year})",
        "datasets": [ds(name, by_age[name].astype(int).tolist(), color, "bar")
                     for name, color in zip(STI_MAIN, ["blue", "orange"])],
    })
    print(f"  [sti] {by_year.index.min()}–{last_year}; {last_year}: "
          + ", ".join(f"{n} {int(by_year.loc[last_year, n])}" for n in by_year.columns))


# ── 19. Tuberkulóza — Registr tuberkulózy ────────────────────────────────────
def tbc_registry():
    if not TBC_FILE.exists():
        print("  [tbc] chybí data/uzis/uzis_tuberkuloza.csv — přeskakuji"); return
    df = pd.read_csv(TBC_FILE, encoding="utf-8-sig")
    # Rok incidence = první potvrzené datum onemocnění; před rokem 2000 jde o pár
    # případů dohlášených zpětně, registr jako celek začíná rokem 2000.
    df = df[df["rok_incidence"] >= 2000]
    last_year = int(df["rok_incidence"].max())

    by_year = df.groupby("rok_incidence")["pripady"].sum()
    population = _national_population()
    if not population.empty:
        rate = _per_100k(by_year, population)
        save("tbc_incidence", {
            "labels": [str(y) for y in rate.index], "x_title": "Rok incidence", "unit": "na 100 000 obyvatel",
            "datasets": [ds("Tuberkulóza (A15–A19)", rate.tolist(), "blue")],
        })
        window = df[df["rok_incidence"] > last_year - TBC_MAP_YEARS]
        regions, pop_year = _regional_incidence(window.groupby("kraj_kod")["pripady"].sum(),
                                                last_year, per_year=TBC_MAP_YEARS)
        save("tbc_map", {
            "year": last_year, "years_averaged": TBC_MAP_YEARS, "population_year": pop_year,
            "unit": "případů na 100 000 obyvatel ročně", "regions": regions, "labels": NUTS3_NAMES,
        })

    by_origin = df.groupby(["rok_incidence", "CZ"])["pripady"].sum().unstack(fill_value=0)
    save("tbc_origin", {
        "labels": [str(y) for y in by_origin.index], "x_title": "Rok incidence",
        "datasets": [ds("Narození v ČR", by_origin[1].astype(int).tolist(), "blue", "bar"),
                     ds("Narození v zahraničí", by_origin[0].astype(int).tolist(), "orange", "bar")],
    })

    by_age = df.groupby(["rok_incidence", "vek_nazev"])["pripady"].sum().unstack(fill_value=0)
    save("tbc_age", {
        "labels": [str(y) for y in by_age.index], "x_title": "Rok incidence",
        "datasets": [ds(age, by_age[age].astype(int).tolist(), color)
                     for age, color in zip(TBC_AGE_ORDER, ["teal", "blue", "orange"]) if age in by_age.columns],
    })
    abroad = by_origin[0].loc[last_year] / by_year.loc[last_year]
    print(f"  [tbc] 2000–{last_year}; {last_year}: {int(by_year.loc[last_year])} případů, "
          f"{abroad:.0%} narozených v zahraničí")


if __name__ == "__main__":
    print("Generuji Chart.js JSON data...")
    covid_cases_weekly()
    covid_hospitalization()
    covid_testing()
    covid_incidence()
    covid_summary()
    print("  --- Influenza ---")
    flu_season_overview()
    flu_weekly()
    flu_respiratory_all()
    print("  --- Regionální ---")
    flu_regional_overview()
    flu_regional_weekly()
    print("  --- Pozitivita (FluNet, ERVISS) ---")
    flu_positivity_seasons()
    flu_positivity_weekly()
    print("  --- COVID věk & očkování ---")
    covid_by_age()
    covid_by_vaccination()
    print("  --- ISIN infekční nemoci ---")
    isin_top_diseases()
    isin_regional_map()
    isin_regional_incidence()
    isin_monthly_trend()
    isin_age_groups()
    isin_disease_groups()
    print("  --- Registry ÚZIS mimo ISIN ---")
    sti_registry()
    tbc_registry()
    print("Hotovo.")
