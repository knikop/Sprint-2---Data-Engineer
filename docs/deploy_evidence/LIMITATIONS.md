# Limitations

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