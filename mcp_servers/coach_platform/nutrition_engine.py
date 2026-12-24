"""Daily carbohydrate calculation, Hom Mali rice math, and evening adjustments."""

import re
from datetime import datetime
from typing import Any, Literal

from coach_platform.config import settings

SUPPORTED_LANGUAGES = ["fr", "en", "th"]

# Hom Mali Rice Cooker ratio: 1g dry Hom Mali rice yields ~2.35g cooked rice.
HOM_MALI_RATIO = 2.35

NUTRITION_TRANSLATIONS = {
    "fr": {
        "title_prefix": "Plan Repas Demain",
        "header": "PLAN NUTRITION DEMAIN - {date}",
        "category_label": "Catégorie",
        "duration": "Durée",
        "dplus": "D+",
        "breakdown_header": "RÉPARTITION NUTRITION DEMAIN :",
        "breakfast": "Petit-déjeuner : {oats}g Flocons d'Avoine",
        "intra": "Pendant l'effort : {intra}g Glucides (Boisson d'effort & Gels)",
        "intra_rest": "Pendant l'effort : 0g (Repos)",
        "lunch": "Déjeuner (Midi) : {midi}g Riz Hom Mali Cuit",
        "snack": "Collation 16h : 1 Banane (~25g glucides)",
        "snack_rest": "Collation 16h : Repos (0g)",
        "dinner": "Dîner (Soir) : {diner}g Riz Hom Mali Cuit",
        "total": (
            "TOTAL RIZ HOM MALI DEMAIN : {total_cuit}g Cuit "
            "(~{total_cru}g Sec Rice Cooker)"
        ),
        "no_note": "Plan Riz ({date}) : Aucune note trouvée sur TrainingPeaks.",
        "categories": {
            "rest": "🛋️ Repos / Récupération",
            "light": "🏃 Séance Léger / Maintien",
            "moderate": "⛰️ Séance Modérée / 2h30 Figuerolles",
            "high": "💣 Gros Volume / D+",
            "peak": "👑 PEAK 100-MILES / Ultra",
        },
    },
    "en": {
        "title_prefix": "Tomorrow Rice Plan",
        "header": "TOMORROW NUTRITION PLAN - {date}",
        "category_label": "Category",
        "duration": "Duration",
        "dplus": "D+",
        "breakdown_header": "TOMORROW NUTRITION BREAKDOWN:",
        "breakfast": "Breakfast: {oats}g Rolled Oats",
        "intra": "During Workout: {intra}g Carbs (Sports Drink & Gels)",
        "intra_rest": "During Workout: 0g (Rest)",
        "lunch": "Lunch: {midi}g Cooked Hom Mali Rice",
        "snack": "Afternoon Snack (4PM): 1 Banana (~25g carbs)",
        "snack_rest": "Afternoon Snack (4PM): Rest (0g)",
        "dinner": "Dinner: {diner}g Cooked Hom Mali Rice",
        "total": (
            "TOTAL HOM MALI RICE TOMORROW: {total_cuit}g Cooked "
            "(~{total_cru}g Dry Rice Cooker)"
        ),
        "no_note": "Rice Plan ({date}): No note found on TrainingPeaks.",
        "categories": {
            "rest": "🛋️ Rest / Recovery",
            "light": "🏃 Light Session / Maintenance",
            "moderate": "⛰️ Moderate Session / 2h30 Figuerolles",
            "high": "💣 High Volume / Elevation",
            "peak": "👑 PEAK 100-MILES / Ultra",
        },
    },
    "th": {
        "title_prefix": "แผนข้าวสำหรับพรุ่งนี้",
        "header": "แผนโภชนาการสำหรับพรุ่งนี้ - {date}",
        "category_label": "ประเภท",
        "duration": "ระยะเวลา",
        "dplus": "ความชัน",
        "breakdown_header": "ตารางโภชนาการสำหรับพรุ่งนี้:",
        "breakfast": "มื้อเช้า: ข้าวโอ๊ต {oats}g",
        "intra": "ระหว่างออกกำลังกาย: คาร์บ {intra}g (เครื่องดื่มเกลือแร่ & เจล)",
        "intra_rest": "ระหว่างออกกำลังกาย: 0g (พักผ่อน)",
        "lunch": "มื้อเที่ยง: ข้าวหอมมะลิสุก {midi}g",
        "snack": "อาหารว่าง (16:00 น.): กล้วย 1 ลูก (~25g คาร์บ)",
        "snack_rest": "อาหารว่าง (16:00 น.): พักผ่อน (0g)",
        "dinner": "มื้อเย็น: ข้าวหอมมะลิสุก {diner}g",
        "total": (
            "รวมข้าวหอมมะลิสำหรับพรุ่งนี้: {total_cuit}g สุก (~ข้าวสาร {total_cru}g หม้อหุงข้าว)"
        ),
        "no_note": "แผนข้าว ({date}): ไม่พบโน้ตบน TrainingPeaks",
        "categories": {
            "rest": "🛋️ พักผ่อน / ฟื้นฟู",
            "light": "🏃 ออกกำลังกายเบาๆ / ประคอง",
            "moderate": "⛰️ ออกกำลังกายปานกลาง / 2ชม.30 Figuerolles",
            "high": "💣 ปริมาณมาก / ความชันสูง",
            "peak": "👑 พีค 100 ไมล์ / อัลตร้า",
        },
    },
}


def _to_num(val: Any) -> float:
    if val is None or val == "":
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def sanitize_for_free_mobile_sms(text: str) -> str:
    """Strip emojis and normalize whitespace for Free Mobile SMS API."""
    replacements = {
        "🍚": "[RIZ]",
        "🎯": "[PLAN]",
        "🌅": "[Matin]",
        "⚡": "[Effort]",
        "☀️": "[Midi]",
        "🍌": "[16h]",
        "🍎": "[16h]",
        "🌙": "[Soir]",
        "⚖️": "[Total]",
        "⚖": "[Total]",
        "🛋️": "[Repos]",
        "🛋": "[Repos]",
        "🏃": "[Courir]",
        "⛰️": "[Trail]",
        "⛰": "[Trail]",
        "💣": "[Volume]",
        "👑": "[Peak]",
        "📱": "",
        "🔑": "",
        "⚠️": "",
        "️": "",
    }
    for emoji, replacement in replacements.items():
        text = text.replace(emoji, replacement)

    while "\n\n" in text:
        text = text.replace("\n\n", "\n")

    return re.sub(r"[\U00010000-\U0010ffff]", "", text)


def _compute_plan_from_totals(
    day_str: str,
    total_dur: float,
    total_tss: float,
    total_dplus: float,
    base_rice_meal: int,
    base_oats: int,
) -> dict[str, Any]:
    dt = datetime.strptime(day_str[:10], "%Y-%m-%d")
    is_weekend = dt.weekday() >= 5

    oats_breakfast = base_oats
    if total_dur == 0 or total_tss == 0:
        cat_key = "rest"
        intra_carbs = 0
        has_snack = False
        midi = base_rice_meal
        diner = base_rice_meal
    elif total_dur <= 1.25 and total_tss < 75:
        cat_key = "light"
        intra_carbs = 30
        has_snack = True
        if is_weekend:
            oats_breakfast = base_oats + 10
            midi = base_rice_meal + 40
            diner = base_rice_meal + 20
        else:
            midi = base_rice_meal + 20
            diner = base_rice_meal + 40
    elif total_dur <= 2.6 or (total_tss < 160 and total_dplus < 1000):
        cat_key = "moderate"
        intra_carbs = 120
        has_snack = True
        if is_weekend:
            oats_breakfast = base_oats + 20
            midi = base_rice_meal + 60
            diner = base_rice_meal + 60
        else:
            midi = base_rice_meal + 60
            diner = base_rice_meal + 100
    elif total_dur <= 4.0 or (total_tss < 260 and total_dplus < 1800):
        cat_key = "high"
        intra_carbs = 200
        has_snack = True
        if is_weekend:
            oats_breakfast = base_oats + 20
            midi = base_rice_meal + 100
            diner = base_rice_meal + 100
        else:
            midi = base_rice_meal + 100
            diner = base_rice_meal + 130
    else:
        cat_key = "peak"
        intra_carbs = 300
        has_snack = True
        if is_weekend:
            oats_breakfast = base_oats + 30
            midi = base_rice_meal + 130
            diner = base_rice_meal + 160
        else:
            midi = base_rice_meal + 140
            diner = base_rice_meal + 180

    total_rice_cuit = midi + diner
    total_rice_cru = int(total_rice_cuit / HOM_MALI_RATIO)

    return {
        "day": day_str[:10],
        "cat_key": cat_key,
        "oats_breakfast": oats_breakfast,
        "intra_carbs": intra_carbs,
        "has_snack": has_snack,
        "midi": midi,
        "diner": diner,
        "total_rice_cuit": total_rice_cuit,
        "total_rice_cru": total_rice_cru,
        "total_dur": round(total_dur, 2),
        "total_tss": round(total_tss, 1),
        "total_dplus": int(total_dplus),
    }


def _sum_planned(workouts: list[dict[str, Any]]) -> tuple[float, float, float]:
    total_dur = sum(
        _to_num(w.get("totalTimePlanned") or w.get("PlannedDuration")) for w in workouts
    )
    total_tss = sum(
        _to_num(w.get("tssPlanned") or w.get("PlannedTSS")) for w in workouts
    )
    total_dplus = sum(
        _to_num(w.get("elevationGainPlanned") or w.get("PlannedElevation"))
        for w in workouts
    )
    return total_dur, total_tss, total_dplus


def _sum_actual(workouts: list[dict[str, Any]]) -> tuple[float, float, float, float]:
    total_dur = sum(
        _to_num(w.get("totalTime") or w.get("TimeTotalInHours")) for w in workouts
    )
    total_tss = sum(_to_num(w.get("tssActual") or w.get("TSS")) for w in workouts)
    total_dplus = sum(
        _to_num(w.get("elevationGain") or w.get("Elevation")) for w in workouts
    )
    total_energy = sum(_to_num(w.get("energy") or w.get("Energy")) for w in workouts)
    return total_dur, total_tss, total_dplus, total_energy


def calculate_rice_plan(
    day_str: str,
    workouts: list[dict[str, Any]],
    base_rice_meal: int | None = None,
    base_oats: int | None = None,
) -> dict[str, Any]:
    """Calculate daily rice/oats/carb targets using planned (or actual) values."""
    rice = base_rice_meal if base_rice_meal is not None else settings.BASE_RICE_MEAL
    oats = base_oats if base_oats is not None else settings.BASE_OATS

    total_tss = sum(
        _to_num(
            w.get("tssPlanned")
            or w.get("PlannedTSS")
            or w.get("tssActual")
            or w.get("TSS")
        )
        for w in workouts
    )
    total_dur = sum(
        _to_num(
            w.get("totalTimePlanned")
            or w.get("PlannedDuration")
            or w.get("totalTime")
            or w.get("TimeTotalInHours")
        )
        for w in workouts
    )
    total_dplus = sum(
        _to_num(
            w.get("elevationGainPlanned")
            or w.get("PlannedElevation")
            or w.get("elevationGain")
            or w.get("Elevation")
        )
        for w in workouts
    )

    return _compute_plan_from_totals(
        day_str, total_dur, total_tss, total_dplus, rice, oats
    )


def calculate_daily_nutrition(
    day_str: str,
    workouts: list[dict[str, Any]],
    mode: Literal["morning_plan", "evening_actual"] = "morning_plan",
    base_rice_meal: int | None = None,
    base_oats: int | None = None,
    lang: str = "fr",
    for_sms: bool = False,
) -> dict[str, Any]:
    """Compute morning planned nutrition or evening dinner-adjusted nutrition."""
    rice = base_rice_meal if base_rice_meal is not None else settings.BASE_RICE_MEAL
    oats = base_oats if base_oats is not None else settings.BASE_OATS

    p_dur, p_tss, p_dplus = _sum_planned(workouts)
    planned_plan = _compute_plan_from_totals(day_str, p_dur, p_tss, p_dplus, rice, oats)

    if mode == "morning_plan":
        title, message = format_rice_plan_message(
            planned_plan, lang=lang, for_sms=for_sms
        )
        return {
            "date": day_str[:10],
            "mode": mode,
            "plan": planned_plan,
            "title": title,
            "message": message,
        }

    # Evening actual mode: compare realized vs planned and adjust dinner cooked rice
    a_dur, a_tss, a_dplus, a_energy = _sum_actual(workouts)
    actual_plan = _compute_plan_from_totals(day_str, a_dur, a_tss, a_dplus, rice, oats)

    rice_delta = actual_plan["total_rice_cuit"] - planned_plan["total_rice_cuit"]
    min_diner = max(60, rice - 40)
    adjusted_diner = max(min_diner, planned_plan["diner"] + rice_delta)
    applied_diner_delta = adjusted_diner - planned_plan["diner"]

    adjusted_total_cuit = planned_plan["midi"] + adjusted_diner
    adjusted_plan = {
        **planned_plan,
        "cat_key": actual_plan["cat_key"],
        "diner": adjusted_diner,
        "total_rice_cuit": adjusted_total_cuit,
        "total_rice_cru": int(adjusted_total_cuit / HOM_MALI_RATIO),
        "total_dur": actual_plan["total_dur"],
        "total_tss": actual_plan["total_tss"],
        "total_dplus": actual_plan["total_dplus"],
    }

    title, base_message = format_rice_plan_message(
        adjusted_plan, lang=lang, for_sms=for_sms
    )
    delta_info = {
        "duration_h": round(a_dur - p_dur, 2),
        "tss": round(a_tss - p_tss, 1),
        "elevation_m": int(round(a_dplus - p_dplus)),
        "diner_rice_g": applied_diner_delta,
        "total_rice_cuit_g": adjusted_total_cuit - planned_plan["total_rice_cuit"],
        "actual_energy_kcal": int(round(a_energy)) if a_energy > 0 else None,
    }
    adjustment_note = (
        f"\n[Ajustement soir] Dîner {planned_plan['diner']}g -> {adjusted_diner}g "
        f"({applied_diner_delta:+d}g riz cuit | ΔTSS {delta_info['tss']:+.1f} | "
        f"ΔDurée {delta_info['duration_h']:+.2f}h)"
    )
    if for_sms:
        adjustment_note = sanitize_for_free_mobile_sms(adjustment_note)

    return {
        "date": day_str[:10],
        "mode": mode,
        "planned_plan": planned_plan,
        "actual_plan": actual_plan,
        "adjusted_plan": adjusted_plan,
        "delta": delta_info,
        "title": title,
        "message": f"{base_message}{adjustment_note}",
    }


def parse_rice_note_text(raw_text: str, day_str: str) -> dict[str, Any]:
    """Extract numerical nutrition plan values from TP Day Note text."""
    oats_match = re.search(
        r"(?:Petit-déjeuner|Breakfast|มื้อเช้า)\s*:\s*(?:ข้าวโอ๊ต\s*)?(\d+)g",
        raw_text,
        re.IGNORECASE,
    )
    intra_match = re.search(
        r"(?:Pendant l'effort|During Workout|ระหว่างออกกำลังกาย)"
        r"\s*:\s*(?:คาร์บ\s*)?(\d+)g",
        raw_text,
        re.IGNORECASE,
    )
    midi_match = re.search(
        r"(?<![a-zA-Z-])(?:Déjeuner|Lunch|มื้อเที่ยง)[^:\n]*:?\s*[^\d\n]*(\d+)g",
        raw_text,
        re.IGNORECASE,
    )
    diner_match = re.search(
        r"(?:Dîner|Dinner|มื้อเย็น)[^:\n]*:?\s*[^\d\n]*(\d+)g",
        raw_text,
        re.IGNORECASE,
    )
    dur_match = re.search(
        r"(?:Durée|Duration|ระยะเวลา)\s*:\s*([\d\.]+)h?",
        raw_text,
        re.IGNORECASE,
    )
    tss_match = re.search(r"TSS\s*:\s*([\d\.]+)", raw_text, re.IGNORECASE)
    dplus_match = re.search(
        r"(?:D\+|Elevation|ความชัน)\s*:\s*(\d+)m?",
        raw_text,
        re.IGNORECASE,
    )

    oats = int(oats_match.group(1)) if oats_match else 60
    intra = int(intra_match.group(1)) if intra_match else 0
    midi = int(midi_match.group(1)) if midi_match else 150
    diner = int(diner_match.group(1)) if diner_match else 180
    dur = float(dur_match.group(1)) if dur_match else 0.0
    tss = float(tss_match.group(1)) if tss_match else 0.0
    dplus = int(dplus_match.group(1)) if dplus_match else 0

    cat_key = "rest"
    if any(k in raw_text for k in ["Léger", "Maintenance", "Light", "เบา"]):
        cat_key = "light"
    elif any(k in raw_text for k in ["Modérée", "Moderate", "Figuerolles", "ปานกลาง"]):
        cat_key = "moderate"
    elif any(k in raw_text for k in ["Volume", "Gros", "High", "ปริมาณมาก"]):
        cat_key = "high"
    elif any(k in raw_text for k in ["PEAK", "Ultra", "พีค"]):
        cat_key = "peak"

    tot_cuit = midi + diner
    return {
        "day": day_str[:10],
        "cat_key": cat_key,
        "oats_breakfast": oats,
        "intra_carbs": intra,
        "has_snack": dur > 0,
        "midi": midi,
        "diner": diner,
        "total_rice_cuit": tot_cuit,
        "total_rice_cru": int(tot_cuit / HOM_MALI_RATIO),
        "total_dur": dur,
        "total_tss": tss,
        "total_dplus": dplus,
    }


def format_rice_plan_message(
    plan: dict[str, Any], lang: str = "fr", for_sms: bool = False
) -> tuple[str, str]:
    """Format nutrition plan title and description for display or SMS."""
    lang_code = lang.lower().strip()
    if lang_code not in SUPPORTED_LANGUAGES:
        lang_code = "fr"

    t = NUTRITION_TRANSLATIONS[lang_code]
    cat_key = plan.get("cat_key", "rest")
    category_name = t["categories"].get(cat_key, t["categories"]["rest"])

    date_str = plan["day"]
    tot_cuit = plan["total_rice_cuit"]
    tot_cru = plan["total_rice_cru"]
    intra = plan.get("intra_carbs", 0)

    cat_line = (
        f"{t['category_label']} : {category_name} "
        f"({t['duration']}: {plan['total_dur']}h | "
        f"TSS: {plan['total_tss']} | {t['dplus']}: {plan['total_dplus']}m)"
    )

    if for_sms:
        title = f"[{t['title_prefix']} {date_str}]"
        lines = [
            title,
            cat_line,
            t["breakdown_header"],
            f"- 🌅 {t['breakfast'].format(oats=plan['oats_breakfast'])}",
        ]
    else:
        title = f"🍚 {t['title_prefix']} : {tot_cuit}g ({category_name})"
        header = t["header"].format(date=date_str)
        lines = [
            title,
            f"{t['title_prefix']} : {tot_cuit}g ({category_name})",
            "",
            header,
            cat_line,
            "",
            t["breakdown_header"],
            f"- 🌅 {t['breakfast'].format(oats=plan['oats_breakfast'])}",
        ]

    if intra > 0:
        lines.append(f"- ⚡ {t['intra'].format(intra=intra)}")
    else:
        lines.append(f"- ⚡ {t['intra_rest']}")

    lines.append(f"- ☀️ {t['lunch'].format(midi=plan['midi'])}")
    lines.append(f"- 🍌 {t['snack'] if plan.get('has_snack') else t['snack_rest']}")
    lines.extend(
        [
            f"- 🌙 {t['dinner'].format(diner=plan['diner'])}",
            "",
            f"⚖️ {t['total'].format(total_cuit=tot_cuit, total_cru=tot_cru)}",
        ]
    )

    full_text = "\n".join(lines)
    if for_sms:
        full_text = sanitize_for_free_mobile_sms(full_text)
    return title, full_text
