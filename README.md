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

```
├── README.md · requirements.txt · environment.yml · .env.example · .gitignore · Dockerfile · .dockerignore
├── src/
│   ├── config.py            paths, .env loading, constants (timezone, silver schema)
│   ├── storage.py           MongoDB Atlas or local JSONL · Neon or local SQLite · REQUIRE_REMOTE guard
│   ├── schema_registry.py   era detection (era_a / era_b / era_c), adapters → uniform schema, SchemaDriftError
│   ├── bronze.py            file manifest (sha256), Open-Meteo fetch, weather_raw, run log
│   ├── silver.py            cleaning rules with counts, pandera hard gates, warnings, parquet partitions, weather
│   ├── gold.py              marts, delete-insert by (season, month), ops tables
│   ├── mongo_to_pg.py       MongoDB weather_raw → gold.weather_hourly (inventory, flatten, upsert, provenance)
│   ├── drift.py             schema drift · KPI continuity · PSI/KS distribution drift → ops.drift_report
│   ├── run_pipeline.py      the CLI the schedulers call (exit 0 ok / 1 stopped)
│   ├── gcs_sync.py          Path B: pulls one season's bronze files from the GCS bucket at run time
│   └── download_bixi.py     real data: finds and downloads the season zips from bixi.com
├── sql/schema.sql           gold + ops DDL (matches every table the pipeline loads)
├── tests/test_pipeline.py   pytest: registry, cleaning rules, gates, idempotency, weather, PSI (offline)
├── notebooks/
│   ├── 00_student_template.ipynb
│   └── pipeline_walkthrough.ipynb   evidence for every layer, executed with outputs
└── docs/
    ├── architecture.svg / .png · design_decisions.md · LIMITATIONS.md · executive_summary.pdf
    ├── deploy_guide.md · deploy_evidence/   (scheduler configs, ok and failed logs per path, real-data logs)
    └── Sprint2_Roadmap_interactive.html
```

`data/` (bronze, silver, local fallbacks, logs) and `.env` are never committed.

## Quick start (students)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill MONGODB_URI (Atlas) and DATABASE_URL (Neon); leave empty to run fully local
unzip sprint2_sample_data.zip -d data/   # students: sample files → data/bronze/bixi + data/bronze/weather
# instructor only: python -m src.make_sample_data regenerates them (≈ 15 s)
python -m src.run_pipeline --sample --drift 2021 2023     # ≈ 80 s: bronze → silver → gold → drift
python -m src.run_pipeline --drift 2023 2024
pytest -q
jupyter lab notebooks/00_student_template.ipynb
```

Without credentials the pipeline uses `data/bronze/_mongo_fallback/*.jsonl` and `data/gold.db` (SQLite) — same
code, same tables. With Atlas + Neon it writes there. Create the Postgres schemas once: `psql "$DATABASE_URL" -f sql/schema.sql`
(or let pandas create the tables on first load; the DDL is the reference).

Real data (needs internet): `python -m src.download_bixi --seasons 2021 2023 2024` then
`python -m src.run_pipeline --season 2023` (fetches weather Apr–Nov, processes the 2023 files).

## Instructor notes

- The sample replicates the real formats exactly (column names, `Code` quirk in 2019, `emplacement_pk_*` in 2021,
  epoch-ms UTC in 2022+), so pipelines written against it run unchanged on the real downloads.
- Planted defects and drift, with counts: `tests/ground_truth/ground_truth_sprint2.json`. Do not distribute it,
  `src/make_sample_data.py`, or the solution notebook.
- Solution verified from a fresh copy: make_sample_data → run_pipeline → pytest (7 passed) → executed notebook, zero errors.
- Free tiers: Atlas M0 (512 MB) holds manifests, JSON and logs comfortably; rides never go to Mongo. Neon free tier holds the
  marts (~0.5 M rows for four sample seasons; real seasons add ~0.3 M `station_day` rows each).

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
