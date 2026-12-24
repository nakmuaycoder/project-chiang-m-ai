# ⛰️ Gemini Coach (Project Chiang M-AI v2)

![Python](https://img.shields.io/badge/python-3.12+-blue.svg)
![uv](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/uv/main/assets/badge/v0.json)
![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)
![License](https://img.shields.io/badge/license-MIT-green)
![CI](https://github.com/nakmuaycoder/project-chiang-m-ai/actions/workflows/ci.yml/badge.svg)

**Gemini Coach v2** refactors the legacy CLI (preserved on git tag `v1-legacy-cli`) into an **MCP server** (`coach-platform`) backed by TrainingPeaks, local SQLite caching, deterministic coaching analytics, a Hom Mali rice nutrition engine, and strength-workout management — paired with optional Free Mobile SMS notifications (`freeMobileSMS[mcp]`).

> [!TIP]
> **Technical Series**: [Project Chiang M-AI](https://nakmuaycoder.github.io/nakmuaycoder-r-d-lab/posts/project-chiang-m-ai/)
> - Use git tag `v1-legacy-cli` (or episode tags such as `episode-10-v1.2.0`, `episode-5-v1.1.0`, `episode-4-v1.0.0`) to browse the earlier CLI implementation.

---

## 🏗️ Architecture

```text
Antigravity / MCP Client
├── coach-platform (FastMCP, stdio)
│   ├── TrainingPeaks provider (ISportPlatform ABC — ready for Intervals.icu)
│   ├── TrainingPeaks Strength provider + exercise catalog (exercises.json)
│   ├── SQLite local cache (data/coach_cache.sqlite) + historical CSV reader
│   ├── Deterministic analytics (CTL/ATL/TSB/ACWR, HRV z-score, smoothed weight trend)
│   └── Nutrition engine (morning_plan / evening_actual, Hom Mali rice math)
└── free-mobile-sms (external MCP via freeMobileSMS[mcp])
    ├── list_recipients()
    └── send_sms(message, recipient=None, dry_run=False)
```

> **Note:** The companion Antigravity plugin manifest (`plugin.json`), coaching rules (`rules/AGENTS.md`), and skills (`season-planner`, `daily-adaptation`, `nutrition-coach`) live in the companion PR `#10` (`feat/coach-skills` → `feat/plugin-v2`).

---

## 🚀 Installation

### Prerequisites

- **Python 3.12+**
- **[uv](https://github.com/astral-sh/uv)**

### Setup

```bash
git clone https://github.com/nakmuaycoder/project-chiang-m-ai.git
cd project-chiang-m-ai
uv sync --dev
```

This installs the `coach_platform` package and registers the `coach-platform-mcp` console script.

---

## ⚙️ Configuration

Create a `.env` file (never commit it) with the environment variables read by `coach_platform.config.Settings`:

```env
# TrainingPeaks session cookie (TP_AUTH_COOKIE, TRAININGPEAKS_COOKIE, or TP_COOKIE)
TP_AUTH_COOKIE=your_production_tp_auth_cookie

# Optional settings (defaults shown)
API_TIMEOUT=15
COACH_PLATFORM=trainingpeaks
CACHE_DB_PATH=data/coach_cache.sqlite
HISTORICAL_DATA_DIR=.
WELLNESS_HISTORY_DAYS=30

# Nutrition baselines (grams)
BASE_RICE_MEAL=120
BASE_OATS=60

# Free Mobile SMS (used by the external free-mobile-sms MCP server)
FREE_MOBILE_USER=your_free_mobile_user_id
FREE_MOBILE_PASS=your_free_mobile_api_key
# Or multi-recipient:
# FREE_MOBILE_RECIPIENTS='[{"user":"...","pass":"...","lang":"fr","name":"perso"}]'
```

### MCP Configuration (`mcp_config.json`)

The repo ships with [mcp_config.json](mcp_config.json):

```json
{
  "mcpServers": {
    "coach-platform": {
      "command": "uv",
      "args": ["run", "coach-platform-mcp"]
    },
    "free-mobile-sms": {
      "command": "uvx",
      "args": [
        "--from",
        "freeMobileSMS[mcp] @ git+https://github.com/nakmuaycoder/freeMobileSMS.git",
        "free-mobile-sms-mcp"
      ]
    }
  }
}
```

Run the server directly over stdio if needed:

```bash
uv run coach-platform-mcp
```

---

## 🧰 MCP Tools (`coach-platform`)

All write tools default to **`dry_run=True`**, validate workouts with Pydantic before calling TrainingPeaks, and refuse to modify or delete past or already-completed workouts (`totalTime > 0`). On HTTP `401`/`403` (or missing cookie), tools return a structured `{"error": "auth_expired", ...}` payload.

### Sync & Read

| Tool | Purpose |
| :--- | :--- |
| `sync_data(start_date, end_date)` | Bulk-syncs workouts, metrics, and day notes into SQLite cache; returns compact counts only. |
| `get_workouts(start_date, end_date, detail="compact"\|"full", source="live"\|"cache")` | Lists workouts (`compact` strips empty fields to save tokens). |
| `get_metrics(start_date, end_date, metric_types=None, source="live"\|"cache")` | Fetches wellness metrics (HRV, RHR, sleep, weight, % fat, etc.). |
| `get_day_notes(start_date, end_date=None)` | Fetches TrainingPeaks Day Notes. |

### Deterministic Analytics & Nutrition

| Tool | Purpose |
| :--- | :--- |
| `get_readiness_report(days=30)` | Computes HRV 7d vs baseline z-score, RHR delta, sleep avg, CTL/ATL/TSB/ACWR, health flags, and `green`/`amber`/`red` status. |
| `get_weight_trend(days=28)` | Computes smoothed 7d vs prior-7d rolling averages and slope for weight & % fat (ignores single-day noise). |
| `get_season_summary(start_date, end_date, group_by="month"\|"week")` | Aggregates hours, TSS, D+, sport split, long sessions (>3h), and injury/sickness periods (reads SQLite + historical `202*-*.csv` exports). |
| `calculate_daily_nutrition(date, mode="morning_plan"\|"evening_actual", base_rice_meal=None, base_oats=None)` | Calculates oats, intra-workout carbs, and Hom Mali cooked/dry rice targets; `evening_actual` adjusts dinner based on actual vs planned effort. |

### Bulk Writes & Day Notes

| Tool | Purpose |
| :--- | :--- |
| `bulk_upsert_workouts(workouts, dry_run=True)` | Validates and creates/updates multiple workouts in one call. |
| `bulk_upsert_workouts_from_file(file_path, dry_run=True)` | Loads a training block JSON file and bulk-upserts it. |
| `delete_workout(workout_id, dry_run=True)` | Deletes a future, uncompleted workout. |
| `bulk_upsert_day_notes(notes, dry_run=True)` | Creates or updates Day Notes in bulk (e.g., daily nutrition plans). |

### Strength Workouts

| Tool | Purpose |
| :--- | :--- |
| `search_exercises(...)` | Searches the bundled TrainingPeaks exercise catalog (`exercises.json`). |
| `get_strength_workouts(start_date, end_date)` | Lists strength workouts in a date range. |
| `get_strength_workout(workout_id)` | Retrieves a single strength workout with sets/reps/loads. |
| `upsert_strength_workout(..., dry_run=True)` | Creates or updates a structured strength workout. |
| `delete_strength_workout(workout_id, dry_run=True)` | Deletes a future, uncompleted strength workout. |

---

## 📂 Project Structure

```text
.
├── mcp_config.json
├── pyproject.toml
├── mcp_servers/coach_platform/
│   ├── config.py                   # Pydantic Settings + stderr-safe logging
│   ├── models.py                   # Run / Ride / Strength Pydantic models & zones
│   ├── cache.py                    # SQLite cache + historical CSV loader
│   ├── analytics.py                # Readiness, weight trend, season summary
│   ├── nutrition_engine.py         # Hom Mali rice & FR/EN/TH formatting
│   ├── server.py                   # FastMCP server (17 tools)
│   └── providers/
│       ├── base.py                 # ISportPlatform ABC & PlatformAuthError
│       ├── trainingpeaks.py        # TrainingPeaks REST client
│       ├── trainingpeaks_strength.py
│       └── exercises.json
├── docs/seasonal_planning_prompt.md
└── tests/
```

---

## 🧪 Development

```bash
uv run pytest -v
uv run ruff check .
uv run ruff format --check .
```

Or via `Makefile` (`make test`, `make lint`, `make format`).

---

## 📝 License

MIT License — see [LICENSE](LICENSE) for details.
