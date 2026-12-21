# Changelog

Releases are git tags `vMAJOR.MINOR.PATCH`. The portal pins one of them as its submodule; see
[docs/deployment.md](docs/deployment.md). Changes that break the
[contract with the portal](README.md#contract-with-the-portal) are marked **Breaking**.

## Unreleased

Nothing yet.

## v0.6.0 — 2026-12-22

Outbreaks of animal diseases for a new portal panel, and a fingerprint of the facts behind every
data comment so the portal can show texts written by a language model. No breaking change: new
files and new fields only; the template comments read differently.

- **Added: outbreaks of animal diseases** (no issue) — a new chart `outbreak_map.json` for the
  portal's "Animal diseases" panel: one record per outbreak of avian influenza (since 2020) or
  Newcastle disease (with a place, since 2025), placed at the centroid of its municipality.
  Scrapers `svs_outbreaks.py` (State Veterinary Administration tables) and `eu_adis.py` (EU ADIS
  weekly and annual reports), generator `compute_outbreaks.py`, municipality centroids in
  `curated/obce_cz.csv` (Eurostat GISCO LAU 2021). ADIS is read for counts only — it publishes
  no coordinates and does not pair outbreak references with districts — and serves as a check
  that the SVA tables are neither incomplete nor stale. The SVA states no licence, so the chart
  carries "the terms of the source apply"; ADIS is CC BY 4.0.
- **Added: fingerprint of the facts behind a comment** (no issue) — every comment block in the
  chart files (`facts`) carries `facts.sha`: the first 16 hex characters of SHA-256 over the
  canonical JSON of its values, facts and required facts (not the template text). The portal shows
  a comment written by a language model only while the chart file still has exactly those facts,
  and its job calls the model only for fingerprints it has not seen.
- **Changed: template comments** (no issue) — weeks read as a date with the week number in
  brackets ("2.–8. listopadu (KT 45/26)") instead of "KT 45/26" alone, which readers did not
  understand. The templates of the respiratory overview, influenza types, holiday weeks and
  genomics state each required caveat in full (the shortened versions were misleading in blind
  review, December 2026); the overview comment may have up to 95 words. `methodology_changes.yaml`
  has reader texts `pro_ctenare` / `pro_ctenare_en` for every record, without internal
  measurements or code references; chart caveats carry them as `public` (cs/en) and, where a
  record applies only to some diseases or regions, `scope`.

## v0.5.0 — 2026-12-20

Daily e-surveillance, weekly infectious-disease data, Signals by week, the date of the last source
check, the pathogen registry, WHO/ECDC influenza sources with MEM thresholds, and the scraper
fixes for the current SZÚ PDFs (PPDB-96). No breaking change: new files and new fields only.

- **Fixed: duplicated rows in the ECDC ERVISS release** (no issue) — ECDC's release of
  18 December 2026 lists every row twice, and weeks revised since the previous release appear once
  with the old and once with the new value. The ERVISS scraper drops exact copies and keeps the
  value not found in the previous release; when that cannot decide, it fails instead of guessing.
  The snapshot mirror repairs the stored snapshots, and `compute_mem.py` stops with a clear message
  if a week still appears twice.
- **Fixes after a review of the dev portal** (no issue) — the e-surveillance scraper reads the
  ÚZIS headers changed on 2 December 2026 (the disease appended to some column names, the column
  "Souhrnná týdenní změna" dropped); it had failed daily since 27 November. The weekly COVID-19
  case and hospital charts end with the last complete ISO week, like `covid_testing`. `flu_mem`
  names RespiCast among its sources. A working Nextstrain licence link and Czech grammar in the
  AMR note.
- **Daily e-surveillance of respiratory infections** (no issue) — a new scraper,
  `uzis_esurveillance.py`, reads the daily ÚZIS report (NZIP 2860): cases of influenza,
  COVID-19, RSV and ARI/ILI reported by physicians, hospitalisations with the type of care,
  deaths during a hospital stay, vaccine doses and laboratory confirmations, by day since
  26 May 2025, by region and by age group. `compute_esurv.py` builds fifteen new files
  `esurv_*.json` for a new dashboard: 7-day sums of cases and admissions, patients in hospital
  by day, rates by age, regional maps, vaccination, and a summary with facts and comments.
  The figures are automated reports, not sentinel rates, and are never set against the MEM
  thresholds; the registry of methodology changes carries the note
  `esurv-hlaseni-lekaru-a-nemocnic`. The source states no licence, only a citation, so the
  charts go out under "the terms of the source apply". `load_to_db.py` loads the series into
  `observation` (new metrics `hospitalized`, `icu_admissions`, `vaccine_doses`) and keeps the
  newest and the Monday snapshots. New machine unit `per_100` and metric `vaccine_doses` in
  `charts.yaml`. The pathogen registry links influenza, SARS-CoV-2 and RSV to the new page. The
  scraper is a side source and `compute_esurv.py` a `||`-guarded step in `CMD`: their failure
  does not stop the refresh.
  **One existing file gains a tile:** `resp_overview.json` carries a new tile `hosp` — new
  hospital admissions with an acute respiratory infection per complete ISO week — with the unit
  `admissions`, an optional sentence in the comment and `uzis-esurveillance` among its sources.
  The `covid` tile and the new one carry `holiday` / `prev_holiday` like the ILI tiles, so a
  week-on-week change next to a holiday week is not shown.
  The portal must know the unit before this lands (pathogensportal branch of the same name);
  an older `pp-resp.js` would label the number "per 100,000". Without the downloaded source the
  tile is simply absent.
- **Date of the last source check** (no issue) — a new last step of the container command,
  `last_checked.py`, writes `last_checked.json`: for every chart file, the day (UTC) on which all
  of its sources were last asked successfully and the chart was rebuilt from that download or
  found unchanged. The portal shows it next to the date of the data, which still moves only when
  the data do — a page with annual data no longer looks abandoned between releases.
  `run_all.py` records which sources a run really checked (the jobs now name their source ids);
  a scraper that failed, or returned its files from disk without asking the source
  (`download.source_checked = False`: the weekly ÚZIS summary within one week, the frozen ECDC
  archive, ČSÚ without the age file), does not advance the date, and neither does a chart whose
  generator did not finish. The file holds days only, so it changes at most once a day per chart
  although the pipeline runs every hour. New output file and a new `||`-guarded step in `CMD`;
  no existing file changes.
- **Signals up to the last complete month for 11 diagnoses** (no issue) —
  `detect_anomalies.py --zdroj tydenni` runs the detector on the weekly ÚZIS summary and writes a
  new file, `anomaly_signals_weekly.json`; `anomaly_signals.json` is unchanged. The monthly series
  are built from the weeks by `weekly_months.py` (a week across two months is split by working
  days, in whole cases) and the whole history comes from the weekly source, from 2022. Diagnoses are grouped by what EWS did to them (reports moved: scored on the total;
  new channel: not scored; uncertain: the EWS verdict), and epidemic months leave the baseline.
  Besides `signals` the file carries `national` (every diagnosis with its group, status and last
  12 months against the usual range) and `input`. The container runs it after the main detection; it is a side output and
  its failure does not stop the refresh. `uzis_isin_weekly.py` now keeps a year that the source
  no longer carries from the previous download, so that the history of the signals does not
  lose 2022 in 2027; the weekly overview block still shows five years. Method, measurements and limits:
  [docs/analytics/anomaly-detection.md](docs/analytics/anomaly-detection.md#the-weekly-source-eleven-diagnoses-up-to-the-last-complete-month).
- **Weekly infectious-disease data and overview blocks** (no issue) — a new scraper,
  `uzis_isin_weekly.py`, reads the weekly ÚZIS data summary NR-27-04 (11 diagnoses by ISO week up
  to the previous week, with the records created from EWS reports counted separately), and
  `compute_isin.py` builds `isin_weekly.json` and `isin_overview.json` for the overview
  dashboard: weekly counts of the running year, the ten most frequent diagnoses of every year
  with their EWS share, age groups per 100,000 and the sentence for the regional map. A
  diagnosis with more than 10% of records from EWS is not compared with previous years; the
  text carries a warning instead. `csu_population.py` also downloads population by single year
  of age (`population_age.csv`). The weekly summary states no licence, only a citation, so
  `isin_weekly` goes out under "the terms of the source apply". The scraper is a side source:
  its failure does not stop the refresh.
- **Pathogen registry** (no issue) — `curated/pathogens.yaml` lists the 48 pathogens the portal
  covers: Czech and English names, the NCBI Taxonomy number (the same one ENA at EMBL-EBI uses),
  Wikidata and MeSH identifiers, the ICD-10 codes of the disease, and the dashboards that show it.
  `load_pathogens.py` loads it into PostgreSQL: the existing `pathogens` table gains columns
  (`ADD COLUMN IF NOT EXISTS`, so a running database is extended in place) and there are new
  tables for identifiers, a glossary, ICD-10 codes and dashboards, with three views
  (`pathogen_overview`, `pathogen_glossary`, `pathogen_ids`). A code is either exclusive to a
  pathogen or shared with others, and a shared code is never attributed to one pathogen. For
  every dashboard the loader reads how far its data reach and when its chart was last written, so
  the database can say when the data about a pathogen last moved. `load_to_db.py` loads the
  registry too. `verify_pathogens.py` compares the registry with ENA, Wikidata and NLM; it needs
  the network and is run by hand. The container command and the generated JSON are unchanged.
  [docs/pathogen-registry.md](docs/pathogen-registry.md).
- **Thematic disease groups** (no issue) — `compute_isin.py` also builds `isin_groups.json` for the
  group pages: yearly counts of every diagnosis with the EWS part, age groups per 100,000 and, for
  "other", the ten largest diagnoses of every year. **Changed grouping:** whooping cough,
  infectious mononucleosis and the other viral rash infections moved from "other" to
  `childhood_airborne`, tularaemia from `rare_severe` to `vector_animal`. The series of
  `isin_group_childhood_airborne`, `isin_group_vector_animal`, `isin_group_rare_severe` and the
  total of `isin_group_other` change accordingly.
- **Fixed: a corrected SZÚ regional PDF stopped the whole refresh** (no issue) — on 16 November
  2026 SZÚ published the corrected table of week 45 under the file name of week 46. The scraper
  reads the week from the table, so every region appeared twice in that week,
  `flu_regional_weekly` raised a `TypeError` and the container chain stopped before any chart
  was written. Now the later PDF replaces the earlier one for the same week
  (`szu_weekly.merge_kraje`), a PDF whose name and table disagree is downloaded again on every
  run instead of being served from the cache, and `generate_json.py` drops a doubled
  region-week when it reads the CSV — which also keeps `flu_regional_overview` from counting
  such a week twice.
- **Respiratory blocks** (no issue) — `compute_resp.py` builds `resp_overview.json`,
  `resp_age.json` and `flu_types.json`: the week at a glance, ILI/ARI by age against the range of
  previous seasons, and influenza detections by type and subtype. Each block carries facts and a
  comment composed from them (`facts.py`), so the text can later be written by a language model
  without touching the page. National holiday weeks come from `curated/holidays_cz_weekly.csv`.
- **Genomic data from Czechia** (no issue) — three new scrapers and `compute_genomics.py` build
  `genomics_overview.json`, `genomics_lineages.json` and `genomics_amr.json`: what is publicly
  held in ENA from Czech specimens, how many Czech strains are in the public Nextstrain trees,
  and which resistance genes NCBI's AMRFinderPlus found in Czech bacterial isolates. The
  pathogen and tree lists are in `curated/genomics_taxa.yaml` and `curated/genomics_trees.yaml`.
  Record counts are never presented as illness counts and resistance-gene counts are never turned
  into percentages — the isolates are not a random sample; tests enforce both.
  The three sources are side jobs in `run_all.py`: an outage of ENA, Nextstrain or NCBI does not
  return exit 1 and so cannot stop the refresh of the other charts. `compute_genomics.py` then
  leaves the JSON untouched (same `fetched_at`), so the page keeps its true update date.
- **MIT licence** (no issue) — `LICENSE` for the code, same text as in the portal repository;
  README states that data keep the terms of their sources.
- **WHO FluNet / FluID and ECDC ERVISS scrapers** (PPDB-60) — weekly influenza laboratory
  detections with the number of specimens tested, and ILI/ARI rates; loaders and tests.
- **Seasonal influenza thresholds** (PPDB-61) — Moving Epidemic Method on ILI and ARI, golden tests
  against the R package `mem`; seasons without an epidemic are excluded from the data; δ fixed at
  2.8. New output `flu_mem.json`, and `compute_mem.py` added to the container command.
- **RespiCast forecast** (PPDB-62) — scraper of the ECDC hub forecasts for Czechia, probability of
  exceeding the epidemic threshold from the quantiles, evaluation against the hub's baseline model
  (WIS, coverage).
- **Growth / decline trend** (PPDB-63) — CDC-style trend category with a back-test.
- **EWS reporting channel** (PPDB-64) — anomaly signals distinguish robust from undecidable ones
  when part of the cases arrived through the new channel.
- **STI and tuberculosis registries** (PPDB-65) — scraper, loader and nine charts for the ÚZIS
  registries RPN and RTBC; these diseases are not in ISIN.
- **Source metadata** (PPDB-67) — `source_metadata.py`, `sources.yaml`, `charts.yaml`: freshness,
  licence and periodicity are fetched from the publishers (CSVW, NKOD, HTTP headers, GitHub)
  instead of being copied by hand. Every chart carries a `meta` block with metric, unit, period,
  source and caveats.
- **Documentation** (PPDB-69) — README rewritten in English, `docs/` added, three flowcharts,
  YAML comments translated.
- **Positivity charts** (PPDB-71) — `flu_positivity_seasons.json` (WHO FluNet: influenza
  positivity by week of the season, seasons since 2021/22) and `flu_positivity_weekly.json`
  (ECDC ERVISS: weekly positivity of influenza, RSV and SARS-CoV-2). Two downloaded files that
  no chart read are now used. Five reporting caveats added to `methodology_changes.yaml`.

- **English labels in the generated JSON** (PPDB-77) — every chart gets optional `labels_en`,
  `datasets[].label_en`, `x_title_en`, `unit_en`, `x_unit_en`; anomaly signals `diagnoza_nazev_en`
  and `kraj_nazev_en`; `flu_mem.json` and `flu_nowcast.json` English labels and notes. Translations
  in `curated/labels_en.yaml`, keyed by ICD-10 and NUTS3 codes (WHO ICD-10 2019 titles), with a
  test that fails when a diagnosis or region in the data has no English name. The English site
  previously showed the 114 ISIN diagnosis names, age groups and region names in Czech. Not
  breaking: only new fields; the Czech ones are unchanged.

- **Titles, ISO dates and ICD-10 codes in the chart metadata** (no issue) — every chart's `meta`
  block carries a `title` in Czech and English (`curated/chart_titles.yaml`); `meta.period` gets
  `start_date` and `end_date` as ISO dates next to the axis labels it already repeated
  (`KT 40/26` could not be read as a date); the series of the ISIN disease charts carry the ICD-10
  code in `datasets[].code`, with `meta.series_code_system` naming the code list. The code was in
  the input all along and was dropped when the charts grouped by the Czech name. `meta.licence`
  states what the chart itself may be reused under: CC BY 4.0 when every source of the chart
  allows open reuse (`licence.open` in `sources.yaml` — ÚZIS, the Ministry of Health, CZSO),
  otherwise "the terms of the source apply" with the deciding sources named (SZÚ, WHO, ECDC).
  Not breaking: only new fields.

### Fixed

- **Grain of three charts in `charts.yaml`** (no issue) — `flu_season_overview` and
  `flu_respiratory_all` were declared weekly although their axis is one point per season (new
  grain `season`); `tbc_age` was declared as an age axis although its axis is years, so it had no
  `period`.

- **Frozen ECDC COVID-19 source no longer blocks the pipeline** (PPDB-73) — `ecdc_covid.py`
  skips the download when `ecdc_covid_cz.csv` already exists. The dataset has been frozen since
  October 2022 and no chart reads it; from 30 September 2026 the ECDC server reset every
  connection, `run_all.py` exited with 1 and the dev server stopped refreshing the portal data.

- **COVID-19 test positivity** (PPDB-71) — `covid_testing.json` divided all positive cases,
  most of them from antigen tests, by the number of PCR tests only. The result was too high
  throughout and, after PCR testing dropped to tens a week in August 2026, went above 100 %
  (the chart clipped it). Positivity is now computed separately for PCR and antigen tests, each
  with its own denominator, with no percentage below 30 tests and without the unfinished last
  week.
- **SZÚ three-season PDF** (PPDB-74) — from week 40/2026 SZÚ prints three seasons side by side;
  both SZÚ scrapers failed on it and stopped the whole pipeline (no data refresh from 6 October).
  The matrix parser now handles two or three tables and validates each one against its own
  cumulative column. Season totals of the running season are summed from that matrix instead of
  `extract_table`, which also fixes 2025/26: H3N2, B and RSV had been merged into one garbled row.
- **SZÚ PDF with a summary block** (no issue) — from week 41/2026 SZÚ adds an "influenza A, B,
  A+B" summary with its own week row above the matrix, marks the tables with the season
  (`2024/2025`) instead of the year, and puts the cumulative column right after week 39. Both SZÚ
  scrapers failed again (lab data stuck at week 39). The parser now takes the week row that has the
  year marks above it, accepts season marks, and finds the cumulative column by its header.
- **Nowcast of weekly lab detections, shadow mode** (PPDB-75) — estimate of the final number of
  influenza A, influenza B and RSV detections for the last two weeks, which laboratories are still
  reporting (chain-ladder on ERVISS snapshots, negative binomial uncertainty). New scraper
  `ecdc_erviss_snapshots.py` (optional job), `nowcast.py`, `compute_nowcast.py` and output
  `flu_nowcast.json` with `"display": false` — the portal does not show it yet. Every estimate is
  logged and scored against the completed number; the decision to show it follows after 8–10
  in-season weeks. `compute_nowcast.py` is added to the container command behind `||`, so its
  failure does not stop the data refresh. Not breaking: one new output file, nothing changed.
- **Licences and citations checked against the publishers** (no issue, 2026-10-25) — `sources.yaml`
  now states what each publisher's own page says: ÚZIS ISIN/RPN/RTBC CC BY 4.0 with the NZIP
  citation, SZÚ CC BY-NC-ND 4.0 from the site footer, WHO Terms and Conditions for data, ECDC
  third-party data notice with its attribution sentence (ERVISS, COVID-19), ČSÚ CC BY 4.0 with the
  derived-data rule, MZČR terms from NKOD, RespiCast citation from the README. New optional keys
  `licence.note`, `licence.verified` and `citation`; charts carry `meta.sources[].citation`. README
  and docs no longer say the SZÚ seasons 2022/23–2024/25 are offline, and no longer say FluNet
  equals SZÚ for 2022/23–2023/24. Not breaking: one new optional field.

## v0.4.0 — 2026-09-06

Detection v3 (π, FDR, registry, reproducibility); Ebola out of the pipeline.

- **Breaking: the Ebola part was removed** (PPDB-53). `process_ebola.py`, `gdrive_ebola.py` and the
  variable `CONTENT_DIR` are gone. The pipeline no longer writes any Hugo pages; Ebola content and
  charts are delivered to the portal as pull requests by an AI agent. The portal tolerates this
  without a change — its pipeline step copies pages only when there are any.
- **Anomaly detection v3** (PPDB-54) — `--as-of` for reproducible runs on an archived snapshot,
  π by parametric bootstrap, Bayesian FDR, the registry of methodology changes applied to
  baselines, a `provenance` block in the output.
- Registry of methodology changes (`methodology_changes.yaml`) and the declared holdout
  (`docs/HOLDOUT.md`).
- Tests of the GLM core against `statsmodels` and a golden test of the scoring.
- Issue-number detection in the PR notification workflows fixed to match `PROJECT_PREFIX`.

## v0.3.0 — 2026-09-03

Anomaly detection, weekly SZÚ data, COVID-19 from open data.

- **Anomaly detection** (PPDB-44) — an early-warning system on ISIN (Farrington/Noufaily),
  validated by a back-test and a simulation study; its output drives the Signals page. The full
  Noufaily model is the default; symmetric re-weighting; an option to leave the COVID years out of
  the baseline.
- **Weekly SZÚ scraper** (`szu_weekly.py`, PPDB-46) — the virus × week matrix from one PDF plus the
  regional reports. It revived the weekly and regional influenza charts and gave the database
  weekly granularity.
- **COVID-19 demographics from MZČR open data** (PPDB-46) — the datasets `osoby`, `umrti` and
  `ockovani-*` replace the non-reproducible `covid.db`. Totals match the summary tiles to the
  unit, and the share of records with a missing age dropped from 12.9 % to 0.5 %. `sqlite3`
  removed from the image.
- **Curated seasons** `curated/szu/` — three closed seasons without an online source.
- The former `flu_weekly` chart, which always drew a single point, was removed and later replaced
  by the real weekly series.
- Provenance notes on the generated Ebola charts; an Ebola card with its own pictogram.

## v0.2.0 — 2026-09-02

Data layer, denominators, fixes of scrapers and charts.

### Data layer (new)

- **Snapshot archive** — every download is stored as a dated gzip with a manifest and sha256
  de-duplication, so it can be shown later which data a published chart was built from.
- **PostgreSQL as the normalised layer** — tables `observation` and `population`, one schema for
  all sources, `snapshot_date` in the unique key for the reporting triangle.
- **The loader ensures the schema itself** by applying `db/init.sql`, so it also works against a
  database that has already run once (PPDB-37).
- **Fix: data duplicated on repeated runs** — the unique key contains columns that are `NULL` for
  some sources; with PostgreSQL's default behaviour the key never matched. Solved with
  `UNIQUE NULLS NOT DISTINCT` (PPDB-37).
- **`generate_json.py` reads from the database** and falls back to CSV when it is unavailable.

### New sources and extensions

- **ČSÚ population** — a new scraper for population by region, which allows **incidence per
  100,000 inhabitants** instead of bare counts.
- **SZÚ: automatic download of the running season** next to the historical PDFs, and missing
  seasons filled in retrospectively.
- **ISIN: disease groups** (PPDB-28) — instead of a ranking of the ten most frequent diseases,
  diagnoses are sorted into thematic groups.

### Scraper fixes

- Wrong season assignment for SZÚ (the season boundary is week 40) and swapped year and week in
  the sort key.
- Data lost from PDF cells containing several viruses at once — only the first value was taken.
- Rate limiting when downloading from Google Drive — reworked to a manifest of identifiers.
- A tool missing from the Docker image, which made part of the charts silently not generate.

### Charts and pages

- **COVID-19 age cohorts** (PPDB-35): records without a birth year used to merge into one
  meaningless cohort. They are now left out of the chart, but their number and share are stated.
- **Ebola outbreak trajectories** (PPDB-39): the current outbreak is computed from its own time
  series, the X axis is numeric and the Y axis logarithmic.
- The Ebola value table is generated statically; the summary tiles are computed from the same
  series as the charts (PPDB-33).

### Environment

- Workflow that triggers the data pipeline on the dev server (PPDB-26).
- A unified contract of the variables `DATA_DIR` / `OUTPUT_DIR` / `CONTENT_DIR` with the portal.

## v0.1.0 — 2026-08-31

The first version that could be plugged into the portal.

- Pipeline scripts moved here from the portal repository; GitHub Actions for issue, branch and PR
  automation and the test CI.
- `Dockerfile` for the `datascrapper` image (PPDB-9) and a single `requirements.txt` (PPDB-7).
- `db/init.sql` — the PostgreSQL schema (PPDB-10).
- **Breaking at the time:** `DATA_IN` / `DATA_OUT` renamed to `DATA_DIR` / `OUTPUT_DIR` (PPDB-22).
- The Ebola pipeline wired into the container (PPDB-24).
- Scraper fixes: SZÚ automation, Ebola de-duplication, `run_all.py` exit code.
