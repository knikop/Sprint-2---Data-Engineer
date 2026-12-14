"""
mongo_to_pg.py — the MongoDB → PostgreSQL procedure, applied to `weather_raw`.

One Mongo document = one month of Open-Meteo JSON (parallel arrays under payload.hourly).
One Postgres row    = one hour in gold.weather_hourly, keyed by ts, with the id of the source document.

The four steps of the procedure:
  1. inventory   — which fields exist in the documents, and are the parallel arrays the same length? (gate)
  2. DDL         — gold.weather_hourly in sql/schema.sql: typed columns, PRIMARY KEY (ts), source_doc_id NOT NULL
  3. flatten     — arrays -> rows, local time -> TIMESTAMPTZ, duplicates removed
  4. upsert      — INSERT … ON CONFLICT (ts) DO UPDATE: re-running a month changes nothing (idempotent)

AI-assisted (Claude) — reviewed and adapted by Konstantinos Nikopoulos
"""
from __future__ import annotations

import pandas as pd
from sqlalchemy import text

from . import config
from .storage import bronze_db, gold_engine

VARS = ["temperature_2m", "precipitation", "rain", "snowfall", "wind_speed_10m", "relative_humidity_2m"]

UPSERT = text(f"""
INSERT INTO gold.weather_hourly (ts, {', '.join(VARS)}, source_doc_id)
VALUES (:ts, {', '.join(':' + v for v in VARS)}, :source_doc_id)
ON CONFLICT (ts) DO UPDATE SET {', '.join(f'{v} = EXCLUDED.{v}' for v in VARS)},
    source_doc_id = EXCLUDED.source_doc_id, loaded_at = now()
""")


def inventory() -> pd.DataFrame:
    """Step 1: one row per weather_raw document — fields present and array lengths."""
    rows = []
    for doc in bronze_db()["weather_raw"].find({}):
        h = doc["payload"]["hourly"]
        rows.append({"year": doc["year"], "month": doc["month"], "n_time": len(h["time"]),
                     **{f"n_{v}": len(h.get(v, [])) for v in VARS},
                     "missing_fields": [v for v in VARS if v not in h]})
    return pd.DataFrame(rows).sort_values(["year", "month"]).reset_index(drop=True) if rows else pd.DataFrame()


def flatten(doc: dict) -> pd.DataFrame:
    """Step 3: one document -> hourly rows. Gate: parallel arrays must have the same length."""
    h = doc["payload"]["hourly"]
    bad = [v for v in VARS if len(h.get(v, [])) != len(h["time"])]
    if bad:
        raise ValueError(f"weather_raw {doc['year']}-{doc['month']:02d}: arrays of unequal length: {bad}")
    df = pd.DataFrame({"ts": pd.to_datetime(h["time"]), **{v: h[v] for v in VARS}})
    df = df.drop_duplicates()                                   # re-fetch overlap (identical rows)
    try:
        df["ts"] = df["ts"].dt.tz_localize(config.TZ, ambiguous="infer", nonexistent="shift_forward")
    except Exception:  # noqa: BLE001
        df["ts"] = df["ts"].dt.tz_localize(config.TZ, ambiguous="NaT", nonexistent="shift_forward")
    df = df.dropna(subset=["ts"]).drop_duplicates("ts")
    df["source_doc_id"] = str(doc["_id"])
    return df


def land_weather_hourly() -> int:
    """Step 4: upsert every weather_raw document into gold.weather_hourly. Returns rows written."""
    rows = 0
    eng = gold_engine()
    for doc in bronze_db()["weather_raw"].find({}):
        df = flatten(doc)
        df["ts"] = df["ts"].dt.tz_convert("UTC")
        recs = df.astype(object).where(df.notna(), None).to_dict("records")
        with eng.begin() as con:
            con.execute(UPSERT, recs)                           # executemany
        rows += len(recs)
    return rows
