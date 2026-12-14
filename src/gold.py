"""
gold.py — silver → gold marts in PostgreSQL (Neon) or SQLite fallback.

Marts (one row per …):
  gold.daily_rides      date            rides, median/mean duration, member share (NULL when the era has no flag),
                                        weather of the day (mean temp, total precip), weekday flag
  gold.hourly_profile   season × hour   share of rides starting at that hour
  gold.station_day      station × date  departures, arrivals (keyed by code: or name: key)
  gold.weather_daily    date            mean/min/max temp, precipitation, rainy-day flag
  ops.schema_registry   file            era, columns, rows in/out (from the manifest)
  ops.dq_results        run × file      cleaning log + warnings
  ops.pipeline_runs     step            status log

Loading is idempotent: every load deletes the partition (season/month) it is about to write.
"""
from __future__ import annotations

import json

import pandas as pd
from sqlalchemy import text

from . import config
from .silver import read_silver_rides, read_silver_weather
from .storage import gold_engine, qualify, bronze_db
from . import storage
from .bronze import log_run


def _delete_insert(df: pd.DataFrame, table: str, key_cols: list[str]) -> int:
    """Delete rows whose key values appear in df, then append df. Works on Postgres and SQLite."""
    eng = gold_engine(); t = qualify(table)
    if df.empty:
        return 0
    with eng.begin() as con:
        try:
            keys = df[key_cols].drop_duplicates()
            for _, row in keys.iterrows():
                cond = " AND ".join(f"{c} = :{c}" for c in key_cols)
                con.execute(text(f"DELETE FROM {t} WHERE {cond}"), {c: (row[c].item() if hasattr(row[c], 'item') else row[c]) for c in key_cols})
        except Exception:  # table may not exist yet on SQLite
            pass
    df.to_sql(t.split(".")[-1], eng, schema=(None if "." not in t else t.split(".")[0]), if_exists="append", index=False, method="multi", chunksize=5000)
    return len(df)


def build_daily_rides(rides: pd.DataFrame, weather: pd.DataFrame) -> pd.DataFrame:
    r = rides.copy(); r["date"] = r["start_ts"].dt.tz_convert(config.TZ).dt.date
    g = r.groupby("date").agg(rides=("ride_id", "count"), mean_duration_min=("duration_sec", lambda s: s.mean() / 60),
                              median_duration_min=("duration_sec", lambda s: s.median() / 60),
                              member_share=("is_member", "mean"), schema_era=("schema_era", "first")).reset_index()
    g["date"] = pd.to_datetime(g["date"]); g["season"] = g["date"].dt.year; g["month"] = g["date"].dt.month
    g["is_weekend"] = g["date"].dt.day_of_week >= 5
    if not weather.empty:
        w = weather.copy(); w["date"] = w["ts"].dt.tz_convert(config.TZ).dt.normalize().dt.tz_localize(None)
        wd = w.groupby("date").agg(temp_mean_c=("temp_c", "mean"), temp_max_c=("temp_c", "max"), precip_mm=("precip_mm", "sum")).reset_index()
        g = g.merge(wd, on="date", how="left")
    else:
        g["temp_mean_c"] = g["temp_max_c"] = g["precip_mm"] = None
    return g[["date", "season", "month", "is_weekend", "rides", "mean_duration_min", "median_duration_min", "member_share", "temp_mean_c", "temp_max_c", "precip_mm", "schema_era"]]


def build_hourly_profile(rides: pd.DataFrame) -> pd.DataFrame:
    r = rides.copy(); r["hour"] = r["start_ts"].dt.tz_convert(config.TZ).dt.hour; r["season"] = r["season"].astype(int)
    g = r.groupby(["season", "hour"]).size().rename("rides").reset_index()
    g["share"] = g["rides"] / g.groupby("season")["rides"].transform("sum")
    return g


def build_station_day(rides: pd.DataFrame) -> pd.DataFrame:
    r = rides.copy(); r["date"] = pd.to_datetime(r["start_ts"].dt.tz_convert(config.TZ).dt.date)
    dep = r.groupby(["date", "start_station_key"]).size().rename("departures").reset_index().rename(columns={"start_station_key": "station_key"})
    arr = r.dropna(subset=["end_station_key"]).groupby(["date", "end_station_key"]).size().rename("arrivals").reset_index().rename(columns={"end_station_key": "station_key"})
    g = dep.merge(arr, on=["date", "station_key"], how="outer").fillna({"departures": 0, "arrivals": 0})
    g["season"] = g["date"].dt.year; g["month"] = g["date"].dt.month
    return g[["date", "season", "month", "station_key", "departures", "arrivals"]]


def build_weather_daily(weather: pd.DataFrame) -> pd.DataFrame:
    if weather.empty:
        return pd.DataFrame()
    w = weather.copy(); w["date"] = w["ts"].dt.tz_convert(config.TZ).dt.normalize().dt.tz_localize(None)
    g = w.groupby("date").agg(temp_mean_c=("temp_c", "mean"), temp_min_c=("temp_c", "min"), temp_max_c=("temp_c", "max"),
                              precip_mm=("precip_mm", "sum"), snow_cm=("snow_cm", "sum"), wind_max_kmh=("wind_kmh", "max"),
                              hours_observed=("temp_c", "count")).reset_index()
    g["rainy_day"] = g["precip_mm"] >= 1.0; g["season"] = g["date"].dt.year; g["month"] = g["date"].dt.month
    return g


# AI-assisted (Claude) — reviewed and adapted by Konstantinos Nikopoulos
# Mongo documents carry extra fields (zip documents from download_bixi have url/members/fetched_at; dq documents
# hold lists). Project them onto exactly the columns of sql/schema.sql so the load never fails on a new field.
REG_COLS = ["sha256", "file_name", "path", "kind", "size_bytes", "columns", "schema_era",
            "registered_at", "processed", "rows_in", "rows_out", "processed_at"]
DQ_COLS = ["stage", "file", "schema_era", "status", "rows_in", "rows_out", "cleaning_log", "warnings", "partitions",
           "year", "month", "partition", "seasons", "months", "cross_file_duplicates_dropped", "note", "error"]
DAILY_COLS = ["ride_id", "season", "month", "start_ts", "duration_sec", "is_member", "schema_era",
              "start_station_key", "end_station_key", "end_ts"]


def _replace_table(df: pd.DataFrame, table: str) -> int:
    """Full reload of a small ops table (a copy of a Mongo collection): delete all, insert all."""
    eng = gold_engine(); t = qualify(table)
    with eng.begin() as con:
        try: con.execute(text(f"DELETE FROM {t}"))
        except Exception: pass   # first run on SQLite: the table does not exist yet
    schema, name = (None, t) if storage.IS_SQLITE else t.split(".")
    df.to_sql(name, eng, schema=schema, if_exists="append", index=False, method="multi", chunksize=1000)
    return len(df)


def load_gold(seasons: list[int] | None = None, month: int | None = None) -> dict:
    """silver → gold. With `month`, daily_rides / station_day / weather_daily are rewritten for that month only;
    hourly_profile is a whole-season mart and is always recomputed for the season(s)."""
    weather = read_silver_weather()
    rides = read_silver_rides(seasons, [month] if month else None, columns=DAILY_COLS)
    if rides.empty:
        raise RuntimeError("no silver rides to load")
    counts = {}
    daily = build_daily_rides(rides, weather); counts["gold.daily_rides"] = _delete_insert(daily, "gold.daily_rides", ["season", "month"])
    sd = build_station_day(rides); counts["gold.station_day"] = _delete_insert(sd, "gold.station_day", ["season", "month"])
    season_rides = read_silver_rides(sorted(rides["season"].dropna().unique().tolist()), columns=["season", "start_ts"]) if month else rides
    hp = build_hourly_profile(season_rides); counts["gold.hourly_profile"] = _delete_insert(hp, "gold.hourly_profile", ["season"])
    del season_rides, rides
    wd = build_weather_daily(weather)
    if not wd.empty:
        if month:
            wd = wd[wd["month"] == month]
        if seasons:
            wd = wd[wd["season"].isin(seasons)]
        counts["gold.weather_daily"] = _delete_insert(wd, "gold.weather_daily", ["season", "month"])
    # ops tables: copies of the Mongo collections
    man = pd.DataFrame(bronze_db()["file_manifest"].find({}))
    if not man.empty:
        man = man.reindex(columns=REG_COLS).dropna(subset=["sha256"]).drop_duplicates("sha256", keep="last")
        man["columns"] = man["columns"].map(lambda v: json.dumps(v) if isinstance(v, list) else None)
        man["processed"] = man["processed"].map(lambda v: bool(v) if pd.notna(v) else None)   # zip documents have none
        counts["ops.schema_registry"] = _replace_table(man, "ops.schema_registry")
    dq = pd.DataFrame(bronze_db()["dq_results"].find({}))
    if not dq.empty:
        for c in ("cleaning_log", "warnings", "partitions", "seasons", "months"):
            if c in dq.columns: dq[c] = dq[c].map(lambda v: json.dumps(v, default=str) if isinstance(v, (list, dict)) else v)
        dq = dq.reindex(columns=DQ_COLS)
        counts["ops.dq_results"] = _replace_table(dq, "ops.dq_results")
    # MongoDB weather_raw documents -> gold.weather_hourly rows (keyed upsert with provenance); Postgres only
    if not storage.IS_SQLITE:
        from .mongo_to_pg import land_weather_hourly
        counts["gold.weather_hourly"] = land_weather_hourly()
    log_run("gold.load", "ok", **counts)
    return counts
