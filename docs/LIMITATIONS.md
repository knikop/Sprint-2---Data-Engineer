# Limitations

*AI-assisted using Claude, review and edited by Konstantinos Nikopoulos.*

## What the marts cannot say, and why

| Limitation | Cause | Consequence for users of the marts |
|---|---|---|
| **Member share is unknown from 2022.** | BIXI's 2022+ files no longer carry `is_member`. | `member_share` is NULL for every day from 2022. Member vs occasional-rider trends cannot be compared across the break. |
| **Station history breaks at 2022.** | Codes before 2022, names after, and no published mapping between them. | `station_day` series for one physical station stop in 2021 and restart under a new key in 2022. Station-level growth across the break cannot be computed. |
| **No bike type or e-bike flag.** | Not in any era of the open data. | A change in ride duration (for example 2023 → 2024) cannot be attributed to e-bikes, pricing or behaviour. |
| **`ride_id` is a hash, not a native id.** | The source has no ride id. The hash uses start/end time and start/end station. | Two genuinely different rides with identical times and stations would merge into one. Very rare, but not provable to be zero. |
| **Rides under 1 minute or over 2 hours are excluded.** | The publisher already filters them, and the quality gate enforces the same range. | Very long rentals (lost bikes, day trips) are invisible. |
| **The DST fall-back hour is lost for 2014–2021 rides.** | Naive local timestamps at 01:00–01:59 on the fall-back night are ambiguous; they become NaT and are dropped (counted under `unparseable_start_ts`). | At most one hour of rides per season, early on a Sunday morning in November. Weather keeps both hours when the API returns them in order. |
| **Outage days are missing days, not zero demand.** | No rides are published for days when the system was down. | Averages per day must exclude these days; a zero would be a false low. The pipeline warns (`days_without_rides`). |
| **Weather is one point for the whole island.** | One Open-Meteo grid point (45.51, −73.59). | Borough-level rain or temperature differences are not captured. |
| **Missing weather hours stay NULL.** | Gaps in the API response are never interpolated. | Daily means use fewer hours on those days (`hours_observed` in `weather_daily`). |
| **Winter rides have no weather.** | BIXI ran winter service from late 2023, but `--season` fetches weather for April–November only. | 2023 has December rides and 2024 has rides on all 366 days; 2024 has 363,467 rides outside April–November whose `daily_rides` weather columns are NULL. Weather analyses should use April–November. |
| **Daily-volume drift mixes season lengths.** | `daily_volume` compares the mean rides per day over whatever days each file covers. | 2023 → 2024 is flagged "decline" (43,650 → 35,597 rides/day) because 2024 includes low winter days. On April–November only, 2024 grew +5.8 % per day. The check should compare the same months. |
| **Rides with no start station are dropped.** | Some 2023 rows have a blank `STARTSTATIONNAME`. | They cannot be placed in `station_day`; they are removed and counted (`missing_start_station_dropped`), with a warning above 1 %. |
| **Free-tier and memory limits.** | Atlas M0 (512 MB), Neon free tier, a laptop's RAM. | The pipeline streams each file in chunks, but the drift step samples up to 200 000 rides per season, and three real seasons is about the comfortable maximum on the free tiers. |

## Negative results and what did not work

*(AI-assisted using Claude, review and edited by Konstantinos Nikopoulos; All numbers used located within the run logs)*

- **Null values halted the 2023 pipeline.** Unlike the synthetic sample, the real 2023 dataset contained rides missing a start station, triggering a hard not-null gate (real_data/real_2023_gate_failed.log). While the gate worked as designed, halting a 12M-row batch over a few bad records was overly strict; invalid rides are now dropped and logged instead.
- **Daily volume drift alerts were misleading.** As shown in the table above, automated flags suggested a decline in 2024. Manual inspection of the April–November records in Neon confirmed that ridership actually grew.
- **Schema changes skewed the 2022 station-mix PSI.** The 1.76 PSI across 2022 reflects a key migration from station codes to names rather than true data drift, so the report now flags it as an artifact. Within a consistent schema (2023 → 2024), the 0.14 PSI accurately captures network expansion to 1,066 stations.
- **Processing times scale linearly with file size.** Local runs took 7.8, 21.9, and 27.1 minutes for 5.6M, 11.8M, and 13.3M rows (~2 minutes per million rows). Because ten seasons would take hours sequentially, scaling requires parallelizing monthly batches and storing the silver layer in GCS.
- **Environment variables routed local runs to the cloud.** Leaving GCS_BUCKET populated in the local .env file forced the script to fetch synthetic bronze data from GCS, crashing due to missing credentials. Valid credentials would have silently mixed sample and real data, so GCS_BUCKET must remain blank outside Cloud Run.
- **Deployment required manual IAM and auth fixes.** Path A needed a GitHub token for repository cloning and storage permissions for the VM's service account, while Path B's --source deployment failed until the compute service account was granted Cloud Build roles.
- **Windows CLI quirks corrupted early logs.** PowerShell’s Tee-Object defaulted to UTF-16 encoding, and cmd evaluated %errorlevel% prematurely, falsely logging exit=0 on failed runs. Logging now uses cmd /v:on with !errorlevel! for accurate exit codes.

## Data to request from BIXI / the City

1. A **native ride id**, so duplicates and re-exports can be detected without hashing.
2. **Station ids after 2022**, or an official name → id mapping, to join station history across the break.
3. **Bike type / e-bike flag**, to explain duration and demand changes.
4. The **member flag** (or a pass type), to restore the member-share KPI.
5. **Dock capacity per station and per day**, to separate low demand from empty or full stations.

## What I would monitor next

- PSI on duration and hour of day every month against the same month of the previous season.
- Share of never-docked bikes and of rides at impossible coordinates per file (already logged; needs an alert threshold).
- Run time and row counts per run in `pipeline_runs`, with an alert when a month loads 30 % fewer rides than the previous season's same month.

