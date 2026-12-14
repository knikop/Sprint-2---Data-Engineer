"""
schema_registry.py — detect which BIXI file era a CSV belongs to, and map every era to
the one uniform silver schema. This is the heart of "schema drift handled explicitly".

Known eras (header fingerprints):
  era_a  2014–2020  start_date,start_station_code,end_date,end_station_code,duration_sec,is_member
  era_b  2021       start_date,emplacement_pk_start,end_date,emplacement_pk_end,duration_sec,is_member
  era_c  2022+      STARTSTATIONNAME,STARTSTATIONARRONDISSEMENT,STARTSTATIONLATITUDE,STARTSTATIONLONGITUDE,
                    ENDSTATIONNAME,ENDSTATIONARRONDISSEMENT,ENDSTATIONLATITUDE,ENDSTATIONLONGITUDE,
                    STARTTIMEMS,ENDTIMEMS           (epoch milliseconds, UTC; no duration, no member flag)
Station files:
  2014–2020  code,name,latitude,longitude  (2019: Code,name,latitude,longitude)
  2021       pk,name,latitude,longitude
  2022+      no station file: coordinates travel with every ride

A header that matches none of these raises SchemaDriftError: the run must stop and a human
must register the new era. That is the correct behaviour for a production pipeline.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

import numpy as np
import pandas as pd

from . import config


class SchemaDriftError(Exception):
    pass


def clean_header(c: str) -> str:
    """Strip spaces and a UTF-8 byte-order mark (Excel re-exports add one to the first column)."""
    return str(c).replace("\ufeff", "").strip()


ERAS = {
    "era_a": {"start_date", "start_station_code", "end_date", "end_station_code", "duration_sec", "is_member"},
    "era_b": {"start_date", "emplacement_pk_start", "end_date", "emplacement_pk_end", "duration_sec", "is_member"},
    "era_c": {"STARTSTATIONNAME", "STARTSTATIONARRONDISSEMENT", "STARTSTATIONLATITUDE", "STARTSTATIONLONGITUDE",
              "ENDSTATIONNAME", "ENDSTATIONARRONDISSEMENT", "ENDSTATIONLATITUDE", "ENDSTATIONLONGITUDE",
              "STARTTIMEMS", "ENDTIMEMS"},
}


def detect_era(columns: list[str]) -> str:
    cols = {clean_header(c) for c in columns}
    for era, sig in ERAS.items():
        if sig.issubset(cols):
            return era
    raise SchemaDriftError(f"Unknown BIXI file schema: {sorted(cols)}")


def clean_code(codes: pd.Series) -> pd.Series:
    """Station code as text: '6184' whether the CSV gave 6184, 6184.0 (a column with blanks is read as float)
    or ' 6184 '. Blank / NaN -> <NA>.  AI-assisted (Claude) — reviewed and adapted by <your name>"""
    c = codes.astype("string").str.strip().str.replace(r"\.0$", "", regex=True)
    return c.mask(c.isin(["", "nan", "None", "NaN", "<NA>"]))


def norm_name(s: str) -> str:
    """Station name key: lowercase, accents removed, spaces collapsed, common prefixes unified."""
    if s is None or (isinstance(s, float) and np.isnan(s)) or s is pd.NA or not str(s).strip():
        return None
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode()
    s = " ".join(s.lower().replace("métro", "metro").split())
    s = re.sub(r"\bst-", "saint-", s); s = re.sub(r"\bste-", "sainte-", s)   # word start only ("ouest-" stays)
    return s


def ride_id(parts: pd.DataFrame) -> pd.Series:
    """Deterministic id from the fields that identify a ride; makes re-runs idempotent and exposes duplicates."""
    key = None
    for c in parts.columns:
        col = parts[c].astype("string").fillna("")
        key = col if key is None else key + "|" + col
    return key.map(lambda k: hashlib.md5(str(k).encode()).hexdigest())


def to_silver(df: pd.DataFrame, era: str, source_file: str, stations: pd.DataFrame | None = None) -> pd.DataFrame:
    """Map one raw chunk to the uniform silver schema. Timestamps become tz-aware America/Toronto."""
    df = df.rename(columns=clean_header)
    out = pd.DataFrame()
    if era in ("era_a", "era_b"):
        s_col, e_col = ("start_station_code", "end_station_code") if era == "era_a" else ("emplacement_pk_start", "emplacement_pk_end")
        out["start_ts"] = pd.to_datetime(df["start_date"], errors="coerce").dt.tz_localize(config.TZ, ambiguous="NaT", nonexistent="NaT")
        out["end_ts"] = pd.to_datetime(df["end_date"], errors="coerce").dt.tz_localize(config.TZ, ambiguous="NaT", nonexistent="NaT")
        out["duration_sec"] = pd.to_numeric(df["duration_sec"], errors="coerce")
        s_codes, e_codes = clean_code(df[s_col]), clean_code(df[e_col])
        out["start_station_key"] = "code:" + s_codes          # NA stays NA (a missing end station is not a station)
        out["end_station_key"] = "code:" + e_codes
        out["is_member"] = pd.to_numeric(df["is_member"], errors="coerce")
        for side, codes in (("start", s_codes), ("end", e_codes)):
            if stations is not None:
                st = stations.drop_duplicates("code").set_index("code")
                out[f"{side}_lat"] = codes.map(st["latitude"]).astype(float).values
                out[f"{side}_lon"] = codes.map(st["longitude"]).astype(float).values
            else:
                out[f"{side}_lat"] = np.nan; out[f"{side}_lon"] = np.nan
    elif era == "era_c":
        out["start_ts"] = pd.to_datetime(pd.to_numeric(df["STARTTIMEMS"], errors="coerce"), unit="ms", utc=True).dt.tz_convert(config.TZ)
        out["end_ts"] = pd.to_datetime(pd.to_numeric(df["ENDTIMEMS"], errors="coerce"), unit="ms", utc=True).dt.tz_convert(config.TZ)
        out["duration_sec"] = (out["end_ts"] - out["start_ts"]).dt.total_seconds()
        out["start_station_key"] = "name:" + df["STARTSTATIONNAME"].map(norm_name).astype("string")
        out["end_station_key"] = "name:" + df["ENDSTATIONNAME"].map(norm_name).astype("string")
        out["is_member"] = np.nan                      # the field no longer exists: KPI continuity break
        out["start_lat"] = pd.to_numeric(df["STARTSTATIONLATITUDE"], errors="coerce")
        out["start_lon"] = pd.to_numeric(df["STARTSTATIONLONGITUDE"], errors="coerce")
        out["end_lat"] = pd.to_numeric(df["ENDSTATIONLATITUDE"], errors="coerce")
        out["end_lon"] = pd.to_numeric(df["ENDSTATIONLONGITUDE"], errors="coerce")
    else:
        raise SchemaDriftError(era)

    out["season"] = out["start_ts"].dt.year.astype("Int64")
    out["month"] = out["start_ts"].dt.month.astype("Int64")
    out["source_file"] = source_file
    out["schema_era"] = era
    out["ride_id"] = ride_id(out[["start_ts", "end_ts", "start_station_key", "end_station_key"]])
    return out[config.SILVER_COLUMNS]


def read_stations(path) -> pd.DataFrame:
    st = pd.read_csv(path)
    st = st.rename(columns={c: c.strip().lower() for c in st.columns}).rename(columns={"pk": "code"})
    st["code"] = clean_code(st["code"])
    return st[["code", "name", "latitude", "longitude"]]
