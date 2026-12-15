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


```
sprint2/
├── README.md · requirements.txt · .env.example · Dockerfile · .dockerignore
├── src/
│   ├── config.py            paths, env, constants (timezone, silver schema)
│   ├── storage.py           MongoDB (Atlas) or JSONL fallback · Neon PostgreSQL or SQLite fallback
│   ├── schema_registry.py   era detection (era_a / era_b / era_c), adapters → uniform schema, SchemaDriftError
│   ├── bronze.py            file manifest (sha256), Open-Meteo fetch, weather_raw, run log
│   ├── silver.py            cleaning rules with counts, pandera gates, parquet partitions, weather tidy-up
│   ├── gold.py              marts (daily_rides, hourly_profile, station_day, weather_daily, ops.*) — delete-insert loads
│   ├── drift.py             schema drift · KPI continuity · PSI/KS distribution drift → ops.drift_report
│   ├── run_pipeline.py      the CLI the scheduler calls (exit 0 ok / 1 stopped)
│   ├── download_bixi.py     real data: discovers the season zips on bixi.com and downloads them
│   └── make_sample_data.py  INSTRUCTOR: seeded replica of the three formats + weather JSON + planted defects
├── sql/schema.sql           gold + ops DDL for Neon
├── tests/                   pytest (registry, cleaning rules, PSI, e2e on sample); ground_truth/ INSTRUCTOR ONLY
├── notebooks/
│   ├── 00_student_template.ipynb
│   └── 01_solution_pipeline_walkthrough.ipynb   INSTRUCTOR ONLY — executed end to end on the sample
├── docs/
│   ├── Sprint2_Brief_Mobilite_Montreal.docx · architecture.svg · deploy_guide.md
└── tools/                   build scripts for notebooks and brief (instructor)
```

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

## Data licences

BIXI Montréal open data — CC BY 4.0 (Ville de Montréal open-data portal). Open-Meteo — CC BY 4.0. Neither contains personal data.
