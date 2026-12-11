"""
Actualiza automáticamente, cada día, las partes del dashboard que se pueden
derivar de datos reales. **Todas las pestañas**, no solo la de Resumen general:

  De Strava (`scripts/update_dashboard.py`):
    - Fecha del encabezado y pie con la cobertura real de datos
    - Resumen: nada propio (sus datos vienen de Coros)
    - Entrenamiento: estado del plan (semana de 33), objetivo de maratón y
      viabilidad (3:30), mejores marcas 10K/21K, últimas 4 semanas, gráfico de
      volumen, tabla de zonas Karvonen y aviso de fuerza
    - Dieta: contexto real de la semana (km, sesiones, pasos, ratio de carga)
    - Hábitos: fuerza, sueño/pasos, FC en Z2 y rampa de volumen
    - Historial: tendencia 4+4 semanas, carreras del año, barras y FC reposo
      mensuales, tarjetas mensuales, 12 semanas de detalle y semana en curso
    - Recomendaciones: avisos generados a partir de los datos (volumen, carga,
      recuperación, fuerza, sueño, viabilidad del 3:30 y tirada larga de 30 km)

  De Coros (opcional, si existe coros_data.json — ver README paso 4):
    - Tarjetas "Estado actual": FC reposo 14 días, HRV base, pasos
    - Tarjetas del hero: FC reposo media y ratio de carga de hoy
    - Gráficos: FC reposo 30 días, carga 14 días, FC reposo mensual
    - Líneas Sueño / FC reposo del gráfico semanal y de las tarjetas semanales
    - Recomendaciones de recuperación

Lo de Coros es tolerante a fallos: si falta `coros_data.json` o le falta un
campo, esa parte se deja intacta (queda el valor manual que hubiera) y el
workflow no revienta. Coros usa una API NO oficial que puede caerse.

Igual con Strava: si una sección no tiene datos, se conserva lo que ya había en
el HTML (nunca se inventa un valor ni se escribe un 0 donde no hay dato). Y cada
sección va aislada: si una falla, las demás se actualizan igual.

Volumen: cuenta **todo lo que se hace a pie** — carreras (Run/TrailRun/VirtualRun)
y caminatas o senderismo (Walk/Hike) —, no solo las carreras: en el gráfico de la
pestaña Entrenamiento salen apiladas (la barra entera es el volumen de la semana).
Lo que registra kilómetros pero no es andar (bici, natación, remo, elíptica…)
queda fuera del volumen a propósito: se cambia en `stats.FOOT_TYPES`.

Uso:
  python scripts/update_dashboard.py               # Strava + Coros (lo que hace el workflow)
  python scripts/update_dashboard.py --only-coros  # solo la parte Coros (sin red de Strava)
  python scripts/update_dashboard.py --dry-run     # no escribe el HTML

Variables de entorno requeridas (ya las tienes configuradas):
  STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET, STRAVA_REFRESH_TOKEN

Extras útiles:
  STRAVA_FIXTURE     path a un JSON con actividades crudas de Strava → no usa red
  DASHBOARD_PATH     path del HTML a reescribir (para probar contra una copia)
  HR_REST_FROM_COROS "1" → recalcula las zonas Karvonen con tu FC reposo real
"""

import argparse
import html as html_lib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

try:  # `requests` solo hace falta para la parte de Strava
    import requests
except ModuleNotFoundError:  # --only-coros funciona sin instalar dependencias
    requests = None

sys.path.insert(0, str(Path(__file__).resolve().parent))  # para importar los módulos de al lado

import coros_data
import dashboard_stats as stats
import marathon_goal
import training_plan

# Env DASHBOARD_PATH permite probar contra una copia sin tocar el real.
DASHBOARD_PATH = Path(os.environ.get("DASHBOARD_PATH") or Path(__file__).resolve().parent.parent / "dashboard" / "dashboard-kthuluh.html")

MAX_WEEKS_IN_CHART = 14   # semanas del gráfico de tendencia (Historial)
CHARTVOL_WEEKS = 8        # barras del gráfico de volumen (Entrenamiento)
WEEKLY_CARDS = 12         # tarjetas "semana a semana" (Historial)
STRAVA_HISTORY_DAYS = 365 # ventana de actividades que se descarga

# Espejo de las constantes de scripts/daily_brief.py (el plan y las zonas tienen
# que decir lo mismo en el correo y en el dashboard). Hay un test que lo compara.
# Todo el plan vive en training_plan.py: aquí solo se importa para que el correo
# y el dashboard no puedan decir cosas distintas.
from training_plan import (  # noqa: E402  (tras insertar scripts/ en sys.path)
    PLAN_START, PLAN_WEEKS, GOAL_MARATHON, GOAL_MARATHON_TIME, GOAL_MARATHON_PACE,
    GOAL_MARATHON_TIME_B, RACES, WEEKS, WEEKS_HISTORICO, all_weeks as _all_weeks,
)
HR_REST = 50
HR_MAX = 182
# Objetivo de sueño del bloque de Hábitos (y de la línea del correo). Se puede
# pisar sin tocar el código: SLEEP_TARGET_HOURS=8 como variable del workflow.
SLEEP_TARGET_HOURS = float(os.environ.get("SLEEP_TARGET_HOURS") or stats.SLEEP_TARGET_HOURS)
HR_REST_FROM_COROS = os.environ.get("HR_REST_FROM_COROS", "").strip().lower() in {"1", "true", "yes", "si", "sí"}

MESES = stats.MESES
MESES_LARGO = stats.MESES_LARGO
DIAS = stats.DIAS

FLAT_DELTA = '<span class="delta flat">＝</span>'

# Estilos de las zonas (los mismos colores que ya tenía la tabla del HTML)
ZONE_STYLE = {
    "Z1": ("#8FA98F", "Recuperación", "Rodajes de recuperación, calentamiento"),
    "Z2": ("#3F5C46", "Aeróbico/fácil", "Base, tiradas largas, la mayoría del volumen"),
    "Z3": ("#35586B", "Tempo", "Ritmo controlado, umbral aeróbico"),
    "Z4": ("#A9552E", "Umbral", "Series largas, ritmo de 21K exigido"),
    "Z5": ("#B8402B", "VO2max", "Series cortas, ritmo de 10K"),
}


# ---------------------------------------------------------------------------
# Strava
# ---------------------------------------------------------------------------

def strava_access_token():
    if requests is None:
        raise SystemExit(
            "Falta `requests` para la parte de Strava:  pip install -r requirements.txt\n"
            "(o ejecuta solo la parte de Coros:  python scripts/update_dashboard.py --only-coros)"
        )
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


def strava_activities(token, after_epoch, per_page=200, max_pages=6):
    """Todas las actividades desde `after` (paginado), no solo carreras.

    Strava devuelve de la más reciente a la más antigua; con per_page=200 un año
    normal de entrenamiento cabe en 1-2 páginas.
    """
    out = []
    for page in range(1, max_pages + 1):
        resp = requests.get(
            "https://www.strava.com/api/v3/athlete/activities",
            headers={"Authorization": f"Bearer {token}"},
            params={"after": after_epoch, "per_page": per_page, "page": page},
            timeout=30,
        )
        resp.raise_for_status()
        batch = resp.json()
        out.extend(batch)
        if len(batch) < per_page:
            break
    return out


def load_activities(today):
    """Actividades normalizadas del último año (o del fixture de pruebas)."""
    fixture = os.environ.get("STRAVA_FIXTURE")
    if fixture:
        raw = json.loads(Path(fixture).read_text(encoding="utf-8"))
        print(f"· Usando fixture local de Strava: {fixture}")
        return stats.normalize(raw)
    token = strava_access_token()
    since = today - timedelta(days=STRAVA_HISTORY_DAYS)
    after = int(datetime.combine(since, datetime.min.time(), tzinfo=timezone.utc).timestamp())
    raw = strava_activities(token, after)
    from daily_brief import enrich_yesterday_laps
    enrich_yesterday_laps(raw, token, today)
    return stats.normalize(raw)


# ---------------------------------------------------------------------------
# Reemplazos marcados en el HTML
# ---------------------------------------------------------------------------

def replace_marked(html, marker, new_value):
    pattern = re.compile(
        re.escape(f"/*AUTO:{marker}*/") + r".*?" + re.escape(f"/*/AUTO:{marker}*/"),
        re.DOTALL,
    )
    replacement = f"/*AUTO:{marker}*/{new_value}/*/AUTO:{marker}*/"
    new_html, n = pattern.subn(replacement, html)
    if n != 1:
        raise RuntimeError(f"Marcador {marker} no encontrado (o encontrado más de una vez) en el HTML.")
    return new_html


def replace_marked_html(html, marker, new_value):
    pattern = re.compile(
        re.escape(f"<!--AUTO:{marker}-->") + r".*?" + re.escape(f"<!--/AUTO:{marker}-->"),
        re.DOTALL,
    )
    replacement = f"<!--AUTO:{marker}-->{new_value}<!--/AUTO:{marker}-->"
    new_html, n = pattern.subn(replacement, html)
    if n != 1:
        raise RuntimeError(f"Marcador {marker} no encontrado (o encontrado más de una vez) en el HTML.")
    return new_html


def get_marked(html, marker_html=True, marker=""):
    if marker_html:
        pattern = re.compile(
            re.escape(f"<!--AUTO:{marker}-->") + r"(.*?)" + re.escape(f"<!--/AUTO:{marker}-->"),
            re.DOTALL,
        )
    else:
        pattern = re.compile(
            re.escape(f"/*AUTO:{marker}*/") + r"(.*?)" + re.escape(f"/*/AUTO:{marker}*/"),
            re.DOTALL,
        )
    m = pattern.search(html)
    return m.group(1) if m else None


def has_marker(html, marker, marker_html=True):
    return get_marked(html, marker_html=marker_html, marker=marker) is not None


def set_html(html, marker, value, notes=None, note=None):
    """Reemplaza un marcador solo si existe; deja constancia en `notes`."""
    if not has_marker(html, marker):
        if notes is not None:
            notes.append(f"{marker}: marcador ausente, no toco nada")
        return html
    if notes is not None and note:
        notes.append(note)
    return replace_marked_html(html, marker, value)


def set_js(html, marker, value, notes=None, note=None):
    if not has_marker(html, marker, marker_html=False):
        if notes is not None:
            notes.append(f"{marker}: marcador ausente, no toco nada")
        return html
    if notes is not None and note:
        notes.append(note)
    return replace_marked(html, marker, value)


def js_list(values, quote=False):
    """[7.1, null] / ['a','b'] — null en vez de None, como espera Chart.js."""
    out = []
    for v in values:
        if v is None:
            out.append("null")
        elif quote:
            out.append("'" + str(v).replace("'", "") + "'")
        elif isinstance(v, float):
            out.append(f"{v:g}")
        else:
            out.append(str(v))
    return "[" + ",".join(out) + "]"


def parse_js_array(raw):
    """'['a','b']' → ['a','b'] ; '[1,2.5,null]' → [1, 2.5, None]."""
    if raw is None:
        return []
    body = raw.strip().strip("[]")
    if not body:
        return []
    items = re.findall(r"'([^']*)'|([-\d.]+|null)", body)
    out = []
    for quoted, bare in items:
        if quoted:
            out.append(quoted)
        elif bare == "null":
            out.append(None)
        else:
            try:
                out.append(float(bare) if "." in bare else int(bare))
            except ValueError:
                out.append(None)
    return out


def esc(text):
    return html_lib.escape(str(text), quote=False)


# ---------------------------------------------------------------------------
# Helpers de pintado
# ---------------------------------------------------------------------------

def delta_span(cur, prev, good_up=True, kind="num", unit=""):
    """Flechita de cambio con el mismo criterio de color que el HTML original.

    `good_up=False` para cosas donde subir es malo (FC reposo).
    """
    if cur is None or prev is None:
        return ""
    d = float(cur) - float(prev)
    if kind == "num":
        if abs(d) < 0.05:
            return FLAT_DELTA
        txt = stats.fmt_es(abs(d), 1)
    elif kind == "bpm":
        if abs(d) < 0.5:
            return FLAT_DELTA
        txt = f"{abs(d):.0f}"
    elif kind == "hours":
        if abs(d) < 1 / 120:
            return FLAT_DELTA
        txt = stats.fmt_minutes(abs(d))
    elif kind == "pct":
        if abs(d) < 1:
            return FLAT_DELTA
        txt = f"{abs(d):.0f}%"
    else:
        txt = f"{abs(d):g}"
    cls = "up" if (d > 0) == good_up else "down"
    arrow = "▲" if d > 0 else "▼"
    return f'<span class="delta {cls}">{arrow}{txt}{unit}</span>'


def week_sessions_label(sess, compact=False):
    """Cómo se cuentan las sesiones de una semana: carreras + caminatas + fuerza.

    compact=True → '2 + 1 caminata + 2 fuerza' (las tarjetas semana a semana);
    si no → '2 salidas + 1 caminata + 2 fuerza' (frases, como el contexto de la
    dieta). Las caminatas cuentan como sesión porque suman volumen, aunque no
    sean carrera.
    """
    bits = []
    if sess.get("runs"):
        bits.append(str(sess["runs"]) if compact
                    else f"{sess['runs']} salida" + ("s" if sess["runs"] > 1 else ""))
    if sess.get("walks"):
        bits.append(f"{sess['walks']} caminata" + ("s" if sess["walks"] > 1 else ""))
    if sess.get("strength"):
        bits.append(f"{sess['strength']} fuerza")
    if not bits:
        return "" if compact else "ninguna sesión"
    if compact:
        return bits[0] + "".join(f" + {b}" for b in bits[1:])
    return " + ".join(bits)


def fmt_miles(v):
    """15984 → '15.984' (separador de miles como en el resto del dashboard)."""
    if v is None:
        return "—"
    return f"{float(v):,.0f}".replace(",", ".")


def fmt_hours(v):
    return coros_data.fmt_hours(v)          # '7 h 03 m' (tarjetas grandes y prosa)


def fmt_hours_compact(v):
    """'7h 03m' — para las tarjetas pequeñas (semanal y tendencia)."""
    if v is None:
        return "—"
    try:
        total = round(float(v) * 60)
    except (TypeError, ValueError):
        return "—"
    return f"{total // 60}h {total % 60:02d}m"


def coros_bits_line(coros):
    """'FC reposo, HRV, carga' — lo que realmente trae el JSON de Coros."""
    labels = {"resting_hr": "FC reposo", "hrv": "HRV", "sleep_hours": "sueño",
              "steps": "pasos", "load_ratio": "carga"}
    avail = (coros or {}).get("available") or {}
    bits = [label for key, label in labels.items() if avail.get(key)]
    if not bits and coros:
        bits = ["FC reposo"]
    return ", ".join(bits)


MARATHON_BUILD_START_WEEK = 21


def bloque_for_week(week):
    """Bloque y fase de una semana del plan (1-33 y 34-35)."""
    if week is None:
        return None, None
    return training_plan.bloque_for_week(week)


def plan_progress(today):
    """(nº de semana del plan, bloque) o (None, None) si aún no ha empezado."""
    days_in = (today - PLAN_START).days
    if days_in < 0:
        return None, None
    week = days_in // 7 + 1
    return week, bloque_for_week(week)[0]


def hr_rest_for_zones(coros):
    """FC reposo para las zonas: la de Coros si HR_REST_FROM_COROS y hay dato."""
    if HR_REST_FROM_COROS and coros:
        rhr = (coros.get("latest_14") or {}).get("resting_hr_avg")
        if rhr:
            return int(round(float(rhr))), True
    return HR_REST, False


# ---------------------------------------------------------------------------
# Coros → HTML (Resumen general)
# ---------------------------------------------------------------------------

def apply_coros(html, coros, today, notes=None):
    """Tarjetas y gráficos del Resumen general (hero, estado actual y gráficos).

    Solo toca datos que existen: si falta un campo, se queda lo que hubiera.
    Las líneas semanales del gráfico de tendencia las lleva
    `reconcile_weekly_lines`, que también necesita los valores manuales.
    """
    notes = notes if notes is not None else []
    if not coros:
        notes.append("sin coros_data.json → la parte de Coros queda como estaba (manual)")
        return html

    latest = coros.get("latest") or {}
    last14 = coros.get("latest_14") or {}
    days = coros_data.by_date(coros)
    num = stats.as_number  # red de seguridad: un JSON editado a mano no debe tumbar el cron

    # 1) Hero: FC reposo media (14 días) y ratio de carga de hoy
    rhr_avg = num(last14.get("resting_hr_avg"))
    if rhr_avg is not None and has_marker(html, "HERO_RHR"):
        html = replace_marked_html(html, "HERO_RHR", f"{round(rhr_avg)}")
        notes.append(f"hero: FC reposo media {round(rhr_avg)} bpm")
    ratio = num(latest.get("load_ratio"))
    if ratio is not None and has_marker(html, "HERO_RATIO"):
        html = replace_marked_html(html, "HERO_RATIO", f"{ratio:.2f}")
        notes.append(f"hero: ratio de carga {ratio:.2f}")

    # 2) Tarjetas "Estado actual"
    if rhr_avg is not None:
        lo, hi = num(last14.get("resting_hr_min")), num(last14.get("resting_hr_max"))
        rango = f"Rango {lo:.0f}–{hi:.0f} bpm" if lo is not None and hi is not None else "Rango no disponible"
        if has_marker(html, "RHR_CARD"):
            html = replace_marked_html(html, "RHR_CARD", f"{round(rhr_avg)} bpm")
        if has_marker(html, "RHR_CARD_SUB"):
            html = replace_marked_html(
                html, "RHR_CARD_SUB",
                f"{rango}, últimos {last14.get('n_days', 14)} días desde el reloj Coros "
                f"(último dato {coros.get('steps_date') or coros.get('date', '—')}, {'MCP oficial' if coros.get('steps_source') else 'API no oficial'}).",
            )
        notes.append(f"FC reposo 14 días: {round(rhr_avg)} bpm")

    hrv_base = num(latest.get("hrv_base"))
    hrv_avg = num(last14.get("hrv_avg"))
    if hrv_avg is not None or hrv_base is not None:
        val = hrv_avg if hrv_avg is not None else hrv_base
        if has_marker(html, "HRV_CARD"):
            html = replace_marked_html(html, "HRV_CARD", f"{round(val)} ms")
        if has_marker(html, "HRV_CARD_SUB"):
            txt = f"Media de las últimas 2 semanas desde EvoLab; baseline Coros {round(hrv_base)} ms" if hrv_base else \
                  "Media de las últimas 2 semanas desde EvoLab"
            html = replace_marked_html(html, "HRV_CARD_SUB", f"{txt} (la HRV nocturna sí la expone la librería; se refresca a diario).")
        notes.append(f"HRV: {round(val)} ms")

    # 2b) Tarjeta de pasos (solo si Coros los trae; si no, se queda manual)
    steps_avg = num(last14.get("steps_avg"))
    if steps_avg is not None:
        steps_days = [v for v in (num(d.get("steps")) for d in (coros.get("days") or [])[-14:]) if v is not None]
        if has_marker(html, "STEPS_CARD"):
            html = replace_marked_html(html, "STEPS_CARD", f"~{fmt_miles(steps_avg)}")
        if has_marker(html, "STEPS_CARD_SUB"):
            rango = ""
            if steps_days:
                rango = f"Rango {fmt_miles(min(steps_days))}–{fmt_miles(max(steps_days))} pasos. "
            html = replace_marked_html(
                html, "STEPS_CARD_SUB",
                f"{rango}Media de los últimos {len(steps_days) or 14} días desde Coros "
                f"(último dato {coros.get('steps_date') or coros.get('date', '—')}, {'MCP oficial' if coros.get('steps_source') else 'API no oficial'}).",
            )
        notes.append(f"pasos 14 días: {round(steps_avg)}")
    else:
        if has_marker(html, "STEPS_CARD"):
            html = replace_marked_html(html, "STEPS_CARD", "—")
        if has_marker(html, "STEPS_CARD_SUB"):
            html = replace_marked_html(html, "STEPS_CARD_SUB", "Sin datos de pasos recientes en COROS.")

    # 3) Gráfico FC reposo — últimos 30 días
    last30 = [days[d] for d in sorted(days)[-30:]]
    rhr_series = [num(d.get("resting_hr")) for d in last30]
    if any(v is not None for v in rhr_series):
        if has_marker(html, "RHR30_LABELS", marker_html=False):
            html = replace_marked(html, "RHR30_LABELS", js_list([d["date"][5:].replace("-", "/") for d in last30], quote=True))
        if has_marker(html, "RHR30_DATA", marker_html=False):
            html = replace_marked(html, "RHR30_DATA", js_list([round(v) if v is not None else None for v in rhr_series]))
        notes.append(f"gráfico FC reposo: {sum(1 for v in rhr_series if v is not None)}/30 días con dato")

    # 4) Gráfico de carga (corto = t7d, largo = t28d) — últimos 14 días
    last14_days = [days[d] for d in sorted(days)[-14:]]
    short = [num(d.get("load_short")) for d in last14_days]
    long_ = [num(d.get("load_long")) for d in last14_days]
    if any(v is not None for v in short) or any(v is not None for v in long_):
        if has_marker(html, "LOAD14_LABELS", marker_html=False):
            html = replace_marked(html, "LOAD14_LABELS", js_list([d["date"][5:].replace("-", "/") for d in last14_days], quote=True))
        if has_marker(html, "LOAD14_SHORT", marker_html=False):
            html = replace_marked(html, "LOAD14_SHORT", js_list([round(v) if v is not None else None for v in short]))
        if has_marker(html, "LOAD14_LONG", marker_html=False):
            html = replace_marked(html, "LOAD14_LONG", js_list([round(v) if v is not None else None for v in long_]))
        if has_marker(html, "LOAD_CAPTION"):
            cap = (
                f"Carga corto plazo (7 días) vs. largo plazo (28 días, Base Fitness). "
                f"Ratio actual {ratio:.2f}" if ratio is not None else "Carga corto plazo (7 días) vs. largo plazo (28 días, Base Fitness)"
            )
            tail = (
                " → por debajo de tu carga habitual: hay margen para meter más volumen."
                if ratio is not None and ratio < 0.85
                else " → dentro de la banda habitual de rendimiento."
                if ratio is not None and ratio <= 1.3
                else " → por encima de la banda habitual: prioriza recuperación y sueño."
                if ratio is not None
                else "."
            )
            html = replace_marked_html(html, "LOAD_CAPTION", f"{cap}{tail} Datos de EvoLab vía Coros, {coros.get('date', '—')}.")
        notes.append("gráfico de carga: actualizado")

    # 5) Sueño 14 días (solo si Coros lo trae)
    sleep_avg = num(last14.get("sleep_hours_avg"))
    if sleep_avg is not None:
        if has_marker(html, "SLEEP_14D_AVG"):
            html = replace_marked_html(html, "SLEEP_14D_AVG", coros_data.fmt_hours(sleep_avg))
        if has_marker(html, "SLEEP_14D_SUB"):
            html = replace_marked_html(html, "SLEEP_14D_SUB", f"Media real de {last14.get('sleep_n_days', last14.get('n_days', 14))} noches leída de Coros.")
        notes.append(f"sueño 14 días: {coros_data.fmt_hours(sleep_avg)}")
    else:
        if has_marker(html, "SLEEP_14D_AVG"):
            html = replace_marked_html(html, "SLEEP_14D_AVG", "—")
        if has_marker(html, "SLEEP_14D_SUB"):
            html = replace_marked_html(html, "SLEEP_14D_SUB", "Sin datos de sueño en los últimos 14 días.")
        notes.append("sueño: sin datos recientes de la consulta MCP")

    return html


def reconcile_weekly_lines(html, mondays, coros, manual_by_week=None, notes=None):
    """Reescribe WEEKLY_RHR / WEEKLY_SLEEP alineados con los lunes del gráfico.

    Para cada semana: si Coros tiene dato → se usa; si no, se conserva el valor
    manual que hubiera en el HTML (indexado por su lunes, no por posición, para
    que no se corra al desplazar la ventana); si no hay de ninguno → null
    (Chart.js deja hueco) en vez de inventar un dato.
    """
    notes = notes if notes is not None else []
    if not has_marker(html, "WEEKLY_RHR", marker_html=False) and not has_marker(html, "WEEKLY_SLEEP", marker_html=False):
        notes.append("gráfico semanal: sin marcadores WEEKLY_RHR/WEEKLY_SLEEP, no toco las líneas")
        return html
    if not mondays:
        notes.append("gráfico semanal: no hay lista de lunes → no puedo alinear sueño/FC reposo")
        return html

    weeks = coros_data.weekly(coros) if coros else {}
    manual_by_week = manual_by_week or {}
    for marker, key in (("WEEKLY_RHR", "resting_hr"), ("WEEKLY_SLEEP", "sleep_hours")):
        if not has_marker(html, marker, marker_html=False):
            continue
        as_int = key == "resting_hr"  # bpm enteros; horas de sueño con 2 decimales
        merged, filled, kept = [], 0, 0
        for monday in mondays:
            coros_val = stats.as_number((weeks.get(monday) or {}).get(key))
            manual = (manual_by_week.get(monday) or {}).get(marker)
            if coros_val is not None:
                merged.append(round(coros_val) if as_int else round(coros_val, 2))
                filled += 1
            elif manual is not None:
                merged.append(manual)
                kept += 1
            else:
                merged.append(None)
        html = replace_marked(html, marker, js_list(merged))
        src = f"{filled} desde Coros, " if coros else ""
        notes.append(f"{marker}: {src}{kept} manuales conservadas, {merged.count(None)} en hueco")
    return html


def snapshot_weekly_manual(html):
    """{ lunes: { 'WEEKLY_RHR': v, 'WEEKLY_SLEEP': v } } con lo que hay en el HTML."""
    old_mondays = [m for m in parse_js_array(get_marked(html, marker_html=False, marker="WEEKLY_MONDAYS")) if isinstance(m, str)]
    if not old_mondays:
        return {}
    out = {}
    for marker in ("WEEKLY_RHR", "WEEKLY_SLEEP"):
        vals = parse_js_array(get_marked(html, marker_html=False, marker=marker))
        for monday, val in zip(old_mondays, vals):
            if val is not None:
                out.setdefault(monday, {})[marker] = val
    return out


# ---------------------------------------------------------------------------
# Encabezado y pie
# ---------------------------------------------------------------------------

def apply_header_footer(html, acts, coros, today, notes):
    fecha_txt = f"{today.day} {MESES_LARGO[today.month-1][:3]} {today.year}"
    html = set_html(html, "UPDATED_DATE", fecha_txt, notes, f"fecha del encabezado: {fecha_txt}")

    if has_marker(html, "FOOTER_INFO"):
        if acts:
            strava_txt = f"actividades del {stats.fmt_range(acts[0]['date'], acts[-1]['date'])}"
        else:
            strava_txt = "actividades de los últimos 12 meses"
        if coros and coros_bits_line(coros):
            # Misma fecha que usa el aviso de Recomendaciones: el último día con
            # datos reales, no la de cabecera del JSON.
            hasta = coros_data.last_data_date(coros) or coros.get("date")
            coros_txt = f"Coros ({coros_bits_line(coros)}) hasta el {hasta or '—'}"
        else:
            coros_txt = "Coros (sin datos estos días)"
        f = f"Datos de Strava ({strava_txt}) y {coros_txt}, actualizado el {today.day} de {MESES_LARGO[today.month-1]} de {today.year}. "
        html = set_html(html, "FOOTER_INFO", f, notes)
    return html


# ---------------------------------------------------------------------------
# Entrenamiento 10K / 21K
# ---------------------------------------------------------------------------

def apply_entreno(html, acts, coros, today, notes):
    if not acts and not coros:
        notes.append("entreno: sin datos de Strava ni Coros, no toco la pestaña")
        return html

    # 0) Estado del plan
    week, bloque = plan_progress(today)
    if has_marker(html, "PLAN_STATUS"):
        left = (GOAL_MARATHON - today).days
        if week is None:
            txt = f"<b>Plan:</b> arranca el {PLAN_START.day} de {MESES_LARGO[PLAN_START.month-1]} de {PLAN_START.year} (semana 1 del bloque 10K)."
        elif week <= PLAN_WEEKS:
            fase = bloque_for_week(week)[1]
            cuenta = (f" Faltan {left} días para la maratón del "
                      f"{GOAL_MARATHON.day} de {MESES_LARGO[GOAL_MARATHON.month-1]} ({GOAL_MARATHON_TIME}, {GOAL_MARATHON_PACE})."
                      if left >= 0 else " La maratón ya se corrió.")
            txt = (f"<b>Plan:</b> hoy {DIAS[today.weekday()]} {today.day} de {MESES_LARGO[today.month-1]} de {today.year} — "
                   f"vas por la <b>semana {week} de {PLAN_WEEKS}</b> ({fase}). Arrancó el "
                   f"{PLAN_START.day} de {MESES_LARGO[PLAN_START.month-1]} de {PLAN_START.year}.{cuenta}")
        else:
            txt = (f"<b>Plan:</b> las {PLAN_WEEKS} semanas del plan ya terminaron (arrancó el "
                   f"{PLAN_START.day} de {MESES_LARGO[PLAN_START.month-1]} de {PLAN_START.year}); toca recuperar de la maratón.")
        html = set_html(html, "PLAN_STATUS", txt, notes, f"plan: semana {week} de {PLAN_WEEKS}")

    # 0b) Objetivo y viabilidad de la maratón (mismo cálculo que el correo)
    if has_marker(html, "MARATHON_GOAL"):
        pb10 = stats.best_effort(acts, 10.0) if acts else None
        pb21 = stats.best_effort(acts, 21.1) if acts else None
        verdict = marathon_goal.assess(today,
                                       best_10k_s=pb10["time_s"] if pb10 else None,
                                       best_half_s=pb21["time_s"] if pb21 else None,
                                       race_date=GOAL_MARATHON)
        marca = ""
        if verdict.get("estimated_s"):
            marca = (f" Marca de referencia: mejor {verdict['base']} → maratón equivalente "
                     f"~{marathon_goal.fmt_hms(verdict['estimated_s'])}.")
        txt = (f"<b>Objetivo y viabilidad:</b> maratón del "
               f"{GOAL_MARATHON.day} de {MESES_LARGO[GOAL_MARATHON.month-1]} de {GOAL_MARATHON.year} "
               f"en <b>{GOAL_MARATHON_TIME}</b> ({GOAL_MARATHON_PACE}). "
               f"<b>{verdict['label']}.</b> {verdict['detail']}{marca}")
        html = set_html(html, "MARATHON_GOAL", txt, notes,
                        f"objetivo maratón: {verdict['label']}")

    # 1) Mejores marcas 10K / 21K (últimos 12 meses, calculadas de Strava)
    if acts and has_marker(html, "ENTRENO_PB"):
        pb10 = stats.best_effort(acts, 10.0)
        pb21 = stats.best_effort(acts, 21.1)
        pieces = []
        if pb10:
            pieces.append(f"tu mejor 10K es <b>{stats.fmt_time(pb10['time_s'])}</b> ({stats.fmt_pace(pb10['pace_s'])})")
        if pb21:
            pieces.append(f"tu mejor 21K es <b>{stats.fmt_time(pb21['time_s'])}</b> ({stats.fmt_pace(pb21['pace_s'])})")
        if pieces:
            html = set_html(html, "ENTRENO_PB", " y ".join(pieces) + " (de los últimos 12 meses en Strava)", notes,
                            "mejores marcas 10K/21K recalculadas")

    # 2) Últimas 4 semanas: sesiones/semana y tirada larga más larga
    if acts and has_marker(html, "ENTRENO_LAST4W"):
        mondays = stats.recent_mondays(today, 4)
        weeks = [stats.weekly_sessions(acts, m) for m in mondays]
        sessions = [w["runs"] for w in weeks]
        if any(sessions):
            mean_runs = sum(sessions) / len(sessions)
            in_window = [a for a in stats.runs(acts) if a["date"] >= mondays[0]]
            longest = max(in_window, key=lambda a: a["km"], default=None)
            txt = f"Últimas 4 semanas registradas: ~{stats.fmt_es(mean_runs, 1)} salidas/semana"
            if longest:
                txt += f", tirada larga hasta {stats.fmt_es(longest['km'], 1)} km"
                if longest["elevation_m"]:
                    txt += f" con desnivel (hasta {longest['elevation_m']:.0f} m)"
            n_walks = sum(w["walks"] for w in weeks)
            walk_km = sum(w["walk_km"] for w in weeks)
            if n_walks:
                txt += (f", más {stats.fmt_es(n_walks / len(weeks), 1)} caminatas/semana "
                        f"({stats.fmt_es(walk_km / len(weeks), 1)} km/semana que también suman volumen)")
            html = set_html(html, "ENTRENO_LAST4W", txt + ".", notes, "últimas 4 semanas: resumen actualizado")

    # 3) Nota de rampa de volumen
    ramp = stats.volume_ramp(acts, today, weeks=4, lookback_weeks=3) if acts else None
    if ramp and has_marker(html, "ENTRENO_VOL_NOTE"):
        if ramp["trough_km"] is not None and ramp["peak_km"] > 0:
            pct = f" (+{ramp['pct']*100:.0f}%)" if ramp["pct"] else ""
            txt = (f"El volumen semanal (carrera + caminatas) ha subido rápido: de "
                   f"{stats.fmt_es(ramp['trough_km'], 1)} km "
                   f"({stats.fmt_week(ramp['trough_monday'])}) a {stats.fmt_es(ramp['peak_km'], 1)} km "
                   f"({stats.fmt_week(ramp['peak_monday'])}) en {ramp['span_weeks']} semanas{pct} dentro de las últimas cuatro semanas completas.")
            html = set_html(html, "ENTRENO_VOL_NOTE", txt, notes, "nota de volumen: actualizada")
        else:
            html = set_html(html, "ENTRENO_VOL_NOTE", "No hay una subida comparable en las últimas cuatro semanas completas.")

    # 4) Gráfico de volumen semanal (barras apiladas) de la pestaña Entrenamiento
    if acts and has_marker(html, "CHARTVOL_LABELS", marker_html=False):
        mondays = stats.recent_mondays(today, CHARTVOL_WEEKS, include_current=True)
        this_monday = stats.week_start(today)
        labels = [stats.week_label(m) + ("*" if m == this_monday else "") for m in mondays]
        _, run_km, walk_km = stats.weekly_km_series(acts, mondays)
        html = set_js(html, "CHARTVOL_LABELS", js_list(labels, quote=True))
        html = set_js(html, "CHARTVOL_RUN", js_list(run_km))
        html = set_js(html, "CHARTVOL_WALK", js_list(walk_km), notes,
                      f"gráfico de volumen: {CHARTVOL_WEEKS} semanas (carrera + caminatas)")

    # 5) Zonas Karvonen (opcionalmente con la FC reposo real de Coros)
    hr_rest, from_coros = hr_rest_for_zones(coros)
    if has_marker(html, "ZONES_META"):
        extra = f" — recalculadas con tu FC reposo real de Coros" if from_coros else ""
        html = set_html(html, "ZONES_META", f"Zonas de FC (Karvonen: FC reposo {hr_rest} · FC máx {HR_MAX}){extra}",
                        notes, f"zonas: FC reposo {hr_rest}")
    if has_marker(html, "ZONES_ROWS"):
        rows = []
        for z in stats.zone_table(hr_rest, HR_MAX):
            color, label, use = ZONE_STYLE[z["name"]]
            rows.append(
                f'<tr><td><span class="zone-chip" style="background:{color}"></span>{z["name"]} — {label}</td>'
                f'<td class="num">{z["lo"]}–{z["hi"]}</td><td>{use}</td></tr>'
            )
        html = set_html(html, "ZONES_ROWS", "\n        " + "\n        ".join(rows))

    # 6) Nota de fuerza (se solapa con la pestaña de Hábitos, a propósito)
    st = stats.strength_stats(acts, today) if acts else None
    if st and has_marker(html, "ENTRENO_STRENGTH_NOTE"):
        if st["last_date"] is None:
            txt = ("No hay ninguna sesión de fuerza registrada en Strava en los últimos 12 meses. "
                   "El plan detallado incluye dos sesiones en casa (martes y viernes, 35–45 min con "
                   "mancuernas y bandas): no son un extra, son la parte que protege las piernas cuando "
                   "sube el volumen. El detalle de cada sesión sale en el correo del día — mira también "
                   "la pestaña de Hábitos.")
        elif st["days_ago"] > 21:
            recientes = f"{st['n_now']} sesiones" if st["n_now"] else "ninguna"
            txt = (f"Tu última sesión de fuerza fue el {stats.fmt_day(st['last_date'])} "
                   f"(hace {st['days_ago']} días) y en los últimos 28 días: {recientes}. "
                   f"El plan pide dos sesiones en casa (martes y viernes, 35–45 min): con el volumen "
                   f"subiendo son la palanca más barata contra las lesiones — mira la pestaña de Hábitos.")
        else:
            txt = (f"Fuerza en marcha: {st['n_now']} sesiones en los últimos 28 días "
                   f"(última el {stats.fmt_day(st['last_date'])}). Mantén las dos del plan "
                   f"(martes y viernes) y baja el peso en las semanas de descarga.")
        html = set_html(html, "ENTRENO_STRENGTH_NOTE", txt, notes, "nota de fuerza: actualizada")

    return html


# ---------------------------------------------------------------------------
# Dieta
# ---------------------------------------------------------------------------

def apply_dieta(html, acts, coros, today, notes):
    if has_marker(html, "DIETA_MENU"):
        from daily_brief import diet_for, DIET, RACES
        from meal_plan import tomorrow_diet
        info = tomorrow_diet(today, diet_for, race_dates=tuple(RACES))
        if not info or not info.get("date"):
            menu_html = '<div class="card">El plan todavía no ha empezado; no hay menú calculado.</div>'
        elif info["kind"] == "libre":
            pautas = ''.join(f'<li>{esc(p)}</li>' for p in info.get("pautas", []))
            menu_html = (f'<p class="sub">Mañana, {esc(info["date"].strftime("%A %d/%m"))}: '
                         f'<b>dieta libre</b> (sábado o domingo). No hay menú cerrado; solo pautas.</p>'
                         f'<div class="card"><h3>Fin de semana: come normal, sin pesar nada</h3>'
                         f'<ul>{pautas}</ul></div>')
        else:
            targets = DIET.get(info.get("session_type"), DIET["descanso"])
            extra = " · tirada de 26 km o más: hidratos ampliados" if info.get("big") else ""
            menu_html = (f'<p class="sub">Mañana, {esc(info["date"].strftime("%A %d/%m"))} '
                         f'({esc(info["kind"])}){esc(extra)}. Referencia del plan: {esc(targets["kcal"])}, '
                         f'proteína {esc(targets["prot"])}, hidratos {esc(targets["carbs"])} y grasa {esc(targets["grasa"])}. '
                         f'Tres opciones completas: elige una y síguela entera.</p><div class="grid2">')
            for menu in info.get("menus", []):
                rows = ''.join(f'<li><b>{esc(name)}:</b> {esc(meal)}</li>' for name, meal in menu['meals'])
                menu_html += (f'<div class="card"><h3>{esc(menu["label"])}</h3><ul>{rows}</ul>'
                              f'<p class="sub">Estimación: ~{menu["kcal"]} kcal · proteína {menu["protein"]} g · '
                              f'hidratos {menu["carbs"]} g · grasa {menu["fat"]} g.</p></div>')
            menu_html += ('</div><p class="sub">Cifras aproximadas con valores genéricos y 4/4/9 kcal por g; '
                          'varían por marca y preparación. Arroz, patata, lentejas, pollo y pescado ya cocinados; '
                          'avena en seco y fruta sin piel. No mezcles platos de opciones distintas. '
                          'Ejemplos sin preferencias ni alergias conocidas: adapta ingredientes e hidratación y '
                          'consulta a un dietista-nutricionista si tienes alergias o necesidades médicas.</p>')
        html = set_html(html, "DIETA_MENU", menu_html, notes, "dieta: menú de mañana (3 opciones)")
    last14 = (coros or {}).get("latest_14") or {}
    steps_avg = stats.as_number(last14.get("steps_avg"))

    # Pasos reales en el texto de introducción (si Coros los trae)
    if steps_avg is not None and has_marker(html, "DIETA_ACTIVITY"):
        html = set_html(html, "DIETA_ACTIVITY",
                        f"(carreras + ~{fmt_miles(steps_avg)} pasos/día de media en 14 días, vía Coros)",
                        notes, f"dieta: pasos {round(steps_avg)}")
    elif coros and has_marker(html, "DIETA_ACTIVITY"):
        html = set_html(html, "DIETA_ACTIVITY", "(carreras; sin datos recientes de pasos)")

    # Contexto real de las últimas semanas
    if (acts or coros) and has_marker(html, "DIETA_CONTEXT"):
        mondays = stats.recent_mondays(today, 4)
        km4 = [stats.weekly_km(acts, m) for m in mondays] if acts else []
        bits = []
        if acts:
            this_week = stats.weekly_sessions(acts, stats.week_start(today))
            week_km = stats.weekly_km(acts, stats.week_start(today))
            # El volumen cuenta todo lo que sea andar: carreras y caminatas.
            detalle = ""
            if this_week["walk_km"] > 0:
                detalle = f" ({stats.fmt_es(this_week['run_km'], 1)} de carrera)"
            bits.append(f"esta semana: {stats.fmt_es(week_km, 1)} km{detalle} "
                        f"en {week_sessions_label(this_week)}")
            if any(km4):
                bits.append(f"media de las 4 semanas anteriores: {stats.fmt_es(sum(km4)/len(km4), 1)} km/semana")
        ratio_coros = stats.as_number((coros or {}).get("latest", {}).get("load_ratio")) if coros else None
        if ratio_coros is not None:
            bits.append(f"ratio de carga {ratio_coros:.2f} (Coros)")
        if steps_avg is not None:
            bits.append(f"~{fmt_miles(steps_avg)} pasos/día en 14 días")
        if bits:
            html = set_html(html, "DIETA_CONTEXT",
                            "<b>Contexto real (auto):</b> " + " · ".join(bits) +
                            ". Ajusta las calorías de los días de calidad/tirada larga según lo que toque cada día.",
                            notes, "dieta: contexto actualizado")
    return html


# ---------------------------------------------------------------------------
# Hábitos
# ---------------------------------------------------------------------------

def apply_habitos(html, acts, coros, today, notes):
    # 01 · Fuerza
    if acts and has_marker(html, "HABIT_01_BODY"):
        st = stats.strength_stats(acts, today)
        if st["last_date"] is not None:
            prev = f" (las 4 semanas anteriores: {st['n_prev']})" if st["n_prev"] else ""
            recientes = f"{st['n_now']} sesiones" if st["n_now"] else "ninguna"
            txt = (f"Última sesión registrada: {stats.fmt_day(st['last_date'])} (hace {st['days_ago']} días). "
                   f"En los últimos 28 días: {recientes}{prev}. Con el volumen de carrera subiendo, "
                   f"puede ayudarte a mantener fuerza y tolerancia a la carga de aquí a la maratón. 25–30 min: sentadilla, zancada, "
                   f"puente de glúteo, plancha/core, gemelo.")
            html = set_html(html, "HABIT_01_BODY", txt, notes, f"hábitos 01: última fuerza {st['last_date']}")
        else:
            html = set_html(html, "HABIT_01_BODY", "No hay sesiones de fuerza registradas en los datos disponibles. La fuerza del plan es opcional; revisa Strava si la hiciste sin registrarla.")

    elif has_marker(html, "HABIT_01_BODY"):
        html = set_html(html, "HABIT_01_BODY", "No hay sesiones de fuerza registradas en los datos disponibles. La fuerza del plan es opcional; revisa Strava si la hiciste sin registrarla.")

    # 02 · Sueño / pasos
    nights = stats.sleep_short_nights(coros, today, days=30, n=3)
    if nights and has_marker(html, "HABIT_02_BODY"):
        def night_txt(n):
            base = f"{fmt_hours(n['hours'])} el {n['date'].day}/{n['date'].month}"
            if n["steps"]:
                base += f" ({fmt_miles(n['steps'])} pasos)"
            return base
        listed = "; ".join(night_txt(n) for n in nights)
        tail = ""
        if any(n["steps"] and n["steps"] >= 15000 for n in nights):
            tail = " Algunas coinciden con días de muchos pasos; esto no demuestra la causa."
        txt = (f"Tus noches más cortas de los últimos 30 días: {listed}.{tail} "
               f"Son justo las noches en las que más necesitas recuperar — intenta adelantar la hora de acostarte esos días.")
        html = set_html(html, "HABIT_02_BODY", txt, notes, "hábitos 02: noches más cortas actualizadas")
    elif has_marker(html, "HABIT_02_BODY"):
        html = set_html(html, "HABIT_02_BODY", "Sin datos de sueño recientes disponibles; no se pueden evaluar las noches más cortas.")

    # 03 · Correr Z2 realmente en Z2
    hr_rest, _ = hr_rest_for_zones(coros)
    ceiling = stats.karvonen(hr_rest, HR_MAX)["Z2"][1]
    hard = stats.hard_runs(acts, ceiling, today, days=28) if acts else None
    if hard and hard["n_with_hr"] and has_marker(html, "HABIT_03_BODY"):
        if hard["n_hard"] == 0:
            txt = (f"Ninguna de tus {hard['n_with_hr']} salidas de las últimas 4 semanas con pulso pasó del techo de Z2 "
                   f"({ceiling} bpm): el rodaje fácil está controlado. Sigue usando la FC como límite duro, no la sensación.")
        else:
            worst = hard["worst"]
            extra = ""
            if worst:
                extra = (f" La más alta: {worst['avg_hr']:.0f} bpm de media el {worst['date'].day}/{worst['date'].month}"
                         f" ({esc(worst['name'])}).") if worst.get("name") else ""
            txt = (f"De tus últimas {hard['n_runs']} salidas ({hard['n_with_hr']} con pulso), {hard['n_hard']} acabaron con "
                   f"FC media por encima del techo de Z2 ({ceiling} bpm).{extra} Este recuento incluye carreras y series, por lo que no indica por sí solo que los rodajes fáciles sean demasiado intensos.")
        html = set_html(html, "HABIT_03_BODY", txt, notes, f"hábitos 03: {hard['n_hard']}/{hard['n_with_hr']} salidas sobre Z2")

    elif has_marker(html, "HABIT_03_BODY"):
        html = set_html(html, "HABIT_03_BODY", "Sin salidas recientes con frecuencia cardiaca suficiente para evaluar. En rodajes fáciles usa Z2 como referencia.")

    # 05 · Subir el volumen con calma
    ramp = stats.volume_ramp(acts, today, weeks=4, lookback_weeks=3) if acts else None
    if ramp and ramp["trough_km"] is not None and has_marker(html, "HABIT_05_BODY"):
        pct = f" (+{ramp['pct']*100:.0f}%)" if ramp["pct"] else ""
        txt = (f"Pasaste de {stats.fmt_es(ramp['trough_km'], 1)} km ({stats.fmt_week(ramp['trough_monday'])}) a "
               f"{stats.fmt_es(ramp['peak_km'], 1)} km ({stats.fmt_week(ramp['peak_monday'])}) en {ramp['span_weeks']} semanas{pct} dentro de las últimas cuatro semanas completas "
               f"(contando carrera y caminatas). Valora los aumentos de forma gradual y según recuperación, "
               f"salvo semanas de descarga.")
        html = set_html(html, "HABIT_05_BODY", txt, notes, "hábitos 05: rampa de volumen actualizada")
    elif has_marker(html, "HABIT_05_BODY"):
        html = set_html(html, "HABIT_05_BODY", "No hay datos suficientes en las últimas cuatro semanas completas para comparar la progresión de volumen.")

    # 05b · Volumen frente al que pide el bloque de maratón
    if acts and has_marker(html, "HABIT_05B_BODY"):
        week, _ = plan_progress(today)
        mondays = stats.recent_mondays(today, 4)
        km4 = [stats.weekly_km(acts, m) for m in mondays]
        media = sum(km4) / len(km4)
        if week and week >= MARATHON_BUILD_START_WEEK:
            fase = bloque_for_week(week)[1]
            objetivo = {"Desarrollo maratón": "36-47 km/sem",
                        "Pico maratón": "51-63 km/sem",
                        "Afinado maratón": "28-40 km/sem"}.get(fase, "según la fase")
            txt = (f"Media de las últimas 4 semanas: <b>{stats.fmt_es(media, 1)} km/sem</b> "
                   f"(carrera + caminatas) frente a los <b>{objetivo}</b> de la fase de {fase.lower()}. "
                   f"La maratón se gana en estas semanas: si la media va muy por debajo, recorta el ritmo de las "
                   f"calidades antes que el kilometraje de los rodajes.")
        else:
            txt = (f"Media de las últimas 4 semanas: <b>{stats.fmt_es(media, 1)} km/sem</b>. El bloque de "
                   f"maratón pide 36-47 km/sem en desarrollo y 51-63 km/sem en el pico (semanas 26-30).")
        html = set_html(html, "HABIT_05B_BODY", txt, notes, "hábitos 05b: volumen frente al bloque de maratón")

    return html


# ---------------------------------------------------------------------------
# Sueño — bloque al final de Hábitos
#
# Todo sale de `stats.sleep_analysis`, que devuelve None en cuanto falta el
# dato. Aquí no se redondea hacia arriba ni se rellena ningún hueco: si Coros no
# trae `sleep_hours`, el bloque muestra que no hay datos.
# ---------------------------------------------------------------------------

def build_sleep_cards(a):
    """Las 4 tarjetas del bloque de sueño (.grid4).

    Recibe solo el dict de `stats.sleep_analysis`, así que no tiene de dónde
    sacarse un número: lo que falta sale como "—". Con `n == 0` devuelve None en
    vez de pintar "None%" — hoy `apply_sleep` ya sale antes, pero así un
    refactor no puede colar una tarjeta inventada.
    """
    if not a.get("n"):
        return None
    target = stats.fmt_minutes(a["target"])
    noches = "noche" if a["n"] == 1 else "noches"
    if a["delta7"] is None:
        trend_big = "—"
        trend_sub = "Hacen falta 14 noches con dato para comparar una semana con la anterior."
    else:
        trend_big = f'{fmt_hours_compact(a["last7"])} {delta_span(a["last7"], a["prev7"], kind="hours")}'
        trend_sub = f'Últimas 7 noches frente a las 7 anteriores ({fmt_hours_compact(a["prev7"])}).'
    return (
        '<div class="grid4">\n'
        f'      <div class="card"><h3>Media ({a["n"]} {noches})</h3><div class="big">{fmt_hours(a["mean"])}</div>'
        f'<div class="sub">Rango {stats.fmt_minutes(a["lo"])}–{stats.fmt_minutes(a["hi"])} · objetivo {target}.</div></div>\n'
        f'      <div class="card"><h3>Noches en objetivo</h3><div class="big">{a["on_target_pct"]}%</div>'
        f'<div class="sub">{a["n"] - a["below"]} de {a["n"]} {noches} por encima de {target}.</div></div>\n'
        f'      <div class="card"><h3>Deuda de sueño</h3><div class="big">{fmt_hours(a["debt_h"])}</div>'
        f'<div class="sub">Horas por debajo del objetivo acumuladas en los últimos {a["days"]} días.</div></div>\n'
        f'      <div class="card"><h3>Tendencia (7 vs 7)</h3><div class="big">{trend_big}</div>'
        f'<div class="sub">{trend_sub}</div></div>\n'
        '    </div>'
    )


def build_sleep_notes(a, coros):
    """Noches peores + lo que Coros no da (las fases), que conviene que se lea.

    Las peores salen de `a["series"]`, no de `stats.sleep_short_nights`: así las
    notas miran exactamente la misma ventana que las tarjetas y el gráfico.
    """
    bits = []
    pasos = {}
    for d in (coros or {}).get("days", []):
        try:
            day = date.fromisoformat(str(d.get("date"))[:10])
        except (ValueError, TypeError):
            continue
        s = stats.as_number(d.get("steps"))
        if s is not None:
            pasos[day] = s

    # `series` ya viene ordenado por fecha, y sorted() es estable: a igualdad de
    # horas gana la noche más antigua, así que el texto no baila entre ejecuciones.
    peores = sorted(a["series"], key=lambda r: r[1])[:3]
    if peores:
        def one(item):
            dia, horas = item
            txt = f"{stats.fmt_minutes(horas)} del {dia.day}/{dia.month}"
            if dia in pasos:
                txt += f" ({fmt_miles(pasos[dia])} pasos)"
            return txt
        bits.append("Las noches más cortas de la ventana: " + ", ".join(one(x) for x in peores) + ".")
    if a["worst"] is not None and a["best"] is not None:
        gap = a["best"]["hours"] - a["worst"]["hours"]
        bits.append(
            f"De la mejor noche ({stats.fmt_minutes(a['best']['hours'])} del "
            f"{a['best']['date'].day}/{a['best']['date'].month}) a la peor "
            f"({stats.fmt_minutes(a['worst']['hours'])} del {a['worst']['date'].day}/{a['worst']['date'].month}) "
            f"hay {stats.fmt_minutes(gap)} de diferencia — mucha irregularidad, y es lo primero que se puede arreglar."
        )
    bits.append(
        "El análisis usa la duración del sueño principal de COROS; las fases "
        "(ligero/profundo/REM) no se analizan en este dashboard."
    )
    return " ".join(bits)


def apply_sleep(html, coros, today, notes=None):
    """Tarjetas, gráfico y veredicto del sueño (pestaña Hábitos).

    Ventana de 30 días naturales terminada hoy. Si no hay datos de sueño,
    se muestra un aviso y el gráfico deja huecos en lugar de datos antiguos.
    """
    notes = notes if notes is not None else []
    a = stats.sleep_analysis(coros, today, days=stats.SLEEP_WINDOW_DAYS, target=SLEEP_TARGET_HOURS)

    if a["n"] == 0:
        html = set_html(html, "SLEEP_TITLE", "Análisis del sueño — últimos 30 días · sin datos disponibles")
        html = set_html(html, "SLEEP_CARDS", '<div class="card">Sin datos de sueño disponibles para esta ventana.</div>')
        html = set_html(html, "SLEEP_VERDICT", "<b>Sueño:</b> sin datos suficientes para el análisis.")
        html = set_html(html, "SLEEP_NOTES", "Comprueba el paso Fetch sueño de COROS; no se muestran cifras antiguas como si fueran actuales.")
        notes.append("sueño (Hábitos): sin noches con dato en los últimos 30 días")

    if a["n"] and has_marker(html, "SLEEP_TITLE"):
        html = replace_marked_html(
            html, "SLEEP_TITLE",
            f"Análisis del sueño — últimos {a['days']} días "
            f"({a['n']} {'noche' if a['n'] == 1 else 'noches'} con dato · "
            f"Coros {esc((coros or {}).get('date') or '—')})",
        )

    cards = build_sleep_cards(a)
    if cards:
        html = set_html(
            html, "SLEEP_CARDS", cards, notes,
            f"sueño: media {stats.fmt_minutes(a['mean'])} en {a['n']} "
            f"{'noche' if a['n'] == 1 else 'noches'} · veredicto '{a['verdict']}'",
        )
    verdict = stats.sleep_verdict(a)
    if verdict:
        html = set_html(html, "SLEEP_VERDICT", f"<b>Sueño:</b> {verdict}")
    if a["n"]:
        html = set_html(html, "SLEEP_NOTES", build_sleep_notes(a, coros))

    # Gráfico: misma forma que el de FC reposo (30 días, null donde no hay dato),
    # con la línea del objetivo encima para que el hueco se vea de un vistazo.
    days = coros_data.by_date(coros)
    last = [(today - timedelta(days=i)).isoformat() for i in range(a["days"] - 1, -1, -1)]
    values = [stats.as_number(days.get(d, {}).get("sleep_hours")) for d in last]
    if has_marker(html, "SLEEP30_LABELS", marker_html=False):
        html = replace_marked(html, "SLEEP30_LABELS",
                              js_list([d[5:].replace("-", "/") for d in last], quote=True))
    if has_marker(html, "SLEEP30_DATA", marker_html=False):
        html = replace_marked(html, "SLEEP30_DATA",
                              js_list([round(v, 2) if v is not None else None for v in values]))
    if has_marker(html, "SLEEP30_TARGET", marker_html=False):
        html = replace_marked(html, "SLEEP30_TARGET", js_list([a["target"]] * len(values)))
    notes.append(f"gráfico de sueño: {sum(1 for v in values if v is not None)}/{len(values)} noches con dato")
    return html


# ---------------------------------------------------------------------------
# Historial
# ---------------------------------------------------------------------------

def snapshot_weekly_cards(html, today=None):
    """Lee las tarjetas de semana que ya hay en el HTML → { lunes: {...} }.

    Sirve para no perder tus valores manuales de Sueño / FC reposo cuando Strava
    regenera esa rejilla (Coros casi nunca trae sueño, así que sin esto se
    quedaría en '—'). El año se deduce buscando la fecha más cercana a hoy.
    """
    block = get_marked(html, marker="WEEKLY_CARDS")
    if not block:
        return {}
    out = {}
    today = today or date.today()
    for card in re.findall(r'<div class="wk-lbl">(.*?)</div>(.*?)(?=<div class="wcard|<div class="wk-lbl">|$)', block, re.DOTALL):
        label, body = card
        monday = _monday_from_label(label, today)
        if monday is None:
            continue
        vals = {}
        sleep = re.search(r'<span>Sueño[^<]*(?:<i[^>]*>.*?</i>)?</span>\s*<span class="v">(\d+)\s*h\s*(\d+)\s*m', body)
        if sleep:
            vals["sleep_hours"] = int(sleep.group(1)) + int(sleep.group(2)) / 60
        rhr = re.search(r'<span>FC reposo</span>\s*<span class="v">(\d+)\s*bpm', body)
        if rhr:
            vals["resting_hr"] = int(rhr.group(1))
        if vals:
            out[monday.isoformat()] = vals
    return out


def _monday_from_label(label, today):
    """'8–14 jun' / '29 jun–5 jul' / '14-20 sep · en curso' → el lunes de esa semana."""
    txt = label.split("·")[0].strip()
    parts = re.split(r"[–-]", txt.replace("\u2013", "-"))
    if len(parts) < 2:
        return None

    def parse(part, fallback_month=None):
        m = re.match(r"^\s*(\d{1,2})\s*([a-záéíóú]{3,})?\s*$", part, re.IGNORECASE)
        if not m:
            return None
        day = int(m.group(1))
        month_txt = (m.group(2) or fallback_month or "").lower()[:3]
        month = next((i + 1 for i, name in enumerate(MESES_LARGO) if name.startswith(month_txt)), None) if month_txt else None
        return (day, month)

    end = parse(parts[-1])
    start = parse(parts[0], fallback_month=(MESES_LARGO[end[1] - 1] if end and end[1] else None))
    if not (start and end and start[1] and end[1]):
        return None
    best = None
    for year in (today.year - 1, today.year, today.year + 1):
        try:
            d = date(year, start[1], start[0])
        except ValueError:
            continue
        monday = stats.week_start(d)
        dist = abs((monday - today).days)
        if best is None or dist < best[0]:
            best = (dist, monday)
    return best[1] if best else None


def snapshot_monthly_cards(html):
    """{ 1..12: '<div class="mcard">…</div>' } con las tarjetas mensuales manuales."""
    block = get_marked(html, marker="MONTHLY_CARDS")
    if not block:
        return {}
    out = {}
    for snippet in re.findall(r'<div class="mcard">.*?</div></div>', block, re.DOTALL):
        m = re.search(r"<h4>([^<]+)</h4>", snippet)
        if not m:
            continue
        name = m.group(1).strip().lower()
        month = next((i + 1 for i, mes in enumerate(MESES_LARGO) if mes.startswith(name[:3])), None)
        if month:
            out[month] = snippet.strip()
    return out


# ---------------------------------------------------------------------------
# Carreras: detección automática y memoria entre ejecuciones
# ---------------------------------------------------------------------------
# El dashboard se regenera cada día desde cero con lo que devuelva Strava de los
# últimos 365 días. Eso ya incluye cualquier cursa nueva, así que el Historial se
# actualiza solo… salvo que Strava no la etiquete como carrera y que el nombre no
# se reconozca, o que un día Strava devuelva menos actividades de las normales.
# Para no perder lo ya detectado, las carreras se guardan en el propio HTML
# (`RACE_LOG`) y en cada ejecución se fusionan con las de Strava: se añaden las
# nuevas y se conservan las antiguas que sigan dentro de la ventana.

RACE_LOG_DAYS = 400          # se conservan las carreras del último año largo
RACE_LOG_MAX = 60            # tope de entradas guardadas


def parse_race_log(html):
    """[[iso, nombre, km, segundos], …] guardado en el HTML (o [])."""
    raw = get_marked(html, marker_html=False, marker="RACE_LOG")
    if not raw:
        return []
    try:
        data = json.loads(raw.strip() or "[]")
    except ValueError:
        return []
    out = []
    for item in data if isinstance(data, list) else []:
        if not isinstance(item, list) or len(item) < 3:
            continue
        try:
            d = date.fromisoformat(str(item[0])[:10])
            km = float(item[2])
        except (TypeError, ValueError):
            continue
        name = str(item[1] or "Carrera")
        secs = item[3]
        try:
            secs = int(secs) if secs is not None else None
        except (TypeError, ValueError):
            secs = None
        out.append({"date": d, "name": name, "km": km, "time_s": secs})
    return out


def _race_key(d, km):
    """Clave tolerante: mismo día y distancia (±200 m) = misma carrera.

    El nombre no entra en la clave a propósito: Strava lo cambia (o lo devuelve
    en otro idioma) y serviría para duplicar la misma carrera.
    """
    return (d.isoformat(), round(km * 5))  # 0,2 km de margen


def merge_races(detected, previous, today, days=RACE_LOG_DAYS):
    """Une carreras de Strava con las guardadas, sin duplicar.

    `previous` son las que ya estaban en el HTML; `detected` las de esta
    ejecución. Las guardadas solo se usan si siguen en la ventana y no chocan
    con una detectada (misma fecha y distancia).
    """
    merged, seen = [], set()
    for r in detected:
        key = _race_key(r["date"], r["km"])
        if key in seen:
            continue
        seen.add(key)
        merged.append(dict(r))
    limite = today - timedelta(days=days)
    for r in previous:
        if r["date"] > today or r["date"] < limite:
            continue
        key = _race_key(r["date"], r["km"])
        if key in seen:      # ya la tenemos desde Strava (con su nombre bueno)
            continue
        seen.add(key)
        item = dict(r)
        item.setdefault("inferred", True)
        item["kept"] = True   # venía del HTML, no de esta descarga de Strava
        merged.append(item)
    merged.sort(key=lambda r: r["date"], reverse=True)
    return merged[:RACE_LOG_MAX]


def race_log_js(races):
    """Lista JSON para `RACE_LOG` (compacta, sin acentos rotos)."""
    payload = [[r["date"].isoformat(), r["name"], round(float(r["km"]), 2), r.get("time_s")]
               for r in races]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def new_races(merged, previous, today):
    """Carreras que no estaban guardadas antes (para destacarlas al avisar)."""
    prev_keys = {_race_key(r["date"], r["km"]) for r in previous}
    return [r for r in merged if _race_key(r["date"], r["km"]) not in prev_keys
            and r["date"] <= today]


def apply_race_log(html, races, today, notes):
    """Guarda la lista fusionada en el HTML (marcador script `RACE_LOG`)."""
    if not has_marker(html, "RACE_LOG", marker_html=False):
        return html
    html = replace_marked(html, "RACE_LOG", race_log_js(races))
    notes.append(f"carreras guardadas: {len(races)}")
    return html


def apply_historial(html, acts, coros, today, notes):
    coros_weeks = stats.coros_weekly_map(coros)
    manual_cards = snapshot_weekly_cards(html)

    # 0) Nota de cobertura (solo si hay datos: sin ellos, el texto manual
    #    explica más que cualquier cosa que podamos generar)
    if (acts or coros) and has_marker(html, "HIST_COVERAGE_NOTE"):
        bits = []
        if acts:
            bits.append(f"actividades de Strava del {stats.fmt_range(acts[0]['date'], acts[-1]['date'])}")
        if coros:
            try:
                coros_day = date.fromisoformat(str(coros.get("date"))[:10])
            except (TypeError, ValueError):
                coros_day = None
            cuando = stats.fmt_day(coros_day) if coros_day else str(coros.get("date", "—"))
            bits.append(f"Coros hasta el {cuando} ({coros_bits_line(coros)})")
        week, bloque = plan_progress(today)
        plan_txt = (f"Hoy es {DIAS[today.weekday()]} {today.day} de {MESES_LARGO[today.month-1]} y vas por la semana {week} de {PLAN_WEEKS} "
                    f"del plan ({bloque_for_week(week)[1]})." if week and week <= PLAN_WEEKS else
                    f"Hoy es {DIAS[today.weekday()]} {today.day} de {MESES_LARGO[today.month-1]}.")
        txt = (f"<b>Cobertura de datos:</b> {'; '.join(bits) if bits else 'sin datos nuevos'}. "
               f"El detalle semana a semana cubre las últimas {WEEKLY_CARDS} semanas completas. {plan_txt}")
        html = set_html(html, "HIST_COVERAGE_NOTE", txt, notes)

    # 1) Tarjetas de tendencia (4 + 4 semanas) y veredicto
    t = stats.trend(acts, coros, today, weeks=4)
    rng_now = stats.fmt_range(t["now"]["start"], t["now"]["end"])
    rng_prev = stats.fmt_range(t["prev"]["start"], t["prev"]["end"])

    if t["vol"]["now"] is not None and has_marker(html, "TREND_VOL_CARD"):
        pct = None
        if t["vol"]["prev"]:
            pct = (t["vol"]["now"] - t["vol"]["prev"]) / t["vol"]["prev"] * 100
        # Volumen a pie: carrera + caminatas, con el desglose de cuánto es correr.
        run_now = t.get("vol_run", {}).get("now")
        desglose = ""
        if run_now is not None and t["vol"]["now"] and abs(run_now - t["vol"]["now"]) >= 0.05:
            desglose = (f' · {stats.fmt_es(run_now, 1)} km de carrera y '
                        f'{stats.fmt_es(t["vol"]["now"] - run_now, 1)} km caminando de media')
        card = (f'<div class="card">\n        <h3>Volumen a pie</h3>\n'
                f'        <div class="big">{stats.fmt_es(t["vol"]["now"], 1)} <span style="font-size:16px;">km/sem</span> '
                f'{delta_span(pct, 0, kind="pct")}</div>\n'
                f'        <div class="sub">Media de las últimas 4 semanas ({rng_now}), carrera + caminatas')
        if t["vol"]["prev"] is not None:
            card += f', frente a las 4 anteriores ({rng_prev}, {stats.fmt_es(t["vol"]["prev"], 1)} km/sem).'
        else:
            card += "."
        if desglose:
            card += desglose + "."
        card += '</div>\n      </div>'
        html = set_html(html, "TREND_VOL_CARD", card, notes, "historial: tarjeta de volumen")

    if t["rhr"]["now"] is not None and has_marker(html, "TREND_RHR_CARD"):
        d = (t["rhr"]["now"] - t["rhr"]["prev"]) if t["rhr"]["prev"] is not None else None
        card = (f'<div class="card">\n        <h3>FC reposo</h3>\n'
                f'        <div class="big">{t["rhr"]["now"]:.0f} <span style="font-size:16px;">bpm</span> '
                f'{delta_span(t["rhr"]["now"], t["rhr"]["prev"], good_up=False, kind="bpm")}</div>\n'
                f'        <div class="sub">Media de {t["rhr"]["n_now"]} días con dato de Coros en las últimas 4 semanas ({rng_now})')
        if d is not None and abs(d) >= 0.5:
            card += (f' → {stats.fmt_es(d, 1)} bpm respecto a las 4 anteriores '
                     f'({stats.fmt_es(t["rhr"]["prev"], 1)} bpm, {t["rhr"]["n_prev"]} días con dato).')
        elif d is not None:
            card += f' → prácticamente igual que las 4 anteriores ({stats.fmt_es(t["rhr"]["prev"], 1)} bpm).'
        else:
            card += ' (aún no hay 4 semanas anteriores con dato de Coros para comparar).'
        card += '</div>\n      </div>'
        html = set_html(html, "TREND_RHR_CARD", card, notes, "historial: tarjeta de FC reposo")

    if t["sleep"]["now"] is not None and has_marker(html, "TREND_SLEEP_CARD"):
        card = (f'<div class="card">\n        <h3>Sueño</h3>\n'
                f'        <div class="big">{fmt_hours_compact(t["sleep"]["now"])} '
                f'{delta_span(t["sleep"]["now"], t["sleep"]["prev"], kind="hours")}</div>\n'
                f'        <div class="sub">Media de {t["sleep"]["n_now"]} noches con dato de Coros ({rng_now}).</div>\n      </div>')
        html = set_html(html, "TREND_SLEEP_CARD", card, notes, "historial: tarjeta de sueño")

    if has_marker(html, "TREND_VERDICT"):
        sent = []
        if t["vol"]["now"] is not None and t["vol"]["prev"]:
            pct = (t["vol"]["now"] - t["vol"]["prev"]) / t["vol"]["prev"] * 100
            if pct >= 20:
                sent.append(f"el volumen sube un {pct:.0f}% respecto a las 4 semanas anteriores")
            elif pct <= -20:
                sent.append(f"el volumen ha bajado un {abs(pct):.0f}%")
            else:
                sent.append("el volumen se mantiene estable")
        warn = False
        if t["rhr"]["now"] is not None and t["rhr"]["prev"] is not None:
            d = t["rhr"]["now"] - t["rhr"]["prev"]
            if d >= 2:
                sent.append(f"y la FC reposo lo está notando ({d:+.0f} bpm)")
                warn = True
            elif d <= -2:
                sent.append(f"y la FC reposo mejora ({d:+.0f} bpm)")
        if t["sleep"]["now"] is not None and t["sleep"]["prev"] is not None:
            mins = (t["sleep"]["now"] - t["sleep"]["prev"]) * 60
            if mins <= -15:
                sent.append(f"el sueño baja {abs(mins):.0f} min")
                warn = True
            elif mins >= 15:
                sent.append(f"el sueño mejora {mins:.0f} min")
        if sent:
            conclusion = ("No es alarmante, pero es el momento de reforzar el descanso en los días de carga alta "
                          "(pestaña Hábitos) antes de seguir subiendo volumen.") if warn else \
                         ("Toleras bien la carga: hay margen para seguir subiendo volumen con control.")
            html = set_html(html, "TREND_VERDICT", "En conjunto: " + ", ".join(sent) + ". " + conclusion, notes,
                            "historial: veredicto actualizado")

    # 2) Carreras del año (Strava workout_type = Race + reconocidas por nombre)
    previous_races = parse_race_log(html)
    merged_races = merge_races(stats.races(acts), previous_races, today) if acts else previous_races
    for r in new_races(merged_races, previous_races, today):
        notes.append(f"carrera nueva detectada: {r['name']} ({r['date'].isoformat()}, "
                     f"{stats.fmt_es(r['km'], 1)} km)")
    if has_marker(html, "RACES"):
        # Ventana móvil de 12 meses (no "año natural"): así una carrera de
        # diciembre no desaparece del Historial el 1 de enero.
        desde = today - timedelta(days=365)
        year_races = [r for r in merged_races if desde <= r["date"] <= today]
        year_races.sort(key=lambda r: r["date"], reverse=True)
        if year_races:
            items = []
            for r in year_races:
                cuando = f"{r['date'].day} {MESES_LARGO[r['date'].month-1]}"
                items.append(
                    f'<div class="race-item"><div><div class="rname">{esc(r["name"])}</div>'
                    f'<div class="rmeta">{cuando} · {stats.fmt_es(r["km"], 1)} km</div></div>'
                    f'<div class="num">{stats.fmt_time(r["time_s"])}</div></div>'
                )
            html = set_html(html, "RACES", "\n      ".join(items), notes, f"historial: {len(year_races)} carreras (últimos 12 meses)")
        else:
            html = set_html(html, "RACES", "<p>Sin carreras identificadas en los últimos 12 meses. Marca la actividad como carrera o revisa su sincronización.</p>")

    # 3) Gráficos mensuales (barras + FC reposo) y tarjetas mensuales
    manual_months = snapshot_monthly_cards(html)
    if acts:
        year = today.year
        months = list(range(1, today.month + 1))
        vol_split = stats.month_volume_split(acts, year)
        vol = {m: v["km"] for m, v in vol_split.items()}
        manual_year = parse_js_array(get_marked(html, marker_html=False, marker="MONTHLY_YEAR"))
        manual_rhr = [v for v in parse_js_array(get_marked(html, marker_html=False, marker="MONTHLY_RHR"))]
        coros_rhr = stats.coros_month_rhr(coros, year) if coros else {}

        if any(m in vol for m in months):
            html = set_js(html, "MONTHLY_LABELS",
                          js_list([f"{MESES[m-1]}{'*' if m == today.month else ''}" for m in months], quote=True))
            # Barras apiladas: carrera + caminatas (la altura total es el volumen)
            html = set_js(html, "MONTHLY_VOL_RUN", js_list([(vol_split.get(m) or {}).get("run_km") or 0.0 for m in months]))
            html = set_js(html, "MONTHLY_VOL_WALK", js_list([(vol_split.get(m) or {}).get("walk_km") or 0.0 for m in months]),
                          notes, "historial: barras mensuales (carrera + caminatas)")
            html = set_js(html, "MONTHLY_YEAR", str(year))
            html = set_html(html, "MONTHLY_VOL_YEAR", str(year))
            html = set_html(html, "MONTHLY_RHR_YEAR", str(year))

            # FC reposo mensual: dato de Coros si lo hay; si no, se conserva el
            # valor manual (solo si el array manual es del mismo año).
            same_year = bool(manual_year) and int(manual_year[0]) == year
            rhr_vals = []
            for i, m in enumerate(months):
                if m in coros_rhr:
                    rhr_vals.append(coros_rhr[m]["avg"])
                elif same_year and i < len(manual_rhr):
                    rhr_vals.append(manual_rhr[i])
                else:
                    rhr_vals.append(None)
            html = set_js(html, "MONTHLY_RHR", js_list(rhr_vals), notes, "historial: FC reposo mensual")

        if has_marker(html, "MONTHLY_RANGE_TITLE"):
            title = (f"Resumen mensual — {MESES_LARGO[0]}" if today.month == 1
                     else f"Resumen mensual — {MESES_LARGO[0]} a {MESES_LARGO[today.month-1]}")
            html = set_html(html, "MONTHLY_RANGE_TITLE", title)

        if has_marker(html, "MONTHLY_CARDS"):
            cards = []
            for m in months:
                km = vol.get(m)
                sess = stats.month_sessions(acts, year).get(m, {})
                race = next((r for r in merged_races if r["date"].year == year and r["date"].month == m), None)
                coros_m = coros_rhr.get(m)
                if km is None and not sess.get("runs") and not sess.get("walks"):
                    # Sin dato en Strava: se conserva la tarjeta manual de ese mes
                    if m in manual_months:
                        cards.append(manual_months[m])
                    continue
                parts = []
                if sess.get("runs"):
                    parts.append(f"{sess['runs']} salida" + ("s" if sess["runs"] > 1 else ""))
                if sess.get("walks"):
                    walk_km = (vol_split.get(m) or {}).get("walk_km") or 0.0
                    parts.append(f"{sess['walks']} caminata" + ("s" if sess["walks"] > 1 else "")
                                 + f" ({stats.fmt_es(walk_km, 1)} km)")
                if sess.get("strength"):
                    parts.append(f"{sess['strength']} de fuerza")
                if coros_m:
                    parts.append(f"FC reposo {coros_m['avg']:.0f} bpm")
                if race:
                    parts.append(esc(race["name"]))
                cards.append(
                    f'<div class="mcard"><h4>{MESES_LARGO[m-1].capitalize()}</h4>'
                    f'<div class="v">{stats.fmt_es(km or 0, 1)} km</div>'
                    f'<div class="m2">{" · ".join(parts) if parts else "—"}</div></div>'
                )
            if cards:
                html = set_html(html, "MONTHLY_CARDS", "\n      ".join(cards), notes, f"historial: {len(cards)} meses resumidos")

    # 4) Gráfico de tendencia semanal (rolling window de semanas consecutivas)
    if acts:
        mondays = stats.recent_mondays(today, MAX_WEEKS_IN_CHART, include_current=True)
        this_monday = stats.week_start(today)
        _, run_values, walk_values = stats.weekly_km_series(acts, mondays)
        labels = [stats.week_label(m) + ("*" if m == this_monday else "") for m in mondays]
        html = set_js(html, "WEEKLY_LABELS", js_list(labels, quote=True))
        html = set_js(html, "WEEKLY_VOL_RUN", js_list(run_values))
        html = set_js(html, "WEEKLY_VOL_WALK", js_list(walk_values))
        html = set_js(html, "WEEKLY_MONDAYS", js_list([m.isoformat() for m in mondays], quote=True))
        notes.append(f"gráfico semanal: {MAX_WEEKS_IN_CHART} semanas")
        mondays_iso = [m.isoformat() for m in mondays]
    else:
        mondays_iso = [m for m in parse_js_array(get_marked(html, marker_html=False, marker="WEEKLY_MONDAYS")) if isinstance(m, str)]

    # 5) Tarjetas "semana a semana" (12 semanas completas)
    if acts and has_marker(html, "WEEKLY_CARDS"):
        mondays = stats.recent_mondays(today, WEEKLY_CARDS)
        max_km = max((stats.weekly_km(acts, m) for m in mondays), default=0)
        cards = []
        for i, m in enumerate(mondays):
            sess = stats.weekly_sessions(acts, m)
            km = sess["km"]
            prev_km = stats.weekly_km(acts, m - timedelta(days=7))
            iso = m.isoformat()
            coros_w = coros_weeks.get(iso) or {}
            sleep = stats.as_number(coros_w.get("sleep_hours"))
            if sleep is None:
                sleep = (manual_cards.get(iso) or {}).get("sleep_hours")
            rhr = stats.as_number(coros_w.get("resting_hr"))
            if rhr is None:
                rhr = (manual_cards.get(iso) or {}).get("resting_hr")
            prev_iso = (m - timedelta(days=7)).isoformat()
            prev_sleep = stats.as_number((coros_weeks.get(prev_iso) or {}).get("sleep_hours"))
            if prev_sleep is None:
                prev_sleep = (manual_cards.get(prev_iso) or {}).get("sleep_hours")
            prev_rhr = stats.as_number((coros_weeks.get(prev_iso) or {}).get("resting_hr"))
            if prev_rhr is None:
                prev_rhr = (manual_cards.get(prev_iso) or {}).get("resting_hr")

            if (not sess["runs"] and not sess["strength"] and not sess["walks"]
                    and sleep is None and rhr is None):
                continue  # semana sin nada que contar

            sessions_txt = week_sessions_label(sess, compact=True) or "0"
            if km and km == max_km:
                sessions_txt += " — pico del periodo"

            sleep_txt = (f"{fmt_hours_compact(sleep)} {delta_span(sleep, prev_sleep, kind='hours')}".strip()
                         if sleep is not None else "—")
            rhr_txt = (f"{rhr:.0f} bpm {delta_span(rhr, prev_rhr, good_up=False, kind='bpm')}".strip()
                       if rhr is not None else "—")
            partial = ' partial' if m == stats.week_start(today) else ''
            km_txt = f"{stats.fmt_es(km, 1)} km"
            # Si esa semana hay caminatas, se dice cuánto del total es correr
            if sess["walk_km"] > 0:
                km_txt += f' <i style="font-size:10px;opacity:.7">({stats.fmt_es(sess["run_km"], 1)} carrera)</i>'
            km_delta = delta_span(km, prev_km, kind="num") if i else ""
            cards.append(
                f'<div class="wcard{partial}"><div class="wk-lbl">{stats.week_label(m)}</div>\n'
                f'        <div class="metric"><span>Volumen</span><span class="v">'
                f'{km_txt + (" " + km_delta if km_delta else "")}</span></div>\n'
                f'        <div class="metric"><span>Sesiones</span><span class="v">{sessions_txt}</span></div>\n'
                f'        <div class="metric"><span>Sueño</span><span class="v">{sleep_txt}</span></div>\n'
                f'        <div class="metric"><span>FC reposo</span><span class="v">{rhr_txt}</span></div>\n'
                f'      </div>'
            )
        if cards:
            html = set_html(html, "WEEKLY_CARDS", "\n      ".join(cards), notes, f"historial: {len(cards)} tarjetas semanales")
        else:
            notes.append("historial: no hay semanas con datos para las tarjetas")

    return html, mondays_iso


def build_current_week_card(this_week_monday, this_week_km, this_week_sessions, coros_week=None,
                            has_coros=False, run_km=None):
    """Tarjeta de la semana en curso; con sueño/FC reposo reales si los hay.

    `this_week_km` es el volumen a pie (carrera + caminatas); si `run_km` llega
    y hay caminatas, se desglosa cuánto de ese total es correr.
    """
    label = stats.week_label(this_week_monday) + " · en curso"
    coros_week = coros_week or {}
    sleep = stats.as_number(coros_week.get("sleep_hours"))
    rhr = stats.as_number(coros_week.get("resting_hr"))

    def metric(name, value, ok):
        if ok:
            return f'<div class="metric"><span>{name}</span><span class="v">{value}</span></div>'
        style = ' style="opacity:0.7;"' if has_coros else ""
        tag = " <i style=\"font-size:10px;\">(manual)</i>"
        return (
            f'<div class="metric"{style}><span>{name}{tag}</span><span class="v">—</span></div>'
        )

    # Ojo: los dos argumentos se evalúan siempre, aunque `ok` sea False. Se
    # calculan aquí para que un None (Coros sin esa semana) no reviente el
    # `round()` como pasaba antes.
    sleep_val = fmt_hours_compact(sleep) if sleep is not None else "—"
    rhr_val = f"{round(rhr)} bpm" if rhr is not None else "—"

    vol_val = f"{stats.fmt_es(this_week_km, 1)} km"
    if run_km is not None and abs(run_km - this_week_km) >= 0.05:
        vol_val += f' <i style="font-size:10px;opacity:.7">({stats.fmt_es(run_km, 1)} carrera)</i>'

    return (
        f'''<div class="wcard partial"><div class="wk-lbl">{label}</div>
        <div class="metric"><span>Volumen</span><span class="v">{vol_val}</span></div>
        <div class="metric"><span>Sesiones</span><span class="v">{this_week_sessions}</span></div>
        {metric("Sueño", sleep_val, sleep is not None)}
        {metric("FC reposo", rhr_val, rhr is not None)}
      </div>'''
    )


# ---------------------------------------------------------------------------
# Recomendaciones
# ---------------------------------------------------------------------------

def build_recos(acts, coros, today):
    """[(warn, título, cuerpo)] generados a partir de los datos disponibles."""
    items = []
    latest = (coros or {}).get("latest") or {}
    last14 = (coros or {}).get("latest_14") or {}
    if coros:
        # La frescura se mide por el último día CON DATOS (FC, sueño o pasos),
        # no por `date` (que es solo la última noche de EvoLab y se queda atrás
        # en cuanto el MCP oficial completa sueño o pasos de días posteriores).
        coros_day = coros_data.last_data_date(coros)
        days_old = coros_data.days_behind(coros, today)
        if coros_day is None or coros_day > today or (days_old is not None and days_old > 2):
            # Sin datos recientes no se evalúa nada, pero se dice qué se ha visto.
            visto = (f" El último dato es del {stats.fmt_day(coros_day)}."
                     if coros_day is not None and coros_day <= today else "")
            items.append((True, "Datos de Coros no actualizados",
                          "No se evalúan carga, FC ni sueño con datos antiguos o sin fecha; revisa la "
                          "sincronización del reloj." + visto))
            latest, last14 = {}, {}

    ramp = stats.volume_ramp(acts, today, weeks=4, lookback_weeks=3) if acts else None
    if ramp and ramp["trough_km"] is not None and ramp["pct"] and ramp["pct"] >= 0.6 and ramp["span_weeks"] <= 4:
        items.append((True, "Salto fuerte de volumen reciente",
                      f"De {stats.fmt_es(ramp['trough_km'], 1)} km ({stats.fmt_week(ramp['trough_monday'])}) a "
                      f"{stats.fmt_es(ramp['peak_km'], 1)} km ({stats.fmt_week(ramp['peak_monday'])}) en "
                      f"{ramp['span_weeks']} semanas (+{ramp['pct']*100:.0f}%). Es una subida importante en las últimas cuatro semanas completas: "
                      f"estabiliza 1–2 semanas antes de volver a subir el volumen."))

    ratio = stats.as_number(latest.get("load_ratio"))
    if ratio is not None:
        if ratio > 1.3:
            items.append((True, "Ratio de carga alto (por encima de 1.3)",
                          f"Ratio de carga {ratio:.2f} en Coros: estás metiendo más carga de la que tu base digiere sin coste. "
                          f"Baja la intensidad de las próximas 2–3 sesiones y prioriza dormir."))
        elif ratio < 0.85:
            items.append((False, "Carga por debajo de tu referencia",
                          f"Ratio de carga {ratio:.2f} en Coros: por debajo de tu carga habitual. Sigue el plan y ajusta según tus sensaciones; el ratio por sí solo no indica que debas aumentar volumen."))
        else:
            items.append((False, "Carga en banda óptima",
                          f"Ratio de carga {ratio:.2f} en Coros: dentro de la banda habitual de rendimiento."))

    rhr14 = stats.as_number(last14.get("resting_hr_avg"))
    if rhr14 is not None:
        lo = stats.as_number(last14.get("resting_hr_min"))
        hi = stats.as_number(last14.get("resting_hr_max"))
        rango = f"rango {lo:.0f}–{hi:.0f}" if lo is not None and hi is not None else "sin rango"
        hrv, hrv_base = last14.get("hrv_avg"), latest.get("hrv_base")
        hrv_txt = ""
        if hrv is not None:
            hrv_txt = f" y HRV {hrv:.0f} ms"
            if hrv_base:
                hrv_txt += f" (baseline {hrv_base:.0f})"
        if rhr14 >= HR_REST + 3:
            items.append((True, "FC reposo por encima de tu referencia",
                          f"{rhr14:.0f} bpm de media en 14 días ({rango}) frente a tu referencia de {HR_REST} bpm{hrv_txt}. "
                          f"Suele ser fatiga acumulada o falta de sueño: baja intensidad hasta que vuelva a su sitio."))
        else:
            items.append((False, "Buena base de recuperación",
                          f"FC reposo {rhr14:.0f} bpm de media en 14 días ({rango}){hrv_txt}: tu cuerpo tolera bien la carga "
                          f"actual. Son indicadores orientativos, no garantizan recuperación completa; considera también sensaciones y fatiga."))

    sleep14 = stats.as_number(last14.get("sleep_hours_avg"))
    if sleep14 is not None:
        if sleep14 < 7:
            items.append((True, "Sueño por debajo de 7 h de media",
                          f"{fmt_hours(sleep14)} de media en 14 días. Con el volumen actual, dormir es la palanca más barata "
                          f"que tienes: intenta adelantar la hora de acostarte los días de carga alta."))
        else:
            items.append((False, "Sueño en rango",
                          f"{fmt_hours(sleep14)} de media en los datos disponibles de los últimos 14 días; valora también calidad de sueño y sensaciones."))

    if acts:
        st = stats.strength_stats(acts, today)
        if st["last_date"] is None:
            items.append((True, "Sin sesiones de fuerza registradas",
                          "No aparece ninguna sesión de WeightTraining en el último año de Strava. Retomar 2x/semana es la "
                          "palanca más directa para llegar sano a la maratón con el volumen que viene."))
        elif st["days_ago"] > 21:
            items.append((True, f"Fuerza parada desde el {stats.fmt_day(st['last_date'])}",
                          f"Última sesión hace {st['days_ago']} días. Retomarla 2x/semana es la palanca más directa para llegar "
                          f"sano a la maratón con el volumen que viene."))
        else:
            items.append((False, "Fuerza en marcha",
                          f"{st['n_now']} sesiones en los últimos 28 días (última el {stats.fmt_day(st['last_date'])}). "
                          f"Mantén el ritmo de 2x/semana."))

    # Objetivo de maratón: viabilidad con la marca real de Strava, y aviso si
    # el pico de volumen no ha llegado a la tirada de 30 km.
    pb10 = stats.best_effort(acts, 10.0) if acts else None
    pb21 = stats.best_effort(acts, 21.1) if acts else None
    verdict = marathon_goal.assess(today,
                                   best_10k_s=pb10["time_s"] if pb10 else None,
                                   best_half_s=pb21["time_s"] if pb21 else None,
                                   race_date=GOAL_MARATHON)
    if verdict["state"] != "pasado":
        items.append((verdict["state"] in ("justo", "no_factible"),
                      f"Objetivo maratón 3:30 — {verdict['label']}", verdict["detail"]))
    if acts:
        in_mara = [a for a in stats.runs(acts)
                   if date(2027, 1, 25) <= a["date"] <= GOAL_MARATHON]
        longest = max((a["km"] for a in in_mara), default=None)
        ok = marathon_goal.long_run_verdict(longest, GOAL_MARATHON, today)
        if ok is False:
            items.append((True, "Tirada larga corta para el bloque de maratón",
                          f"A menos de 6 semanas de la maratón tu tirada más larga del bloque es "
                          f"{stats.fmt_es(longest, 1)} km. Con 4 días/semana el pico previsto es de 30–32 km; "
                          f"si no llegas, el objetivo B (3:40–3:45) es más seguro que forzar 3:30."))

    # Recomendaciones fijas (no dependen de datos automáticos)
    items.append((False, "Peso de referencia: 73 kg",
                  "La dieta utiliza un peso manual de referencia; comprueba y actualízalo si ha cambiado."))
    items.append((False, "Revisa las zonas de FC",
                  "Compara las zonas de Strava con las calculadas en el dashboard; no podemos comprobar automáticamente su configuración."))
    return items


def apply_recos(html, acts, coros, today, notes):
    if not acts and not coros:
        notes.append("recomendaciones: sin datos recientes disponibles")
        return set_html(html, "RECOS", '<div class="card">Sin datos recientes disponibles para generar recomendaciones.</div>')
    if not has_marker(html, "RECOS"):
        notes.append("recomendaciones: marcador RECOS ausente")
        return html
    items = build_recos(acts, coros, today)
    out = []
    for warn, title, body in items:
        cls = "rec warn" if warn else "rec"
        out.append(f'<div class="{cls}">\n      <div class="dot"></div>\n      '
                   f'<div><h3>{esc(title)}</h3><p>{esc(body)}</p></div>\n    </div>')
    html = replace_marked_html(html, "RECOS", "\n    ".join(out))
    notes.append(f"recomendaciones: {sum(1 for i in items if i[0])} avisos de {len(items)} puntos")
    return html


# Cabeceras de las tablas de plan. Bloques 2 y 3 comparten columnas a propósito
# (y son las mismas palabras), para que se lean igual; `_filas_plan` emite
# exactamente una celda por cada una de estas.
CABECERAS_PLAN = ("Semanas", "Fase", "Foco (calidad)", "Tirada larga", "Total semanal")


def _fase_corta(fase):
    """'Maratón (pico)' → 'Pico'; '21K (descarga)' → 'Descarga'; '21K' → 'Base'."""
    txt = (fase or "").strip()
    if "(" in txt and txt.endswith(")"):
        return txt[txt.index("(") + 1:-1].capitalize() or "—"
    # Sin paréntesis solo queda "21K" (semanas normales del bloque de la Mitja).
    if txt.upper() == "21K":
        return "Base"
    return txt.capitalize() or "—"


def _celda_km(km):
    if not km:
        return "—"
    return f"~{(km[0] + km[1]) / 2:.0f} km"


def _fila_plan(n, con_fecha=True):
    """Una fila con tantas celdas como `CABECERAS_PLAN`."""
    week = training_plan.WEEKS[n - training_plan.FIRST_WEEK]
    sesiones = week["sessions"]
    lunes = training_plan.PLAN_START + timedelta(weeks=n - 1)
    etiqueta = f"{n}"
    if con_fecha:
        etiqueta += f" · {lunes.day} {MESES[lunes.month - 1].lower()}"
    return (
        f'<tr><td>{esc(etiqueta)}</td>'
        f'<td>{esc(_fase_corta(week["fase"]))}</td>'
        f'<td>{esc(sesiones[2].get("summary") or "—")}</td>'
        f'<td>{esc(sesiones[6].get("summary") or "—")}</td>'
        f'<td class="num">{esc(_celda_km(training_plan.total_km_week(week)))}</td></tr>'
    )


def _filas_plan(week_nums, con_fecha=True):
    """Filas de las tablas de plan a partir del calendario detallado.

    Se generan desde `training_plan` para que la tabla y lo que se envía cada
    día no puedan decir cosas distintas (volumen, calidad y tirada salen del
    mismo sitio). Siempre 5 celdas: las mismas columnas que `CABECERAS_PLAN`.
    """
    return "".join(
        _fila_plan(n, con_fecha=con_fecha)
        for n in week_nums
        if training_plan.FIRST_WEEK <= n <= training_plan.PLAN_WEEKS
    )


def _cabecera_plan():
    return "<tr>" + "".join(f"<th>{esc(c)}</th>" for c in CABECERAS_PLAN) + "</tr>"


def apply_plan_tables(html, today, notes):
    """Regenera cabecera y filas de las tablas de los bloques 2 y 3.

    La cabecera también se genera (marcador `PLAN_B2_HEAD` / `PLAN_B3_HEAD`):
    así no puede quedarse desfasada respecto a las filas, que es justo lo que
    pasaba con el bloque 2 (4 columnas de cabecera y 5 celdas por fila).
    """
    # El bloque 3 llega hasta la última semana del plan (la de la maratón,
    # semana 33): si el rango se queda corto, la tabla acaba antes que el plan
    # y parece que no hay semana de carrera.
    for marker, semana, label in (
        ("PLAN_B2", range(14, 21), "bloque 2 (semanas 14-20)"),
        ("PLAN_B3", range(21, training_plan.PLAN_WEEKS + 1),
         f"bloque 3 (semanas 21-{training_plan.PLAN_WEEKS})"),
    ):
        if has_marker(html, f"{marker}_HEAD"):
            html = set_html(html, f"{marker}_HEAD", _cabecera_plan(), notes, f"cabecera {label}")
        if has_marker(html, marker):
            html = set_html(html, marker, _filas_plan(semana), notes, f"tabla {label}")
    return html


def apply_weekly_review(html, acts, coros, today, notes):
    """Revisión semanal del lunes: cumplimiento, señales y ajustes."""
    if not has_marker(html, "WEEKLY_REVIEW"):
        return html
    from daily_brief import weekly_review_for
    rev = weekly_review_for(today, acts, coros)
    status = (rev.get("status") or "sin datos").capitalize()
    datos = []
    if rev.get("done_km") is not None:
        datos.append(f"<b>{rev['done_km']:g} km/semana</b> de media (plan ~{rev['planned_km']:g})")
    if rev.get("runs_mean") is not None:
        datos.append(f"{rev['runs_mean']:g} salidas/semana")
    if rev.get("strength_mean") is not None:
        datos.append(f"{rev['strength_mean']:g} de fuerza/semana")
    if rev.get("sleep_mean") is not None:
        datos.append(f"{rev['sleep_mean']:g} h de sueño")
    score = f" · cumplimiento {rev['score']} %" if rev.get("score") is not None else ""
    clase = {"en plan": "ok", "flojo": "warn", "exceso": "warn"}.get(rev.get("status"), "")
    signals = "".join(
        f'<div class="metric"><span>{"⚠" if c == "rojo" else ("✓" if c == "verde" else "•")}</span>'
        f'<span class="v" style="font-weight:500;font-size:12px;text-align:right">{esc(txt)}</span></div>'
        for c, txt in rev.get("signals", []))
    actions = "".join(f"<li>{esc(a)}</li>" for a in rev.get("actions", []))
    content = (f'<div class="card {"warn" if clase == "warn" else ""}">'
               f'<h3>Semana {esc(str(rev.get("week_num") or "—"))} · {esc(status)}{score}</h3>'
               + (f'<p class="sub">{" · ".join(datos)}.</p>' if datos else "")
               + (f'<div class="metrics">{signals}</div>' if signals else "")
               + (f'<h3>Ajustes para esta semana</h3><ul>{actions}</ul>' if actions else "")
               + '<p class="sub">Compara lo planificado con lo registrado en Strava (carreras y fuerza) y en Coros '
                 '(FC reposo, HRV, sueño y carga). Los topes son prudentes a propósito: mejor una semana corta que '
                 'una lesión. No sustituye el criterio de un entrenador.</p></div>')
    return set_html(html, "WEEKLY_REVIEW", content, notes,
                    f"revisión semanal: {rev.get('status')}")


def apply_adherence(html, acts, today, notes):
    if not has_marker(html, "ADHERENCE"):
        return html
    from daily_brief import assess_adherence, yesterday_report, get_today_plan
    from activity_report import fmt_pace, fmt_dur
    result = assess_adherence(today, acts)
    report = result.get("report") or {}
    plan_hoy = get_today_plan(today) or {}

    # Números de ayer (Strava + Coros) en tabla, no en un párrafo corrido.
    rows = "".join(
        f'<div class="metric"><span>{esc(k)}</span><span class="v">{esc(str(v))}</span></div>'
        for k, v in (report.get("numbers") or [])[:12])
    flags = "".join(f"<li>{esc(f)}</li>" for f in (report.get("flags") or []))

    sesion = ""
    session = plan_hoy.get("session") or {}
    if session:
        def lista(valor):
            if isinstance(valor, (list, tuple)):
                return "<ul>" + "".join(f"<li>{esc(v)}</li>" for v in valor if v) + "</ul>"
            return f"<p>{esc(valor)}</p>" if valor else ""
        km = session.get("total_km")
        km_txt = ""
        if isinstance(km, tuple):
            km_txt = f"{km[0]:g}-{km[1]:g} km" if km[0] != km[1] else f"{km[0]:g} km"
        sesion = (f'<div class="card"><h3>Hoy · {esc(session.get("title") or "")}</h3>'
                  f'<p class="sub">{esc(session.get("summary") or "")}'
                  + (f" · volumen {esc(km_txt)}" if km_txt else "")
                  + f' · esfuerzo {esc(session.get("rpe") or "—")}</p>'
                  f'<h3>Calentamiento</h3>{lista(session.get("warmup"))}'
                  f'<h3>Bloque principal</h3>{lista(session.get("main"))}'
                  f'<h3>Vuelta a la calma</h3>{lista(session.get("cooldown"))}'
                  f'<h3>Comer/beber</h3>{lista(session.get("fuel"))}'
                  f'<h3>Qué revisar al acabar</h3>{lista(session.get("checks"))}</div>')

    content = (f'<div class="card"><h3>Ayer · {esc((today - timedelta(days=1)).isoformat())}</h3>'
               f'<p><b>Plan previsto:</b> {esc(result["yesterday_plan"])}</p>'
               f'<p><b>Registrado en Strava:</b> {esc(result["recorded"])}</p>'
               f'<p>{esc(result["yesterday"])}</p>'
               + (f'<div class="metrics">{rows}</div>' if rows else "")
               + (f'<h3>Avisos del día</h3><ul>{flags}</ul>' if flags else "")
               + f'<h3>Análisis del entreno de ayer</h3><p>{esc(result["analysis"])}</p>'
               f'<h3>Alternativa orientativa</h3><p>{esc(result["advice"])}</p>'
               '<p class="sub">Se calcula con los datos de Strava (distancia, ritmo en movimiento, vueltas, FC, '
               'desnivel y paradas) y de Coros (FC reposo, HRV, sueño y carga). No verifica sensaciones ni '
               'actividades sin sincronizar, y no modifica el plan por sí solo.</p></div>'
               + sesion)
    return set_html(html, "ADHERENCE", content, notes, "seguimiento del plan actualizado")


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def safe(html, label, fn, notes):
    """Ejecuta una sección sin tumbar el resto: un fallo se anota y se sigue."""
    try:
        result = fn(html)
    except Exception as exc:  # noqa: BLE001 — es un cron: mejor parcial que nada
        notes.append(f"⚠ {label} falló: {exc}")
        print(f"  ⚠ {label} falló: {exc}")
        return html
    return result


def main():
    parser = argparse.ArgumentParser(description="Actualiza el dashboard desde Strava y (opcional) Coros")
    parser.add_argument("--only-coros", action="store_true", help="solo la parte de Coros; no toca Strava")
    parser.add_argument("--dry-run", action="store_true", help="no escribe el HTML")
    args = parser.parse_args()

    today = date.today()
    html = DASHBOARD_PATH.read_text(encoding="utf-8")
    coros = coros_data.load()
    notes = []

    # Fotograma de los valores manuales ANTES de tocar nada, indexado por el
    # lunes al que le tocan, para poder conservarlos al desplazar la ventana.
    manual_by_week = snapshot_weekly_manual(html)

    html = safe(html, "tablas del plan", lambda h: apply_plan_tables(h, today, notes), notes)

    if args.only_coros:
        acts = []
        mondays = [m for m in parse_js_array(get_marked(html, marker_html=False, marker="WEEKLY_MONDAYS")) if isinstance(m, str)]
        html = safe(html, "Resumen (Coros)", lambda h: apply_coros(h, coros, today, notes), notes)
        html = safe(html, "líneas semanales", lambda h: reconcile_weekly_lines(h, mondays, coros, manual_by_week, notes), notes)
        html = safe(html, "encabezado/pie", lambda h: apply_header_footer(h, acts, coros, today, notes), notes)
        # El bloque de sueño vive en Hábitos pero solo bebe de Coros: aquí sí toca.
        html = safe(html, "Sueño (Hábitos)", lambda h: apply_sleep(h, coros, today, notes), notes)
        notes.append("modo --only-coros: Strava no se toca (entreno, dieta, historial, recos) "
                     "y de Hábitos solo el bloque de sueño, que es de Coros")
    else:
        strava_ok = True
        try:
            acts = load_activities(today)
        except (OSError, ValueError, KeyError, RuntimeError, requests.RequestException if requests else RuntimeError) as exc:
            acts = []
            strava_ok = False
            notes.append(f"Strava no disponible ({type(exc).__name__}); no se puede evaluar el cumplimiento.")
        print(f"· Strava: {len(acts)} actividades (últimos {STRAVA_HISTORY_DAYS} días), "
              f"{len(stats.foot_activities(acts))} con kilómetros a pie "
              f"({len(stats.runs(acts))} de carrera, {len(stats.walks(acts))} caminando).")

        this_monday = stats.week_start(today)
        this_week = stats.weekly_sessions(acts, this_monday)
        month_km = sum(v for m, v in stats.month_volume(acts, today.year).items() if m == today.month)
        caminando = (f" + {this_week['walk_km']} caminando" if this_week["walk_km"] else "")
        print(f"· Semana en curso: {this_week['km']} km a pie ({this_week['run_km']} de carrera"
              f"{caminando}) / {this_week['runs']} salidas · mes {month_km:.1f} km.")

        html = safe(html, "encabezado/pie", lambda h: apply_header_footer(h, acts, coros, today, notes), notes)
        html = safe(html, "Resumen (Coros)", lambda h: apply_coros(h, coros, today, notes), notes)
        html = safe(html, "Entrenamiento", lambda h: apply_entreno(h, acts, coros, today, notes), notes)
        html = safe(html, "Dieta", lambda h: apply_dieta(h, acts, coros, today, notes), notes)
        html = safe(html, "Hábitos", lambda h: apply_habitos(h, acts, coros, today, notes), notes)
        html = safe(html, "Sueño (Hábitos)", lambda h: apply_sleep(h, coros, today, notes), notes)
        result = safe_result(html, "Historial", lambda h: apply_historial(h, acts, coros, today, notes), notes)
        html, mondays_iso = result
        # La lista de carreras se guarda en el propio HTML: mañana se puede
        # fusionar con lo nuevo aunque Strava falle o devuelva menos historial.
        races_now = merge_races(stats.races(acts), parse_race_log(html), today) if acts else parse_race_log(html)
        html = safe(html, "registro de carreras", lambda h: apply_race_log(h, races_now, today, notes), notes)
        html = safe(html, "líneas semanales", lambda h: reconcile_weekly_lines(h, mondays_iso, coros, manual_by_week, notes), notes)
        html = safe(html, "Recomendaciones", lambda h: apply_recos(h, acts, coros, today, notes), notes)
        if not strava_ok:
            # Sin Strava se conserva la lista guardada; solo se avisa de que no
            # se ha podido comprobar si hay carreras nuevas.
            guarded = [r for r in parse_race_log(html) if r["date"] <= today]
            if guarded:
                notes.append(f"Strava caído: se conservan {len(guarded)} carreras guardadas")
            else:
                html = set_html(html, "RACES",
                                "<p>Strava no disponible: no se pueden actualizar las carreras.</p>")
        html = safe(html, "Seguimiento", lambda h: apply_adherence(h, acts if strava_ok else None, today, notes), notes)
        if not args.only_coros:
            html = safe(html, "Revisión semanal",
                        lambda h: apply_weekly_review(h, acts if strava_ok else None, coros, today, notes), notes)

        # Tarjeta de la semana en curso (solo si Strava devolvió algo: sin
        # actividades no sabemos si es descanso o un fallo de la API)
        if acts and has_marker(html, "CURRENT_WEEK"):
            coros_week = stats.coros_weekly_map(coros).get(this_monday.isoformat()) if coros else None
            card = build_current_week_card(this_monday, this_week["km"],
                                           week_sessions_label(this_week, compact=True),
                                           coros_week=coros_week, has_coros=coros is not None,
                                           run_km=this_week["run_km"])
            html = set_html(html, "CURRENT_WEEK", card, notes, "historial: tarjeta de la semana en curso")

    for n in notes:
        print(f"  · {n}")
    for w in (coros or {}).get("warnings", []):
        print(f"  ⚠ {w}")

    if args.dry_run:
        print("· --dry-run: no escribo el HTML.")
        return 0

    DASHBOARD_PATH.write_text(html, encoding="utf-8")
    try:
        donde = DASHBOARD_PATH.relative_to(DASHBOARD_PATH.parents[1])
    except ValueError:  # ruta rara (tests, /tmp…)
        donde = DASHBOARD_PATH
    print(f"Dashboard escrito en {donde}.")
    return 0


def safe_result(html, label, fn, notes):
    """Como `safe`, pero para secciones que devuelven (html, extra)."""
    try:
        return fn(html)
    except Exception as exc:  # noqa: BLE001
        notes.append(f"⚠ {label} falló: {exc}")
        print(f"  ⚠ {label} falló: {exc}")
        return html, []


if __name__ == "__main__":
    sys.exit(main())
