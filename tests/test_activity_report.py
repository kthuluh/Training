"""Informe del día anterior (Strava + Coros) y revisión semanal del lunes.

Son los dos módulos que sostienen la parte "más precisa" del encargo: el
análisis del día anterior con todos los números disponibles y el go/no-go
semanal. Aquí se fija el contrato para que no se degrade sin que salte un test.
"""
import unittest
from datetime import date, timedelta

from scripts import activity_report as ar
from scripts import dashboard_stats as stats
from scripts import training_plan as tp
from scripts import weekly_review as wr
from tests.test_dashboard import raw_activity


def actividad(day, km, minutos, hr=None, laps=None, name="Rodaje"):
    raw = raw_activity(day, km, minutos)
    raw["name"] = name
    if hr is not None:
        raw["average_heartrate"] = hr
        raw["max_heartrate"] = hr + 10
    if laps is not None:
        raw["laps"] = laps
    return stats.normalize([raw])[0]


def vueltas(n, metros, segundos):
    return [{"distance": metros, "moving_time": segundos} for _ in range(n)]


class FormatoDeNumeros(unittest.TestCase):
    def test_ritmo_y_duracion(self):
        self.assertEqual(ar.fmt_pace(300), "5:00/km")
        self.assertEqual(ar.fmt_pace(298.4), "4:58/km")
        self.assertEqual(ar.fmt_pace(None), "—")
        self.assertEqual(ar.fmt_dur(3661), "1:01:01")
        self.assertEqual(ar.fmt_dur(95), "1:35")

    def test_rango_de_ritmo_del_plan(self):
        self.assertEqual(ar._pace_range("8 km Z2 (5:40-6:05/km)"), (340, 365))
        self.assertEqual(ar._pace_range("4:58/km"), (298, 298))
        self.assertIsNone(ar._pace_range("series suaves"))


class InformeStrava(unittest.TestCase):
    def test_detalle_de_una_salida(self):
        a = actividad(date(2026, 12, 13), 12, 68, hr=145,
                      laps=vueltas(12, 1000, 340))
        d = ar.strava_detail(a)
        self.assertAlmostEqual(d["km"], 12, places=1)
        self.assertEqual(ar.fmt_pace(d["pace_moving"]), "5:40/km")
        self.assertEqual(d["avg_hr"], 145)
        self.assertEqual(len(d["laps"]), 12)
        self.assertIsNotNone(d["best_lap"])

    def test_evaluacion_compara_con_el_ritmo_del_plan(self):
        plan = tp.session_for(date(2026, 12, 14))       # lunes: rodaje fácil
        a = actividad(date(2026, 12, 14), 8, 48)
        rep = ar.evaluate(plan, [a], None, day=date(2026, 12, 14))
        self.assertTrue(any("dentro del objetivo" in v for v in rep["verdict"]))
        self.assertTrue(any(k.endswith("distancia") for k, _ in rep["numbers"]))

    def test_ritmo_demasiado_rapido_avisa(self):
        """Un rodaje fácil corrido a ritmo de calidad tiene que salir marcado."""
        plan = tp.session_for(date(2026, 12, 14))
        a = actividad(date(2026, 12, 14), 8, 36)   # 4:30/km
        rep = ar.evaluate(plan, [a], None, day=date(2026, 12, 14))
        self.assertTrue(any("más rápido que el objetivo" in v for v in rep["verdict"]))
        self.assertTrue(any("más rápido" in f for f in rep["flags"]))

    def test_paradas_largas_se_senalan(self):
        a = actividad(date(2026, 12, 14), 10, 50)
        a["elapsed_time"] = a["moving_time"] + 12 * 60
        rep = ar.evaluate(tp.session_for(date(2026, 12, 14)), [a], None, day=date(2026, 12, 14))
        self.assertTrue(any("parado" in f for f in rep["flags"]))

    def test_deriva_cardiaca(self):
        laps = ([{"distance": 1000, "moving_time": 340, "average_heartrate": 140}] * 5
                + [{"distance": 1000, "moving_time": 340, "average_heartrate": 152}] * 5)
        a = actividad(date(2026, 12, 14), 10, 56.7, hr=146, laps=laps)
        rep = ar.evaluate(tp.session_for(date(2026, 12, 14)), [a], None, day=date(2026, 12, 14))
        self.assertTrue(any("Deriva cardiaca" in f for f in rep["flags"]))

    def test_sin_actividades_no_inventa_nada(self):
        rep = ar.evaluate(tp.session_for(date(2026, 12, 14)), [], None, day=date(2026, 12, 14))
        self.assertTrue(rep["verdict"])
        self.assertIn("No hay actividades", rep["verdict"][0])
        self.assertEqual(rep["numbers"], [])

    def test_titular_de_una_linea(self):
        a = actividad(date(2026, 12, 14), 8, 46, hr=140)
        rep = ar.evaluate(tp.session_for(date(2026, 12, 14)), [a], None, day=date(2026, 12, 14))
        titular = ar.headline(rep)
        self.assertIn("Plan:", titular)
        self.assertIn("8.0 km", titular)


class SenalesDeCoros(unittest.TestCase):
    def setUp(self):
        self.coros = {
            "days": [{"date": "2026-12-13", "resting_hr": 54, "hrv": 38, "hrv_base": 45,
                      "sleep_hours": 6.0, "load_ratio": 1.45}],
            "latest": {"resting_hr": 54, "hrv": 38, "hrv_base": 45, "sleep_hours": 6.0,
                       "load_ratio": 1.45},
            "latest_14": {"resting_hr_avg": 47, "hrv_avg": 45},
        }

    def test_datos_del_dia_exacto(self):
        c = ar.coros_detail(self.coros, date(2026, 12, 13))
        self.assertEqual(c["resting_hr"], 54)
        self.assertEqual(c["sleep_hours"], 6.0)

    def test_la_revision_marca_las_senales_en_rojo(self):
        rev = wr.review([], self.coros, date(2026, 12, 14))
        colores = [c for c, _ in rev["signals"]]
        self.assertIn("rojo", colores)
        textos = " ".join(t for _, t in rev["signals"])
        self.assertIn("FC reposo", textos)
        self.assertIn("Ratio de carga", textos)
        self.assertTrue(any("Z2 suave" in a for a in rev["actions"]))


class RevisionSemanal(unittest.TestCase):
    def _semana(self, monday, dias=4, km=8):
        return stats.normalize([
            raw_activity(monday + timedelta(days=d), km, km * 6) for d in (0, 2, 3, 6)
        ])

    def test_en_plan(self):
        today = date(2026, 12, 14)
        acts = []
        for m in stats.recent_mondays(today, 4):
            acts += self._semana(m)
        rev = wr.review(acts, None, today)
        self.assertIn(rev["status"], ("en plan", "flojo", "exceso"))
        self.assertIsNotNone(rev["score"])
        self.assertTrue(rev["actions"])

    def test_sin_datos_no_acusa_de_abandonar(self):
        rev = wr.review(None, None, date(2026, 12, 14))
        self.assertEqual(rev["status"], "sin datos")
        self.assertIn("no se puede evaluar", " ".join(rev["actions"]))

    def test_volumen_excesivo_recorta(self):
        today = date(2026, 12, 14)
        acts = []
        for m in stats.recent_mondays(today, 4):
            for d in (0, 1, 2, 3, 4, 5, 6):
                acts.append(raw_activity(m + timedelta(days=d), 20, 120))
        rev = wr.review(stats.normalize(acts), None, today)
        self.assertEqual(rev["status"], "exceso")
        self.assertIn("Recorta", " ".join(rev["actions"]))

    def test_nunca_sube_mas_de_un_diez_por_ciento(self):
        today = date(2026, 12, 14)
        acts = []
        for m in stats.recent_mondays(today, 4):
            acts += self._semana(m, km=4)
        rev = wr.review(acts, None, today)
        for accion in rev["actions"]:
            if "Tope prudente" in accion:
                tope = int(accion.split("~")[1].split(" km")[0])
                # 4 dias x 4 km = 16 km/semana; +10 % = 17,6 → 17
                self.assertLessEqual(tope, 18)

    def test_fuerza_por_debajo_del_plan_se_senala(self):
        today = date(2026, 12, 14)
        acts = []
        for m in stats.recent_mondays(today, 4):
            acts += self._semana(m)
        rev = wr.review(acts, None, today)
        self.assertIn("Fuerza", " ".join(rev["actions"]))
        self.assertEqual(rev["strength_mean"], 0.0)


class PlanDetallado(unittest.TestCase):
    """El calendario día a día tiene que ser completo y coherente."""

    def test_cada_sesion_tiene_lo_necesario(self):
        for week in tp.WEEKS:
            for dia, sesion in week["sessions"].items():
                with self.subTest(week=week["week_num"], dia=dia):
                    self.assertIn(sesion["kind"],
                                  ("facil", "calidad", "larga", "descanso", "fuerza", "carrera"))
                    for campo in ("title", "summary", "warmup", "main", "cooldown", "fuel", "checks"):
                        self.assertTrue(sesion.get(campo), f"falta {campo}")
                    self.assertIsInstance(sesion["main"], list)

    def test_las_semanas_cubren_14_a_33(self):
        numeros = [w["week_num"] for w in tp.WEEKS]
        self.assertEqual(numeros, list(range(14, 34)))

    def test_fuerza_dos_veces_y_con_programa(self):
        for week in tp.WEEKS:
            fuerzas = [s for s in week["sessions"].values() if s["kind"] == "fuerza"]
            self.assertEqual(len(fuerzas), 2)
            for sesion in fuerzas:
                programa = sesion["strength"]
                self.assertTrue(programa["calentamiento"])
                self.assertTrue(programa["estiramiento"])
                for nombre, series, descanso, pista in programa["bloques"]:
                    self.assertTrue(nombre and series and descanso and pista)

    def test_los_ritmos_del_plan_son_los_del_objetivo(self):
        """4:58/km es el ritmo de la maratón de 3:30 y aparece en las sesiones específicas."""
        # 42,195 km a 4:58/km = 3:29:34, es decir el objetivo de 3:30.
        self.assertAlmostEqual(42.195 * (4 * 60 + 58) / 3600, 3.49, delta=0.02)
        sumarios = " ".join(w["sessions"][6]["summary"] for w in tp.WEEKS)
        self.assertIn("4:58", sumarios)

    def test_semana_de_carrera(self):
        """El domingo es la maratón, el sábado descanso absoluto y la calidad es mínima."""
        semana33 = [w for w in tp.WEEKS if w["week_num"] == 33][0]
        self.assertEqual(semana33["sessions"][6]["kind"], "carrera")
        self.assertEqual(semana33["sessions"][5]["kind"], "descanso")
        self.assertIn("nada de trote", semana33["sessions"][5]["summary"].lower())
        self.assertLessEqual(semana33["sessions"][2]["total_km"], 10)   # calidad corta de afinado


if __name__ == "__main__":
    unittest.main()
