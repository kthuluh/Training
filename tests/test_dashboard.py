"""
Tests del dashboard automático (sin red, sin credenciales).

    python -m unittest discover -s tests -t .
    # o simplemente:  python -m unittest tests.test_dashboard

Cubren las tres cosas que pueden romperse en silencio:

1. Que los marcadores `AUTO:` que el script intenta escribir existan (y una sola
   vez) en `dashboard/dashboard-kuthuluh.html`.
2. Que con datos los números salgan bien, y sin datos **no se invente nada**
   (el HTML se queda con los valores manuales).
3. Que dos ejecuciones seguidas den el mismo HTML (idempotencia) y que las
   constantes compartidas con `daily_brief.py` sigan cuadrando.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import coros_data  # noqa: E402
import dashboard_stats as stats  # noqa: E402
import update_dashboard as ud  # noqa: E402

DASHBOARD = ROOT / "dashboard" / "dashboard-kthuluh.html"
TODAY = date(2026, 9, 18)  # viernes: fijo, para que las aserciones sean estables

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


def raw_activity(day, km, minutes, type_="Run", hr=None, name="Rodaje", workout_type=None, elev=0.0):
    return {
        "id": f"{day.isoformat()}-{name[:6]}-{km}",
        "name": name,
        "type": type_,
        "sport_type": type_,
        "start_date_local": f"{day.isoformat()}T07:30:00Z",
        "distance": km * 1000,
        "moving_time": int(minutes * 60),
        "elapsed_time": int(minutes * 60) + 40,
        "total_elevation_gain": elev,
        "average_heartrate": hr,
        "workout_type": workout_type,
    }


# Volumen de las últimas 12 semanas completas (de más antigua a más reciente):
# incluye una rampa fuerte (10 → 31 km en 3 semanas) para disparar los avisos.
WEEKLY_KM = [22, 18, 16, 12, 10, 12, 26, 31, 28, 24, 22, 20]
CURRENT_WEEK_KM = [8.0, 4.2]


def build_activities():
    acts = []
    this_monday = stats.week_start(TODAY)

    # Semanas completas (martes, jueves, sábado y domingo según el volumen)
    for i, km in enumerate(WEEKLY_KM):
        monday = this_monday - timedelta(weeks=len(WEEKLY_KM) - i)
        if km == 0:
            continue
        easy, quality, long_run = km * 0.25, km * 0.3, km * 0.45
        acts.append(raw_activity(monday + timedelta(days=1), round(easy, 1), round(easy * 6.0), hr=136))
        acts.append(raw_activity(monday + timedelta(days=3), round(quality, 1), round(quality * 4.45), hr=158, name="Series"))
        acts.append(raw_activity(monday + timedelta(days=6), round(long_run, 1), round(long_run * 5.6), hr=141, elev=180))

    # Semana en curso (sin terminar) → tarjeta "en curso" y última barra con *
    for j, km in enumerate(CURRENT_WEEK_KM):
        acts.append(raw_activity(this_monday + timedelta(days=j + 1), km, round(km * 6.1), hr=138))

    # Carreras del año (workout_type=1)
    acts.append(raw_activity(date(2026, 1, 18), 21.1, 117.0, name="La Mitja de Granollers", workout_type=1, hr=165))
    acts.append(raw_activity(date(2026, 2, 15), 42.2, 264.1, name="Marató Sevilla", workout_type=1, hr=158))
    acts.append(raw_activity(date(2026, 5, 10), 10.0, 49.5, name="Cursa El Corte Inglés", workout_type=1, hr=172))
    acts.append(raw_activity(date(2026, 5, 24), 10.0, 49.2, name="Cursa Diagonal", workout_type=1, hr=171))

    # Fuerza: 2x/semana hasta el 20 de julio, después nada
    for i in range(18):
        day = date(2026, 4, 6) + timedelta(days=7 * i)
        if day > date(2026, 7, 20):
            break
        acts.append(raw_activity(day, 0.0, 30, type_="WeightTraining", name="Fuerza"))

    # Alguna caminata suelta
    acts.append(raw_activity(this_monday - timedelta(days=9), 4.5, 55, type_="Walk", name="Caminata"))
    return acts


def build_coros(today=TODAY, days=120):
    """Un coros_data.json con la misma forma que escribe scripts/coros_fetch.mjs."""
    day_list = []
    for i in range(days):
        d = today - timedelta(days=i)
        rhr = 46 + (i % 7) % 5
        day_list.append({
            "date": d.isoformat(),
            "resting_hr": rhr,
            "hrv": 44 + (i % 5) - 2,
            "hrv_base": 42,
            "sleep_hours": round(6.1 + (i % 5) * 0.35, 2),  # 6.10 - 7.50
            "steps": 12000 + (i * 613) % 9000,
            "load_short": 200 + i,
            "load_long": 1300 - i,
            "load_ratio": 0.52 + (i % 10) * 0.01,
        })
    day_list[0]["sleep_hours"] = 5.75  # la noche más corta, para el hábito 02

    def mean(key, upto):
        vals = [d[key] for d in day_list[:upto] if d.get(key) is not None]
        return round(sum(vals) / len(vals), 2) if vals else None

    weeks = {}
    for d in day_list:
        monday = stats.week_start(date.fromisoformat(d["date"])).isoformat()
        bucket = weeks.setdefault(monday, {"resting_hr": [], "sleep_hours": [], "hrv": []})
        bucket["resting_hr"].append(d["resting_hr"])
        bucket["sleep_hours"].append(d["sleep_hours"])
        bucket["hrv"].append(d["hrv"])

    return {
        "schema_version": 1,
        "generated_at": today.isoformat() + "T05:10:00+00:00",
        "source": "@pinta365/coros (no oficial)",
        "region": "eu",
        "date": day_list[0]["date"],
        "latest": day_list[0],
        "latest_14": {
            "resting_hr_avg": mean("resting_hr", 14),
            "resting_hr_min": min(d["resting_hr"] for d in day_list[:14]),
            "resting_hr_max": max(d["resting_hr"] for d in day_list[:14]),
            "sleep_hours_avg": mean("sleep_hours", 14),
            "steps_avg": mean("steps", 14),
            "hrv_avg": mean("hrv", 14),
            "n_days": 14,
        },
        "days": day_list,
        "weeks": [
            {"week_start": k, "resting_hr": round(sum(v["resting_hr"]) / len(v["resting_hr"])),
             "sleep_hours": round(sum(v["sleep_hours"]) / len(v["sleep_hours"]), 2),
             "hrv": round(sum(v["hrv"]) / len(v["hrv"])), "load_ratio": 0.7,
             "distance_km": 20.0, "n_days": len(v["resting_hr"])}
            for k, v in sorted(weeks.items())
        ],
        "available": {"resting_hr": True, "hrv": True, "sleep_hours": True,
                      "steps": True, "load_ratio": True},
        "warnings": [],
        "resting_hr": day_list[0]["resting_hr"],
        "sleep_hours": day_list[0]["sleep_hours"],
        "hrv": day_list[0]["hrv"],
    }


def sleep_coros(hours_by_offset):
    """coros_data.json mínimo con solo sueño: {días hacia atrás: horas}.

    Para poder hacer las cuentas a mano en los tests del bloque de sueño sin
    arrastrar los 120 días de `build_coros` (offset 0 = hoy).
    """
    return {
        "days": [
            {"date": (TODAY - timedelta(days=k)).isoformat(), "sleep_hours": v}
            for k, v in sorted(hours_by_offset.items())
        ]
    }


# 14 noches con las cuentas exactas: media 7,18 h, 7 por debajo del objetivo de
# 7,5 h, deuda 6,5 h. Orden cronológico (de más antigua a más reciente) =
# [7.0, 6.0, 8.0, 7.5, 7.0, 6.5, 8.5, 7.5, 6.0, 7.5, 7.0, 8.0, 6.5, 7.5].
SUEÑO_14 = {
    0: 7.5, 1: 6.5, 2: 8.0, 3: 7.0, 4: 7.5, 5: 6.0, 6: 7.5,
    7: 8.5, 8: 6.5, 9: 7.0, 10: 7.5, 11: 8.0, 12: 6.0, 13: 7.0,
}


def new_html():
    return DASHBOARD.read_text(encoding="utf-8")


def run_all_sections(html, acts, coros, today=TODAY):
    """Pasa el HTML por todas las secciones, como hace main(), sin red."""
    notes = []
    html = ud.apply_header_footer(html, acts, coros, today, notes)
    html = ud.apply_coros(html, coros, today, notes)
    html = ud.apply_entreno(html, acts, coros, today, notes)
    html = ud.apply_dieta(html, acts, coros, today, notes)
    html = ud.apply_habitos(html, acts, coros, today, notes)
    html = ud.apply_sleep(html, coros, today, notes)
    html, mondays = ud.apply_historial(html, acts, coros, today, notes)
    html = ud.reconcile_weekly_lines(html, mondays, coros, ud.snapshot_weekly_manual(html), notes)
    html = ud.apply_recos(html, acts, coros, today, notes)
    # Tarjeta de la semana en curso (en main() se pinta al final, tras Historial)
    this_monday = stats.week_start(today)
    week = stats.weekly_sessions(acts, this_monday) if acts else {"runs": 0, "km": 0.0}
    coros_week = stats.coros_weekly_map(coros).get(this_monday.isoformat()) if coros else None
    if acts and ud.has_marker(html, "CURRENT_WEEK"):
        html = ud.replace_marked_html(
            html, "CURRENT_WEEK",
            ud.build_current_week_card(this_monday, week["km"], week["runs"],
                                       coros_week=coros_week, has_coros=coros is not None),
        )
    return html, notes


def marked(html, marker):
    return ud.get_marked(html, marker_html=True, marker=marker)


def marked_js(html, marker):
    return ud.get_marked(html, marker_html=False, marker=marker)


# ---------------------------------------------------------------------------
# 1. Marcadores
# ---------------------------------------------------------------------------

class TestMarkers(unittest.TestCase):
    """Todo marcador que el script puede escribir tiene que existir (una vez)."""

    # Marcadores de texto/HTML de esta versión
    HTML_MARKERS = [
        "UPDATED_DATE", "FOOTER_INFO", "HERO_RHR", "HERO_RATIO", "RHR_CARD", "RHR_CARD_SUB",
        "HRV_CARD", "HRV_CARD_SUB", "SLEEP_14D_AVG", "SLEEP_14D_SUB", "STEPS_CARD", "STEPS_CARD_SUB",
        "LOAD_CAPTION", "PLAN_STATUS", "MARATHON_GOAL", "ENTRENO_PB", "ENTRENO_LAST4W", "ENTRENO_VOL_NOTE",
        "ZONES_META", "ZONES_ROWS", "ENTRENO_STRENGTH_NOTE", "DIETA_ACTIVITY", "DIETA_CONTEXT", "DIETA_MENU",
        "HABIT_01_BODY", "HABIT_02_BODY", "HABIT_03_BODY", "HABIT_05_BODY", "HABIT_05B_BODY",
        "SLEEP_TITLE", "SLEEP_CARDS", "SLEEP_VERDICT", "SLEEP_NOTES", "HIST_COVERAGE_NOTE",
        "TREND_VOL_CARD", "TREND_RHR_CARD", "TREND_SLEEP_CARD", "TREND_VERDICT", "RACES",
        "MONTHLY_VOL_YEAR", "MONTHLY_RHR_YEAR", "MONTHLY_RANGE_TITLE", "MONTHLY_CARDS",
        "WEEKLY_CARDS", "CURRENT_WEEK", "RECOS", "ADHERENCE",
    ]
    JS_MARKERS = [
        "RHR30_LABELS", "RHR30_DATA", "LOAD14_LABELS", "LOAD14_SHORT", "LOAD14_LONG",
        "SLEEP30_LABELS", "SLEEP30_DATA", "SLEEP30_TARGET",
        "CHARTVOL_LABELS", "CHARTVOL_RUN", "CHARTVOL_WALK",
        "MONTHLY_YEAR", "MONTHLY_LABELS", "MONTHLY_VOL_RUN", "MONTHLY_VOL_WALK",
        "MONTHLY_RHR", "WEEKLY_MONDAYS", "WEEKLY_LABELS",
        "WEEKLY_VOL_RUN", "WEEKLY_VOL_WALK", "WEEKLY_SLEEP", "WEEKLY_RHR",
    ]

    def test_marcadores_de_texto_existen_y_no_se_repiten(self):
        html = new_html()
        for marker in self.HTML_MARKERS:
            with self.subTest(marker=marker):
                self.assertEqual(html.count(f"<!--AUTO:{marker}-->"), 1, f"apertura de {marker}")
                self.assertEqual(html.count(f"<!--/AUTO:{marker}-->"), 1, f"cierre de {marker}")

    def test_marcadores_de_js_existen_y_no_se_repiten(self):
        html = new_html()
        for marker in self.JS_MARKERS:
            with self.subTest(marker=marker):
                self.assertEqual(html.count(f"/*AUTO:{marker}*/"), 1, f"apertura de {marker}")
                self.assertEqual(html.count(f"/*/AUTO:{marker}*/"), 1, f"cierre de {marker}")


# ---------------------------------------------------------------------------
# 2. Con datos
# ---------------------------------------------------------------------------

class TestConDatos(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.acts = stats.normalize(build_activities())
        cls.coros = build_coros()
        # `clean_html()`: el dashboard del repo arrastra la memoria de carreras
        # (`RACE_LOG`) de la última ejecución real; los tests del fixture deben
        # partir de una lista vacía para que el recuento sea el de las 4 carreras
        # sintéticas.
        cls.html, cls.notes = run_all_sections(clean_html(), cls.acts, cls.coros)

    def test_entreno(self):
        # Zonas: con FC reposo 50 la tabla tiene que ser idéntica a la manual
        rows = marked(self.html, "ZONES_ROWS")
        self.assertIn("116–129", rows)
        self.assertIn("170–182", rows)
        self.assertIn("Zonas de FC (Karvonen: FC reposo 50 · FC máx 182)", marked(self.html, "ZONES_META"))
        # Mejor 10K = la carrera más rápida de las que cubren 10 km (49:12)
        self.assertIn("49:12", marked(self.html, "ENTRENO_PB"))
        self.assertIn("1:57:00", marked(self.html, "ENTRENO_PB"))
        # Gráfico de volumen: 8 barras apiladas (carrera + caminatas), la última
        # es la semana en curso y va con *
        run = ud.parse_js_array(marked_js(self.html, "CHARTVOL_RUN"))
        walk = ud.parse_js_array(marked_js(self.html, "CHARTVOL_WALK"))
        self.assertEqual(len(run), ud.CHARTVOL_WEEKS)
        self.assertEqual(len(walk), ud.CHARTVOL_WEEKS)
        # La caminata de 4,5 km del fixture cae en la semana del 31 ago
        self.assertAlmostEqual(sum(walk), 4.5, delta=0.05)
        self.assertTrue(marked_js(self.html, "CHARTVOL_LABELS").rstrip("]").endswith("*'"))
        # Las tarjetas semanales ya no dicen "Carrera": el km es volumen a pie
        self.assertIn("<span>Volumen</span>", marked(self.html, "WEEKLY_CARDS"))
        self.assertNotIn("<span>Carrera</span>", marked(self.html, "WEEKLY_CARDS"))
        self.assertIn("<span>Volumen</span>", marked(self.html, "CURRENT_WEEK"))
        # Estado del plan: 18 sep 2026 = semana 2 (arrancó el 7 sep)
        self.assertIn("semana 2 de 33", marked(self.html, "PLAN_STATUS"))
        # Objetivo de maratón: con la marca del fixture (21K de 1:57) la
        # estimación Riegel (~3:59) no da para 3:30, así que sale "Exigente".
        objetivo = marked(self.html, "MARATHON_GOAL")
        self.assertIn("3:30", objetivo)
        self.assertIn("Exigente", objetivo)
        self.assertIn("Riegel", objetivo)

    def test_dieta(self):
        contexto = marked(self.html, "DIETA_CONTEXT")
        self.assertIn("Contexto real", contexto)
        self.assertIn("km", contexto)
        self.assertIn("ratio de carga", contexto)
        self.assertIn("pasos", marked(self.html, "DIETA_ACTIVITY"))

    def test_habitos(self):
        self.assertIn("20 jul", marked(self.html, "HABIT_01_BODY").replace("julio", "jul"))
        self.assertIn("noches más cortas", marked(self.html, "HABIT_02_BODY"))
        self.assertIn("techo de Z2", marked(self.html, "HABIT_03_BODY"))
        self.assertIn("semana", marked(self.html, "HABIT_05_BODY"))
        # Volumen frente al que pide el bloque de maratón (TODAY = semana 2: aún 10K)
        self.assertIn("km/sem", marked(self.html, "HABIT_05B_BODY"))

    def test_historial(self):
        # Carreras del año: las 4 del fixture, con su tiempo
        races = marked(self.html, "RACES")
        self.assertEqual(races.count('class="race-item"'), 4)
        self.assertIn("Cursa El Corte Inglés", races)
        self.assertIn("1:57:00", races)
        # Barras mensuales (carrera + caminatas apiladas): de enero al mes en curso
        self.assertEqual(len(ud.parse_js_array(marked_js(self.html, "MONTHLY_VOL_RUN"))), TODAY.month)
        self.assertEqual(len(ud.parse_js_array(marked_js(self.html, "MONTHLY_VOL_WALK"))), TODAY.month)
        self.assertEqual(marked(self.html, "MONTHLY_VOL_YEAR"), "2026")
        # 12 tarjetas semanales + la de la semana en curso aparte
        self.assertEqual(marked(self.html, "WEEKLY_CARDS").count('class="wcard'), ud.WEEKLY_CARDS)
        self.assertIn("en curso", marked(self.html, "CURRENT_WEEK"))
        # No se conserva una rampa histórica fuera de las cuatro semanas recientes.
        self.assertNotIn("17 ago", marked(self.html, "ENTRENO_VOL_NOTE"))
        # Tendencia: las 3 tarjetas con datos
        self.assertIn("km/sem", marked(self.html, "TREND_VOL_CARD"))
        self.assertIn("bpm", marked(self.html, "TREND_RHR_CARD"))
        self.assertIn("h", marked(self.html, "TREND_SLEEP_CARD"))
        self.assertIn("En conjunto", marked(self.html, "TREND_VERDICT"))

    def test_recomendaciones(self):
        recos = marked(self.html, "RECOS")
        self.assertNotIn("Salto fuerte de volumen reciente", recos)
        self.assertIn("Fuerza parada", recos)
        self.assertGreaterEqual(recos.count('class="rec'), 5)

    def test_sueño_y_pasos_de_coros(self):
        self.assertIn("~", marked(self.html, "STEPS_CARD"))
        self.assertIn("Rango", marked(self.html, "STEPS_CARD_SUB"))
        self.assertNotEqual(marked(self.html, "SLEEP_14D_AVG"), "7h 03m")

    def test_ninguna_nota_de_error(self):
        errores = [n for n in self.notes if n.startswith("⚠")]
        self.assertEqual([], errores)

    def test_idempotente(self):
        """Reescribir un HTML ya generado no cambia nada."""
        segundo, _ = run_all_sections(self.html, self.acts, self.coros)
        self.assertEqual(self.html, segundo)

    def test_marcadores_equilibrados(self):
        """Los marcadores siguen ahí a propósito (son el contrato), pero cerrados."""
        self.assertEqual(self.html.count("<!--AUTO:"), self.html.count("<!--/AUTO:"))
        self.assertEqual(self.html.count("/*AUTO:"), self.html.count("/*/AUTO:"))


# ---------------------------------------------------------------------------
# 3. Sin datos: nunca inventar
# ---------------------------------------------------------------------------

def clean_html():
    """El dashboard sin la memoria de carreras que deja el bot.

    `RACE_LOG` se rellena en cada ejecución real y el repo lo arrastra; si un
    test compara dos pasadas, las carreras guardadas de una pasada aparecerían
    en la otra. Se deja vacío para partir siempre del mismo estado.
    """
    import re
    return re.sub(r"/\*AUTO:RACE_LOG\*/.*?/\*/AUTO:RACE_LOG\*/", "/*AUTO:RACE_LOG*/[]/*/AUTO:RACE_LOG*/",
                  new_html(), count=1, flags=re.S)


class TestSinDatos(unittest.TestCase):
    def test_sin_strava_ni_coros_solo_cambia_fecha_y_pie(self):
        html, notes = run_all_sections(clean_html(), [], None)
        original = ud.apply_dieta(clean_html(), [], None, TODAY, [])
        original = ud.apply_habitos(original, [], None, TODAY, [])
        original = ud.apply_sleep(original, None, TODAY)
        original = ud.apply_recos(original, [], None, TODAY, [])
        original = ud.set_html(original, "RACES", "<p>Sin carreras identificadas en los últimos 12 meses. Marca la actividad como carrera o revisa su sincronización.</p>")
        # Normalizamos los dos bloques que sí se actualizan siempre
        for marker in ("UPDATED_DATE", "FOOTER_INFO"):
            original = ud.replace_marked_html(original, marker, "X")
            html = ud.replace_marked_html(html, marker, "X")
        self.assertEqual(original, html)
        self.assertTrue(any("sin coros_data.json" in n for n in notes))

    def test_sin_coros_se_conservan_los_valores_manuales(self):
        """Sin coros_data.json todo lo que sale de Coros se queda como está."""
        acts = stats.normalize(build_activities())
        antes = new_html()
        html, _ = run_all_sections(antes, acts, None)
        # Las tarjetas del Resumen… (se comparan con el propio HTML: el bot las
        # reescribe cada mañana y los tests no deben caducar)
        for marker in ("RHR_CARD", "HERO_RHR", "STEPS_CARD", "TREND_RHR_CARD",
                       "TREND_SLEEP_CARD", "HRV_CARD", "LOAD_CAPTION"):
            self.assertTrue(marked(antes, marker), f"{marker} vacío en el HTML")
            self.assertEqual(marked(html, marker), marked(antes, marker), marker)
        # …y las semanas sin dato conservan el valor manual leído del HTML
        # (no un 0 ni un guion inventado)
        esperado = ud.parse_js_array(marked_js(antes, "WEEKLY_RHR"))
        ahora = ud.parse_js_array(marked_js(html, "WEEKLY_RHR"))
        self.assertEqual(ahora[:len(esperado)], esperado)   # los manuales, intactos
        self.assertTrue(all(v is None for v in ahora[len(esperado):]),
                        "las semanas sin dato se quedan en blanco, no en 0")
        self.assertEqual(ud.parse_js_array(marked_js(html, "MONTHLY_RHR")),
                         ud.parse_js_array(marked_js(antes, "MONTHLY_RHR"))[:TODAY.month])

    def test_meses_sin_datos_conservan_la_tarjeta_manual(self):
        """Un mes sin datos en Strava conserva su tarjeta manual; con datos, no.

        Se monta un HTML de juguete para que el test no dependa de lo que el bot
        haya dejado en el dashboard real (en marzo hay datos de verdad, aunque el
        fixture no los traiga).
        """
        manual = ('<div class="mcard"><h4>Marzo</h4><div class="v">44,1 km</div>'
                  '<div class="m2">recuperación post-maratón</div></div>')
        html = ("<!--AUTO:MONTHLY_CARDS-->" + manual + "<!--/AUTO:MONTHLY_CARDS-->"
                "<!--AUTO:MONTHLY_RANGE_TITLE-->enero a mayo<!--/AUTO:MONTHLY_RANGE_TITLE-->")
        notes = []
        out, _ = ud.apply_historial(html, stats.normalize(build_activities()),
                                    build_coros(), TODAY, notes)
        meses = ud.get_marked(out, marker="MONTHLY_CARDS")
        self.assertIn("Marzo", meses)                        # sin datos: manual
        self.assertIn("recuperación post-maratón", meses)
        self.assertIn("Agosto", meses)                       # con datos: regenerada
        self.assertIn("114,5 km", meses)   # agosto del fixture
        # El título del bloque mensual se recalcula solo
        self.assertEqual(ud.get_marked(out, marker="MONTHLY_RANGE_TITLE"),
                         "Resumen mensual — enero a septiembre")
        # Y con datos en marzo, la tarjeta manual se sustituye por la calculada
        con_marzo = stats.normalize(build_activities() + [raw_activity(date(2026, 3, 8), 12.0, 70.0)])
        out2, _ = ud.apply_historial(html, con_marzo, build_coros(), TODAY, [])
        meses2 = ud.get_marked(out2, marker="MONTHLY_CARDS")
        self.assertNotIn("recuperación post-maratón", meses2)
        self.assertIn("Marzo", meses2)

    def test_coros_con_valores_basura_no_revienta(self):
        """Un coros_data.json editado a mano no debe tumbar la actualización."""
        coros = build_coros()
        coros["days"] = [{"date": "no-fecha", "resting_hr": "x", "sleep_hours": "y", "steps": "z"}] + coros["days"]
        coros["latest"] = {"load_ratio": None, "hrv_base": "muchas"}
        coros["latest_14"] = {"resting_hr_avg": "?", "steps_avg": "muchos", "sleep_hours_avg": "7"}
        coros["weeks"] = [{"week_start": "2026-09-07", "resting_hr": "x", "sleep_hours": "y"}]
        html, notes = run_all_sections(new_html(), stats.normalize(build_activities()), coros)
        self.assertEqual([n for n in notes if n.startswith("⚠")], [])
        # Y lo que no se puede leer, no se escribe
        self.assertEqual(html.count("<!--AUTO:"), html.count("<!--/AUTO:"))

    def test_sin_actividades_no_se_tocan_los_graficos_de_strava(self):
        """Sin sesiones de Strava los gráficos se quedan como estaban.

        Se comparan contra el propio HTML, no contra números fijos: el bot
        reescribe esos valores cada mañana en `main` y el test no debe caducar.
        """
        antes = new_html()
        html, _ = run_all_sections(antes, [], build_coros())
        for marker in ("CHARTVOL_RUN", "CHARTVOL_WALK", "MONTHLY_VOL_RUN", "MONTHLY_VOL_WALK",
                       "WEEKLY_VOL_RUN", "WEEKLY_VOL_WALK"):
            esperado = ud.parse_js_array(marked_js(antes, marker))
            self.assertTrue(esperado, f"{marker} está vacío en el HTML")
            self.assertEqual(ud.parse_js_array(marked_js(html, marker)), esperado, marker)


# ---------------------------------------------------------------------------
# 4. Piezas sueltas
# ---------------------------------------------------------------------------

class TestHelpers(unittest.TestCase):
    def test_zonas_karvonen_igual_que_la_tabla_manual(self):
        self.assertEqual(
            stats.karvonen(50, 182),
            {"Z1": (116, 129), "Z2": (130, 142), "Z3": (143, 156), "Z4": (157, 169), "Z5": (170, 182)},
        )

    def test_lee_las_tarjetas_del_html(self):
        """El parser de la rejilla semanal: valores exactos y sin estridencias.

        Los valores del HTML real no se dejan fijos a propósito: el dashboard se
        reescribe solo cada mañana y lo que hay que garantizar es que el parser
        lea bien lo que se encuentre (lunes válidos, cifras con sentido).
        """
        sintetico = (
            "<!--AUTO:WEEKLY_CARDS-->"
            '<div class="wcard"><div class="wk-lbl">31 ago–6 sep</div>'
            '<div class="metric"><span>Sueño</span><span class="v">7 h 34 m</span></div>'
            '<div class="metric"><span>FC reposo</span><span class="v">49 bpm</span></div></div>'
            '<div class="wcard"><div class="wk-lbl">7–13 sep</div>'
            '<div class="metric"><span>Sueño (Coros)</span><span class="v">8 h 5 m</span></div></div>'
            "<!--/AUTO:WEEKLY_CARDS-->"
        )
        cards = ud.snapshot_weekly_cards(sintetico, TODAY)
        # "31 ago–6 sep" → lunes 31 ago 2026, con sueño y pulso
        self.assertEqual(cards["2026-08-31"], {"sleep_hours": 7 + 34 / 60, "resting_hr": 49})
        # La semana sin pulso solo trae sueño
        self.assertEqual(cards["2026-09-07"], {"sleep_hours": 8 + 5 / 60})

        reales = ud.snapshot_weekly_cards(new_html(), TODAY)
        self.assertGreaterEqual(len(reales), 8, "la rejilla semanal se ha quedado corta")
        for iso, vals in reales.items():
            self.assertEqual(date.fromisoformat(iso).weekday(), 0, iso)
            if "resting_hr" in vals:
                self.assertTrue(30 <= vals["resting_hr"] <= 90, (iso, vals))
            if "sleep_hours" in vals:
                self.assertTrue(3 <= vals["sleep_hours"] <= 12, (iso, vals))

    def test_best_effort_se_queda_con_la_mejor(self):
        acts = stats.normalize([
            raw_activity(date(2026, 5, 10), 10.0, 49.5, workout_type=1),
            raw_activity(date(2026, 6, 1), 10.4, 55.0),   # más lenta
            raw_activity(date(2026, 7, 1), 4.0, 18.0),    # no llega a 10K
        ])
        best = stats.best_effort(acts, 10.0)
        self.assertAlmostEqual(best["time_s"], 49.5 * 60, delta=1)

    def test_rampa_de_volumen(self):
        acts = stats.normalize(build_activities())
        ramp = stats.volume_ramp(acts, TODAY)
        self.assertAlmostEqual(ramp["peak_km"], 31.0, delta=0.3)
        self.assertAlmostEqual(ramp["trough_km"], 10.0, delta=0.3)
        self.assertEqual(ramp["span_weeks"], 3)
        self.assertGreater(ramp["pct"], 1.0)

    def test_trend_4_mas_4(self):
        acts = stats.normalize(build_activities())
        t = stats.trend(acts, build_coros(), TODAY, weeks=4)
        # El volumen cuenta también las caminatas: el fixture mete 4,5 km andando
        # en la semana del 31 ago, que cae en la ventana "now".
        self.assertAlmostEqual(t["vol"]["now"], (sum([28, 24, 22, 20]) + 4.5) / 4, delta=0.6)
        self.assertAlmostEqual(t["vol"]["prev"], sum([10, 12, 26, 31]) / 4, delta=0.6)
        # Y el desglose dice cuánto de eso es correr (sin la caminata)
        self.assertAlmostEqual(t["vol_run"]["now"], sum([28, 24, 22, 20]) / 4, delta=0.6)
        self.assertAlmostEqual(t["vol_run"]["prev"], sum([10, 12, 26, 31]) / 4, delta=0.6)
        self.assertIsNotNone(t["rhr"]["now"])
        self.assertEqual(t["now"]["end"], stats.week_start(TODAY) - timedelta(days=1))

    def test_no_hay_solapes_entre_zonas(self):
        zones = stats.karvonen(47, 182)
        self.assertEqual(zones["Z2"][0], zones["Z1"][1] + 1)
        self.assertEqual(zones["Z5"][1], 182)


# ---------------------------------------------------------------------------
# 5. Constantes compartidas y flujo completo (main)
# ---------------------------------------------------------------------------

class TestVolumenMultiactividad(unittest.TestCase):
    """El volumen del dashboard es **todo lo que se hace a pie**, no solo carrera.

    Caminar y el senderismo suman al volumen semanal/mensual (y salen apilados
    en los gráficos para que se vea cuánto es correr). La bici, la natación o el
    remo registran kilómetros pero no son carga de carrera: quedan fuera a
    propósito, y hay un test que lo vigila.
    """

    def setUp(self):
        self.monday = date(2026, 9, 7)     # lunes de la semana de prueba
        self.acts = stats.normalize([
            raw_activity(self.monday, 6.0, 32, type_="TrailRun"),
            raw_activity(self.monday + timedelta(days=1), 10.0, 55, type_="Run"),
            raw_activity(self.monday + timedelta(days=2), 5.0, 50, type_="Walk"),
            raw_activity(self.monday + timedelta(days=3), 8.0, 80, type_="Hike"),
            raw_activity(self.monday + timedelta(days=4), 40.0, 90, type_="Ride"),    # bici: fuera
            raw_activity(self.monday + timedelta(days=5), 1.5, 30, type_="Swim"),     # natación: fuera
            raw_activity(self.monday + timedelta(days=6), 0.0, 30, type_="WeightTraining"),
        ])

    def test_la_semana_suma_carrera_y_caminatas(self):
        self.assertEqual(stats.weekly_km(self.acts, self.monday), 29.0)      # 10 + 6 + 5 + 8
        self.assertEqual(stats.weekly_run_km(self.acts, self.monday), 16.0)
        self.assertEqual(stats.weekly_walk_km(self.acts, self.monday), 13.0)

    def test_el_desglose_cierra(self):
        s = stats.weekly_sessions(self.acts, self.monday)
        self.assertEqual((s["runs"], s["walks"], s["strength"]), (2, 2, 1))
        self.assertAlmostEqual(s["run_km"] + s["walk_km"], s["km"], delta=0.05)

    def test_las_caminatas_cuentan_como_sesion(self):
        sess = stats.weekly_sessions(self.acts, self.monday)
        self.assertEqual(ud.week_sessions_label(sess, compact=True), "2 + 2 caminatas + 1 fuerza")
        self.assertEqual(ud.week_sessions_label(sess),
                         "2 salidas + 2 caminatas + 1 fuerza")
        # Semana vacía: ni "None" ni "0 sesiones" inventadas
        self.assertEqual(ud.week_sessions_label({"runs": 0, "walks": 0, "strength": 0}, compact=True), "")
        self.assertEqual(ud.week_sessions_label({"runs": 0, "walks": 0, "strength": 0}),
                         "ninguna sesión")

    def test_serie_apilada_alineada_con_los_lunes(self):
        totals, run, walk = stats.weekly_km_series(
            self.acts, [self.monday, self.monday + timedelta(days=7)])
        self.assertEqual(totals, [29.0, 0.0])
        self.assertEqual(run, [16.0, 0.0])
        self.assertEqual(walk, [13.0, 0.0])

    def test_el_mes_tambien_cuenta_caminatas(self):
        split = stats.month_volume_split(self.acts, 2026)
        self.assertEqual(split[9], {"km": 29.0, "run_km": 16.0, "walk_km": 13.0})
        self.assertEqual(stats.month_volume(self.acts, 2026)[9], 29.0)
        self.assertEqual(stats.month_run_volume(self.acts, 2026)[9], 16.0)
        self.assertEqual(stats.month_sessions(self.acts, 2026)[9],
                         {"runs": 2, "strength": 1, "walks": 2})

    def test_lo_que_no_es_andar_no_cuenta(self):
        self.assertTrue({"run", "trailrun", "virtualrun", "walk", "hike"} <= stats.FOOT_TYPES)
        self.assertFalse({"ride", "swim", "row", "elliptical"} & stats.FOOT_TYPES)
        self.assertEqual(sorted(a["type"] for a in stats.foot_activities(self.acts)),
                         ["Hike", "Run", "TrailRun", "Walk"])

    def test_la_tarjeta_de_la_semana_en_curso_dice_cuanto_es_correr(self):
        card = ud.build_current_week_card(self.monday, 29.0, 2, run_km=16.0)
        self.assertIn("<span>Volumen</span>", card)
        self.assertIn("29,0 km", card)
        self.assertIn("(16,0 carrera)", card)
        # Sin caminatas no hay nada que desglosar
        self.assertNotIn("carrera)", ud.build_current_week_card(self.monday, 16.0, 2, run_km=16.0))

    def test_la_tarjeta_semanal_desglosa_cuando_hay_caminata(self):
        html = ud.apply_historial(
            "<!--AUTO:WEEKLY_CARDS-->x<!--/AUTO:WEEKLY_CARDS-->",
            self.acts, None, self.monday + timedelta(days=10), [],
        )[0]
        cards = marked(html, "WEEKLY_CARDS")
        self.assertIn("<span>Volumen</span>", cards)
        self.assertIn("29,0 km", cards)
        self.assertIn("(16,0 carrera)", cards)


class TestSueño(unittest.TestCase):
    """Bloque 'Análisis del sueño' de Hábitos: cálculos, pintado y silencio.

    La regla que se vigila aquí es la del resto del repo: con dato se pinta, y
    sin dato **no se inventa nada** — el bloque se queda con el texto manual.
    """

    # 1 · cálculo puro con las cuentas hechas a mano
    def test_analisis_con_datos(self):
        a = stats.sleep_analysis(sleep_coros(SUEÑO_14), TODAY)
        self.assertEqual(a["n"], 14)
        self.assertEqual(a["mean"], 7.18)                       # 100,5 h / 14
        self.assertEqual((a["lo"], a["hi"]), (6.0, 8.5))
        self.assertEqual(a["below"], 7)                         # 7 noches < 7,5 h
        self.assertEqual(a["on_target_pct"], 50)
        self.assertEqual(a["debt_h"], 6.5)                      # suma de lo que falta
        self.assertEqual(a["last7"], 7.14)                      # 7 noches más recientes
        self.assertEqual(a["prev7"], 7.21)
        self.assertEqual(a["delta7"], -0.07)
        self.assertEqual(a["verdict"], "close")                 # a menos de 30 min del objetivo
        # peor y mejor noche: a igualdad de horas gana la más antigua
        self.assertEqual(a["worst"], {"date": TODAY - timedelta(days=12), "hours": 6.0})
        self.assertEqual(a["best"], {"date": TODAY - timedelta(days=7), "hours": 8.5})

    # 2 · sin dato: n == 0, nada inventado y veredicto mudo
    def test_analisis_sin_datos_no_inventa(self):
        for coros in (None, {}, {"days": []},
                      {"days": [{"date": TODAY.isoformat(), "resting_hr": 46}]}):
            with self.subTest(coros=coros):
                a = stats.sleep_analysis(coros, TODAY)
                self.assertEqual(a["n"], 0)
                self.assertEqual(a["series"], [])
                for campo in ("mean", "lo", "hi", "debt_h", "delta7", "worst", "best"):
                    self.assertIsNone(a[campo], campo)
                self.assertEqual(a["verdict"], "nodata")
                self.assertIsNone(stats.sleep_verdict(a))

    # 3 · un coros_data.json editado a mano no tumba el bloque
    def test_valores_basura_se_ignoran_sin_reventar(self):
        coros = {"days": [
            {"date": "no-fecha", "sleep_hours": 8},                       # fecha ilegible
            {"date": TODAY.isoformat(), "sleep_hours": "muchas"},         # texto
            {"date": (TODAY - timedelta(days=1)).isoformat(), "sleep_hours": True},  # bool
            {"date": (TODAY - timedelta(days=2)).isoformat(), "sleep_hours": None},
            {"date": (TODAY - timedelta(days=3)).isoformat()},            # sin clave
            {"date": (TODAY - timedelta(days=4)).isoformat(), "sleep_hours": 7.0},
        ]}
        a = stats.sleep_analysis(coros, TODAY)
        self.assertEqual(a["n"], 1)
        self.assertEqual(a["series"], [(TODAY - timedelta(days=4), 7.0)])
        self.assertEqual(a["mean"], 7.0)
        self.assertIsNone(a["delta7"])                     # hacen falta 14 noches
        cards = ud.build_sleep_cards(a)
        self.assertIn("Media (1 noche)", cards)            # plural, no "1 noches"
        self.assertIn("14 noches con dato", cards)
        # Con cero noches no se pinta ninguna tarjeta: nada de "None%" en el panel
        self.assertIsNone(ud.build_sleep_cards(stats.sleep_analysis(None, TODAY)))
        self.assertIsNone(ud.build_sleep_cards({"n": 0}))

    # 4 · el objetivo manda: misma noche, veredicto distinto
    def test_el_veredicto_cambia_con_el_objetivo(self):
        coros = sleep_coros(SUEÑO_14)                      # media 7,18 h
        self.assertEqual(stats.sleep_analysis(coros, TODAY, target=6.0)["verdict"], "ok")
        self.assertEqual(stats.sleep_analysis(coros, TODAY, target=7.5)["verdict"], "close")
        self.assertEqual(stats.sleep_analysis(coros, TODAY, target=9.0)["verdict"], "debt")
        self.assertIn("por encima del objetivo",
                      stats.sleep_verdict(stats.sleep_analysis(coros, TODAY, target=6.0)))
        self.assertIn("deuda acumulada",
                      stats.sleep_verdict(stats.sleep_analysis(coros, TODAY, target=9.0)))

    # 5 · el objetivo se pisa por entorno, y el vacío no se cuela como 0
    def test_el_objetivo_se_pisa_por_entorno(self):
        """Los workflows pasan SLEEP_TARGET_HOURS desde `vars`: si la variable no
        existe llega como cadena vacía, y ahí hay que caer en el valor por
        defecto en vez de dejar un objetivo de 0 h (que daría "objetivo cumplido"
        todas las noches). Se prueba en un proceso aparte porque la constante se
        lee al importar el módulo."""
        codigo = ("import sys; sys.path.insert(0, 'scripts');"
                  "import update_dashboard as ud; print(ud.SLEEP_TARGET_HOURS)")
        for valor, esperado in (("8", 8.0), ("", stats.SLEEP_TARGET_HOURS), (None, stats.SLEEP_TARGET_HOURS)):
            with self.subTest(env=valor):
                env = dict(os.environ)
                if valor is None:
                    env.pop("SLEEP_TARGET_HOURS", None)
                else:
                    env["SLEEP_TARGET_HOURS"] = valor
                proc = subprocess.run([sys.executable, "-c", codigo], cwd=ROOT, env=env,
                                      capture_output=True, text=True, timeout=120)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertEqual(float(proc.stdout.strip()), esperado)

    # 6 · con dato, el bloque entero se rellena
    def test_bloque_se_rellena_con_datos(self):
        coros = build_coros()
        html, notes = run_all_sections(new_html(), stats.normalize(build_activities()), coros)

        # Media calculada aquí a mano, no vía stats: si el cálculo se rompe, falla.
        noches = [d["sleep_hours"] for d in coros["days"][:30]]
        self.assertEqual(len(noches), 30)
        media = round(sum(noches) / len(noches), 2)

        cards = marked(html, "SLEEP_CARDS")
        self.assertIn('class="grid4"', cards)
        self.assertIn("Media (30 noches)", cards)
        self.assertIn(coros_data.fmt_hours(media), cards)

        datos = ud.parse_js_array(marked_js(html, "SLEEP30_DATA"))
        etiquetas = ud.parse_js_array(marked_js(html, "SLEEP30_LABELS"))
        objetivo = ud.parse_js_array(marked_js(html, "SLEEP30_TARGET"))
        self.assertEqual(len(datos), 30)
        self.assertEqual(len(etiquetas), 30)
        self.assertTrue(all(v is not None for v in datos))
        self.assertEqual(objetivo, [ud.SLEEP_TARGET_HOURS] * 30)

        self.assertIn("Sueño:", marked(html, "SLEEP_VERDICT"))
        self.assertIn("fases", marked(html, "SLEEP_NOTES"))    # lo que Coros no da, dicho
        self.assertTrue(any(n.startswith("sueño:") for n in notes))
        self.assertTrue(any("gráfico de sueño" in n for n in notes))

    # 7 · sin sueño, no deben mostrarse cifras históricas como actuales
    def test_sin_sueno_muestra_aviso_y_ventana_actual(self):
        antes = new_html()
        coros = build_coros()
        for d in coros["days"]:
            d["sleep_hours"] = None
        coros["latest_14"]["sleep_hours_avg"] = None
        coros["available"]["sleep_hours"] = False
        html, notes = run_all_sections(antes, stats.normalize(build_activities()), coros)
        self.assertIn("sin datos disponibles", marked(html, "SLEEP_TITLE"))
        self.assertIn("Sin datos", marked(html, "SLEEP_CARDS"))
        self.assertEqual(ud.parse_js_array(marked_js(html, "SLEEP30_DATA")), [None] * 30)
        labels = ud.parse_js_array(marked_js(html, "SLEEP30_LABELS"))
        self.assertEqual(labels[-1], TODAY.strftime("%m/%d"))
        self.assertTrue(any("sin noches con dato" in n for n in notes))

    def test_grafico_siempre_ventana_actual_con_huecos(self):
        coros = {"days": [{"date": (TODAY - timedelta(days=2)).isoformat(), "sleep_hours": 7.5},
                          {"date": (TODAY - timedelta(days=40)).isoformat(), "sleep_hours": 6.0},
                          {"date": (TODAY + timedelta(days=1)).isoformat(), "sleep_hours": 8.0}]}
        html = ud.apply_sleep(new_html(), coros, TODAY)
        values = ud.parse_js_array(marked_js(html, "SLEEP30_DATA"))
        self.assertEqual(len(values), 30)
        self.assertEqual(values[-3:], [7.5, None, None])
        self.assertEqual(sum(v is not None for v in values), 1)


class TestFetcherCoros(unittest.TestCase):
    """scripts/coros_fetch.mjs con COROS_FIXTURE: sin red y sin node_modules.

    La ruta de fixture no llega a importar @pinta365/coros, así que esto corre
    en el workflow de Tests con solo node instalado.
    """

    NODE = shutil.which("node")
    FETCHER = ROOT / "scripts" / "coros_fetch.mjs"

    def _escribe_fixture(self, ruta, dias=14, hoy=None):
        # El fetcher usa el reloj real de la máquina, no el TODAY de los tests.
        hoy = hoy or date.today()
        day_list = []
        for i in range(dias):
            d = hoy - timedelta(days=i)
            day_list.append({
                "happenDay": int(d.strftime("%Y%m%d")),
                "rhr": 46 + (i % 5),
                "steps": 12000 + i * 250,
                "avgSleepHrv": 44, "sleepHrvBase": 42,
                "t7d": 250, "t28d": 1300, "trainingLoadRatio": 0.9,
                "sleepDuration": int((6.0 + 0.1 * i) * 3600),   # segundos → horas
            })
        ruta.write_text(json.dumps({"dayList": day_list}), encoding="utf-8")

    @unittest.skipUnless(NODE, "node no está instalado")
    def test_el_fixture_rellena_sleep_hours_y_deja_las_fases_fuera(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            fixture, out = tmp / "analyse.json", tmp / "coros_data.json"
            self._escribe_fixture(fixture)
            env = dict(
                os.environ,
                COROS_EMAIL="fixture@example.com",   # solo para pasar el guard
                COROS_PASSWORD="no-se-usa",          # con fixture no hay login
                COROS_FIXTURE=str(fixture),
                COROS_OUT=str(out),
                COROS_DAYS="14",
            )
            proc = subprocess.run([self.NODE, str(self.FETCHER)], env=env, cwd=ROOT,
                                  capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stderr or proc.stdout)
            data = json.loads(out.read_text(encoding="utf-8"))

        # El sueño entra por SLEEP_KEYS (sleepDuration, en segundos)
        self.assertTrue(data["available"]["sleep_hours"])
        self.assertEqual(data["days"][-1]["date"], date.today().isoformat())   # el más reciente al final
        self.assertAlmostEqual(data["days"][-1]["sleep_hours"], 6.0, places=2)
        self.assertAlmostEqual(data["latest"]["sleep_hours"], 6.0, places=2)
        # Si hay sueño, no debe salir el warning de "sleep_hours no disponible"
        self.assertFalse([w for w in data["warnings"] if "sleep_hours" in w])

        # Las fases: declaradas fuera a propósito, no simplemente ausentes
        self.assertFalse(data["available"]["sleep_phases"])
        for d in data["days"]:
            self.assertFalse([k for k in d if re.search(r"phase|deep|rem|light", k, re.I)],
                             "ningún día debe traer fases")

    def test_el_fetcher_documenta_por_qué_no_hay_fases(self):
        """El contrato está escrito en el fichero, no solo en la cabeza de nadie."""
        src = self.FETCHER.read_text(encoding="utf-8")
        self.assertIn("sleep_phases: false", src)
        for trozo in ("API móvil", "APK", "desloguea", "SLEEP_KEYS", "COROS_DEBUG"):
            with self.subTest(trozo=trozo):
                self.assertIn(trozo, src)


class TestConstantesCompartidas(unittest.TestCase):
    """El plan y las zonas tienen que decir lo mismo en el correo y el dashboard."""

    def _const(self, module_path, name):
        text = (ROOT / module_path).read_text(encoding="utf-8")
        m = re.search(rf"{name}\s*=\s*(.+)", text)
        self.assertIsNotNone(m, f"{name} no encontrado en {module_path}")
        return m.group(1).strip().split("#")[0].strip()

    def test_plan_y_zonas(self):
        # El plan vive en un único módulo: correo y dashboard lo importan de ahí.
        for name in ("PLAN_START", "PLAN_WEEKS", "GOAL_MARATHON", "GOAL_MARATHON_TIME",
                     "GOAL_MARATHON_PACE", "GOAL_MARATHON_TIME_B", "RACES"):
            with self.subTest(name=name):
                self.assertIsNotNone(self._const("scripts/training_plan.py", name))
        for name in ("HR_REST", "HR_MAX", "SLEEP_TARGET_HOURS"):
            with self.subTest(name=name):
                self.assertEqual(self._const("scripts/daily_brief.py", name),
                                 self._const("scripts/update_dashboard.py", name))
        # Y ninguno de los dos redefine el plan por su cuenta.
        for path in ("scripts/daily_brief.py", "scripts/update_dashboard.py"):
            texto = (ROOT / path).read_text(encoding="utf-8")
            self.assertNotIn("GOAL_MARATHON = date(", texto)
            self.assertNotIn("PLAN_WEEKS = 33", texto)

    def test_el_plan_importado_coincide(self):
        """Lo que usan correo y dashboard es exactamente el plan de training_plan."""
        from scripts import daily_brief as db
        from scripts import update_dashboard as ud
        from scripts import training_plan as tp
        for modulo in (db, ud):
            self.assertEqual(modulo.PLAN_START, tp.PLAN_START)
            self.assertEqual(modulo.PLAN_WEEKS, tp.PLAN_WEEKS)
            self.assertEqual(modulo.GOAL_MARATHON, tp.GOAL_MARATHON)
            self.assertEqual(modulo.RACES, tp.RACES)


class TestMainEndToEnd(unittest.TestCase):
    """main() completo con fixtures locales: escribe el HTML y es reproducible."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        tmp = Path(self.tmp.name)

        self.html_path = tmp / "dashboard.html"
        self.html_path.write_text(new_html(), encoding="utf-8")

        fixture = tmp / "strava.json"
        fixture.write_text(json.dumps(build_activities()), encoding="utf-8")

        coros_path = tmp / "coros_data.json"
        coros_path.write_text(json.dumps(build_coros()), encoding="utf-8")

        self._env = {
            "STRAVA_FIXTURE": str(fixture),
            "DASHBOARD_PATH": str(self.html_path),
            "COROS_DATA_PATH": str(coros_path),
        }
        self._old_env = {k: os.environ.get(k) for k in self._env}
        os.environ.update(self._env)
        self._old_path = ud.DASHBOARD_PATH
        self._old_coros_path = coros_data.COROS_DATA_PATH
        ud.DASHBOARD_PATH = self.html_path
        coros_data.COROS_DATA_PATH = coros_path
        self._argv = sys.argv

    def tearDown(self):
        for k, v in self._old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        ud.DASHBOARD_PATH = self._old_path
        coros_data.COROS_DATA_PATH = self._old_coros_path
        sys.argv = self._argv

    def _run_main(self):
        sys.argv = ["update_dashboard.py"]
        rc = ud.main()
        self.assertEqual(rc, 0)
        return self.html_path.read_text(encoding="utf-8")

    def test_flujo_completo(self):
        out = self._run_main()
        self.assertNotEqual(out, new_html())
        self.assertIn("49:12", marked(out, "ENTRENO_PB"))
        self.assertEqual(out.count("<!--AUTO:"), out.count("<!--/AUTO:"))

        # Segunda pasada: mismo resultado (no se desplaza ni se degrada nada)
        out2 = self._run_main()
        self.assertEqual(out, out2)

    def test_dry_run_no_escribe(self):
        antes = self.html_path.read_text(encoding="utf-8")
        sys.argv = ["update_dashboard.py", "--dry-run"]
        self.assertEqual(ud.main(), 0)
        self.assertEqual(self.html_path.read_text(encoding="utf-8"), antes)


if __name__ == "__main__":
    unittest.main(verbosity=2)
