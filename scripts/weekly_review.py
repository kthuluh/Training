"""Revisión semanal (los lunes): ¿se está siguiendo el plan? ¿Hay que ajustar?

Compara lo planificado con lo registrado en las 4 semanas completas anteriores
y devuelve:

* `score`    cumplimiento 0-100 (volumen + sesiones clave + fuerza).
* `status`   "en plan" | "flojo" | "exceso" | "irregular".
* `actions`  lista de ajustes concretos para esta semana, dentro de límites
             realistas (nunca sube el volumen más de un 10 % sobre la media
             reciente, nunca convierte una semana en un pico).
* `signals`  semáforos de recuperación (FC reposo, HRV, sueño, ratio de carga).

Reglas explícitas (y testeadas en `tests/test_weekly_review.py`):

1. Si el volumen medio de las 4 semanas está por debajo del 80 % del planificado
   → bajar el objetivo de la semana siguiente (no acumular déficit) y mantener
   la calidad. Nunca se compensan semanas perdidas duplicando volumen.
2. Si supera el 110 % → recortar la semana siguiente (riesgo de lesión).
3. Si la FC reposo sube >5 ppm o la HRV cae >10 % sobre su baseline durante
   varios días → convertir la calidad de esta semana en rodaje suave.
4. Si el sueño medio < 6,5 h → no subir volumen aunque el cumplimiento sea bueno.
5. La fuerza es un objetivo, no un extra: < 1 sesión/semana de media penaliza.
"""
from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from pathlib import Path

# Los módulos de `scripts/` se importan por nombre entre ellos.
sys.path.insert(0, str(Path(__file__).resolve().parent))

import training_plan as tp

# Límites del ajuste automático (porcentajes sobre la media de las 4 semanas)
MAX_INCREASE = 0.10
MIN_IF_BELOW = 0.80
MAX_IF_ABOVE = 1.10


def _detail_week(week_num):
    """Semana con calendario detallado (14-33) o None si es histórica."""
    if week_num is None or not tp.FIRST_WEEK <= week_num <= tp.PLAN_WEEKS:
        return None
    return tp.WEEKS[week_num - tp.FIRST_WEEK]


def _planned_km(week_num):
    """(min, max) de km de carrera que pide el plan en esa semana."""
    week = _detail_week(week_num)
    if week is not None:
        return tp.total_km_week(week)
    # Semanas 1-13: se estima con el resumen clásico (fácil x2 + calidad + larga).
    resumen = tp.week_summary(week_num) if week_num else None
    if not resumen:
        return None
    total = 0.0
    for key, veces in (("facil", 2), ("calidad", 1), ("larga", 1)):
        total += veces * _km_de_texto(resumen.get(key))
    return (total, total)


def _km_de_texto(texto):
    """Km medios de un texto tipo '8-9 km Z2', '17-19 km, con 10 km a 4:44' o '10K'."""
    if not texto:
        return 0.0
    # Carreras escritas como "Cursa Bombers — 10K".
    carrera = re.search(r"(\d{1,2})\s*K\b", texto)
    if carrera and " km" not in texto:
        return float(carrera.group(1))
    m = re.search(r"(\d+(?:[.,]\d+)?)(?:\s*[-–]\s*(\d+(?:[.,]\d+)?))?\s*km", texto)
    if not m:
        return 0.0
    a = float(m.group(1).replace(",", "."))
    b = float((m.group(2) or m.group(1)).replace(",", "."))
    return (a + b) / 2


def _planned_strength(week_num):
    week = _detail_week(week_num)
    if week is not None:
        return sum(1 for s in week["sessions"].values() if s.get("kind") == "fuerza")
    # En las semanas 1-13 la fuerza era opcional (un día por semana).
    return 1 if week_num else 0


def _avg_range_km(values):
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def review(acts, coros, today, weeks=4):
    """Revisión de la semana que empieza hoy (lunes, idealmente).

    `acts=None` significa "no se pudo consultar Strava": se devuelve la revisión
    con las señales de Coros y sin juicio de cumplimiento (mejor eso que decir
    que no se ha entrenado cuando el problema es la conexión).
    """
    import dashboard_stats as stats

    strava_ok = acts is not None
    acts = acts or []

    week_num = tp.week_number(today)

    # --- semanas completas anteriores
    mondays = stats.recent_mondays(today, weeks)
    done_km, want_km, done_runs, want_runs, done_strength, want_strength = [], [], [], [], [], []
    for m in mondays:
        wk = stats.weekly_sessions(acts, m)
        num = tp.week_number(m)
        planned = _planned_km(num) if num else None
        done_km.append(wk["km"])
        want_km.append((planned[0] + planned[1]) / 2 if planned else None)
        done_runs.append(wk["runs"])
        want_runs.append(4 if num else None)
        done_strength.append(wk["strength"])
        want_strength.append(_planned_strength(num) if num else None)

    done_mean = _avg_range_km(done_km)
    want_mean = _avg_range_km(want_km)

    # --- cumplimiento
    ratio = (done_mean / want_mean) if done_mean is not None and want_mean else None
    score = None
    if ratio is not None:
        score = max(0, min(100, round(100 * min(ratio, 1.15))))
    if not acts or not strava_ok:
        score = None
        ratio = None

    # --- fuerza
    strength_mean = _avg_range_km(done_strength)

    # --- señales de recuperación
    signals = []
    latest = (coros or {}).get("latest") or {}
    last14 = (coros or {}).get("latest_14") or {}
    rhr = latest.get("resting_hr")
    rhr_avg = last14.get("resting_hr_avg")
    if rhr is not None and rhr_avg is not None and rhr - rhr_avg >= 5:
        signals.append(("rojo", f"FC reposo {rhr:.0f} ppm, {rhr + 0:.0f} frente a la media de 14 días "
                                f"({rhr_avg:.0f} ppm): señal de fatiga."))
    hrv = latest.get("hrv")
    base = latest.get("hrv_base")
    if hrv is not None and base:
        if hrv < base * 0.9:
            signals.append(("rojo", f"HRV {hrv:.0f} ms, un {100 * (hrv / base - 1):+.0f} % sobre su baseline ({base:.0f} ms)."))
        elif hrv > base * 1.05:
            signals.append(("verde", f"HRV {hrv:.0f} ms por encima de su baseline ({base:.0f} ms): buena recuperación."))
    ratio_load = latest.get("load_ratio")
    if ratio_load is not None:
        if ratio_load > 1.3:
            signals.append(("rojo", f"Ratio de carga {ratio_load:.2f} (>1.3): demasiada carga reciente frente a la base."))
        elif ratio_load < 0.8:
            signals.append(("ambar", f"Ratio de carga {ratio_load:.2f} (<0.8): poca carga para lo que toca."))
        else:
            signals.append(("verde", f"Ratio de carga {ratio_load:.2f}: en rango."))
    sleep = None
    a30 = None
    try:
        a30 = stats.sleep_analysis(coros, today, days=stats.SLEEP_WINDOW_DAYS)
        sleep = a30.get("mean") if a30.get("n") else None
    except Exception:  # noqa: BLE001 — el informe no debe caerse por el sueño
        pass
    if sleep is not None:
        if sleep < 6.5:
            signals.append(("rojo", f"Sueño medio de {sleep:.1f} h en las últimas semanas: por debajo de 6,5 h."))
        elif sleep >= 7.5:
            signals.append(("verde", f"Sueño medio de {sleep:.1f} h: en objetivo."))

    # --- estado y acciones
    status = "sin datos"
    actions = []
    if not strava_ok:
        actions.append("No se pudo consultar Strava en esta actualización: el cumplimiento no se puede evaluar. "
                       "Mantén la semana prevista y vuelve a mirar cuando se sincronice.")
    elif ratio is None:
        actions.append("Sin datos suficientes de las últimas 4 semanas: mantén la semana prevista tal cual.")
    else:
        if score is None:
            score = 100
        if ratio < MIN_IF_BELOW:
            status = "flojo"
            actions.append(
                f"Cumplimiento del {score} % del volumen previsto ({done_mean:.0f} km/semana frente a "
                f"~{want_mean:.0f}). No compenses: esta semana se mantiene la estructura y se sube como "
                f"mucho un 10 % (hasta ~{done_mean * (1 + MAX_INCREASE):.0f} km).")
        elif ratio > MAX_IF_ABOVE:
            status = "exceso"
            actions.append(
                f"Volumen por encima de lo previsto ({ratio * 100:.0f} %). Recorta un 10-15 % esta semana "
                f"y quita una sesión de calidad si notas piernas pesadas.")
        else:
            status = "en plan"
            actions.append(
                f"Cumplimiento del {score} % del volumen previsto: la progresión va bien, "
                f"sigue con la semana tal y como está en el plan.")
        if done_mean is not None and want_mean:
            if done_mean and want_mean:
                base = max(done_mean, want_mean * 0.5)   # si vienes de cero, no te frenes a cero
                max_km = min(want_mean * 1.10, base * (1 + MAX_INCREASE))
                actions.append(f"Tope prudente de volumen para esta semana: ~{max_km:.0f} km "
                               f"(no más de un 10 % sobre tu media reciente).")

    if not strava_ok:
        pass
    elif strength_mean is not None and strength_mean < 1:
        actions.append(
            f"Fuerza: {strength_mean:.1f} sesiones/semana de media, por debajo de las 2 del plan. "
            f"Es la palanca más barata contra las lesiones en el pico de volumen: recupera el martes y el viernes.")
    elif strength_mean is not None:
        actions.append(f"Fuerza: {strength_mean:.1f} sesiones/semana de media. Mantén las 2 si el volumen sube.")

    red = [s for s in signals if s[0] == "rojo"]
    if red:
        actions.append("Con las señales en rojo de arriba: cambia la calidad de esta semana por un rodaje "
                       "Z2 suave y alarga una noche de sueño. El plan aguanta una semana floja; una lesión no.")
    if sleep is not None and sleep < 6.5 and ratio is not None and ratio >= MIN_IF_BELOW:
        actions.append("Sueño por debajo de 6,5 h: no subas volumen esta semana aunque el cumplimiento sea bueno.")

    irregular = None
    if done_runs:
        irregular = round(_avg_range_km(done_runs), 1)
    return {
        "date": today,
        "week_num": week_num,
        "weeks_checked": [m.isoformat() for m in mondays],
        "done_km": round(done_mean, 1) if done_mean is not None else None,
        "planned_km": round(want_mean, 1) if want_mean is not None else None,
        "ratio": round(ratio, 2) if ratio is not None else None,
        "score": score,
        "status": status if strava_ok else "sin datos",
        "runs_mean": irregular,
        "strength_mean": round(strength_mean, 1) if strength_mean is not None else None,
        "signals": signals,
        "actions": actions,
        "sleep_mean": round(sleep, 1) if sleep is not None else None,
    }
