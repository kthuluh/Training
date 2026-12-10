"""
Correo diario de entrenamiento + dieta + resumen (Kthuluh).

Fuentes:
  - Strava API oficial (actividad de ayer + volumen de la semana).
  - Coros (OPCIONAL, no oficial): lee `coros_data.json`, que escribe
    `scripts/coros_fetch.mjs` con la librería @pinta365/coros. FC reposo,
    HRV nocturna y carga de entrenamiento (EvoLab). Si el archivo no existe
    o está caído, el correo se manda igual sin esos datos.
  - Sueño (OPCIONAL, API **oficial**): `coros_sleep.json`, que escribe
    `scripts/coros_mcp.py` contra el MCP oficial de COROS (`querySleepData`).
    La librería de EvoLab no tiene horas de sueño, por eso va aparte; se
    superpone en `coros_data.load()`. Si falta, la casilla sale en "—".

Variables de entorno requeridas (se configuran como GitHub Secrets):
  STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET, STRAVA_REFRESH_TOKEN
  GMAIL_USER, GMAIL_APP_PASSWORD, EMAIL_TO
"""

import os
import smtplib
import ssl
import re
from html import escape
from zoneinfo import ZoneInfo
from datetime import date, datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # para importar coros_data

import coros_data
import dashboard_stats as stats   # análisis de sueño compartido con el dashboard
import marathon_goal

# ---------------------------------------------------------------------------
# 1. CONFIG — ajusta aquí si cambia algo de tu plan o tus datos
# ---------------------------------------------------------------------------


# Objetivos y carreras: una sola fuente de verdad en scripts/training_plan.py
# (GOAL_MARATHON, GOAL_MARATHON_TIME, GOAL_MARATHON_PACE, GOAL_HALF y RACES se
# importan arriba). Aquí solo queda lo que es del correo.

WEIGHT_KG = 73
HR_REST = 50
HR_MAX = 182
# Objetivo de sueño del bloque de Hábitos (y de la línea del correo). Se puede
# pisar sin tocar el código: SLEEP_TARGET_HOURS=8 como variable del workflow.
SLEEP_TARGET_HOURS = float(os.environ.get("SLEEP_TARGET_HOURS") or stats.SLEEP_TARGET_HOURS)

# Si True y Coros responde con una FC reposo, las zonas Karvonen del correo se
# recalculan con ese valor en vez del HR_REST fijo de arriba. Útil si tu FC
# reposo ha cambiado; ponlo False si prefieres zonas estables semana a semana.
HR_REST_FROM_COROS = False

# Zonas de FC (Karvonen). `zones_for` permite recalcularlas con la FC reposo
# de hoy que viene de Coros si HR_REST_FROM_COROS está activado.
def hr_zone(pct_lo, pct_hi, hr_rest=HR_REST):
    hrr = HR_MAX - hr_rest
    lo = round(hr_rest + hrr * pct_lo)
    hi = round(hr_rest + hrr * pct_hi)
    return f"{lo}-{hi} bpm"


def zones_for(hr_rest=HR_REST):
    return {
        "Z1": hr_zone(0.50, 0.60, hr_rest),
        "Z2": hr_zone(0.60, 0.70, hr_rest),
        "Z3": hr_zone(0.70, 0.80, hr_rest),
        "Z4": hr_zone(0.80, 0.90, hr_rest),
        "Z5": hr_zone(0.90, 1.00, hr_rest),
    }


ZONES = zones_for()

# Plan detallado día a día (semanas 14-33): vive en `scripts/training_plan.py`.
# Aquí solo se reexporta para no romper lo que ya lo usaba.
from training_plan import (  # noqa: E402
    PLAN_START, PLAN_WEEKS, GOAL_MARATHON, GOAL_MARATHON_TIME, GOAL_MARATHON_PACE,
    GOAL_MARATHON_TIME_B, GOAL_HALF, RACES, WEEKS, WEEKS_HISTORICO,
    all_weeks as _all_weeks,
)
import training_plan as tp  # noqa: E402
import meal_plan  # noqa: E402
import activity_report  # noqa: E402
import weekly_review  # noqa: E402

# Tipos de día con dieta propia (la fuerza también come como un día de carga).
DIET = {
    "descanso": {"kcal": "2.200-2.450 kcal", "prot": "120-150 g", "carbs": "250-330 g (3,5-4,5 g/kg)", "grasa": "55-70 g"},
    "facil": {"kcal": "2.500-2.750 kcal", "prot": "120-150 g", "carbs": "330-420 g (4,5-5,5 g/kg)", "grasa": "55-70 g"},
    "fuerza": {"kcal": "2.450-2.700 kcal", "prot": "125-155 g", "carbs": "320-400 g (4,5-5,5 g/kg)", "grasa": "55-70 g"},
    "calidad": {"kcal": "2.800-3.100 kcal", "prot": "125-155 g", "carbs": "420-500 g (5,5-7 g/kg)", "grasa": "60-75 g"},
    "larga": {"kcal": "2.900-3.250 kcal", "prot": "125-155 g", "carbs": "440-520 g (6-7 g/kg)", "grasa": "60-75 g"},
    "maraton": {"kcal": "3.200-3.500 kcal", "prot": "125-155 g", "carbs": "500-600 g (7-8 g/kg)", "grasa": "60-80 g"},
    "postmaraton": {"kcal": "2.400-2.700 kcal", "prot": "125-155 g", "carbs": "320-420 g (4,5-5,5 g/kg)", "grasa": "55-70 g"},
    "libre": {"kcal": "—", "prot": "—", "carbs": "—", "grasa": "—"},
}


# ---------------------------------------------------------------------------
# 2. STRAVA — actividad de ayer + volumen de los últimos 7 días
# ---------------------------------------------------------------------------

def strava_access_token():
    resp = requests.post(
        "https://www.strava.com/oauth/token",
        data={
            "client_id": os.environ["STRAVA_CLIENT_ID"],
            "client_secret": os.environ["STRAVA_CLIENT_SECRET"],
            "grant_type": "refresh_token",
            "refresh_token": os.environ["STRAVA_REFRESH_TOKEN"],
        },
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def strava_activities(access_token, after_epoch, before_epoch):
    out = []
    for page in range(1, 11):
        resp = requests.get(
            "https://www.strava.com/api/v3/athlete/activities",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"after": after_epoch, "before": before_epoch, "per_page": 200, "page": page},
            timeout=30,
        )
        resp.raise_for_status()
        batch = resp.json()
        out.extend(batch)
        if len(batch) < 200:
            return out
    raise RuntimeError("Strava: demasiadas actividades para completar el periodo")


def enrich_yesterday_laps(raw, access_token, today):
    """Lee vueltas de sesiones relevantes de ayer; un fallo no impide el correo."""
    prev = get_today_plan(today - timedelta(days=1))
    if not prev or (prev["session_type"] != "calidad" and not
                    (prev["session_type"] == "larga" and re.search(r"\d+:\d{2}\s*[-–]\s*\d+:\d{2}\s*/km", prev["session_desc"]))):
        return
    for item in raw:
        if not isinstance(item, dict):
            continue
        if (stats._local_date(item) != today - timedelta(days=1) or
                str(item.get("sport_type") or item.get("type") or "").lower() not in stats.RUN_TYPES):
            continue
        activity_id = item.get("id")
        if not str(activity_id).isdigit():
            continue
        try:
            response = requests.get(f"https://www.strava.com/api/v3/activities/{activity_id}/laps",
                                    headers={"Authorization": f"Bearer {access_token}"}, timeout=30)
            response.raise_for_status()
            laps = response.json()
            if isinstance(laps, list):
                item["laps"] = laps
        except (requests.RequestException, ValueError, TypeError):
            print("Vueltas de Strava no disponibles; el análisis de series será parcial.")


def fmt_pace(distance_m, moving_time_s):
    if not distance_m:
        return "-"
    sec_per_km = moving_time_s / (distance_m / 1000)
    m, s = divmod(int(sec_per_km), 60)
    return f"{m}:{s:02d}/km"


def get_strava_summary(today):
    # Límites locales: UTC cambia con el horario de verano en España.
    zone = ZoneInfo("Europe/Madrid")
    yesterday = today - timedelta(days=1)
    start = int(datetime.combine(today - timedelta(days=7), datetime.min.time(), tzinfo=zone).timestamp())
    end = int(datetime.combine(today, datetime.min.time(), tzinfo=zone).timestamp())
    try:
        token = strava_access_token()
        raw = strava_activities(token, start, end)
        enrich_yesterday_laps(raw, token, today)
        acts = [a for a in stats.normalize(raw) if today - timedelta(days=7) <= a["date"] < today]
    except (requests.RequestException, KeyError, ValueError, RuntimeError) as exc:
        print(f"Strava no disponible para el seguimiento: {type(exc).__name__}")
        return {"yesterday": "Datos de Strava no disponibles.", "week_km": "—", "activities": None}
    yesterday_acts = [a for a in acts if a["date"] == yesterday]
    y_text = " | ".join(f"{a['name']} ({a['type']}): {a['km']:.1f} km" for a in yesterday_acts)
    return {"yesterday": y_text or "No hay actividad registrada en Strava.",
            "week_km": round(sum(a["km"] for a in acts if a["is_foot"]), 1), "activities": acts}


# ---------------------------------------------------------------------------
# 3. COROS (opcional) — lee coros_data.json si existe
# ---------------------------------------------------------------------------

def get_coros_summary(today=None):
    """Resumen plano de Coros, o None si no hay archivo / está ilegible."""
    data = coros_data.load()
    if data is None:
        return None
    s = coros_data.summary(data)
    # Si el único dato es "stale" y todo lo demás vacío, tratamos como sin datos.
    if all(s.get(k) is None for k in ("resting_hr", "hrv", "sleep_hours", "load_ratio")):
        return None
    # Análisis de sueño de la ventana larga: el mismo cálculo y el mismo objetivo
    # que pinta el bloque de Hábitos del dashboard, para que el correo y el panel
    # no puedan contradecirse. Sale con n == 0 si Coros no expone sleep_hours, y
    # entonces _coros_html no pinta la línea (no se inventa una noche).
    s["sleep_30d"] = stats.sleep_analysis(data, today or date.today(),
                                          days=stats.SLEEP_WINDOW_DAYS,
                                          target=SLEEP_TARGET_HOURS)
    return s


# ---------------------------------------------------------------------------
# 4. Armar el plan y la dieta de hoy
# ---------------------------------------------------------------------------

from training_plan import phase_for_week, bloque_for_week  # noqa: E402,F401  (reexportados)


def diet_kind_of(kind, race=None):
    """Tipo de dieta: la carrera usa la pauta de tirada larga (o la de maratón)."""
    if kind != "carrera":
        return kind
    return "maraton" if (race or {}).get("marathon") else "larga"


# Semanas 1-13 (histórico): día de la semana -> tipo de sesión.
DAY_TO_SESSION = {0: "facil", 2: "calidad", 3: "facil", 6: "larga"}


def get_today_plan(today):
    """Plan del día: sesión detallada (dict) + tipo de dieta.

    `session_desc` es el resumen de una línea que usan el correo, el dashboard y
    los tests; `session` es la sesión completa (calentamiento, bloques, fuerza).
    Las semanas 1-13 se quedan con el resumen histórico; de la 14 a la 33 el
    calendario es día a día (training_plan); después, recuperación.
    """
    data = tp.plan_for(today)
    if data is not None:
        session = data["session"]
        race = data.get("race")
        return {"week_num": data["week_num"], "bloque": data["bloque"],
                "fase": data["fase"],
                # Un día de carrera come como tirada larga (o como maratón).
                "session_type": diet_kind_of(session["kind"], race),
                "session_desc": session["summary"], "session": session,
                "title": session["title"], "nota": data.get("nota"),
                "race": data.get("race")}
    if today < PLAN_START:
        return None  # el plan todavía no empieza

    days_in = (today - PLAN_START).days
    if days_in < len(WEEKS_HISTORICO) * 7:
        # Semanas 1-13: resumen semanal clásico (histórico ya completado).
        week_idx = days_in // 7
        week = WEEKS_HISTORICO[week_idx]
        session_type = DAY_TO_SESSION.get(today.weekday(), "descanso")
        session_desc = week.get(session_type)
        # Días especiales (post-carrera) del plan histórico.
        especial = tp.SPECIAL.get(today)
        if especial is not None:
            return {"week_num": week_idx + 1,
                    "bloque": tp.bloque_for_week(week_idx + 1)[0],
                    "fase": tp.phase_for_week(week_idx + 1),
                    "session_type": especial["kind"],
                    "session_desc": especial["summary"],
                    "session": especial, "title": especial["title"],
                    "nota": week.get("nota"), "race": RACES.get(today)}
        race = RACES.get(today)
        if race:
            session_type = "maraton" if race.get("marathon") else "larga"
            session_desc = RACES[today].get("desc") or f"{race['name']} — {race['distance']}"
        if session_desc is None:
            session_type = "descanso"
            session_desc = "Descanso o fuerza 25-30 min (sentadilla, zancada, puente de glúteo, core)."
        return {"week_num": week_idx + 1,
                "bloque": tp.bloque_for_week(week_idx + 1)[0],
                "fase": tp.phase_for_week(week_idx + 1),
                "session_type": session_type, "session_desc": session_desc,
                "session": tp.detalle_desde_texto(session_type, session_desc),
                "title": session_type.capitalize(),
                "nota": week.get("nota"), "race": race}

    # Semanas 34-35: recuperación de la maratón.
    days_since_race = (today - GOAL_MARATHON).days
    if days_since_race < 14:
        recovery_week = 34 if days_since_race < 7 else 35
        base = tp.rest_week(recovery_week)
        base["session_type"] = "postmaraton"
        base["session_desc"] = base["session"]["summary"]
        base["title"] = base["session"]["title"]
        return base

    base = tp.rest_week(PLAN_WEEKS, fase="Recuperación")
    base["session_type"] = "descanso"
    base["session"]["summary"] = ("Plan completado. Recuperación tras la maratón: 2-3 semanas de descanso "
                                  "o actividad suave antes de preparar el siguiente ciclo.")
    base["session_desc"] = base["session"]["summary"]
    base["title"] = base["session"]["title"]
    base["plan_finished"] = True
    return base


def diet_for(day):
    """(tipo, descripción) para calcular la dieta de un día."""
    plan = get_today_plan(day)
    if plan is None:
        return None, ""
    return plan["session_type"], plan.get("session_desc") or ""


# ---------------------------------------------------------------------------
# 4b. Informe del día anterior (Strava + Coros + plan)
# ---------------------------------------------------------------------------

def yesterday_report(today, acts, coros=None):
    """Informe detallado de ayer: qué se pedía, qué se hizo y cómo salió."""
    yesterday = today - timedelta(days=1)
    plan_y = get_today_plan(yesterday)
    seen = None if acts is None else [a for a in acts if a.get("date") == yesterday]
    if seen is None:
        return {"available": False, "day": yesterday,
                "planned": (plan_y or {}).get("session_desc"),
                "verdict": ["No se pudo consultar Strava: no hay datos de ayer."],
                "numbers": [], "flags": [], "headline": "Sin datos de Strava."}
    report = activity_report.evaluate((plan_y or {}).get("session"), seen, coros, day=yesterday)
    report["available"] = True
    report["day"] = yesterday
    report["plan_title"] = (plan_y or {}).get("title")
    report["plan_desc"] = (plan_y or {}).get("session_desc")
    report["headline"] = activity_report.headline(report)
    return report


def _activity_summary(activities):
    """Actividad de ayer, incluyendo deportes distintos de carrera o fuerza."""
    if not activities:
        return "No hay actividades registradas en Strava; podría faltar alguna sincronización."
    items = []
    for a in activities:
        details = []
        if a.get("km", 0) > 0:
            details.append(f"{a['km']:.1f} km")
        if a.get("moving_time", 0) > 0:
            details.append(f"{round(a['moving_time'] / 60)} min en movimiento")
        if a.get("avg_hr") is not None:
            details.append(f"FC media {round(a['avg_hr'])} ppm")
        suffix = f" · {', '.join(details)}" if details else ""
        items.append(f"{a.get('name') or 'Actividad'} ({a.get('type') or 'tipo desconocido'}){suffix}")
    return " | ".join(items)


def _high_effort_indicators(activities):
    """Indicadores conservadores, no una medición clínica de la carga."""
    indicators = []
    for a in activities:
        hr = a.get("avg_hr")
        if hr is not None and hr >= stats.karvonen(HR_REST, HR_MAX)["Z4"][0]:
            indicators.append("FC media en Z4 o superior según las zonas de referencia")
        if a.get("is_run") and a.get("km", 0) >= 10:
            indicators.append("carrera de al menos 10 km")
        if a.get("is_run") and a.get("moving_time", 0) >= 3600:
            indicators.append("carrera de al menos 60 minutos")
        if a.get("race") and a.get("is_run"):
            indicators.append("actividad marcada como carrera")
    return list(dict.fromkeys(indicators))


def _pace_text(seconds):
    seconds = round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}/km"


def analyse_training(previous, running):
    """Compara métricas disponibles sin confundir ritmo medio con ritmo de series."""
    if not running:
        return "Sin carrera registrada no se pueden evaluar distancia, ritmos ni frecuencia cardiaca."
    description = previous["session_desc"]
    session_type = previous["session_type"]
    result = []
    for activity in running:
        km, elapsed = activity.get("km") or 0, activity.get("moving_time") or 0
        if km > 0 and elapsed > 0:
            result.append(f"Ritmo medio de {activity.get('name') or 'la salida'}: {_pace_text(elapsed / km)} (incluye calentamiento y recuperación).")
        else:
            result.append("Ritmo medio no disponible: faltan distancia o tiempo en movimiento.")
    pace = re.search(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})\s*/km", description, re.I)
    if session_type == "facil":
        if pace:
            low = int(pace.group(1))*60 + int(pace.group(2))
            high = int(pace.group(3))*60 + int(pace.group(4))
            valid = [a for a in running if a.get("km", 0) > 0 and a.get("moving_time", 0) > 0]
            if valid:
                avg = sum(a["moving_time"] for a in valid) / sum(a["km"] for a in valid)
                result.append(f"Referencia del rodaje: {_pace_text(low)}–{_pace_text(high)}; media global {_pace_text(avg)} " +
                              ("dentro del rango." if low <= avg <= high else "fuera del rango; revisa pausas y desnivel."))
        if "z2" in description.lower():
            hrs = [a["avg_hr"] for a in running if a.get("avg_hr") is not None]
            if hrs:
                ceiling = stats.karvonen(HR_REST, HR_MAX)["Z2"][1]
                result.append(f"Techo Z2 de referencia (reposo {HR_REST}, máxima {HR_MAX}): {ceiling} ppm; FC media registrada: " + ", ".join(f"{round(h)} ppm" for h in hrs) + (". Faltan datos de pulso en alguna actividad." if len(hrs) < len(running) else ".") + " La media no indica el tiempo real en cada zona.")
            else:
                result.append("Sin FC registrada no se puede comprobar Z2.")
    elif session_type == "calidad":
        interval = re.search(r"(\d+)\s*[x×]\s*(\d+)\s*m\b", description, re.I)
        if interval:
            count, distance_m = int(interval.group(1)), int(interval.group(2))
            laps = [lap for a in running for lap in (a.get("laps") or []) if isinstance(lap, dict)]
            matching = []
            for lap in laps:
                try:
                    d, t = float(lap.get("distance") or 0), float(lap.get("moving_time") or 0)
                except (TypeError, ValueError):
                    continue
                if distance_m * .85 <= d <= distance_m * 1.15 and t > 0:
                    matching.append(t / (d / 1000))
            if not laps:
                result.append("Sin vueltas de Strava no se pueden verificar las repeticiones ni sus ritmos; el ritmo medio de la actividad no basta.")
            else:
                result.append(f"Vueltas compatibles por distancia: {len(matching)} de {count} repeticiones previstas (±15%). Las vueltas automáticas pueden no corresponder a series.")
                if pace and matching:
                    low = int(pace.group(1))*60 + int(pace.group(2))
                    high = int(pace.group(3))*60 + int(pace.group(4))
                    hits = sum(low <= value <= high for value in matching)
                    result.append(f"Ritmo objetivo {_pace_text(low)}–{_pace_text(high)}: {hits} de {len(matching)} vueltas compatibles dentro del rango. No confirma la sesión completa.")
                elif not pace:
                    result.append("El plan no especifica un rango numérico de ritmo para estas repeticiones.")
        else:
            result.append("No hay segmentos verificables para comparar el ritmo específico; la media global incluye partes fáciles.")
    elif session_type == "larga" and pace:
        laps = [lap for a in running for lap in (a.get("laps") or []) if isinstance(lap, dict)]
        if not laps:
            result.append("Sin vueltas no se pueden evaluar los tramos a ritmo objetivo; la media global no basta.")
        else:
            low = int(pace.group(1))*60 + int(pace.group(2))
            high = int(pace.group(3))*60 + int(pace.group(4))
            matched = 0.0
            for lap in laps:
                try:
                    d, t = float(lap.get("distance") or 0), float(lap.get("moving_time") or 0)
                except (TypeError, ValueError):
                    continue
                if d > 0 and t > 0 and low <= t / (d / 1000) <= high:
                    matched += d / 1000
            result.append(f"Vueltas dentro del ritmo {_pace_text(low)}–{_pace_text(high)}: {matched:.1f} km en total. No se comprueba si son consecutivas ni si las vueltas corresponden al tramo previsto.")
    else:
        result.append("El ritmo global no verifica tramos progresivos ni kilómetros a ritmo objetivo.")
    return " ".join(result)


def assess_adherence(today, acts):
    """Comparación orientativa del plan con todo lo registrado el día anterior."""
    yesterday = today - timedelta(days=1)
    previous, planned = get_today_plan(yesterday), get_today_plan(today)
    today_desc = (planned or {}).get("session_desc", "Plan aún no iniciado.")
    seen = None if acts is None else [a for a in acts if a.get("date") == yesterday]
    recorded = "Strava no está disponible; no se puede comprobar qué se hizo." if seen is None else _activity_summary(seen)
    if not previous or previous.get("plan_finished") or not planned or yesterday < PLAN_START or yesterday > GOAL_MARATHON + timedelta(days=14):
        return {"yesterday": "Ayer no había una sesión dentro del plan; no se puede evaluar el cumplimiento.",
                "yesterday_plan": "Fuera del plan.", "recorded": recorded, "today": today_desc,
                "analysis": "Sin sesión prevista no hay referencia de ritmos para comparar.", "advice": "Sin comparación disponible; ten en cuenta las actividades registradas y tus sensaciones."}
    if seen is None:
        return {"yesterday": "No se pudo consultar Strava; no se puede determinar el cumplimiento.",
                "yesterday_plan": previous["session_desc"], "recorded": recorded, "today": today_desc,
                "analysis": "Análisis de ritmos y FC no disponible sin datos de Strava.", "advice": "Comprueba tus registros y prioriza recuperación si notas fatiga."}

    running = [a for a in seen if a.get("is_run")]
    strength = [a for a in seen if a.get("is_strength")]
    other = [a for a in seen if not a.get("is_run") and not a.get("is_strength")]
    high = _high_effort_indicators(seen)
    prev_type = previous["session_type"]
    optional_run = prev_type != "descanso" and "o descanso" in previous["session_desc"].lower()
    flexible = prev_type == "descanso" or optional_run
    if optional_run and not seen:
        status = "Ayer no consta el rodaje opcional: el descanso también estaba previsto como opción. Comprueba si falta alguna actividad sin sincronizar."
    elif flexible and not seen:
        status = "Ayer no hay actividad registrada: coincide con la opción de descanso prevista. La fuerza era opcional; comprueba si falta alguna actividad sin sincronizar."
    elif flexible and running and not optional_run:
        status = "Ayer se registró una carrera no prevista en un día de descanso o fuerza opcional: se aparta del plan."
        if high:
            status += " Posible esfuerzo elevado: " + ", ".join(high) + "; puede reducir la recuperación."
        else:
            status += " Su intensidad real no puede determinarse solo por el registro."
        if strength:
            status += " También se registró fuerza opcional."
    elif optional_run and not running:
        status = "Ayer no consta el rodaje opcional; el descanso también estaba previsto como opción."
        if strength:
            status += " Se registró fuerza adicional."
        if other:
            status += " Hubo otras actividades: valora su esfuerzo antes de decidir la sesión de hoy."
    elif flexible and strength and not running:
        status = "Ayer se registró fuerza opcional, conforme a una de las opciones previstas."
        if other:
            status += " También hubo otras actividades; revisa su carga."
    elif flexible and not running and other:
        status = "Ayer se registraron otras actividades en un día flexible; no estaban descritas en el plan y su intensidad puede variar."
    elif running:
        status = "Ayer se registró una carrera del tipo previsto; su presencia no confirma por sí sola el cumplimiento completo."
        if prev_type in ("facil", "larga"):
            distance = re.search(r"(?<!\w)(\d+(?:[.,]\d+)?)(?:\s*[-–]\s*(\d+(?:[.,]\d+)?))?\s*km\b", previous["session_desc"], re.I)
            if distance:
                low = float(distance.group(1).replace(",", "."))
                high_km = float((distance.group(2) or distance.group(1)).replace(",", "."))
                actual = sum(a.get("km", 0) for a in running)
                status += f" Distancia registrada: {actual:.1f} km; referencia prevista: {low:g}–{high_km:g} km."
                if actual < low * 0.8 or actual > high_km * 1.2:
                    status += " La distancia difiere de la referencia; puede incluir calentamiento o datos sin sincronizar."
        if prev_type == "facil" and any("Z4" in item for item in high):
            status += " La FC media registrada supera el techo de Z2; revisa si era un rodaje fácil o si hubo segmentos intensos."
        if strength or other:
            status += " También hubo otras actividades que pueden añadir carga."
    else:
        status = "Ayer no aparece la carrera prevista en Strava; podría no haberse registrado o sincronizado."
        if strength or other:
            status += " Sí se registraron otras actividades, indicadas arriba."

    race_today = today in RACES
    if race_today:
        advice = "Día de carrera: no recuperes sesiones perdidas; ajusta el esfuerzo a tus sensaciones. Ante dolor o fatiga considerable, prioriza la salud y valora no competir."
    elif high:
        advice = "Por los indicadores de carga de ayer, prioriza descanso o rodaje Z2 suave en lugar de intensidad; si hay dolor o fatiga notable, descansa. No acumules sesiones."
    elif flexible and running and not optional_run:
        advice = "La carrera no estaba prevista ayer. Si fue exigente o notas fatiga, cambia la calidad de hoy por descanso o Z2 suave; no recuperes sesiones perdidas."
    elif other:
        advice = "Ten en cuenta el esfuerzo de las otras actividades; si fueron exigentes o hay fatiga, elige descanso o Z2 suave en lugar de calidad."
    elif prev_type != "descanso" and not running and not optional_run:
        advice = "No acumules la sesión perdida: mantén lo previsto si estás recuperado, o sustituye la calidad por descanso o rodaje suave."
    elif prev_type == "descanso" and not strength and planned["session_type"] == "descanso":
        advice = "Si estás recuperado, puedes hacer 20–25 min de fuerza suave opcional; si hay fatiga, descansa."
    elif prev_type == "descanso" and not seen:
        advice = "La fuerza era opcional; mantén la sesión prevista si estás recuperado y prioriza descanso ante dolor o fatiga."
    else:
        advice = "Mantén la sesión prevista si te encuentras bien; ante dolor o fatiga, prioriza descanso."
    return {"yesterday": status, "yesterday_plan": previous["session_desc"], "recorded": recorded,
            "today": today_desc, "analysis": analyse_training(previous, running), "advice": advice}


# ---------------------------------------------------------------------------
# 4c. Revisión semanal (los lunes)
# ---------------------------------------------------------------------------

def weekly_review_for(today, acts, coros):
    """Revisión semanal lista para pintar (solo tiene sentido los lunes)."""
    return weekly_review.review(acts, coros, today)


# ---------------------------------------------------------------------------
# 5. Componer y enviar el correo
# ---------------------------------------------------------------------------

def _coros_html(coros):
    """Bloque 'Recuperación (Coros)' del correo; tolera huecos y datos viejos."""
    if not coros:
        return (
            "<p style='color:#888'><i>Sin datos de Coros — FC reposo / sueño / HRV no incluidos hoy. "
            "(Para activarlos: README, paso 4.)</i></p>"
        )

    rhr = coros.get("resting_hr")
    hrv, hrv_base = coros.get("hrv"), coros.get("hrv_base")
    sleep = coros.get("sleep_hours")
    ratio = coros.get("load_ratio")

    def item(label, value):
        return (
            f"<td style='padding:8px 14px 8px 0;vertical-align:top'>"
            f"<div style='font-size:11px;text-transform:uppercase;letter-spacing:.4px;color:#888'>{label}</div>"
            f"<div style='font-size:17px;font-weight:600'>{value}</div></td>"
        )

    hrv_txt = "—"
    if hrv is not None:
        hrv_txt = f"{hrv:.0f} ms"
        if hrv_base:
            delta = hrv - hrv_base
            hrv_txt += f" <span style='font-size:12px;color:#888'>({delta:+.0f} vs base {hrv_base:.0f})</span>"

    sleep_txt = coros_data.fmt_hours(sleep) if sleep is not None else "—"
    rhr_txt = f"{rhr:.0f} bpm" if rhr is not None else "—"
    ratio_txt = f"{ratio:.2f}" if ratio is not None else "—"

    cells = "".join(
        [
            item("FC reposo", rhr_txt),
            item("Sueño", sleep_txt),
            item("HRV", hrv_txt),
            item("Ratio de carga", ratio_txt),
        ]
    )

    notes = []
    if rhr is not None and rhr >= HR_REST + 4:
        notes.append(f"FC reposo {rhr - HR_REST:.0f} bpm por encima de tu referencia ({HR_REST}): toca sesión suave si la notabas dura.")
    if hrv is not None and hrv_base and hrv < hrv_base - 8:
        notes.append(f"HRV baja vs su baseline ({hrv - hrv_base:+.0f} ms): considera recortar la calidad de hoy.")
    if ratio is not None:
        if ratio < 0.8:
            notes.append("Ratio de carga por debajo de 0.8 — hay margen para meter volumen.")
        elif ratio > 1.3:
            notes.append("Ratio de carga por encima de 1.3 — riesgo de pico de fatiga; prioriza dormir.")
    if sleep is not None and sleep < 6.5:
        notes.append("Menos de 6,5 h de sueño: baja la intensidad prevista.")
    if coros.get("stale"):
        notes.append("Datos de Coros de ayer o más viejos (el fetch falló esta madrugada).")
    for w in coros.get("warnings") or []:
        notes.append(f"Coros: {w}")

    notes_html = (
        "<ul style='margin:8px 0 0 18px;padding:0;font-size:13px;color:#555'>"
        + "".join(f"<li>{n}</li>" for n in notes)
        + "</ul>"
        if notes
        else ""
    )
    date_txt = f" · día {coros['date']}" if coros.get("date") else ""

    # Línea de sueño de la ventana larga (30 noches), compartida con el dashboard.
    # Si Coros no expone sleep_hours, sleep_verdict devuelve None y no se pinta:
    # mejor una línea menos que una media inventada.
    a30 = coros.get("sleep_30d") or {}
    frase_sueño = stats.sleep_verdict(a30)
    sleep_line = ""
    if frase_sueño:
        sleep_line = (
            f"<div style='font-size:13px;color:#555;margin-top:6px'>"
            f"<b>Sueño ({a30.get('days')} días):</b> {frase_sueño} "
            f"En objetivo el {a30.get('on_target_pct')}% de las noches.</div>"
        )

    return (
        "<h3 style='margin-bottom:4px'>Recuperación (Coros)</h3>"
        f"<table style='border-collapse:collapse'><tr>{cells}</tr></table>"
        f"{sleep_line}"
        f"<div style='font-size:11px;color:#888'>Fuente: Coros EvoLab vía @pinta365/coros (API no oficial){date_txt}"
        f"{' · sueño: MCP oficial de COROS' if coros.get('sleep_source') else ''}"
        f"{' · ' + 'datos de ayer o más viejos' if coros.get('stale') else ''}</div>"
        f"{notes_html}"
    )


def weeks_to_marathon(today):
    """Semanas (aprox.) que faltan hasta la maratón, para la cabecera del correo."""
    days = (GOAL_MARATHON - today).days
    if days < 0:
        return None
    return max(0, round(days / 7))


def _goal_html(today, strava):
    """Objetivo 3:30 y viabilidad, con el mismo cálculo que el dashboard."""
    acts = strava.get("activities")
    pb10 = stats.best_effort(acts, 10.0) if acts else None
    pb21 = stats.best_effort(acts, 21.1) if acts else None
    verdict = marathon_goal.assess(today,
                                   best_10k_s=pb10["time_s"] if pb10 else None,
                                   best_half_s=pb21["time_s"] if pb21 else None,
                                   race_date=GOAL_MARATHON)
    color = {"factible": "#3F5C46", "justo": "#B07A2A", "no_factible": "#B8402B",
             "sin_datos": "#888", "pasado": "#888"}[verdict["state"]]
    return (f"<div style='font-size:13px;color:#333;border-left:3px solid {color};"
            f"padding:6px 0 6px 10px;margin:8px 0'>"
            f"<b>Objetivo 3:30 ({GOAL_MARATHON_PACE}) · {verdict['label']}.</b> "
            f"{escape(verdict['detail'])}<br>"
            f"<span style='color:#888'>Estimación orientativa (Riegel 1,06 sobre tu mejor marca de "
            f"Strava de 12 meses). No cambia el plan: para eso están las recomendaciones.</span></div>")


# ---------------------------------------------------------------------------
# 5b. Bloques HTML del correo
# ---------------------------------------------------------------------------

def _session_html(session):
    """La sesión de hoy paso a paso."""
    if not session:
        return ""
    def row(label, value):
        if not value:
            return ""
        if isinstance(value, (list, tuple)):
            items = "".join(f"<li>{escape(str(x))}</li>" for x in value if x)
            return (f"<p style='margin:6px 0 2px'><b>{label}</b></p>"
                    f"<ul style='margin:0 0 6px 18px;padding:0'>{items}</ul>")
        return f"<p style='margin:6px 0 2px'><b>{label}</b> {escape(str(value))}</p>"

    km = session.get("total_km")
    if isinstance(km, tuple):
        km_txt = f"{km[0]:g}-{km[1]:g} km" if km[0] != km[1] else f"{km[0]:g} km"
    else:
        km_txt = "—"
    return (
        f"<div style='border:1px solid #E3E8E3;border-radius:8px;padding:10px 14px;margin:8px 0'>"
        f"<h3 style='margin:0 0 4px'>{escape(session.get('title') or '')}</h3>"
        f"<p style='margin:0 0 6px;color:#555;font-size:13px'>"
        f"{escape(session.get('summary') or '')} · volumen {escape(km_txt)} · esfuerzo {escape(session.get('rpe') or '—')}</p>"
        + row("Calentamiento:", session.get("warmup"))
        + row("Bloque principal:", session.get("main"))
        + row("Vuelta a la calma:", session.get("cooldown"))
        + row("Comer/beber:", session.get("fuel"))
        + row("Qué revisar al acabar:", session.get("checks"))
        + "</div>"
    )


def _report_html(report):
    """Informe del día anterior con los números de Strava y Coros."""
    if not report or not report.get("available"):
        return ("<h3>Informe de ayer</h3><p style='color:#888'>Sin datos de Strava para ayer "
                "(o no se pudo consultar).</p>")
    d = report["day"]
    rows = "".join(f"<tr><td style='padding:2px 12px 2px 0;color:#666'>{escape(k)}</td>"
                   f"<td style='padding:2px 0;font-weight:600'>{escape(str(v))}</td></tr>"
                   for k, v in report.get("numbers", [])[:14])
    flags = "".join(f"<li>{escape(f)}</li>" for f in report.get("flags", []))
    verdict = " ".join(escape(v) for v in report.get("verdict", [])[:4])
    return (
        f"<h3>Informe de ayer — {d.strftime('%d/%m/%Y')}</h3>"
        f"<p style='margin:2px 0 6px'><b>Plan:</b> {escape(str(report.get('plan_desc') or '—'))}</p>"
        + (f"<table style='border-collapse:collapse;font-size:13px'>{rows}</table>" if rows else "")
        + (f"<p style='margin:8px 0 2px'>{verdict}</p>" if verdict else "")
        + (f"<ul style='margin:6px 0 0 18px;padding:0;color:#8a2b1e;font-size:13px'>{flags}</ul>" if flags else "")
    )


def _diet_html(diet_plan):
    """Dieta de mañana: 3 opciones completas o día libre."""
    if not diet_plan or not diet_plan.get("date"):
        return ""
    d = diet_plan["date"]
    head = f"<h3>Dieta de mañana — {d.strftime('%A %d/%m')}</h3>"
    if diet_plan["kind"] == "libre":
        pautas = "".join(f"<li>{escape(p)}</li>" for p in diet_plan["pautas"])
        return (head + "<p style='margin:2px 0 6px'><b>Fin de semana: dieta libre.</b> "
                "No hay menú cerrado; solo estas pautas:</p>"
                f"<ul style='margin:0 0 6px 18px;padding:0'>{pautas}</ul>")
    if not diet_plan.get("menus"):
        return head + "<p style='color:#888'>Sin menú calculado para mañana.</p>"
    out = [head]
    extra = " · tirada de 26 km o más: hidratos ampliados" if diet_plan.get("big") else ""
    out.append(f"<p style='margin:2px 0 8px;font-size:13px;color:#555'>Tres opciones completas"
               f"{esc_(extra)}. Elige una y síguela entera (no mezcles platos de varias).</p>")
    for i, menu in enumerate(diet_plan["menus"], 1):
        meals = "".join(f"<li><b>{escape(name)}:</b> {escape(text)}</li>" for name, text in menu["meals"])
        out.append(
            f"<div style='margin:8px 0;padding:8px 12px;background:#F7F9F7;border-radius:8px'>"
            f"<b>{escape(menu['label'])}</b>"
            f"<ul style='margin:4px 0 4px 18px;padding:0'>{meals}</ul>"
            f"<span style='font-size:12px;color:#666'>~{menu['kcal']} kcal · "
            f"proteína {menu['protein']} g · hidratos {menu['carbs']} g · grasa {menu['fat']} g</span>"
            f"</div>")
    out.append("<p style='font-size:11px;color:#888'>Medidas caseras con gramos aproximados; "
               "los valores son orientativos y no tienen en cuenta alergias.</p>")
    return "".join(out)


def _review_html(review):
    """Revisión semanal del lunes."""
    if not review:
        return ""
    color = {"en plan": "#3F5C46", "flojo": "#B07A2A", "exceso": "#B8402A", "sin datos": "#888"}
    signals = "".join(f"<li><b>{escape(s[0].upper())}:</b> {escape(s[1])}</li>" for s in review.get("signals", []))
    actions = "".join(f"<li>{escape(a)}</li>" for a in review.get("actions", []))
    datos = []
    if review.get("done_km") is not None:
        datos.append(f"{review['done_km']:g} km/semana de media (plan ~{review['planned_km']:g})")
    if review.get("runs_mean") is not None:
        datos.append(f"{review['runs_mean']:g} salidas/semana")
    if review.get("strength_mean") is not None:
        datos.append(f"{review['strength_mean']:g} de fuerza/semana")
    return (
        "<h3>Revisión semanal (lunes)</h3>"
        f"<p style='margin:2px 0 6px;border-left:3px solid {color.get(review.get('status'), '#888')};padding-left:8px'>"
        f"<b>{escape(str(review.get('status', '')).capitalize())}</b>"
        + (f" · cumplimiento {review['score']}%" if review.get("score") is not None else "")
        + (f"<br><span style='font-size:13px;color:#555'>{escape('; '.join(datos))}</span>" if datos else "")
        + "</p>"
        + (f"<ul style='margin:4px 0 4px 18px;padding:0;font-size:13px'>{signals}</ul>" if signals else "")
        + (f"<p style='margin:6px 0 2px'><b>Ajustes para esta semana:</b></p>"
           f"<ul style='margin:0 0 6px 18px;padding:0'>{actions}</ul>" if actions else "")
    )


def esc_(text):
    return escape(str(text))


def build_email_html(today, plan, strava, coros, acts=None):
    """Correo completo: sesión detallada, informe de ayer, dieta de mañana y revisión."""
    session = plan.get("session") or {}
    diet = DIET.get(plan["session_type"], DIET["descanso"])
    coros_html = _coros_html(coros)

    # Zonas Karvonen: con la FC reposo de Coros si HR_REST_FROM_COROS y hay dato.
    hr_rest = HR_REST
    if HR_REST_FROM_COROS and coros and coros.get("resting_hr"):
        hr_rest = int(round(coros["resting_hr"]))
    zones = zones_for(hr_rest)
    zone_note = "" if hr_rest == HR_REST else f" (recalculadas con tu FC reposo de hoy: {hr_rest})"

    nota_html = f"<p><b>⚠️ {escape(plan['nota'])}</b></p>" if plan.get("nota") else ""
    activities = acts if acts is not None else strava.get("activities")
    report = yesterday_report(today, activities, coros)
    adherence = assess_adherence(today, activities)

    # Revisión semanal: completa los lunes, breve el resto de días.
    review_html = ""
    if today.weekday() == 0:
        review_html = _review_html(weekly_review_for(today, activities, coros))

    # Dieta de mañana
    diet_plan = meal_plan.tomorrow_diet(today, diet_for, race_dates=tuple(RACES))
    diet_html = _diet_html(diet_plan)

    # Contexto del objetivo: fase, semanas que faltan y ritmo objetivo.
    left = weeks_to_marathon(today)
    fase = plan.get("fase") or plan["bloque"]
    if left is None:
        objetivo = "Maratón completada · recuperación."
    elif today == GOAL_MARATHON:
        objetivo = (f"<b>HOY es el día</b>: objetivo {GOAL_MARATHON_TIME} ({GOAL_MARATHON_PACE}). "
                    f"Sal conservador los primeros 10 km.")
    else:
        objetivo = (f"Objetivo: maratón de Madrid del 25 abr 2027 en <b>{GOAL_MARATHON_TIME}</b> "
                    f"({GOAL_MARATHON_PACE}) · faltan ~{left} semanas.")
    goal_html = _goal_html(today, strava) if today >= PLAN_START else ""

    diet_today = (f"<p style='font-size:13px;color:#555'>Hoy ({escape(plan['session_type'])}): "
                  f"{escape(diet['kcal'])} · proteína {escape(diet['prot'])} · "
                  f"hidratos {escape(diet['carbs'])} · grasa {escape(diet['grasa'])}</p>"
                  if diet["kcal"] != "—" else
                  "<p style='font-size:13px;color:#555'>Hoy la dieta es libre (fin de semana).</p>")

    return f"""
    <h2>🏃 Tu día — {today.strftime('%A %d de %B, %Y')}</h2>
    <p style='font-size:13px;color:#555'>Semana {plan['week_num']} de {PLAN_WEEKS} · {escape(fase)} ·
    volumen de los últimos 7 días: {strava.get('week_km', '—')} km (carrera + caminatas)</p>
    <p style='font-size:13px;color:#555'>{objetivo}</p>
    {goal_html}

    {coros_html}

    <h3>Entrenamiento de hoy</h3>
    {_session_html(session)}
    {nota_html}

    <h3>Seguimiento</h3>
    <p style='font-size:13px;color:#555'>Resumen de ayer: {escape(str(strava.get('yesterday', '—')))}
    · Volumen 7 días: {strava.get('week_km', '—')} km</p>
    {_report_html(report)}
    <p style='margin:8px 0 2px'><b>Cumplimiento:</b> {esc_(adherence['yesterday'])}</p>
    <p style='margin:8px 0 2px'><b>Análisis:</b> {esc_(adherence['analysis'])}</p>
    <p style='margin:2px 0 6px'><b>Recomendación:</b> {esc_(adherence['advice'])}</p>

    {review_html}

    {diet_html}
    {diet_today}
    <p style='font-size:12px;color:#888'>
    Zonas de FC (Karvonen, reposo {hr_rest} / máx {HR_MAX}){zone_note}:
    Z1 {zones['Z1']} · Z2 {zones['Z2']} · Z3 {zones['Z3']} · Z4 {zones['Z4']} · Z5 {zones['Z5']}
    </p>
    <p style='font-size:11px;color:#888'>Peso de referencia: {WEIGHT_KG} kg. No es asesoramiento médico
    ni nutricional: revisa alergias y necesidades propias.</p>
    """


def send_email(subject, html_body):
    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = os.environ["GMAIL_USER"]
    msg["To"] = os.environ["EMAIL_TO"]
    msg.attach(MIMEText(html_body, "html"))

    context = ssl.create_default_context()
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, context=context) as server:
        server.login(os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"])
        server.sendmail(os.environ["GMAIL_USER"], [os.environ["EMAIL_TO"]], msg.as_string())


def main():
    today = date.today()
    plan = get_today_plan(today)
    if plan is None:
        print("El plan aún no empieza (PLAN_START en el futuro). Nada que enviar.")
        return

    strava = get_strava_summary(today)
    coros = get_coros_summary(today)
    print(f"Coros: {'OK — ' + str(coros.get('date')) if coros else 'sin datos (el correo sale solo con Strava)'}")

    html = build_email_html(today, plan, strava, coros)
    titular = activity_report.headline(yesterday_report(today, strava.get("activities"), coros))
    subject = f"🏃 {plan['title']} — {today.strftime('%d %b')}"
    if titular:
        subject += f" · {titular}"

    # DRY_RUN=1 → imprime el correo en vez de enviarlo (para probar el pipeline
    # entero en local sin Spam ni Gmail). En GitHub Actions no se pone.
    if os.environ.get("DRY_RUN"):
        print("--- DRY RUN: correo NO enviado ---")
        print("Asunto:", subject)
        print(html)
        return

    send_email(subject, html)
    print("Correo enviado.")


if __name__ == "__main__":
    main()
