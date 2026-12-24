"""Local SQLite cache and historical CSV reader for coach_platform."""

import csv
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from coach_platform.config import logger, settings


class CoachCache:
    """SQLite cache storing workouts, metrics, and day notes with upsert semantics."""

    def __init__(self, db_path: str | Path | None = None):
        raw_path = db_path if db_path is not None else settings.CACHE_DB_PATH
        self.db_path = Path(raw_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS workouts (
                    workout_id TEXT PRIMARY KEY,
                    workout_day TEXT NOT NULL,
                    title TEXT,
                    workout_type TEXT,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_workouts_day
                    ON workouts(workout_day);

                CREATE TABLE IF NOT EXISTS metrics (
                    timestamp TEXT NOT NULL,
                    metric_type TEXT NOT NULL,
                    value TEXT,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (timestamp, metric_type)
                );
                CREATE INDEX IF NOT EXISTS idx_metrics_ts
                    ON metrics(timestamp);

                CREATE TABLE IF NOT EXISTS day_notes (
                    note_id TEXT PRIMARY KEY,
                    note_date TEXT NOT NULL,
                    title TEXT,
                    description TEXT,
                    data_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_day_notes_date
                    ON day_notes(note_date);
                """
            )

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(timezone.utc).isoformat()

    def upsert_workouts(self, workouts: list[dict[str, Any]]) -> int:
        """Upsert workout records into the SQLite cache."""
        if not workouts:
            return 0
        now = self._now_iso()
        rows = []
        for w in workouts:
            w_id = w.get("workoutId") or w.get("workout_id")
            day = str(w.get("WorkoutDay") or w.get("workoutDay") or "")[:10]
            if not w_id:
                title_part = str(w.get("Title") or w.get("title") or "unknown")
                type_part = str(w.get("WorkoutType") or "")
                w_id = f"{day}:{type_part}:{title_part}"
            rows.append(
                (
                    str(w_id),
                    day,
                    str(w.get("Title") or w.get("title") or ""),
                    str(w.get("WorkoutType") or ""),
                    json.dumps(w, ensure_ascii=False),
                    now,
                )
            )

        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO workouts (
                    workout_id, workout_day, title, workout_type, data_json, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(workout_id) DO UPDATE SET
                    workout_day = excluded.workout_day,
                    title = excluded.title,
                    workout_type = excluded.workout_type,
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
        return len(rows)

    def get_workouts(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """Query cached workouts within [start_date, end_date] inclusive."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                SELECT data_json FROM workouts
                WHERE workout_day >= ? AND workout_day <= ?
                ORDER BY workout_day ASC, workout_id ASC
                """,
                (start_date[:10], end_date[:10]),
            )
            return [json.loads(row["data_json"]) for row in cur.fetchall()]

    def upsert_metrics(self, metrics: list[dict[str, Any]]) -> int:
        """Upsert metric records into the SQLite cache."""
        if not metrics:
            return 0
        now = self._now_iso()
        rows = []
        for m in metrics:
            ts = str(m.get("Timestamp") or m.get("timestamp") or "")
            m_type = str(m.get("Type") or m.get("type") or "")
            if not ts or not m_type:
                continue
            val = m.get("Value")
            rows.append(
                (
                    ts,
                    m_type,
                    "" if val is None else str(val),
                    json.dumps(m, ensure_ascii=False),
                    now,
                )
            )

        if not rows:
            return 0

        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO metrics
                    (timestamp, metric_type, value, data_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(timestamp, metric_type) DO UPDATE SET
                    value = excluded.value,
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
        return len(rows)

    def get_metrics(
        self,
        start_date: str,
        end_date: str,
        metric_types: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Query cached metrics within [start_date, end_date] inclusive."""
        start_prefix = start_date[:10]
        end_prefix = end_date[:10]
        query = """
            SELECT data_json FROM metrics
            WHERE substr(timestamp, 1, 10) >= ? AND substr(timestamp, 1, 10) <= ?
        """
        params: list[Any] = [start_prefix, end_prefix]
        if metric_types:
            placeholders = ",".join("?" for _ in metric_types)
            query += f" AND lower(metric_type) IN ({placeholders})"
            params.extend(t.lower() for t in metric_types)
        query += " ORDER BY timestamp ASC, metric_type ASC"

        with self._connect() as conn:
            cur = conn.execute(query, params)
            return [json.loads(row["data_json"]) for row in cur.fetchall()]

    def upsert_day_notes(self, notes: list[dict[str, Any]]) -> int:
        """Upsert day note records into the SQLite cache."""
        if not notes:
            return 0
        now = self._now_iso()
        rows = []
        for n in notes:
            note_id = n.get("note_id") or n.get("workoutId")
            note_date = str(n.get("date") or n.get("workoutDay") or "")[:10]
            if not note_id:
                note_id = f"{note_date}:{n.get('title', 'note')}"
            # Avoid storing bulky raw_data twice if unnecessary, keep note fields
            serializable = {k: v for k, v in n.items() if k != "raw_data"}
            rows.append(
                (
                    str(note_id),
                    note_date,
                    str(n.get("title") or ""),
                    str(n.get("description") or ""),
                    json.dumps(serializable, ensure_ascii=False),
                    now,
                )
            )

        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO day_notes
                    (note_id, note_date, title, description, data_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(note_id) DO UPDATE SET
                    note_date = excluded.note_date,
                    title = excluded.title,
                    description = excluded.description,
                    data_json = excluded.data_json,
                    updated_at = excluded.updated_at
                """,
                rows,
            )
        return len(rows)

    def get_day_notes(self, start_date: str, end_date: str) -> list[dict[str, Any]]:
        """Query cached day notes within [start_date, end_date] inclusive."""
        with self._connect() as conn:
            cur = conn.execute(
                """
                SELECT data_json FROM day_notes
                WHERE note_date >= ? AND note_date <= ?
                ORDER BY note_date ASC, note_id ASC
                """,
                (start_date[:10], end_date[:10]),
            )
            return [json.loads(row["data_json"]) for row in cur.fetchall()]


def load_historical_workouts_csv(
    data_dir: str | Path | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    """Load historical `202*-workouts.csv` exports from HISTORICAL_DATA_DIR."""
    base = Path(data_dir if data_dir is not None else settings.HISTORICAL_DATA_DIR)
    if not base.exists() or not base.is_dir():
        return []

    records: list[dict[str, Any]] = []
    for csv_path in sorted(base.glob("202*-workouts.csv")):
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    day = (row.get("WorkoutDay") or "")[:10]
                    if start_date and day and day < start_date[:10]:
                        continue
                    if end_date and day and day > end_date[:10]:
                        continue
                    records.append(dict(row))
        except Exception as exc:
            logger.warning(f"Failed to read historical CSV {csv_path}: {exc}")
    return records


def load_historical_metrics_csv(
    data_dir: str | Path | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
) -> list[dict[str, Any]]:
    """Load historical `202*-metrics.csv` exports from HISTORICAL_DATA_DIR."""
    base = Path(data_dir if data_dir is not None else settings.HISTORICAL_DATA_DIR)
    if not base.exists() or not base.is_dir():
        return []

    records: list[dict[str, Any]] = []
    for csv_path in sorted(base.glob("202*-metrics.csv")):
        try:
            with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    day = (row.get("Timestamp") or "")[:10]
                    if start_date and day and day < start_date[:10]:
                        continue
                    if end_date and day and day > end_date[:10]:
                        continue
                    records.append(dict(row))
        except Exception as exc:
            logger.warning(f"Failed to read historical CSV {csv_path}: {exc}")
    return records
