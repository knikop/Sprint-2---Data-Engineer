"""
silver.py — bronze → silver. Uniform schema, de-duplicated, validated, written as parquet
partitioned by season/month (data/silver/rides/season=YYYY/month=MM/<source>.parquet).

Quality gates (pandera) run on every chunk; a failing gate raises and the run stops.
Soft checks (null shares, outlier rates) are recorded, not fatal — thresholds in GATES.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pandera.pandas as pa
from pandera.errors import SchemaError, SchemaErrors

from . import config
from .bronze import register_file, mark_processed, log_run
from .schema_registry import to_silver, read_stations, norm_name
from .storage import bronze_db

CHUNK = 250_000

GATES = {
    "max_duration_sec": 7_200,     # BIXI open data excludes > 2 h
    "min_duration_sec": 60,        # and < 1 min
    "max_null_share_end": 0.02,    # rides with no end station (bike not docked)
    "max_dup_share": 0.05,         # exact duplicates across files
    "max_drop_share_start": 0.01,  # rides with no start station (dropped)
    "lat_range": (45.3, 45.8), "lon_range": (-74.1, -73.3),
}

RideSchema = pa.DataFrameSchema({
    "ride_id": pa.Column(str, nullable=False),
    "season": pa.Column("Int64", pa.Check.between(2014, 2035)),
    "month": pa.Column("Int64", pa.Check.between(1, 12)),
    "start_ts": pa.Column(pd.DatetimeTZDtype(tz=config.TZ), nullable=False),
    "end_ts": pa.Column(pd.DatetimeTZDtype(tz=config.TZ), nullable=True),
    "duration_sec": pa.Column(float, pa.Check.between(GATES["min_duration_sec"], GATES["max_duration_sec"]), nullable=True),
    "start_station_key": pa.Column(str, nullable=False),
    "end_station_key": pa.Column(str, nullable=True),
    "start_lat": pa.Column(float, pa.Check.between(*GATES["lat_range"]), nullable=True),
    "start_lon": pa.Column(float, pa.Check.between(*GATES["lon_range"]), nullable=True),
    "end_lat": pa.Column(float, pa.Check.between(*GATES["lat_range"]), nullable=True),
    "end_lon": pa.Column(float, pa.Check.between(*GATES["lon_range"]), nullable=True),
    "is_member": pa.Column(float, pa.Check.isin([0.0, 1.0]), nullable=True),
    "source_file": pa.Column(str), "schema_era": pa.Column(str),
}, coerce=True, strict=True)


class QualityGateError(Exception):
    pass


def _clean(df: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    """Repairs that are *decisions*, each counted so the cleaning log is automatic."""
    n0 = len(df); log = {"rows_in": n0}
    # 1. timestamps that could not be parsed (also the repeated DST fall-back hour in era_a/era_b: ambiguous -> NaT)
    bad_ts = df["start_ts"].isna(); log["unparseable_start_ts"] = int(bad_ts.sum()); df = df[~bad_ts]
    # 2. end before start → impossible; drop
    neg = df["end_ts"].notna() & (df["end_ts"] < df["start_ts"]); log["end_before_start"] = int(neg.sum()); df = df[~neg]
    # 3. duration outside BIXI's published range → drop (the official files already apply it; files from other sources may not)
    out = df["duration_sec"].notna() & ~df["duration_sec"].between(GATES["min_duration_sec"], GATES["max_duration_sec"])
    log["duration_out_of_range"] = int(out.sum()); df = df[~out].copy()
    # 4. swapped lat/lon (a longitude in the latitude column): fix, don't drop
    for side in ("start", "end"):
        sw = df[f"{side}_lat"].between(*GATES["lon_range"]) & df[f"{side}_lon"].between(*GATES["lat_range"])
        log[f"{side}_latlon_swapped"] = int(sw.sum())
        if sw.any():
            lat = df.loc[sw, f"{side}_lon"].values; lon = df.loc[sw, f"{side}_lat"].values
            df.loc[sw, f"{side}_lat"] = lat; df.loc[sw, f"{side}_lon"] = lon
    # 5. coordinates outside Montréal (e.g. 0, 0) → set to null (keep the ride)
    for side in ("start", "end"):
        bad = df[f"{side}_lat"].notna() & ~(df[f"{side}_lat"].between(*GATES["lat_range"]) & df[f"{side}_lon"].between(*GATES["lon_range"]))
        log[f"{side}_coords_outside_mtl_nulled"] = int(bad.sum()); df.loc[bad, [f"{side}_lat", f"{side}_lon"]] = np.nan
    # 6. missing end station (bike never docked) → keep the ride, end station NULL.
    #    AI-assisted (Claude): era_a/b used to produce the string "code:nan", era_c "name:None"; both are caught here.
    fake = df["end_station_key"].isin(["name:None", "name:nan", "code:nan", "code:None"])
    log["missing_end_station"] = int(df["end_station_key"].isna().sum() + fake.sum())
    df.loc[fake, "end_station_key"] = None
    # 6b. missing START station → drop the ride and count it. A ride that cannot be placed at a station cannot be
    #     counted in station_day or daily departures. The real 2023 file has some (blank STARTSTATIONNAME). Above
    #     GATES["max_drop_share_start"] it becomes a warning; the pandera not-null check stays as the backstop.
    fake = df["start_station_key"].isin(["name:None", "name:nan", "name:", "code:nan", "code:None", "code:"])
    no_start = df["start_station_key"].isna() | fake
    log["missing_start_station_dropped"] = int(no_start.sum()); df = df[~no_start]
    # 7. exact duplicates (same ride_id) within the chunk
    d = df.duplicated("ride_id"); log["duplicates_in_file"] = int(d.sum()); df = df[~d]
    log["rows_out"] = len(df)
    return df, log


def _soft_gates(log: dict, n_in: int) -> list[str]:
    warnings = []
    if n_in and log["duplicates_in_file"] / n_in > GATES["max_dup_share"]:
        warnings.append(f"duplicate share {log['duplicates_in_file']/n_in:.1%} > {GATES['max_dup_share']:.0%}")
    if n_in and log["missing_end_station"] / n_in > GATES["max_null_share_end"]:
        warnings.append(f"missing end station {log['missing_end_station']/n_in:.1%} > {GATES['max_null_share_end']:.0%}")
    if n_in and log.get("missing_start_station_dropped", 0) / n_in > GATES["max_drop_share_start"]:
        warnings.append(f"missing start station {log['missing_start_station_dropped']/n_in:.1%} > {GATES['max_drop_share_start']:.0%}")
    return warnings


def _hard_gate(s: pd.DataFrame, path: Path, era: str) -> None:
    """pandera range checks are HARD gates: on failure, record it in dq_results and stop the run.
    AI-assisted (Claude) — reviewed and adapted by Konstantinos Nikopoulos"""
    try:
        RideSchema.validate(s, lazy=True)
    except (SchemaError, SchemaErrors) as exc:
        fc = getattr(exc, "failure_cases", None)
        if fc is not None and len(fc):
            summary = "; ".join(f"{col} {chk}: {n} rows" for (col, chk), n in fc.groupby(["column", "check"]).size().items())
        else:
            summary = str(exc).splitlines()[0][:300]
        for old in (config.SILVER / "rides").rglob(f"{path.stem}__part*.parquet"):
            old.unlink()                              # no half-written source in silver
        bronze_db()["dq_results"].insert_one({"stage": "silver", "file": path.name, "schema_era": era, "status": "gate_failed",
                                              "error": summary[:2000]})
        log_run("silver.rides", "gate_failed", file=path.name, error=summary[:500])
        raise QualityGateError(f"{path.name}: quality gate failed: {summary}") from exc


def _short_id(ids: pd.Series) -> np.ndarray:
    """First 16 hex digits of the md5 ride_id as an int64: a compact key to find duplicates across chunks."""
    return ids.str.slice(0, 16).map(lambda h: int(h, 16) - (1 << 63)).to_numpy(dtype="int64")


def process_rides_file(path: Path, stations_path: Path | None = None) -> dict:
    """One raw rides file → parquet partitions. Idempotent: partitions for this source are rewritten.

    Streams the file in chunks (a real season is ~10 M rows): each chunk is mapped, cleaned, gated and written
    as its own part file, so memory stays at one chunk plus the set of ride ids already seen."""
    manifest = register_file(path, "rides")
    era = manifest["schema_era"]
    stations = read_stations(stations_path) if stations_path else None
    if stations_path:
        register_file(stations_path, "stations")
    # idempotent: remove every partition file this source wrote on a previous run, then rewrite
    for old in (config.SILVER / "rides").rglob(f"{path.stem}__part*.parquet"):
        old.unlink()
    total_in = 0; agg_log: dict = {}; seen = np.array([], dtype="int64"); written: set = set()
    cross_chunk = 0; days: set = set(); n_out = 0
    for i, chunk in enumerate(pd.read_csv(path, chunksize=CHUNK, low_memory=False, encoding="utf-8-sig")):
        s = to_silver(chunk, era, path.name, stations)
        s, log = _clean(s)
        for k, v in log.items():
            agg_log[k] = agg_log.get(k, 0) + v
        _hard_gate(s, path, era)                         # hard gate: raises QualityGateError
        # duplicates against earlier chunks of the same file (a re-export appended to the end of the file)
        key = _short_id(s["ride_id"]); dup = np.isin(key, seen)
        cross_chunk += int(dup.sum()); s = s[~dup]; seen = np.union1d(seen, key[~dup])
        total_in += len(chunk); n_out += len(s)
        days.update(s["start_ts"].dt.tz_convert(config.TZ).dt.tz_localize(None).dt.normalize().unique())
        for (season, month), g in s.groupby(["season", "month"]):
            pdir = config.SILVER / "rides" / f"season={season}" / f"month={int(month):02d}"; pdir.mkdir(parents=True, exist_ok=True)
            out = pdir / f"{path.stem}__part{i:03d}.parquet"; g.to_parquet(out, index=False)
            written.add(str(out.parent.relative_to(config.ROOT)))
    agg_log["duplicates_in_file"] = agg_log.get("duplicates_in_file", 0) + cross_chunk
    agg_log["rows_out"] = n_out
    # AI-assisted (Claude): counters for defects the starter code fixed silently or did not see
    if days:
        d = pd.DatetimeIndex(sorted(days)); gap = pd.date_range(d.min(), d.max(), freq="D").difference(d)
    else:
        gap = pd.DatetimeIndex([])
    agg_log["days_without_rides"] = len(gap)
    if era == "era_c":
        names = pd.read_csv(path, usecols=["STARTSTATIONNAME"], encoding="utf-8-sig")["STARTSTATIONNAME"].dropna()
        agg_log["station_name_variants_merged"] = int(names.nunique() - names.map(norm_name).nunique())
    warnings = _soft_gates(agg_log, total_in)
    if len(gap):
        warnings.append(f"{len(gap)} day(s) without rides between first and last day: {gap.min().date()} to {gap.max().date()}")
    mark_processed(manifest["sha256"], total_in, n_out)
    result = {"file": path.name, "schema_era": era, "rows_in": total_in, "rows_out": n_out, "cleaning_log": agg_log,
              "warnings": warnings, "partitions": sorted(written), "status": "warning" if warnings else "ok"}
    bronze_db()["dq_results"].insert_one({"stage": "silver", **result})
    log_run("silver.rides", "warning" if warnings else "ok", file=path.name, rows_in=total_in, rows_out=n_out, warnings=warnings)
    return result


# ------------------------------------------------------------------ weather bronze → silver
WeatherSchema = pa.DataFrameSchema({
    "ts": pa.Column(pd.DatetimeTZDtype(tz=config.TZ), nullable=False, unique=True),
    "temp_c": pa.Column(float, pa.Check.between(-45, 45), nullable=True),
    "precip_mm": pa.Column(float, pa.Check.ge(0), nullable=True),
    "rain_mm": pa.Column(float, pa.Check.ge(0), nullable=True),
    "snow_cm": pa.Column(float, pa.Check.ge(0), nullable=True),
    "wind_kmh": pa.Column(float, pa.Check.between(0, 200), nullable=True),
    "humidity_pct": pa.Column(float, pa.Check.between(0, 100), nullable=True),
}, coerce=True)


def process_weather(year: int, month: int) -> dict:
    """Mongo weather_raw document → tidy hourly parquet (one row per hour, gaps filled with NaN)."""
    doc = bronze_db()["weather_raw"].find_one({"year": year, "month": month})
    if not doc:
        raise FileNotFoundError(f"no weather_raw document for {year}-{month:02d}; run bronze.fetch_weather first")
    h = doc["payload"]["hourly"]
    df = pd.DataFrame({"ts": pd.to_datetime(h["time"]), "temp_c": h.get("temperature_2m"), "precip_mm": h.get("precipitation"),
                       "rain_mm": h.get("rain"), "snow_cm": h.get("snowfall"), "wind_kmh": h.get("wind_speed_10m"),
                       "humidity_pct": h.get("relative_humidity_2m")})
    log = {"rows_in": len(df)}
    # AI-assisted (Claude): count the two repairs separately. Exact repeats of a whole row = re-fetch overlap;
    # what is left repeated is the DST fall-back hour (01:00 twice in local time), which is ambiguous -> dropped.
    dup_rows = df.duplicated(keep="first"); log["duplicate_hours"] = int(dup_rows.sum()); df = df[~dup_rows]
    naive = df["ts"]
    try:   # the repeated 01:00 in order (EDT then EST) can be resolved: both hours are kept as distinct instants
        df["ts"] = naive.dt.tz_localize(config.TZ, ambiguous="infer", nonexistent="shift_forward")
        log["dst_ambiguous_hours_dropped"] = 0
    except Exception:  # noqa: BLE001  — not resolvable (hour appears once, or out of order): drop it, count it
        df["ts"] = naive.dt.tz_localize(config.TZ, ambiguous="NaT", nonexistent="shift_forward")
        log["dst_ambiguous_hours_dropped"] = int(df["ts"].isna().sum()); df = df[df["ts"].notna()]
    amb = naive.dt.tz_localize(config.TZ, ambiguous="NaT", nonexistent="shift_forward").isna()
    log["dst_fall_back_hours_seen"] = int(amb.sum())
    extra = df.duplicated("ts"); log["duplicate_hours"] += int(extra.sum()); df = df[~extra]
    full = pd.date_range(df["ts"].min().normalize(), df["ts"].max(), freq="h", tz=config.TZ)
    df = df.set_index("ts").reindex(full).rename_axis("ts").reset_index()
    log["missing_hours_filled_nan"] = int(df["temp_c"].isna().sum())   # gaps stay NULL: never interpolated
    for c in ["temp_c", "precip_mm", "rain_mm", "snow_cm", "wind_kmh", "humidity_pct"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    WeatherSchema.validate(df)
    out = config.SILVER / "weather" / f"weather_{year}-{month:02d}.parquet"; df.to_parquet(out, index=False)
    log["rows_out"] = len(df)
    res = {"year": year, "month": month, "cleaning_log": log, "partition": str(out.relative_to(config.ROOT))}
    bronze_db()["dq_results"].insert_one({"stage": "silver_weather", **res}); log_run("silver.weather", "ok", **res)
    return res


def read_silver_rides(seasons: list[int] | None = None, months: list[int] | None = None,
                      columns: list[str] | None = None) -> pd.DataFrame:
    """Silver rides for some seasons (and months). Pass `columns` to save memory on real seasons."""
    files = sorted((config.SILVER / "rides").rglob("*.parquet"))
    if seasons:
        files = [f for f in files if any(f"season={s}" in f.parts for s in seasons)]
    if months:
        files = [f for f in files if any(f"month={m:02d}" in f.parts for m in months)]
    if not files:
        return pd.DataFrame(columns=columns or config.SILVER_COLUMNS)
    cols = None if columns is None else sorted(set(columns) | {"ride_id"}, key=config.SILVER_COLUMNS.index)
    df = pd.concat([pd.read_parquet(f, columns=cols) for f in files], ignore_index=True)
    # the same ride can appear in two source files (overlapping extracts): keep one, count it
    n_dup = int(df.duplicated("ride_id").sum())
    if n_dup:
        bronze_db()["dq_results"].insert_one({"stage": "silver_read", "seasons": seasons, "months": months,
                                              "cross_file_duplicates_dropped": n_dup,
                                              "note": "same ride_id in two source files (overlapping extracts)"})
    return df.drop_duplicates("ride_id").reset_index(drop=True)


def read_silver_weather() -> pd.DataFrame:
    files = sorted((config.SILVER / "weather").glob("*.parquet"))
    return pd.concat([pd.read_parquet(f) for f in files], ignore_index=True).drop_duplicates("ts") if files else pd.DataFrame()
