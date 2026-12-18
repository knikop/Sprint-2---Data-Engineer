# Design decisions

*Sprint 2 part of the Design & Architecture report. AI-assisted with Claude, then edited by Konstantinos Nikopoulos*

Diagram: [`architecture.svg`](architecture.svg) (PNG export: [`architecture.png`](architecture.png)).

Each decision names the option chosen, the alternative rejected, and the evidence.

## 1. Rides in parquet (silver) and marts in PostgreSQL, not rides in MongoDB

**Chosen.** MongoDB holds only what is document-shaped or small: file manifests, raw API JSON, run logs, quality
results, drift reports. Rides go to parquet partitioned by `season/month`; aggregated marts go to Neon.

**Rejected.** One document per ride in MongoDB.

**Why.** Rides are flat, uniform and high-volume (about 10 million rows per real season). Columnar parquet scans one
column without reading the others, compresses well, and costs nothing to store. The Atlas free tier (M0) is capped at
512 MB, which one real season would exceed. The Open-Meteo responses, by contrast, are nested JSON whose shape we do
not control, so they belong in a document store, kept as received.

**Evidence.** Notebook §1 (manifest and `weather_raw` in Atlas), §3 (parquet partition listing).

## 2. Delete-insert by (season, month) for the marts; upsert only where a natural key exists

**Chosen.** Every load deletes the partition it is about to write, then inserts it, in one transaction per table.
`gold.weather_hourly` uses `INSERT … ON CONFLICT (ts) DO UPDATE`, because one hour is a natural key.

**Rejected.** Append-only loads, or a row-level upsert for every mart.

**Why.** Append doubles the month on every re-run. Marts are recomputed aggregates: if a new cleaning rule drops rows,
a partition rewrite removes the stale rows, while an upsert would leave them in place. A re-run of any month is
therefore safe, which is what a scheduler with retries needs.

**Evidence.** Notebook §4: counts for 2023-06 identical before and after a second run; `weather_hourly` count equal to
its distinct `ts` count after a second load; two `ok` runs in `pipeline_runs`.

## 3. Stop the run on an unknown header

**Chosen.** A header that matches no registered era raises `SchemaDriftError`: the run writes nothing and exits 1.
The file is recorded in the manifest as `UNKNOWN` and is detected again on the next run, once an engineer has
registered the new era.

**Rejected.** Skip the file and continue, or guess the mapping from similar column names.

**Why.** Skipping quietly loses a month, which then looks like a drop in ridership. Guessing produces numbers that look
plausible and are wrong (the 2022 break changed time zone, units and keys at once). A stopped run costs one alert;
a wrong mart costs every report built on it.

**Evidence.** Notebook §2 (`PIPELINE STOPPED … exit code: 1`), Path A and Path B failed-run logs.

## 4. Normalised station name as the station key from 2022; no fuzzy matching to the old codes

**Chosen.** Before 2022 the key is `code:<station code>`; from 2022 it is `name:<normalised name>` (lower case, accents
removed, spaces collapsed, `St-`/`Ste-` expanded).

**Rejected.** Fuzzy-matching 2022+ names to pre-2022 codes.

**Why.** Without official ids the matches cannot be verified, and a wrong merge silently corrupts a station's history.
The cost is honest and visible: station-level series break at 2022 (see LIMITATIONS.md), and the drift report flags
the station-mix comparison across the break as an artifact.

**Evidence.** `station_name_variants_merged` in the cleaning log; `start_station_mix` flagged `artifact` for 2021 → 2023.

## 5. `member_share` is NULL from 2022, never 0 and never imputed

**Chosen.** The era_c adapter sets `is_member` to NULL; `gold.daily_rides.member_share` is therefore NULL for every day
from 2022, and the drift report marks `is_member_availability` as `broken`.

**Rejected.** 0, or the 2021 share carried forward.

**Why.** 0 states "no members rode", which is false. Imputing invents a KPI the source no longer measures. NULL makes
every downstream average skip those days instead of being dragged toward zero.

**Evidence.** Notebook §4: `count(member_share) = 0` for 2023 and 2024.

## Other decisions worth defending in the interview

| Decision | Rejected alternative | Why |
|---|---|---|
| PSI with thresholds 0.10 / 0.25 decides drift | KS p &lt; 0.01 | With up to 200 000 rides per season, KS flags every tiny shift; PSI measures size, not significance |
| Range checks are hard gates; null and duplicate shares are warnings | Every check stops the run | Impossible values mean a broken rule; a high share of never-docked bikes is real and only needs reporting |
| Cloud Run pulls one season from GCS at run time (`src/gcs_sync.py`) | Bake data into the image, or mount with gcsfuse | Image stays small and data-free; no extra infrastructure; the choice is explicit in code |
| `REQUIRE_REMOTE=1` on both servers | Keep the local JSONL / SQLite fallback everywhere | On a server, a fallback means exit 0 with Neon left empty; failing loudly is the only safe behaviour |
| `ops.dq_results` and `ops.schema_registry` fully reloaded each run | Incremental load | They are small copies of Mongo collections; delete-all + insert-all is idempotent and simple |
