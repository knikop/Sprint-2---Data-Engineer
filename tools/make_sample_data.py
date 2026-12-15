"""make_sample_data.py - synthetic stand-in for the course sample (3 BIXI formats + weather, 14 planted defects).
AI-generated (Claude). The data is synthetic."""
import json, sys
from pathlib import Path
import numpy as np, pandas as pd

root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1]; bixi = root / "data/bronze/bixi"; wdir = root / "data/bronze/weather"
bixi.mkdir(parents=True, exist_ok=True); wdir.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(7)
TZ = "America/Toronto"
N_ST = 60
st = pd.DataFrame({"code": np.arange(6000, 6000 + N_ST), "name": [f"Métro Station {i} (Rue {i})" for i in range(N_ST)],
                   "latitude": rng.uniform(45.45, 45.60, N_ST).round(6), "longitude": rng.uniform(-73.70, -73.50, N_ST).round(6)})


def rides(season, months, n, member=True):
    days = pd.date_range(f"{season}-{months[0]:02d}-01", f"{season}-{months[-1]:02d}-28", freq="D")
    d = rng.choice(days, n)
    hour = rng.choice(24, n, p=np.array([1,1,1,1,1,2,4,9,10,6,5,5,6,6,6,7,9,11,9,6,4,3,2,1.0]) / 116)
    start = pd.to_datetime(d) + pd.to_timedelta(hour, "h") + pd.to_timedelta(rng.integers(0, 3600, n), "s")
    dur = np.clip(rng.lognormal(6.6 if season < 2024 else 6.45, .55, n), 61, 7000).astype(int)
    s = rng.integers(0, N_ST, n); e = rng.integers(0, N_ST, n)
    return pd.DataFrame({"start": start, "dur": dur, "s": s, "e": e, "member": rng.choice([0, 1], n, p=[.25, .75])})


def era_ab(df, scol, ecol):
    return pd.DataFrame({"start_date": df["start"].dt.strftime("%Y-%m-%d %H:%M:%S"), scol: st["code"].values[df["s"]],
                         "end_date": (df["start"] + pd.to_timedelta(df["dur"], "s")).dt.strftime("%Y-%m-%d %H:%M:%S"),
                         ecol: st["code"].values[df["e"]].astype(object), "duration_sec": df["dur"], "is_member": df["member"]})

# era_a 2019: two overlapping monthly extracts + station file with 'Code' header and one swapped station
r19 = rides(2019, [6, 7, 8], 12000)
a = era_ab(r19, "start_station_code", "end_station_code")
a.loc[a.sample(150, random_state=1).index, "duration_sec"] = rng.integers(7300, 20000, 150)   # > 2 h
a.loc[a.sample(240, random_state=2).index, "end_station_code"] = None                          # never docked (2 %)
first = a.iloc[:7000]; second = a.iloc[6500:]                                                   # 500-row overlap
first.to_csv(bixi / "OD_2019-06-07.csv", index=False); second.to_csv(bixi / "OD_2019-07-08.csv", index=False)
s19 = st.rename(columns={"code": "Code"}).copy(); la, lo = s19.at[5, "latitude"], s19.at[5, "longitude"]; s19.at[5, "latitude"] = lo; s19.at[5, "longitude"] = la
s19.to_csv(bixi / "Stations_2019.csv", index=False)
# era_b 2021
r21 = rides(2021, [5, 6, 7, 8, 9], 20000)
b = era_ab(r21, "emplacement_pk_start", "emplacement_pk_end")
idx = b.sample(300, random_state=3).index                                                       # end before start
b.loc[idx, "end_date"] = (pd.to_datetime(b.loc[idx, "start_date"]) - pd.Timedelta(minutes=5)).dt.strftime("%Y-%m-%d %H:%M:%S")
b.loc[b.sample(400, random_state=4).index, "emplacement_pk_end"] = None
b.to_csv(bixi / "2021_donnees_ouvertes.csv", index=False)
st.rename(columns={"code": "pk"}).to_csv(bixi / "2021_stations.csv", index=False)


def era_c(df, variants=False):
    names = st["name"].values
    sname = names[df["s"]].astype(object); ename = names[df["e"]].astype(object)
    if variants:
        k = rng.random(len(df)) < .05; sname[k] = [x.upper() for x in sname[k]]
        k = rng.random(len(df)) < .05; sname[k] = [x.replace("Métro", "Metro") for x in sname[k]]
    ms = (df["start"].dt.tz_localize(TZ, ambiguous="NaT", nonexistent="shift_forward").dt.tz_convert("UTC").dt.as_unit("ms").astype("int64"))
    out = pd.DataFrame({"STARTSTATIONNAME": sname, "STARTSTATIONARRONDISSEMENT": "Plateau", "STARTSTATIONLATITUDE": st["latitude"].values[df["s"]],
                        "STARTSTATIONLONGITUDE": st["longitude"].values[df["s"]], "ENDSTATIONNAME": ename, "ENDSTATIONARRONDISSEMENT": "Plateau",
                        "ENDSTATIONLATITUDE": st["latitude"].values[df["e"]], "ENDSTATIONLONGITUDE": st["longitude"].values[df["e"]],
                        "STARTTIMEMS": ms, "ENDTIMEMS": ms + df["dur"].values * 1000})
    return out[out["STARTTIMEMS"] > 0]

c23 = era_c(rides(2023, [5, 6, 7, 8, 9], 24000), variants=True)
z = c23.sample(60, random_state=5).index; c23.loc[z, ["ENDSTATIONLATITUDE", "ENDSTATIONLONGITUDE"]] = 0.0     # (0, 0)
m = c23.sample(480, random_state=6).index; c23.loc[m, ["ENDSTATIONNAME", "ENDSTATIONLATITUDE", "ENDSTATIONLONGITUDE", "ENDTIMEMS"]] = None
c23.to_csv(bixi / "DonneesOuvertes2023.csv", index=False)
r24 = rides(2024, [5, 6, 7, 8, 9], 26000)
day = r24["start"].dt.normalize(); r24 = r24[~day.between("2024-07-10", "2024-07-12")]                       # 3-day outage
c24 = era_c(r24, variants=True)
c24 = pd.concat([c24, c24.sample(400, random_state=8)])                                                       # re-export duplicates
c24.to_csv(bixi / "DonneesOuvertes2024.csv", index=False)

# weather: Open-Meteo shape, local times
for season, months in ((2019, [6, 7, 8]), (2021, range(5, 10)), (2023, range(5, 12)), (2024, range(5, 10))):
    for mth in months:
        t = pd.date_range(f"{season}-{mth:02d}-01", periods=pd.Period(f"{season}-{mth:02d}").days_in_month * 24, freq="h")
        times = [x.strftime("%Y-%m-%dT%H:%M") for x in t]
        if (season, mth) == (2023, 11):           # DST fall-back: 01:00 appears twice
            i = times.index("2023-11-05T01:00"); times = times[:i + 1] + [times[i]] + times[i + 1:]
        n = len(times)
        temp = (18 + 6 * np.sin(np.arange(n) / 24 * 2 * np.pi) + rng.normal(0, 2, n)).round(1).tolist()
        h = {"time": times, "temperature_2m": temp, "precipitation": np.round(rng.exponential(.2, n), 1).tolist(),
             "rain": np.round(rng.exponential(.2, n), 1).tolist(), "snowfall": [0.0] * n,
             "wind_speed_10m": np.round(rng.uniform(0, 30, n), 1).tolist(), "relative_humidity_2m": rng.integers(30, 100, n).tolist()}
        if (season, mth) == (2024, 6):            # six missing hours
            keep = [i for i in range(n) if not 100 <= i < 106]; h = {k: [v[i] for i in keep] for k, v in h.items()}
        if (season, mth) == (2024, 7):            # 24-hour re-fetch overlap
            h = {k: v + v[-24:] for k, v in h.items()}
        payload = {"latitude": 45.51, "longitude": -73.59, "timezone": TZ, "hourly_units": {}, "hourly": h}
        (wdir / f"open-meteo_{season}-{mth:02d}.json").write_text(json.dumps(payload))
print("stand-in sample written")
