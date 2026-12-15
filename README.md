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
