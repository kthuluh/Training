"""Informe del día anterior con **todos** los datos disponibles de Strava y Coros.

Objetivo: que el correo no diga solo "hiciste 8 km", sino cómo salió la sesión
respecto a lo que pedía el plan, con los números reales:

* Strava: ritmo medio y ritmo en movimiento, desnivel, FC media/máxima, cadencia,
  potencia (si hay), tiempo en movimiento vs. total, vueltas por kilómetro
  (parciales) con su ritmo y FC, mejor/peor km y deriva cardiaca.
* Coros: FC reposo de ayer, HRV y su baseline, sueño de la noche, carga
  (7/28 días), ratio de carga y fatiga.
* Plan: qué se pedía ese día (sesión, ritmo objetivo, tirada o series).

El texto se construye con frases cortas y separadas para que el correo y el
dashboard puedan pintarlas igual (mismo módulo, sin duplicar reglas).
"""
from __future__ import annotations

import re
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------

def fmt_pace(sec_per_km):
    if sec_per_km is None or sec_per_km <= 0:
        return "—"
    sec_per_km = round(sec_per_km)
    return f"{sec_per_km // 60}:{sec_per_km % 60:02d}/km"


def fmt_dur(seconds):
    if seconds is None:
        return "—"
    seconds = int(round(seconds))
    h, rest = divmod(seconds, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _pace_range(desc):
    """'4:44-4:48/km' → (284, 288) en segundos, o None."""
    if not desc:
        return None
    m = re.search(r"(\d{1,2}):(\d{2})\s*[-–]\s*(\d{1,2}):(\d{2})\s*/km", desc)
    if m:
        return (int(m.group(1)) * 60 + int(m.group(2)),
                int(m.group(3)) * 60 + int(m.group(4)))
    m = re.search(r"(\d{1,2}):(\d{2})\s*/km", desc)
    if m:
        v = int(m.group(1)) * 60 + int(m.group(2))
        return (v, v)
    return None


# ---------------------------------------------------------------------------
# Strava
# ---------------------------------------------------------------------------

def _lap_rows(activity):
    """Vueltas con datos suficientes, en orden."""
    rows = []
    for i, lap in enumerate(activity.get("laps") or [], start=1):
        if not isinstance(lap, dict):
            continue
        try:
            d = float(lap.get("distance") or 0)
            t = float(lap.get("moving_time") or 0)
        except (TypeError, ValueError):
            continue
        if d <= 0 or t <= 0:
            continue
        hr = lap.get("average_heartrate")
        rows.append({
            "n": i,
            "km": d / 1000,
            "pace": t / (d / 1000),
            "hr": float(hr) if hr else None,
            "elev": float(lap.get("total_elevation_gain") or 0),
        })
    return rows


def _derive(report, laps):
    """Deriva cardiaca: FC de la primera mitad frente a la segunda, a ritmo similar."""
    half = len(laps) // 2
    if half < 2:
        return None
    first, second = laps[:half], laps[half:]
    hr1 = [x["hr"] for x in first if x["hr"]]
    hr2 = [x["hr"] for x in second if x["hr"]]
    p1 = sum(x["pace"] for x in first) / len(first)
    p2 = sum(x["pace"] for x in second) / len(second)
    if not hr1 or not hr2:
        return None
    dr = (sum(hr2) / len(hr2)) - (sum(hr1) / len(hr1))
    dp = p2 - p1
    return {"hr_delta": dr, "pace_delta": dp}


def strava_detail(activity):
    """Todo lo medible de una actividad de Strava, en un dict."""
    km = activity.get("km") or 0
    moving = activity.get("moving_time") or 0
    elapsed = activity.get("elapsed_time") or 0
    laps = _lap_rows(activity)
    out = {
        "name": activity.get("name") or "Actividad",
        "type": activity.get("type"),
        "km": km,
        "moving_time": moving,
        "elapsed_time": elapsed,
        "pace_moving": (moving / km) if km else None,
        "pace_elapsed": (elapsed / km) if km else None,
        "elevation_m": activity.get("elevation_m") or 0,
        "avg_hr": activity.get("avg_hr"),
        "max_hr": activity.get("max_hr"),
        "cadence": activity.get("cadence"),
        "power": activity.get("power"),
        "calories": activity.get("calories"),
        "laps": laps,
        "stops_min": max(0.0, (elapsed - moving) / 60),
        "race": activity.get("race"),
    }
    if laps:
        out["best_lap"] = min(laps, key=lambda x: x["pace"])
        out["worst_lap"] = max(laps, key=lambda x: x["pace"])
        out["derive"] = _derive(out, laps)
        out["laps_in_range"] = None  # lo rellena la evaluación con el plan
    return out


# ---------------------------------------------------------------------------
# Coros
# ---------------------------------------------------------------------------

def coros_detail(coros, day):
    """Datos de Coros de un día concreto (no solo el último)."""
    if not coros:
        return {}
    iso = day.isoformat()
    by_date = {d.get("date"): d for d in (coros.get("days") or []) if d.get("date")}
    today = by_date.get(iso) or {}
    latest = coros.get("latest_14") or {}
    plain = {
        "resting_hr": today.get("resting_hr"),
        "hrv": today.get("hrv"),
        "hrv_base": today.get("hrv_base"),
        "sleep_hours": today.get("sleep_hours"),
        "steps": today.get("steps"),
        "load_short": today.get("load_short"),
        "load_long": today.get("load_long"),
        "load_ratio": today.get("load_ratio"),
        "fatigue": today.get("fatigue"),
        "rhr_avg_14": latest.get("resting_hr_avg"),
        "hrv_avg_14": latest.get("hrv_avg"),
        "sleep_avg_14": latest.get("sleep_hours_avg"),
    }
    # Si no hay día exacto, se usan los agregados de 14 días (bien etiquetados).
    return plain


# ---------------------------------------------------------------------------
# Evaluación contra el plan
# ---------------------------------------------------------------------------

def _focus_of(session_desc):
    """Extrae del plan el bloque principal que hay que comparar."""
    if not session_desc:
        return {}
    desc = session_desc
    info = {"pace_range": _pace_range(desc), "kind": None}
    m = re.search(r"(\d+)\s*[x×]\s*(\d+)\s*m\b", desc)
    if m:
        info["kind"] = "intervalos"
        info["reps"], info["dist_m"] = int(m.group(1)), int(m.group(2))
    m = re.search(r"(\d+)\s*[x×]\s*(\d+)\s*km\b", desc)
    if m and info["kind"] is None:
        info["kind"] = "bloques"
        info["reps"], info["dist_m"] = int(m.group(1)), int(m.group(2)) * 1000
    if info["kind"] is None and re.search(r"\d+(-\d+)?\s*km", desc):
        info["kind"] = "continua"
    return info


def evaluate(plan_session, activities, coros=None, day=None):
    """Informe completo: qué se pidió, qué se hizo y cómo encaja.

    Devuelve un dict con:
      planned   resumen del plan
      actual    lista de actividades con su detalle de Strava
      verdict   frases cortas de valoración (lista)
      numbers   pares (etiqueta, valor) listos para pintar en tabla
      flags     avisos (deriva, paradas, FC alta, ritmo fuera de rango)
    """
    day = day or date.today()
    planned = {
        "title": (plan_session or {}).get("title"),
        "summary": (plan_session or {}).get("summary"),
        "desc": (plan_session or {}).get("summary"),
        "kind": (plan_session or {}).get("kind"),
        "checks": (plan_session or {}).get("checks") or [],
    }
    focus = _focus_of((plan_session or {}).get("summary"))

    runs = [a for a in (activities or []) if a.get("is_run")]
    strength = [a for a in (activities or []) if a.get("is_strength")]
    others = [a for a in (activities or []) if not a.get("is_run") and not a.get("is_strength")]

    actual = [strava_detail(a) for a in runs]
    verdict, numbers, flags = [], [], []

    if not activities:
        verdict.append("No hay actividades registradas ayer en Strava; puede faltar sincronización o ser día de descanso.")
    if not runs and (plan_session or {}).get("kind") in ("facil", "calidad", "larga"):
        verdict.append("El plan pedía carrera y no hay ninguna registrada: o no se hizo o no se sincronizó.")

    for a in actual:
        name = a["name"]
        parts = [f"{a['km']:.1f} km en {fmt_dur(a['moving_time'])}",
                 f"ritmo medio {fmt_pace(a['pace_moving'])}"]
        if a["pace_elapsed"] and abs(a["pace_elapsed"] - a["pace_moving"]) > 5:
            parts.append(f"{fmt_pace(a['pace_elapsed'])} contando paradas")
        if a["elevation_m"]:
            parts.append(f"desnivel +{a['elevation_m']:.0f} m")
        if a["avg_hr"]:
            extra = f"FC media {a['avg_hr']:.0f} ppm"
            if a["max_hr"]:
                extra += f" (máx {a['max_hr']:.0f})"
            parts.append(extra)
        if a["cadence"]:
            parts.append(f"cadencia {a['cadence']:.0f} pasos/min")
        verdict.append(f"{name}: " + ", ".join(parts) + ".")

        numbers.append((f"{name} · distancia", f"{a['km']:.1f} km"))
        numbers.append((f"{name} · ritmo medio", fmt_pace(a["pace_moving"])))
        if a["avg_hr"]:
            numbers.append((f"{name} · FC media", f"{a['avg_hr']:.0f} ppm"))
        if a["elevation_m"]:
            numbers.append((f"{name} · desnivel", f"+{a['elevation_m']:.0f} m"))

        # Paradas largas
        if a["stops_min"] > 3:
            flags.append(f"{a['name']}: {a['stops_min']:.0f} min parado (tiempo total {fmt_dur(a['elapsed_time'])}); "
                         f"el ritmo en movimiento no incluye esas pausas.")

        # Comparación con el ritmo planificado
        rng = focus.get("pace_range")
        if rng and a["pace_moving"]:
            lo, hi = rng
            media = a["pace_moving"]
            if media < lo - 8:
                verdict.append(f"El ritmo medio ({fmt_pace(media)}) es más rápido que el objetivo "
                               f"({fmt_pace(lo)}–{fmt_pace(hi)}): cuidado con hacer los fáciles demasiado fuertes.")
                flags.append("Ritmo por debajo del rango objetivo (más rápido de lo pedido).")
            elif media > hi + 12:
                verdict.append(f"El ritmo medio ({fmt_pace(media)}) es más lento que el objetivo "
                               f"({fmt_pace(lo)}–{fmt_pace(hi)}): puede ser calor, desnivel o fatiga.")
                flags.append("Ritmo por encima del rango objetivo (más lento de lo pedido).")
            else:
                verdict.append(f"Ritmo medio dentro del objetivo ({fmt_pace(lo)}–{fmt_pace(hi)}).")

        # Series: vueltas compatibles
        if focus.get("kind") in ("intervalos", "bloques") and a["laps"]:
            dist = focus["dist_m"]
            want = focus["reps"]
            matching = [x for x in a["laps"] if dist * 0.85 <= x["km"] * 1000 <= dist * 1.15]
            verdict.append(f"Vueltas compatibles con el bloque pedido: {len(matching)} de {want}.")
            if rng and matching:
                lo, hi = rng
                inside = [x for x in matching if lo <= x["pace"] <= hi]
                verdict.append(f"De esas, {len(inside)} de {len(matching)} dentro del ritmo objetivo.")
                a["laps_in_range"] = (len(inside), len(matching))

        # Deriva cardiaca y mejor/peor vuelta
        d = a.get("derive")
        if d:
            if d["hr_delta"] >= 5 and d["pace_delta"] >= -3:
                flags.append(f"Deriva cardiaca: la FC sube {d['hr_delta']:+.0f} ppm en la segunda mitad "
                             f"sin ganar ritmo; señales de fatiga, calor o deshidratación.")
                verdict.append(f"Deriva cardiaca de {d['hr_delta']:+.0f} ppm entre mitades.")
            elif d["hr_delta"] <= -3:
                verdict.append(f"La FC baja {d['hr_delta']:+.0f} ppm en la segunda mitad: buen control.")
        if a["laps"]:
            best, worst = a["best_lap"], a["worst_lap"]
            if len(a["laps"]) >= 3:
                verdict.append(f"Parciales: mejor km {fmt_pace(best['pace'])} ({best['km']:.1f} km), "
                               f"peor km {fmt_pace(worst['pace'])} ({worst['km']:.1f} km); "
                               f"diferencia de {worst['pace'] - best['pace']:.0f} s/km.")

    # Fuerza y otras actividades
    for s in strength:
        mins = round((s.get("moving_time") or 0) / 60)
        verdict.append(f"Fuerza registrada: '{s.get('name')}' ({mins} min).")
        if (plan_session or {}).get("kind") == "fuerza" and (plan_session or {}).get("strength"):
            verdict.append("Coincide con la sesión de fuerza del plan; revisa que hayas completado las series.")
    for o in others:
        verdict.append(f"Otra actividad: {o.get('name')} ({o.get('type')}, "
                       f"{o.get('km', 0):.1f} km, {round((o.get('moving_time') or 0)/60)} min)."
                       if o.get("km") else
                       f"Otra actividad: {o.get('name')} ({o.get('type')}, "
                       f"{round((o.get('moving_time') or 0)/60)} min).")

    # Coros de ayer
    c = coros_detail(coros, day)
    if c.get("resting_hr"):
        numbers.append(("FC reposo (Coros)", f"{c['resting_hr']:.0f} ppm"))
    if c.get("hrv") is not None:
        hrv = f"{c['hrv']:.0f} ms"
        if c.get("hrv_base"):
            hrv += f" (base {c['hrv_base']:.0f})"
        numbers.append(("HRV nocturna", hrv))
    if c.get("sleep_hours"):
        h = c["sleep_hours"]
        numbers.append(("Sueño", f"{int(h)} h {round((h % 1) * 60):02d} m"))
        if h < 6.5:
            flags.append(f"Sueño de {h:.1f} h: por debajo de lo que necesita un día de carga.")
    if c.get("load_ratio") is not None:
        numbers.append(("Ratio de carga", f"{c['load_ratio']:.2f}"))
        if c["load_ratio"] > 1.3:
            flags.append(f"Ratio de carga {c['load_ratio']:.2f}: por encima de 1.3, riesgo de acumular fatiga.")
        elif c["load_ratio"] < 0.8:
            flags.append(f"Ratio de carga {c['load_ratio']:.2f}: por debajo de 0.8, hay margen para más volumen.")

    return {"planned": planned, "actual": actual, "verdict": verdict,
            "numbers": numbers, "flags": flags, "focus": focus}


def headline(report):
    """Una línea para el asunto del correo / el titular del dashboard."""
    planned = report["planned"].get("summary") or "—"
    if not report["actual"]:
        return f"Plan de ayer: {planned}. Sin actividades registradas."
    a = report["actual"][0]
    txt = (f"{a['km']:.1f} km a {fmt_pace(a['pace_moving'])}"
           + (f", FC {a['avg_hr']:.0f}" if a["avg_hr"] else ""))
    return f"Plan: {planned} → hecho: {txt}"
