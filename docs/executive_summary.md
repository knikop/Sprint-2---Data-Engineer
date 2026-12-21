**MOBILITÉ MONTRÉAL — BIXI + WEATHER DATA PLATFORM: EXECUTIVE SUMMARY**
Studio Mobilité · For the Director of Mobility, Ville de Montréal · Konstantinos Nikopoulos · December 2026
Data: BIXI open data, seasons 2021, 2023 and 2024 (30.0 M trips over 851 days, three file formats), and Open-Meteo hourly weather, checked and loaded into Neon PostgreSQL.

**VERDICT**

The platform is ready for monthly use. Every month, without anyone opening a file, it turns BIXI's trip files and hourly weather into four checked tables your analysts can query, and it stops and alerts the data team instead of publishing wrong numbers when the source changes. Its limits come from the open data itself, not from the pipeline: three fields requested from BIXI would remove most of them.

**WHAT YOU RECEIVE EVERY MONTH** (refreshed on the 1st of the month, Cloud Run + Cloud Scheduler)

1. **Daily rides**: trips, duration, weekend flag, temperature and rain for every day.
2. **Hourly profile**: when the network is used, by season and hour (commuting peaks vs leisure).
3. **Station activity**: departures and arrivals per station per day, showing where demand concentrates.
4. **Daily weather**: temperature, precipitation, snow and wind for the same days.

**KEY FINDINGS**

1. **Ridership keeps growing.** April–November trips rose from 11.43 M (2023) to 12.67 M (2024), +10.8 %, or 49,059 → 51,906 trips per day. 2021 averaged 24,802 per day. [§9]
2. **Rain matters most.** Days with more than 5 mm of rain have 31.8 % fewer trips than dry days of the same month. [§9]
3. **Habits are stable.** The median trip is about 10.5 min and the peak is at 5 p.m. in every season. [§5]
4. **The network spread out.** Stations grew from 927 to 1,066 in 2024, and demand moved toward the new stations (moderate drift, PSI 0.14). [§5]
5. **The platform caught real problems.** 1.5–2.3 % of each season's trips were removed and counted (mostly trips under 1 min or over 2 h). In 2023, rides without a start station stopped the run until a rule was set (now 3,835 dropped and counted). [§3]
6. **Some signals need a human.** The automatic check flagged 2024 as a "decline" of 18 % because winter service added low-traffic days. On the same months, 2024 grew. [§5, §9]

**WHAT THE PLATFORM WATCHES BY ITSELF**

Unknown file formats (the run stops, nothing is guessed) · impossible values after cleaning (the run stops) · outage days (flagged, never counted as zero demand) · change between seasons (drift report) · safe re-runs (running a month twice gives the same tables).

**WHAT THE DATA CANNOT YET ANSWER**

Members vs occasional riders since 2022 (the flag was removed, so the share is left blank, never 0) · a station's history across 2022 (codes before, names after, no official link) · why trip length changes (no bike type) · true demand at full or empty stations (no dock data) · weather for winter trips (collected for April–November only) and by borough (one weather point).

**TOP THREE ACTIONS**

1. **Request three fields from BIXI**: a native **ride id**, **station ids after 2022** (or an official name → id table) and the **bike type** (mechanical / electric). With these, the City can follow station growth across 2022 and measure the effect of e-bikes.
2. **Keep the Cloud Run deployment and retire the VM.** It costs nothing between monthly runs and emails the data team when a run fails; the VM bills by the hour and fails silently.
3. **Extend weather to all 12 months and compare seasons on the same months**, now that BIXI runs in winter.

**KEY FIGURES / CHIFFRES CLÉS**

| Indicateur | Indicator | Valeur / Value |
|---|---|---|
| Déplacements chargés (2021, 2023, 2024) | Trips loaded | 30,0 M (851 jours / days) |
| Déplacements avril–novembre 2024 | Trips April–November 2024 | 12,67 M (+10,8 %) |
| Déplacements par jour, avril–novembre 2024 | Trips per day, April–November 2024 | 51 906 (+5,8 %) |
| Stations 2024 | Stations 2024 | 1 066 (927 en 2023) |
| Durée médiane | Median trip | ≈ 10,5 min |
| Heure de pointe | Peak hour | 17 h |
| Effet de la pluie (> 5 mm) | Rain effect (> 5 mm) | −31,8 % |
| Déplacements retirés au nettoyage | Trips removed by cleaning | 1,5 – 2,3 % |
| Part des membres 2021 / depuis 2022 | Member share 2021 / since 2022 | 83,2 % / non disponible |
| Durée d'une exécution mensuelle (Cloud Run) | Monthly run time (Cloud Run) | ≈ 12 s |

*Every figure comes from `notebooks/pipeline_walkthrough.ipynb` (section numbers in brackets) and `docs/deploy_evidence/`. Data: BIXI Montréal open data and Open-Meteo, both CC BY 4.0; neither contains personal information. Drafted with Claude and edited by Konstantinos Nikopoulos.*
