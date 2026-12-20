# Limitations

*AI-assisted using Claude, review and edited by Konstantinos Nikopoulos.*

## What the marts cannot say, and why

| Limitation | Cause | Consequence for users of the marts |
|---|---|---|
| **Member share is unknown from 2022.** | BIXI's 2022+ files no longer carry `is_member`. | `member_share` is NULL for every day from 2022. Member vs occasional-rider trends cannot be compared across the break. |
| **Station history breaks at 2022.** | Codes before 2022, names after, and no published mapping between them. | `station_day` series for one physical station stop in 2021 and restart under a new key in 2022. Station-level growth across the break cannot be computed. |
| **No bike type or e-bike flag.** | Not in any era of the open data. | A change in ride duration (for example 2023 → 2024) cannot be attributed to e-bikes, pricing or behaviour. |
| **`ride_id` is a hash, not a native id.** | The source has no ride id. The hash uses start/end time and start/end station. | Two genuinely different rides with identical times and stations would merge into one. Very rare, but not provable to be zero. |
| **Rides under 1 minute or over 2 hours are excluded.** | BIXI's documented range; the real files still contain such trips (84,516 in 2021, 263,265 in 2023, 245,610 in 2024), so cleaning removes them and the gate enforces the range. | Very long rentals (lost bikes, day trips) and false starts are invisible; they are 1.5–2.2 % of trips. |
| **The DST fall-back hour is lost for 2014–2021 rides.** | Naive local timestamps at 01:00–01:59 on the fall-back night are ambiguous; they become NaT and are dropped (counted under `unparseable_start_ts`). | One hour of rides per season, early on a Sunday morning in November: 616 rides in 2021. Weather keeps both hours when the API returns them in order. |
| **Outage days are missing days, not zero demand.** | No rides are published for days when the system was down. | Averages per day must exclude these days; a zero would be a false low. The pipeline warns (`days_without_rides`). |
| **Weather is one point for the whole island.** | One Open-Meteo grid point (45.51, −73.59). | Borough-level rain or temperature differences are not captured. |
| **Missing weather hours stay NULL.** | Gaps in the API response are never interpolated. | Daily means use fewer hours on those days (`hours_observed` in `weather_daily`). |
| **Winter rides have no weather.** | BIXI ran winter service from late 2023, but `--season` fetches weather for April–November only. | 2023 has December rides and 2024 has rides on all 366 days; 2024 has 363,467 rides outside April–November whose `daily_rides` weather columns are NULL. Weather analyses should use April–November. |
| **Daily-volume drift mixes season lengths.** | `daily_volume` compares the mean rides per day over whatever days each file covers. | 2023 → 2024 is flagged "decline" (43,650 → 35,597 rides/day) because 2024 includes low winter days. On April–November only, 2024 grew +5.8 % per day. The check should compare the same months. |
| **Rides with no start station are dropped.** | Some era_c rows have a blank `STARTSTATIONNAME` (3,835 in 2023, 1,222 in 2024). | They cannot be placed in `station_day`; they are removed and counted (`missing_start_station_dropped`), with a warning above 1 %. |
| **Free-tier and memory limits.** | Atlas M0 (512 MB), Neon free tier, a laptop's RAM. | The pipeline streams each file in chunks, but the drift step samples up to 200 000 rides per season, and three real seasons is about the comfortable maximum on the free tiers. |

## Negative results and what did not work

*(AI-assisted using Claude, review and edited by Konstantinos Nikopoulos; All numbers used located within the run logs)*

- **The real 2023 file stopped the run.** The synthetic sample never had a ride without a start station; the real 2023
  file did, and the not-null hard gate stopped the season (`real_data/real_2023_gate_failed.log`). The gate did its job,
  but stopping a 12 M-row season for a handful of rows was the wrong policy: such rides are now dropped and counted.
- **The daily-volume drift flag was misleading on real data** (see the table above). A human had to check
  April–November in Neon to see that 2024 grew, not declined.
- **The station-mix PSI of 1.76 across 2022 means nothing.** The keys changed from codes to names; the report flags it
  as an artifact instead of drift. Within one era (2023 → 2024) the PSI of 0.14 is real: the network grew to 1,066 stations.
- **Run time grows with the file.** 7.8, 21.9 and 27.1 minutes for 5.6 M, 11.8 M and 13.3 M rows on a laptop, about
  2 minutes per million rows. Ten seasons would take hours; I would process months in parallel and keep silver in GCS.
- **A local setting sent the laptop run to the cloud path.** With `GCS_BUCKET` set in the local `.env`, the run tried to
  pull the (synthetic) bronze files from GCS and crashed on missing Google credentials. Had credentials been present,
  sample files would have mixed silently with real ones. `GCS_BUCKET` must be blank outside Cloud Run.
- **Deployment friction.** Path A needed a GitHub token for `git clone` and a bucket permission for the VM's service
  account; Path B's `--source` deploy failed until the compute service account got the Cloud Build roles.
- **Windows logging.** PowerShell's `Tee-Object` writes UTF-16 logs, and `cmd`'s `%errorlevel%` is read before the
  command runs, so the first log said `exit=0` after a crash. Logs are now written with `cmd /v:on` and `!errorlevel!`.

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