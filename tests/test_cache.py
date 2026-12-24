"""Unit tests for coach_platform.cache."""

import csv

from coach_platform.cache import (
    CoachCache,
    load_historical_metrics_csv,
    load_historical_workouts_csv,
)


def test_sqlite_cache_upsert_and_query(tmp_path):
    db_file = tmp_path / "nested" / "coach_cache.sqlite"
    cache = CoachCache(db_path=db_file)
    assert db_file.exists()

    # Upsert workout twice (second updates title)
    cache.upsert_workouts(
        [
            {
                "workoutId": 101,
                "WorkoutDay": "2026-03-01",
                "Title": "Easy Run",
                "WorkoutType": "Run",
                "TSS": 50,
            }
        ]
    )
    cache.upsert_workouts(
        [
            {
                "workoutId": 101,
                "WorkoutDay": "2026-03-01",
                "Title": "Easy Run Updated",
                "WorkoutType": "Run",
                "TSS": 55,
            }
        ]
    )
    workouts = cache.get_workouts("2026-03-01", "2026-03-02")
    assert len(workouts) == 1
    assert workouts[0]["Title"] == "Easy Run Updated"

    # Metrics upsert & filter (including ISO-8601 'T' timestamp on end_date)
    cache.upsert_metrics(
        [
            {"Timestamp": "2026-03-01 00:00:00", "Type": "HRV", "Value": "62"},
            {"Timestamp": "2026-03-01T08:00:00", "Type": "Pulse", "Value": "48"},
            {"Timestamp": "2026-03-01 00:00:00", "Type": "Weight", "Value": "71.5"},
        ]
    )
    hrv_only = cache.get_metrics("2026-03-01", "2026-03-01", metric_types=["hrv"])
    assert len(hrv_only) == 1
    assert hrv_only[0]["Value"] == "62"

    pulse_iso = cache.get_metrics("2026-03-01", "2026-03-01", metric_types=["pulse"])
    assert len(pulse_iso) == 1
    assert pulse_iso[0]["Value"] == "48"

    # Day notes upsert
    cache.upsert_day_notes(
        [
            {
                "note_id": 201,
                "date": "2026-03-01",
                "title": "Rice Plan",
                "description": "240g",
                "raw_data": {"ignored": True},
            }
        ]
    )
    notes = cache.get_day_notes("2026-03-01", "2026-03-01")
    assert len(notes) == 1
    assert notes[0]["title"] == "Rice Plan"
    assert "raw_data" not in notes[0]


def test_historical_csv_loading_and_missing_dir(tmp_path):
    assert load_historical_workouts_csv(tmp_path / "missing") == []
    assert load_historical_metrics_csv(tmp_path / "missing") == []

    w_csv = tmp_path / "2025-workouts.csv"
    with w_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["WorkoutDay", "Title", "WorkoutType", "TSS"]
        )
        writer.writeheader()
        writer.writerow(
            {
                "WorkoutDay": "2025-05-01",
                "Title": "Trail",
                "WorkoutType": "Run",
                "TSS": 120,
            }
        )
        writer.writerow(
            {
                "WorkoutDay": "2025-08-01",
                "Title": "Peak",
                "WorkoutType": "Run",
                "TSS": 220,
            }
        )

    m_csv = tmp_path / "2025-metrics.csv"
    with m_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["Timestamp", "Type", "Value"])
        writer.writeheader()
        writer.writerow(
            {"Timestamp": "2025-05-01 00:00:00", "Type": "HRV", "Value": "58"}
        )

    loaded_w = load_historical_workouts_csv(
        tmp_path, start_date="2025-04-01", end_date="2025-06-01"
    )
    assert len(loaded_w) == 1
    assert loaded_w[0]["Title"] == "Trail"

    loaded_m = load_historical_metrics_csv(tmp_path)
    assert len(loaded_m) == 1
    assert loaded_m[0]["Value"] == "58"
