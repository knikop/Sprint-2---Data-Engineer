# Mobilité Montréal — BIXI + weather data platform

**One-page summary for the Director of Mobility, Ville de Montréal** · Konstantinos Nikopoulos, Studio Mobilité · December 2026

Every month, without anyone opening a file, the platform turns BIXI's public trip data and hourly
weather into four checked tables your analysts can query, and it stops and alerts us instead of publishing wrong numbers
when the source changes.

## What you receive every month (refreshed on the 1st, 06:15)

| Table | One row per | Answers |
|---|---|---|
| Daily rides | day | How many trips, how long, on what kind of day (temperature, rain, weekend) |
| Hourly profile | season × hour | When the network is used: commuting peaks vs leisure |
| Station activity | station × day | Departures and arrivals per station: where demand concentrates |
| Daily weather | day | Temperature, precipitation, snow, wind for the same days |

Current coverage: seasons 2021, 2023 and 2024: 30.0 million trips over 851 days. Example: on days with more than 5 mm of rain,
ridership is 31.8 % lower than on dry days (under 1 mm) of the same month.

## What the platform watches by itself

- **Format changes.** BIXI has changed its file format twice (2021 and 2022). A file in an unknown format stops the
  monthly run and alerts the data team; nothing is guessed.
- **Data quality.** Impossible values (trips ending before they start, coordinates outside Montréal) are repaired or
  removed and counted; if any survive, the run stops. In the real data, 1.5 % to 2.3 % of each season's trips were
  removed and counted (mostly trips under 1 minute or over 2 hours), and a 2023 file with trips missing their start station stopped the run until a rule was agreed.
- **Change over time.** Each season is compared with the previous one. 2023 → 2024: trip length is unchanged (median
  10.5 min), the 5 p.m. peak did not move, the network grew from 927 to 1,066 stations, and April–November ridership
  rose 10.8 % (49,059 → 51,906 trips per day).
- **Re-runs are safe.** Running a month twice gives the same tables, so a failed month can simply be run again.

## What the data cannot yet answer

- **Members vs occasional riders since 2022.** BIXI stopped publishing the member flag; the share is left blank, never 0.
- **A station's history across 2022.** Stations were identified by code until 2021 and by name since; there is no
  official link between the two.
- **Why trip length changes.** There is no bike type, so the effect of e-bikes cannot be separated from behaviour.
- **True demand on outage days or at full / empty stations.** There is no dock capacity or availability data.
- **Weather by borough.** One weather point is used for the whole island.
- **Winter riding and weather.** Weather is collected for April–November only, so winter trips (since late 2023) have none.

## Data to request from BIXI

1. A **ride identifier** in every file.
2. **Station identifiers after 2022**, or an official name → identifier table.
3. **Bike type** (mechanical / electric) on every ride.
4. The **member flag** or pass type.
5. **Dock capacity** per station, ideally with daily availability.

With items 2 and 3 alone, the platform could report station growth across 2022 and the effect of e-bikes on trip length.

*Data: BIXI Montréal open data (CC BY 4.0, via the Ville de Montréal open-data portal) and Open-Meteo (CC BY 4.0).
Neither contains personal information.*
