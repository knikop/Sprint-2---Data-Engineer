# Mobilité Montréal — BIXI + weather pipeline


**420-977-VA · AI Development Project · Sprint 2 · Data Engineer**
Vanier College · LEA.EU Data Science & AI · Instructor: Steve Ataky, Ph.D.
Author: **Konstantinos Nikopoulos** · Submitted: Sun 20 Dec 2026 · Individual submission

A scheduled, idempotent batch pipeline for the City of Montréal's mobility platform. BIXI trip files (three
incompatible formats since 2014) and Open-Meteo hourly weather land in **bronze** (raw files + MongoDB Atlas), are mapped
to one schema and validated in **silver** (parquet), and are loaded as marts into **gold** (Neon PostgreSQL). Unknown
formats and failed quality gates stop the run with exit code 1; a drift report compares seasons. It runs on Google
Cloud twice: Compute Engine VM + cron, and Cloud Run Job + Cloud Scheduler.

![architecture](docs/architecture.png)


## Repository layout

Items marked *(git-ignored)* exist on the machine but are never committed.

```
Sprint-2---Data-Engineer/
├── .pytest_cache/                         pytest's cache (git-ignored)
├── data/                                  every data file (git-ignored)
│   ├── _real/                             real BIXI downloads parked while the sample was in use
│   ├── _sample_backup/                    the synthetic sample, set aside before the real-data run
│   ├── bronze/                            raw files: bixi/<season>/ CSVs, weather/ JSON, _mongo_fallback/ (local mode only)
│   ├── logs/                              run logs (cron.log on the VM)
│   └── silver/                            cleaned parquet: rides/season=YYYY/month=MM/, weather/
├── docs/
│   ├── deploy_evidence/                   proof of both GCP paths and of the real-data run
│   │   ├── README.md                      evidence checklist and Path A vs Path B comparison table
│   │   ├── pathA_crontab.txt
│   │   ├── pathA_ok.log
│   │   ├── pathA_failed.log
│   │   ├── pathA_idempotency.txt
│   │   ├── pathB_scheduler.yaml
│   │   ├── pathB_ok.log
│   │   ├── pathB_failed.log
│   │   ├── pathB_executions.txt
│   │   ├── pathB_idempotency.txt
│   │   ├── pathB_alert_policy.png
│   │   ├── pathB_incident.png
│   │   └── real_data/                     real_2021.log, real_2023_gate_failed.log, real_2023.log, real_2024.log, real_drift_*.log
│   ├── architecture.png                   architecture diagram (image)
│   ├── architecture.svg                   architecture diagram (source)
│   ├── deploy_guide.md                    step-by-step deployment of Path A and Path B, with troubleshooting
│   ├── design_decisions.md                five design decisions and the alternatives rejected
│   ├── executive_summary.md               one-page summary for the City (exported as executive_summary.pdf)
│   ├── LIMITATIONS.md                     what the marts cannot say, negative results, data to request
│   ├── Sprint2_Brief_Mobilite_Montreal.pdf    the course brief
│   └── Sprint2_Roadmap_interactive.html       the course roadmap
├── notebooks/
│   └── pipeline_walkthrough.ipynb         evidence for every layer, executed on the real data (section 9: real-data summary)
├── sql/
│   └── schema.sql                         gold + ops tables for Neon (safe to re-run)
├── src/
│   ├── __pycache__/                       compiled Python (git-ignored)
│   ├── bronze.py                          file manifest (sha256), Open-Meteo fetch, weather_raw, run log
│   ├── config.py                          paths, .env loading, constants (timezone, season months, silver columns)
│   ├── download_bixi.py                   downloads the real season zips from bixi.com into data/bronze/bixi/<season>/
│   ├── drift.py                           schema drift, KPI continuity, PSI/KS distribution drift → ops.drift_report
│   ├── gcs_sync.py                        pulls one season's bronze files from the GCS bucket at run time (GCP only)
│   ├── gold.py                            marts, delete-insert by (season, month), ops tables
│   ├── mongo_to_pg.py                     MongoDB weather_raw → gold.weather_hourly (flatten, upsert, provenance)
│   ├── run_pipeline.py                    the command the schedulers call (exit 0 ok / 1 stopped)
│   ├── schema_registry.py                 era detection (era_a / era_b / era_c), adapters → one schema, SchemaDriftError
│   ├── silver.py                          cleaning rules with counts, pandera hard gates, warnings, parquet, weather
│   └── storage.py                         MongoDB Atlas or local JSONL, Neon or local SQLite, REQUIRE_REMOTE guard
├── tests/
│   ├── __pycache__/                       compiled Python (git-ignored)
│   └── test_pipeline.py                   pytest: registry, cleaning rules, gates, idempotency, weather, PSI (offline)
├── tools/
│   └── make_sample_data.py                generates the synthetic stand-in sample (AI-generated)
├── .dockerignore                          keeps data/, notebooks/, docs/ and .env out of the Docker image
├── .env                                   connection strings (git-ignored, never committed)
├── .env.example                           template for .env
├── .gitignore
├── Dockerfile                             Path B container (python:3.12-slim)
├── environment.yml                        conda environment "mobilite"
├── README.md
└── requirements.txt                       pip dependencies (used by the VM and the Docker image)
```

`data/` (bronze, silver, local fallbacks, logs) and `.env` are never committed.


## Run it from a fresh clone

Tested on Windows 11 with Anaconda (PowerShell in VS Code), on Debian 12 (the VM) and in Cloud Run. On Windows, keep
the repository **outside OneDrive** (for example `C:\dev\`), or pause OneDrive syncing while the pipeline runs: it
locks and uploads the data files while they are written.

1. **Environment** (Anaconda Prompt or PowerShell, from the repository root):
   ```powershell
   conda env create -f environment.yml
   conda activate mobilite
   python -m ipykernel install --user --name mobilite --display-name "Python (mobilite)"
   ```
2. **Tests** (offline, no credentials needed): `python -m pytest -q tests` → 13 passed, 1 skipped
   (the skipped test needs the instructor's ground truth).
3. **Sample data.** There is **no sample zip** in the course space, so the sample is generated. The instructor's
   unzipped folders were not available to me, so `tools/make_sample_data.py` writes a **synthetic stand-in** with the
   same three BIXI formats and the 14 planted defects of the brief:
   ```powershell
   python tools/make_sample_data.py
   ```
   It prints `stand-in sample written` and creates 7 CSV files in `data/bronze/bixi/` (2019 = era_a with
   `Stations_2019.csv`, 2021 = era_b with `2021_stations.csv`, 2023 and 2024 = era_c) and 20 Open-Meteo JSON files in
   `data/bronze/weather/`. Check with `Get-ChildItem data\bronze -Recurse -File | Measure-Object` (27 files).
   All numbers on the sample are synthetic, not real BIXI ridership.
4. **Run the sample fully local first** (no `.env` yet: MongoDB → `data/bronze/_mongo_fallback/*.jsonl`,
   PostgreSQL → `data/gold.db`; same code, same tables):
   ```powershell
   python -m src.run_pipeline --sample --drift 2021 2023
   ```
5. **Connect Atlas and Neon.** Nothing appears in Atlas or Neon until the pipeline runs **with** a `.env`. Runs without
   it go to the local files of step 4.
   1. Copy `.env.example` to `.env`. Fill in `MONGODB_URI` (Atlas → Connect → Drivers, with your real cluster host:
      the template's `cluster0.xxxxx` placeholder fails with a DNS error) and `DATABASE_URL` (Neon → Connect), **without
      quotes**. Leave `GCS_BUCKET` **blank** on your laptop: it is only for the VM and Cloud Run.
   2. In Atlas → **Network Access**, allow your IP (or `0.0.0.0/0`, which the GCP paths need anyway).
   3. Create the tables once: Neon → **SQL Editor**, paste all of `sql/schema.sql`, **Run**. The tables are empty
      until step 5.5.
   4. Check that both stores are remote:
      ```powershell
      python -c "from src.storage import store_names; print(store_names())"
      # {'bronze': 'MongoDB Atlas', 'gold': 'Neon PostgreSQL'}
      ```
   5. Load the sample into Atlas and Neon, then refresh Neon's Tables view (gold.daily_rides, gold.station_day, …):
      ```powershell
      python -m src.run_pipeline --sample --drift 2021 2023
      python -m src.run_pipeline --drift 2023 2024
      ```
   Neon gives `postgresql://…`; `config.py` switches it to the `postgresql+psycopg://` driver that `requirements.txt`
   installs.
6. **Notebook:** open `notebooks/pipeline_walkthrough.ipynb` with the *Python (mobilite)* kernel and run it top to bottom (about
   20 minutes with the real data in place; `GCS_BUCKET` must be blank).
   After editing `.env` or any file in `src/`, use **Restart** on the kernel first: a running kernel keeps the old code.
7. **One month, as the schedulers run it:** `python -m src.run_pipeline --season 2024 --month 6`, then
   `echo $LASTEXITCODE` (PowerShell) or `echo $?` (bash): 0 = ok, 1 = stopped.
8. **Upload the bronze files to the GCS bucket** for the GCP paths: see
   [`docs/deploy_guide.md`](docs/deploy_guide.md), step 0.


### Real data (three seasons spanning 2022)

Set the sample aside first, or sample and real files mix without any error:

```powershell
New-Item -ItemType Directory data\_sample_backup -Force
Move-Item data\bronze\bixi, data\bronze\weather, data\silver data\_sample_backup\
```

In the Neon SQL Editor, clear the marts so they hold real data only:
`TRUNCATE gold.daily_rides, gold.hourly_profile, gold.station_day, gold.weather_daily, gold.weather_hourly, ops.drift_report;`

Download the seasons. Each lands in its own folder, `data/bronze/bixi/<season>/`; the pipeline matches the season on
the folder name, so file names such as `DonneesOuvertes (1).csv` are fine:

```powershell
python -m src.download_bixi --list
python -m src.download_bixi --seasons 2021 2023 2024
Get-ChildItem data\bronze\bixi -Recurse -Filter *.csv | Select-Object FullName, Length
```

Run one season at a time. Output goes straight to a UTF-8 log with the real exit code. In Windows PowerShell,
`Tee-Object` writes UTF-16 logs, and `cmd`'s `%errorlevel%` is read before the command runs, so use `/v:on` and
`!errorlevel!`:

```powershell
$env:PYTHONUTF8="1"; $env:PYTHONUNBUFFERED="1"
New-Item -ItemType Directory docs\deploy_evidence\real_data -Force
cmd /v:on /c "python -m src.run_pipeline --season 2021 > docs\deploy_evidence\real_data\real_2021.log 2>&1 & echo exit=!errorlevel! >> docs\deploy_evidence\real_data\real_2021.log"
```

Repeat with 2023 and 2024, then the drift reports:

```powershell
cmd /v:on /c "python -m src.run_pipeline --drift 2021 2023 > docs\deploy_evidence\real_data\real_drift_2021_2023.log 2>&1 & echo exit=!errorlevel! >> docs\deploy_evidence\real_data\real_drift_2021_2023.log"
cmd /v:on /c "python -m src.run_pipeline --drift 2023 2024 > docs\deploy_evidence\real_data\real_drift_2023_2024.log 2>&1 & echo exit=!errorlevel! >> docs\deploy_evidence\real_data\real_drift_2023_2024.log"
```

The terminal shows nothing while a season runs (7–27 minutes). Read a log with
`Get-Content docs\deploy_evidence\real_data\real_2021.log -Encoding UTF8`. `--season` fetches the weather for
April–November from Open-Meteo. Each file is streamed in chunks of 250 000 rows, so a 13 M-ride season fits in a
laptop's memory.


## Results

Real data: BIXI open data for 2021, 2023 and 2024, run on a laptop (Windows, 250 000-row chunks) into Atlas + Neon.
Logs: [`docs/deploy_evidence/real_data/`](docs/deploy_evidence/real_data/).

| | Sample (synthetic) | Real data |
|---|---|---|
| Seasons | 2019, 2021, 2023, 2024 | 2021, 2023, 2024 |
| Rides in → kept in silver | see notebook §3 | 2021: 5,566,351 → 5,481,219 · 2023: 11,790,840 → 11,523,690 · 2024: 13,275,326 → 13,028,484 (30.0 M rides kept) |
| Rows removed | 14 planted defects found and counted (§3) | 1.5 % (2021), 2.3 % (2023), 1.9 % (2024). Mostly trips under 1 min or over 2 h (84,516 · 263,265 · 245,610), plus rides with no start station (3,835 in 2023, 1,222 in 2024), DST fall-back hour (616 in 2021) and exact duplicates (50, 10). Per-rule counts: notebook §3 |
| Kept but repaired | | coordinates outside Montréal set to NULL (2021: 9,616 start / 9,926 end; 2023: 45,171 / 52,180); never-docked bikes kept with end station NULL (2023: 65,933; 2024: 72,443, about 0.55 %) |
| Real defect the sample did not have | | rides with a blank start station in the 2023 file stopped the run at the hard gate (`real_2023_gate_failed.log`); now dropped and counted as `missing_start_station_dropped` |
| Days with rides | | 221 (2021), 264 (2023, into December), 366 (2024, winter service) |
| Idempotency (same month twice) | identical counts (§4) | identical counts on both GCP paths (`pathA_/pathB_idempotency.txt`) and for June 2021 in the notebook (§4: 30 days, 791,214 rides) |
| Drift 2021 → 2023 | schema changed, member flag broken, station mix = artifact | same: era_b → era_c, `is_member` broken, station mix flagged artifact (code vs name keys); duration median 10.8 → 10.6 min, peak hour 17 h, both stable; rides/day 24,802 → 43,650 (growth) |
| Drift 2023 → 2024 | | same era; station mix moderate (PSI 0.14, 927 → 1,066 stations); duration 10.6 → 10.5 min, stable; rides/day flagged decline (43,650 → 35,597) but this is a season-length effect: April–November only, 49,059 → 51,906 rides/day (+5.8 %) and 11.43 M → 12.67 M rides (+10.8 %) |
| Run time (laptop) | seconds | 7.8 min (2021), 21.9 min (2023), 27.1 min (2024) |


## Design decisions

Five decisions, each with the alternative rejected: [`docs/design_decisions.md`](docs/design_decisions.md).
In short: rides in parquet, not MongoDB · delete-insert by (season, month), upsert only on `weather_hourly.ts` · stop on
an unknown header · normalised names as station keys from 2022, no fuzzy matching · `member_share` NULL from 2022.

**Bronze in Cloud Run.** The job's disk starts empty and `data/` is not in the image. `src/gcs_sync.py` downloads only
the requested season from `gs://<bucket>/bronze/` at the start of the run. Rejected: baking data into the image (large,
rebuilt for every new file) and mounting with gcsfuse (extra infrastructure, less explicit).


## Deployment

Commands: [`docs/deploy_guide.md`](docs/deploy_guide.md). Evidence: [`docs/deploy_evidence/`](docs/deploy_evidence/).
Both servers set `REQUIRE_REMOTE=1`, so an unreachable Atlas or Neon fails the run instead of writing to a local fallback.

| | Path A (VM + cron) | Path B (Cloud Run Job + Scheduler) |
|---|---|---|
| Steps done by hand | 9: enable Compute API, create VM, SSH, install packages, `git clone` with a GitHub token, venv + `pip install`, write `.env`, grant the VM bucket read access, `crontab -e` | 9: enable APIs, 2 secrets, secret access for the service account, Cloud Build roles for the service account (the first deploy failed without them), deploy, `run.invoker`, Cloud Scheduler job, alert policy |
| Time to redeploy after a code change | SSH, `git pull`, `pip install` if requirements changed: about 1–2 min (not timed) | `gcloud run jobs deploy --source .`: 2 min 56 s (measured with `time`) |
| Run time, one month (2024-06 sample) | 12.0 s | 11.0–11.6 s |
| What runs when idle, and the cost | the whole VM, billed per hour while it is on (e2-medium ≈ 25–27 USD/month if left running; stopped after the tests) | nothing; billed per execution of about 11 s |
| Where the secrets live | `.env` on the VM disk | Secret Manager, injected as environment variables at run time, not in the image |
| How you learn a run failed | only by reading `data/logs/cron.log` (`exit=1`) | the execution shows ✗ in the console, and the alert policy emailed within minutes (`pathB_incident.png`) |
| Retries | none: cron waits for next month | `--max-retries=1`: the failed task ran twice, both stopped at the gate |
| What breaks if the host's Python changes | the venv (an OS upgrade can break it) | nothing: the image pins `python:3.12-slim` |
| My choice for the City, and why | | **Path B.** It costs nothing between monthly runs, keeps the connection strings out of any disk, tells someone when a run fails, and is rebuilt from the repo in under 3 minutes. Path A is simpler to debug by hand, but a forgotten VM costs money every hour and a failed run goes unnoticed. |


## Quality gates and warnings

**Stop** = the run ends with exit code 1 and nothing from that file reaches gold. **Warning** = the run continues, and
the message is stored in `ops.dq_results` and the run log.

| Check | Where | Type | Action |
|---|---|---|---|
| Header matches no registered era | `bronze.py`, `schema_registry.py` | stop | `SchemaDriftError`, `PIPELINE STOPPED: … matches no registered era`, file kept as `UNKNOWN` in the manifest |
| Rides after cleaning: `ride_id`, `start_ts`, start station not null; season 2014–2035; month 1–12; duration 60–7 200 s; coordinates inside Montréal (lat 45.3–45.8, lon −74.1…−73.3); `is_member` ∈ {0, 1} | `silver.py` (pandera `RideSchema`) | stop | `QualityGateError`, `gate_failed` row in `dq_results`, partial parquet of that file deleted |
| Weather: one row per hour; temperature −45…45 °C; precipitation, rain, snow ≥ 0; wind 0–200 km/h; humidity 0–100 % | `silver.py` (pandera `WeatherSchema`) | stop | exit 1 with the pandera error |
| No rides files found for the season | `run_pipeline.py` | stop | exit 1, `no rides files found` |
| Atlas or Neon unreachable while `REQUIRE_REMOTE=1` | `storage.py` | stop | exit 1, never falls back to local files on a server |
| Duplicate share > 5 % of a file | `silver.py` | warning | duplicates removed and counted |
| Missing end station > 2 % of a file | `silver.py` | warning | rides kept, end station NULL |
| Missing start station > 1 % of a file | `silver.py` | warning | rides dropped and counted (`missing_start_station_dropped`) |
| Days without rides between the first and last day of a file | `silver.py` | warning | the days are listed, never filled with 0 (example: 2024-07-10 to 2024-07-12 in the sample) |

Repairs that are always counted, with no warning: unparseable start times, end before start, duration out of range,
swapped latitude/longitude, coordinates outside Montréal (set to NULL), weather re-fetch overlap and DST hours.


## Personal data and Law 25

**Neither source contains personal data.** BIXI's open data has no user, card or member identifier, only times,
stations and (until 2021) a member yes/no flag; Open-Meteo weather has none. If rides carried a user id, I would:
pseudonymise it with a salted hash in bronze (salt in Secret Manager), keep it out of silver and gold, restrict bronze
access to the pipeline's service account, set a retention period, and run a privacy impact assessment (EFVP) before
any use, as Law 25 requires. Credentials are kept in `.env` (git-ignored) and Secret Manager, never in code, images,
notebooks or screenshots.


## Data licences

- BIXI Montréal open data — CC BY 4.0, via the Ville de Montréal open-data portal.
- Open-Meteo historical weather API — CC BY 4.0 (open-meteo.com).


## Use of AI tools

I used Claude (Anthropic) as a coding and writing assistant. Every AI-assisted code block is marked
`# AI-assisted (Claude) — reviewed and adapted by Konstantinos Nikopoulos`, and AI-assited text is marked *(AI-assisted, review and edited...)*.
AI help covered: the fixes to the starter code (driver URL, `REQUIRE_REMOTE` guard, `UNKNOWN` re-detection,
`QualityGateError` wrapping, ops-table projection, missing end-station keys, one-month loads, chunked silver writes, dropping rides with no start station,
season detection in `download_bixi.py`), `src/mongo_to_pg.py`, `src/gcs_sync.py`, the synthetic sample generator
`tools/make_sample_data.py`, the new tests, the notebook scaffolding, the architecture diagram draft, step-by-step help with
the GCP deployment and its errors, and sections of the deployment guide, design decisions, limitations and
executive summary. I ran every cell and command, checked the numbers against the outputs, and can explain each line of code.
