"""Arranque del motor dentro de la app Android (Chaquopy) y puerta única al Python.

La app no habla con cada script: habla con **este fichero**, que recibe un JSON
y devuelve otro JSON. Así el puente Kotlin↔Python es una sola función
(`run_request`) y lo que se prueba aquí es exactamente lo que corre en el móvil.

Contrato (todo JSON, sin estado global aparte de los ficheros del disco virtual):

    {"action": "dashboard", "today": "2026-12-11", "activities": [...], "coros": {...}}
        → {"ok": true, "html": "<!DOCTYPE html>…", "notes": [...], "stats": {...}}
    {"action": "email", "today": "…", "activities": [...], "coros": {...}, "config": {...}}
        → {"ok": true, "subject": "…", "html": "…", "text": "…"}
    {"action": "smoke"}
        → {"ok": true, "checks": {...}}

Dos reglas de diseño que vienen del repo y aquí se respetan:

1. **Sin red desde Python.** Las actividades y los datos de Coros los pide
   Kotlin (es donde viven los tokens y el HTTP de Android) y llegan ya
   normalizados en el JSON. Python solo calcula. Eso hace el motor
   reproducible y testeable sin red, aquí y en el móvil.
2. **Tolerante a fallos.** Si falta Coros o Strava, el dashboard sale igual
   (es lo que ya hacen `update_dashboard.py` y `daily_brief.py`); un aviso se
   añade a `notes` y no se inventan cifras.
"""

from __future__ import annotations

import json
import os
import sys
import traceback
from datetime import date

# En la app el paquete se empaqueta en python/scripts y se importa como paquete; en local se
# ejecuta desde scripts/. Las dos formas funcionan sin tocar nada.
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)

DASHBOARD_TEMPLATE = os.path.join(os.path.dirname(SCRIPTS_DIR), "dashboard",
                                  "dashboard-kthuluh.html")

# Pestañas que expone la app (mismos nombres que el dashboard web).
TABS = ("resumen", "entreno", "dieta", "habitos", "historial", "recos")


def _parse_today(raw):
    if not raw:
        return date.today()
    if isinstance(raw, date):
        return raw
    return date.fromisoformat(str(raw)[:10])


def _template(cfg):
    """HTML de partida: el que manda la app o el del repo (fuente de verdad)."""
    inline = (cfg or {}).get("template")
    if inline:
        return inline
    ruta = (cfg or {}).get("template_path") or DASHBOARD_TEMPLATE
    with open(ruta, encoding="utf-8") as fh:
        return fh.read()


def _activities(raw):
    """Normaliza lo que manda Kotlin (misma forma que la API de Strava)."""
    from dashboard_stats import normalize
    return normalize(raw or [])


def build_dashboard(payload):
    """Genera el HTML completo con los datos del dispositivo.

    Reproduce el orden de `update_dashboard.main()`, saltándose solo lo que
    depende de la red (cargar de Strava) y de ficheros del repo.
    """
    import update_dashboard as ud
    import coros_data

    today = _parse_today(payload.get("today"))
    acts = _activities(payload.get("activities"))
    coros = payload.get("coros") or None
    # El sueño del MCP oficial llega ya superpuesto por Kotlin (o no llega).
    if not coros or not isinstance(coros, dict):
        coros = None
    else:
        coros = coros_data.overlay_steps(coros_data.overlay_sleep(coros, None), None)

    html = _template(payload.get("config"))
    notes = []

    manual_by_week = ud.snapshot_weekly_manual(html)
    html = ud.safe(html, "tablas del plan", lambda h: ud.apply_plan_tables(h, today, notes), notes)
    html = ud.safe(html, "encabezado/pie", lambda h: ud.apply_header_footer(h, acts, coros, today, notes), notes)
    html = ud.safe(html, "Resumen (Coros)", lambda h: ud.apply_coros(h, coros, today, notes), notes)
    html = ud.safe(html, "Entrenamiento", lambda h: ud.apply_entreno(h, acts, coros, today, notes), notes)
    html = ud.safe(html, "Dieta", lambda h: ud.apply_dieta(h, acts, coros, today, notes), notes)
    html = ud.safe(html, "Hábitos", lambda h: ud.apply_habitos(h, acts, coros, today, notes), notes)
    html = ud.safe(html, "Sueño (Hábitos)", lambda h: ud.apply_sleep(h, coros, today, notes), notes)
    result = ud.safe_result(html, "Historial", lambda h: ud.apply_historial(h, acts, coros, today, notes), notes)
    html, mondays_iso = result

    # Memoria de carreras: la app la guarda entre ejecuciones y la manda en
    # `config.race_log` (aquí el HTML se regenera desde plantilla, así que la
    # lista no puede vivir dentro del propio HTML).
    guardadas = ud.parse_race_log(html)
    extra = payload.get("race_log") or []
    guardadas = guardadas + [{"date": _parse_today(r[0]), "name": str(r[1]),
                              "km": float(r[2]), "time_s": r[3] if len(r) > 3 else None}
                             for r in extra if isinstance(r, (list, tuple)) and len(r) >= 3]
    races_now = ud.merge_races(ud.stats.races(acts), guardadas, today)
    html = ud.safe(html, "registro de carreras", lambda h: ud.apply_race_log(h, races_now, today, notes), notes)
    html = ud.safe(html, "líneas semanales",
                   lambda h: ud.reconcile_weekly_lines(h, mondays_iso, coros, manual_by_week, notes), notes)
    html = ud.safe(html, "Recomendaciones", lambda h: ud.apply_recos(h, acts, coros, today, notes), notes)
    html = ud.safe(html, "Seguimiento", lambda h: ud.apply_adherence(h, acts, today, notes), notes)
    html = ud.safe(html, "Revisión semanal", lambda h: ud.apply_weekly_review(h, acts, coros, today, notes), notes)

    if acts:
        this_monday = ud.stats.week_start(today)
        this_week = ud.stats.weekly_sessions(acts, this_monday)
        if ud.has_marker(html, "CURRENT_WEEK"):
            coros_week = ud.stats.coros_weekly_map(coros).get(this_monday.isoformat()) if coros else None
            card = ud.build_current_week_card(this_monday, this_week["km"],
                                              ud.week_sessions_label(this_week, compact=True),
                                              coros_week=coros_week, has_coros=coros is not None,
                                              run_km=this_week["run_km"])
            html = ud.set_html(html, "CURRENT_WEEK", card, notes,
                               "historial: tarjeta de la semana en curso")

    return {
        "ok": True,
        "html": html,
        "notes": notes,
        "race_log": ud.race_log_js(races_now),
        "stats": {
            "activities": len(acts),
            "runs": len(ud.stats.runs(acts)),
            "races": len(races_now),
            "coros": coros is not None,
            "week": ud.stats.week_label(ud.stats.week_start(today)),
        },
    }


def build_email(payload):
    """Correo diario: el mismo HTML que el de GitHub, con los datos del móvil.

    `strava_summary` lo compone Kotlin con las actividades del dispositivo (es
    lo que a `get_strava_summary()` le llegaría de la API). Si no viene, se deja
    vacío en vez de llamar a la red: el correo sale con plan y dieta igualmente.
    """
    import daily_brief as db

    today = _parse_today(payload.get("today"))
    acts = _activities(payload.get("activities"))
    coros = payload.get("coros") or None
    plan = db.get_today_plan(today)
    strava = payload.get("strava_summary")
    if not isinstance(strava, dict):
        strava = {"activities": acts, "error": None}
    html = db.build_email_html(today, plan, strava, coros, acts=acts)
    titulo = plan.get("title") or plan.get("session_desc") or plan.get("kind") or ""
    subject = f"Entreno {today.isoformat()} · {titulo}".strip(" ·")
    text = (payload.get("text")
            or f"Resumen del {today.isoformat()}: {plan.get('summary') or titulo}")
    return {"ok": True, "subject": subject, "html": html, "text": text}


def smoke(payload=None):
    """Autodiagnóstico: lo que la app comprueba al arrancar el motor."""
    import fernet  # noqa: F401  (que el cifrado en Python puro esté disponible)
    import coros_data  # noqa: F401
    import dashboard_stats as stats
    import training_plan as tp
    checks = {
        "python": sys.version.split()[0],
        "weeks": tp.PLAN_WEEKS,
        "marathon": tp.GOAL_MARATHON.isoformat(),
        "template": os.path.exists(DASHBOARD_TEMPLATE),
        "shortcuts": tp.total_km_week(tp.WEEKS[0]) is not None,
        "stats": hasattr(stats, "best_effort"),
        "fernet": bool(fernet.Fernet.generate_key()),
    }
    return {"ok": all(v for k, v in checks.items() if k in ("template", "stats", "fernet")),
            "checks": checks}


ACTIONS = {"dashboard": build_dashboard, "email": build_email, "smoke": smoke}


def run_request(request_json):
    """Punto de entrada único desde Kotlin: JSON de entrada → JSON de salida."""
    try:
        req = json.loads(request_json) if isinstance(request_json, str) else (request_json or {})
        action = req.get("action")
        fn = ACTIONS.get(action)
        if fn is None:
            return json.dumps({"ok": False, "error": f"acción desconocida: {action!r}",
                               "actions": sorted(ACTIONS)})
        return json.dumps(fn(req), ensure_ascii=False)
    except Exception as exc:  # noqa: BLE001 — el móvil necesita el error, no un crash
        return json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}",
                           "traceback": traceback.format_exc()[-4000:]}, ensure_ascii=False)


if __name__ == "__main__":        # uso local:  python scripts/app_engine.py '{"action":"smoke"}'
    print(run_request(sys.argv[1] if len(sys.argv) > 1 else '{"action":"smoke"}'))
