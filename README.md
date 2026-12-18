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

Items marked *(git-ignored)* exist on your machine but are never committed.

```
Sprint-2---Data-Engineer/
├── .pytest_cache/                         pytest's cache (git-ignored)
├── app/                                   TODO: describe what this folder holds, or delete it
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
│   └── pipeline_walkthrough.ipynb         evidence for every layer (sections 1–8 on the sample, 9 on real data)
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
├── .env                                   your connection strings (git-ignored, never committed)
├── .env.example                           template for .env
├── .gitignore
├── Dockerfile                             Path B container (python:3.12-slim)
├── environment.yml                        conda environment "mobilite"
├── README.md
└── requirements.txt                       pip dependencies (used by the VM and the Docker image)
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
