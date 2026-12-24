"""Unit tests for coach_platform.nutrition_engine."""

from coach_platform.nutrition_engine import (
    HOM_MALI_RATIO,
    calculate_daily_nutrition,
    calculate_rice_plan,
    format_rice_plan_message,
    parse_rice_note_text,
    sanitize_for_free_mobile_sms,
)


def test_sanitize_for_free_mobile_sms():
    raw = "🍚 Plan Repas\n\n🛋️ Repos\n\n🍌 1 Banane\n\n⚖️ TOTAL: 300g"
    out = sanitize_for_free_mobile_sms(raw)
    assert "[RIZ]" in out
    assert "[Repos]" in out
    assert "[Total]" in out
    assert "\n\n" not in out


def test_calculate_rice_plan_rest_day():
    plan = calculate_rice_plan("2026-02-02", [], base_rice_meal=120, base_oats=60)
    assert plan["cat_key"] == "rest"
    assert plan["total_rice_cuit"] == 240
    assert plan["total_rice_cru"] == int(240 / HOM_MALI_RATIO)


def test_calculate_daily_nutrition_morning_and_evening_actual():
    # Planned light (1h, TSS 50), actual high volume (3.5h, TSS 210, D+ 1300)
    workouts = [
        {
            "PlannedDuration": 1.0,
            "PlannedTSS": 50,
            "PlannedElevation": 100,
            "TimeTotalInHours": 3.5,
            "TSS": 210,
            "Elevation": 1300,
            "Energy": 2200,
        }
    ]
    morning = calculate_daily_nutrition(
        "2026-02-02", workouts, mode="morning_plan", base_rice_meal=120, base_oats=60
    )
    assert morning["mode"] == "morning_plan"
    assert morning["plan"]["cat_key"] == "light"
    assert morning["plan"]["diner"] == 160

    evening = calculate_daily_nutrition(
        "2026-02-02", workouts, mode="evening_actual", base_rice_meal=120, base_oats=60
    )
    assert evening["mode"] == "evening_actual"
    assert evening["planned_plan"]["cat_key"] == "light"
    assert evening["actual_plan"]["cat_key"] == "high"
    # Planned total = 140 + 160 = 300; actual total = 220 + 250 = 470 -> delta = +170g
    assert evening["delta"]["diner_rice_g"] == 170
    assert evening["adjusted_plan"]["diner"] == 160 + 170
    assert evening["delta"]["actual_energy_kcal"] == 2200
    assert "Ajustement soir" in evening["message"]


def test_parse_and_format_rice_note():
    plan = calculate_rice_plan(
        "2026-02-03",
        [{"totalTimePlanned": 2.5, "tssPlanned": 140, "elevationGainPlanned": 500}],
        base_rice_meal=120,
        base_oats=60,
    )
    title, msg = format_rice_plan_message(plan, lang="fr", for_sms=False)
    assert "Plan Repas Demain" in title
    parsed = parse_rice_note_text(msg, "2026-02-03")
    assert parsed["cat_key"] == "moderate"
    assert parsed["midi"] == plan["midi"]
    assert parsed["diner"] == plan["diner"]
