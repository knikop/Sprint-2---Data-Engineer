"""
pytest -q   — unit tests on the schema registry and the cleaning rules, plus an end-to-end
smoke test on a tiny synthetic file (no network, no credentials: JSONL + SQLite fallbacks).
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from src import config
from src.schema_registry import detect_era, to_silver, norm_name, SchemaDriftError
from src.silver import _clean, RideSchema
from src.drift import psi

ROOT = Path(__file__).resolve().parents[1]
GT = ROOT / "tests" / "ground_truth" / "ground_truth_sprint2.json"


def test_detect_eras():
    assert detect_era(["start_date", "start_station_code", "end_date", "end_station_code", "duration_sec", "is_member"]) == "era_a"
    assert detect_era(["start_date", "emplacement_pk_start", "end_date", "emplacement_pk_end", "duration_sec", "is_member"]) == "era_b"
    assert detect_era(["STARTSTATIONNAME", "STARTSTATIONARRONDISSEMENT", "STARTSTATIONLATITUDE", "STARTSTATIONLONGITUDE", "ENDSTATIONNAME",
                       "ENDSTATIONARRONDISSEMENT", "ENDSTATIONLATITUDE", "ENDSTATIONLONGITUDE", "STARTTIMEMS", "ENDTIMEMS"]) == "era_c"


def test_unknown_schema_stops_the_run():
    with pytest.raises(SchemaDriftError):
        detect_era(["ride_id", "started_at", "ended_at"])


def test_station_name_normalisation():
    assert norm_name("Métro Mont-Royal (Rivard / Mont-Royal)") == norm_name("Metro Mont-Royal (Rivard / Mont-Royal)") == norm_name("METRO MONT-ROYAL (RIVARD / MONT-ROYAL)")


def test_era_c_epoch_ms_is_utc_converted_to_local():
    df = pd.DataFrame({"STARTSTATIONNAME": ["A"], "STARTSTATIONARRONDISSEMENT": ["x"], "STARTSTATIONLATITUDE": [45.5], "STARTSTATIONLONGITUDE": [-73.6],
                       "ENDSTATIONNAME": ["B"], "ENDSTATIONARRONDISSEMENT": ["x"], "ENDSTATIONLATITUDE": [45.5], "ENDSTATIONLONGITUDE": [-73.6],
                       "STARTTIMEMS": [1689368948000], "ENDTIMEMS": [1689369263000]})
    s = to_silver(df, "era_c", "t.csv")
    assert str(s["start_ts"].dt.tz) == config.TZ
    assert s["start_ts"].iloc[0].hour == 17          # 2023-07-14 21:09 UTC = 17:09 EDT
    assert s["duration_sec"].iloc[0] == 315


def test_cleaning_rules_count_what_they_fix():
    ts = pd.Series(pd.date_range("2023-06-01 08:00", periods=6, freq="h", tz=config.TZ))
    df = pd.DataFrame({"ride_id": list("abcdef"), "season": 2023, "month": 6, "start_ts": ts, "end_ts": ts + pd.Timedelta(minutes=10),
                       "duration_sec": [600, 600, 600, 600, 30, 600.0], "start_station_key": "name:a", "end_station_key": ["name:b"] * 5 + ["name:None"],
                       "start_lat": [45.5, -73.6, 45.5, 45.5, 45.5, 45.5], "start_lon": [-73.6, 45.5, -73.6, -73.6, -73.6, -73.6],
                       "end_lat": [45.5, 45.5, 0.0, 45.5, 45.5, 45.5], "end_lon": [-73.6, -73.6, 0.0, -73.6, -73.6, -73.6],
                       "is_member": np.nan, "source_file": "t", "schema_era": "era_c"})
    df.loc[3, "end_ts"] = df.loc[3, "start_ts"] - pd.Timedelta(hours=1)
    out, log = _clean(df)
    assert log["start_latlon_swapped"] == 1 and out.loc[1, "start_lat"] == 45.5
    assert log["end_coords_outside_mtl_nulled"] == 1 and np.isnan(out.loc[2, "end_lat"])
    assert log["end_before_start"] == 1 and log["duration_out_of_range"] == 1
    assert log["missing_end_station"] == 1 and out["end_station_key"].isna().sum() == 1
    RideSchema.validate(out)


def test_missing_start_station_is_dropped_and_counted():
    # real 2023 data has rides with a blank STARTSTATIONNAME; they are dropped and counted, not a run-stopping error
    ts = pd.Series(pd.date_range("2023-06-01 08:00", periods=4, freq="h", tz=config.TZ))
    df = pd.DataFrame({"ride_id": list("abcd"), "season": 2023, "month": 6, "start_ts": ts, "end_ts": ts + pd.Timedelta(minutes=10),
                       "duration_sec": 600.0, "start_station_key": pd.array(["name:a", None, "name:None", "name:a"], dtype="string"),
                       "end_station_key": "name:b", "start_lat": 45.5, "start_lon": -73.6, "end_lat": 45.5, "end_lon": -73.6,
                       "is_member": np.nan, "source_file": "t", "schema_era": "era_c"})
    out, log = _clean(df)
    assert log["missing_start_station_dropped"] == 2 and len(out) == 2
    RideSchema.validate(out)


def test_psi_detects_shift():
    rng = np.random.default_rng(0)
    a = rng.lognormal(6.6, .55, 50000); b = rng.lognormal(6.6, .55, 50000); c = rng.lognormal(6.35, .55, 50000)
    assert psi(a, b) < 0.02 and psi(a, c) > 0.08


@pytest.mark.skipif(not GT.exists(), reason="ground truth not distributed")
def test_sample_traps_match_ground_truth():
    gt = json.loads(GT.read_text(encoding="utf-8"))["planted_traps"]
    assert gt["era_a_cross_file_duplicates"] == 500 and gt["era_b_end_before_start"] == 300


# --------------------------------------------------------------------------------------------------------------
# Tests added for the fixes. AI-assisted (Claude) — reviewed and adapted by Konstantinos Nikopoulos.
# They run fully offline: the fixture points every path at a temporary folder and forces the JSONL + SQLite
# fallbacks, so they never touch data/, MongoDB Atlas or Neon.
from src import storage
from src.schema_registry import clean_code


@pytest.fixture
def local_stores(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ROOT", tmp_path); monkeypatch.setattr(config, "DATA", tmp_path / "data")
    monkeypatch.setattr(config, "BRONZE", tmp_path / "data" / "bronze"); monkeypatch.setattr(config, "SILVER", tmp_path / "data" / "silver")
    monkeypatch.setattr(config, "GOLD_SQLITE", tmp_path / "data" / "gold.db")
    monkeypatch.setattr(config, "MONGODB_URI", ""); monkeypatch.setattr(config, "DATABASE_URL", "")
    monkeypatch.setattr(config, "REQUIRE_REMOTE", False); monkeypatch.setattr(config, "GCS_BUCKET", "")
    for p in (config.BRONZE / "bixi", config.BRONZE / "weather", config.SILVER / "rides", config.SILVER / "weather"):
        p.mkdir(parents=True, exist_ok=True)
    storage.reset()
    yield tmp_path
    storage.reset()


def _era_b_file(path, n=300, seed=0):
    rng = np.random.default_rng(seed)
    start = pd.Timestamp("2021-06-01 07:00") + pd.to_timedelta(rng.integers(0, 20 * 86400, n), "s")
    dur = rng.integers(120, 3000, n)
    df = pd.DataFrame({"start_date": start.strftime("%Y-%m-%d %H:%M:%S"), "emplacement_pk_start": rng.integers(1, 30, n),
                       "end_date": (start + pd.to_timedelta(dur, "s")).strftime("%Y-%m-%d %H:%M:%S"),
                       "emplacement_pk_end": rng.integers(1, 30, n).astype(float), "duration_sec": dur, "is_member": rng.integers(0, 2, n)})
    df.loc[:4, "emplacement_pk_end"] = np.nan                   # 5 bikes never docked
    df.to_csv(path, index=False)
    return df


def test_missing_end_code_is_null_not_a_fake_station():
    """Fix 6: an empty end code must not become the station 'code:nan', and 6184.0 must equal 6184."""
    assert clean_code(pd.Series([6184, 6184.0, " 6184 ", None, np.nan, ""])).tolist()[:3] == ["6184"] * 3
    assert clean_code(pd.Series([None, np.nan, ""])).isna().all()
    raw = pd.DataFrame({"start_date": ["2021-06-01 08:00:00"] * 2, "emplacement_pk_start": [10, 11],
                        "end_date": ["2021-06-01 08:10:00"] * 2, "emplacement_pk_end": [12.0, np.nan],
                        "duration_sec": [600, 600], "is_member": [1, 0]})
    s = to_silver(raw, "era_b", "t.csv")
    assert s["end_station_key"].iloc[0] == "code:12" and pd.isna(s["end_station_key"].iloc[1])
    _, log = _clean(s)
    assert log["missing_end_station"] == 1


def test_unknown_file_is_detected_again_after_registration(local_stores):
    """Fix 3: a file registered as UNKNOWN must not stay UNKNOWN forever."""
    from src.bronze import register_file
    from src import schema_registry
    f = config.BRONZE / "bixi" / "new_format_2025.csv"
    pd.DataFrame({"ride_id": [1], "started_at": ["2025-06-01 08:00"]}).to_csv(f, index=False)
    with pytest.raises(SchemaDriftError):
        register_file(f)
    schema_registry.ERAS["era_test"] = {"ride_id", "started_at"}       # an engineer registers the new era
    try:
        doc = register_file(f)
        assert doc["schema_era"] == "era_test"
        assert storage.bronze_db()["file_manifest"].count_documents({}) == 1
        assert register_file(f)["schema_era"] == "era_test"             # and re-registering is a no-op
        assert storage.bronze_db()["file_manifest"].count_documents({}) == 1
    finally:
        del schema_registry.ERAS["era_test"]


def test_failing_gate_raises_quality_gate_error(local_stores):
    """Fix 4: a failed pandera check must raise QualityGateError and be recorded in dq_results."""
    from src.silver import process_rides_file, QualityGateError
    f = config.BRONZE / "bixi" / "2021_bad.csv"
    df = _era_b_file(f); df.loc[10:19, "is_member"] = 2; df.to_csv(f, index=False)
    with pytest.raises(QualityGateError, match="is_member"):
        process_rides_file(f)
    failed = storage.bronze_db()["dq_results"].find({"status": "gate_failed"})
    assert len(failed) == 1 and not list((config.SILVER / "rides").rglob("*.parquet"))


def test_run_twice_changes_nothing(local_stores):
    """Idempotency end to end on SQLite: same counts after a second run; exit code 0 both times."""
    from src.run_pipeline import main
    from sqlalchemy import text
    _era_b_file(config.BRONZE / "bixi" / "2021_rides.csv")
    pd.DataFrame({"pk": range(1, 30), "name": [f"S{i}" for i in range(1, 30)],
                  "latitude": 45.5, "longitude": -73.6}).to_csv(config.BRONZE / "bixi" / "2021_stations.csv", index=False)
    assert main(["--sample", "--skip-weather"]) == 0
    q = "SELECT count(*), sum(rides), count(member_share) FROM gold_daily_rides"
    with storage.gold_engine().connect() as c: before = c.execute(text(q)).fetchone()
    assert main(["--sample", "--skip-weather"]) == 0
    with storage.gold_engine().connect() as c: after = c.execute(text(q)).fetchone()
    assert tuple(before) == tuple(after) and before[1] == 300
    runs = storage.bronze_db()["pipeline_runs"].find({"step": "pipeline", "status": "ok"})
    assert len(runs) == 2


def test_remote_guard_refuses_fallback(local_stores, monkeypatch):
    """Fix 2: with REQUIRE_REMOTE=1 and no reachable store, the run must fail instead of using SQLite."""
    monkeypatch.setattr(config, "REQUIRE_REMOTE", True)
    with pytest.raises(RuntimeError, match="REQUIRE_REMOTE"):
        storage.gold_engine()


def test_weather_gaps_dst_and_overlap(local_stores):
    """Weather: missing hours stay NULL, re-fetched hours are dropped, the DST fall-back hour is kept twice."""
    from src.bronze import load_weather_file
    from src.silver import process_weather
    t = [x.strftime("%Y-%m-%dT%H:%M") for x in pd.date_range("2023-11-01", periods=30 * 24, freq="h")]
    i = t.index("2023-11-05T01:00"); t = t[:i + 1] + [t[i]] + t[i + 1:]          # 01:00 twice (EDT, then EST)
    t = t[:50] + t[56:]                                                           # six missing hours
    t = t + t[-24:]                                                               # 24-hour re-fetch overlap
    n = len(t); vals = [float(k % 30) for k in range(n - 24)]; vals += vals[-24:]
    h = {"time": t, **{v: vals for v in ["temperature_2m", "precipitation", "rain", "snowfall", "wind_speed_10m", "relative_humidity_2m"]}}
    f = config.BRONZE / "weather" / "open-meteo_2023-11.json"; f.write_text(json.dumps({"hourly": h}))
    load_weather_file(f)
    log = process_weather(2023, 11)["cleaning_log"]
    assert log["duplicate_hours"] == 24 and log["missing_hours_filled_nan"] == 6 and log["rows_out"] == 721
