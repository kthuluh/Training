"""Fechas de las carreras, fases del plan y objetivo de maratón."""
import re
import unittest
from datetime import date
from pathlib import Path
from scripts import daily_brief as db
from scripts import meal_plan
from scripts import marathon_goal as mg


class RacePlanTests(unittest.TestCase):
    def test_race_days_and_diet(self):
        for day, name, diet_kind in [(date(2026, 11, 8), "Bombers", "larga"),
                                     (date(2026, 11, 29), "Jean Bouin", "larga"),
                                     (date(2027, 1, 24), "Granollers", "larga"),
                                     (date(2027, 4, 25), "MARATÓN", "maraton")]:
            with self.subTest(day=day):
                plan = db.get_today_plan(day)
                self.assertIn(name, plan['session_desc'])
                self.assertEqual(plan['session_type'], diet_kind)
                html = db.build_email_html(day, plan, {'yesterday': '—', 'week_km': 0}, None)
                self.assertIn(name, html)
                self.assertIn(db.DIET[diet_kind]['kcal'], html)

    def test_extended_plan(self):
        # 33 semanas: 8 de 10K + 12 de 21K + 13 de maratón.
        self.assertEqual(len(db.WEEKS), 33)
        self.assertEqual(db.get_today_plan(date(2027, 1, 10))["week_num"], 18)
        self.assertEqual(db.get_today_plan(date(2027, 1, 17))["week_num"], 19)
        self.assertEqual(db.get_today_plan(date(2027, 1, 24))["week_num"], 20)
        self.assertEqual(db.get_today_plan(date(2027, 4, 19))["week_num"], 33)
        self.assertEqual(db.get_today_plan(date(2027, 4, 25))["week_num"], 33)
        self.assertNotIn("Granollers", db.get_today_plan(date(2027, 1, 10))["session_desc"])
        self.assertIn("Plan completado", db.get_today_plan(date(2027, 5, 20))["session_desc"])

    def test_recuperacion_y_plan_original(self):
        for day in (date(2026, 11, 11), date(2026, 12, 2)):
            self.assertEqual(db.get_today_plan(day)['session_type'], 'descanso')
        self.assertEqual(db.get_today_plan(date(2026, 12, 13))['session_desc'], '11 km')
        self.assertEqual(db.get_today_plan(date(2026, 11, 5))['session_type'], 'facil')

    def test_bloque_maraton_y_fases(self):
        casos = {21: ("Maratón", "Desarrollo maratón"), 25: ("Maratón", "Desarrollo maratón"),
                 26: ("Maratón", "Pico maratón"), 30: ("Maratón", "Pico maratón"),
                 31: ("Maratón", "Afinado maratón"), 33: ("Maratón", "Afinado maratón")}
        lunes = {21: date(2027, 1, 25), 25: date(2027, 2, 22), 26: date(2027, 3, 1),
                 30: date(2027, 3, 29), 31: date(2027, 4, 5), 33: date(2027, 4, 19)}
        for week, (bloque, fase) in casos.items():
            with self.subTest(week=week):
                plan = db.get_today_plan(lunes[week])
                self.assertEqual(plan["week_num"], week)
                self.assertEqual(plan["bloque"], bloque)
                self.assertEqual(plan["fase"], fase)

    def test_semana_de_la_maraton(self):
        # El sábado 24 no hay trote ni calidad; el domingo es la maratón.
        sabado = db.get_today_plan(date(2027, 4, 24))
        self.assertEqual(sabado["session_type"], "descanso")
        self.assertIn("nada de trote", sabado["session_desc"].lower())
        domingo = db.get_today_plan(date(2027, 4, 25))
        self.assertEqual(domingo["session_type"], "maraton")
        self.assertIn("3:30:00", domingo["session_desc"])
        self.assertIn("4:55-5:00", domingo["session_desc"])
        # Las semanas de recuperación usan pauta postmaratón, no de descanso.
        self.assertEqual(db.get_today_plan(date(2027, 4, 27))["session_type"], "postmaraton")
        self.assertEqual(db.get_today_plan(date(2027, 5, 2))["session_type"], "postmaraton")
        self.assertIn("postmaraton", db.DIET)

    def test_maratones_con_mayusculas_y_tildes_en_el_correo(self):
        html = db.build_email_html(date(2027, 4, 25), db.get_today_plan(date(2027, 4, 25)),
                                   {"yesterday": "—", "week_km": 0}, None)
        self.assertIn("HOY es el día", html)
        self.assertIn(db.DIET["maraton"]["kcal"], html)

    def test_menus_ampliados_para_tiradas_largas_largas(self):
        self.assertTrue(meal_plan.big_long_run("30-32 km Z2 (5:25-5:40/km), últimos 6 km a 5:05/km"))
        self.assertTrue(meal_plan.big_long_run("26-28 km Z2"))
        self.assertFalse(meal_plan.big_long_run("22-24 km Z2"))
        self.assertFalse(meal_plan.big_long_run("Maratón — 42,195 km"))
        normal = meal_plan.menus_for(date(2026, 11, 2), "larga")
        ampliado = meal_plan.menus_for(date(2026, 11, 2), "larga", big=True)
        self.assertGreater(ampliado[0]["kcal"], normal[0]["kcal"])
        # Hasta el techo de la pauta "larga" (3.200 kcal) no se pasa.
        self.assertLessEqual(ampliado[0]["kcal"], 3200)


def _km_estimados(sesion):
    """Km aproximados de una descripción del plan (misma regla que /tmp/vol2)."""
    if not sesion:
        return 0.0
    if "h" in sesion and "rodaje" in sesion:      # "1h20 de rodaje con 2x15min…"
        return 14.0
    m = re.search(r"(\d+)\s*[x×]\s*(\d+)\s*km", sesion)   # 2x6 km
    if m:
        return int(m.group(1)) * int(m.group(2)) + 4
    m = re.search(r"(\d+)\s*[x×]\s*(\d+)\s*m", sesion)    # series en metros
    if m:
        return int(m.group(1)) * int(m.group(2)) / 1000 + 4
    m = re.search(r"(\d+)\s*[-–]\s*(\d+)\s*km", sesion)
    if m:
        return (int(m.group(1)) + int(m.group(2))) / 2
    m = re.search(r"(\d+)\s*km", sesion)
    if m:
        return float(m.group(1))
    return 0.0


class ProgresionMaraton(unittest.TestCase):
    """El bloque de maratón sube en escalones, no en saltos."""

    def volumenes(self):
        out = {}
        for i, week in enumerate(db.WEEKS[20:], start=21):
            out[i] = (_km_estimados(week.get("facil")) * 2 + _km_estimados(week.get("calidad"))
                      + _km_estimados(week.get("larga")))
        return out

    def test_sin_picos_frente_a_la_media_movil(self):
        """Ninguna semana puede superar en >20 % el máximo de las 4 anteriores.

        Tras una descarga el salto respecto a la semana previa es grande a
        propósito, pero no debe ser un pico nuevo: se compara con la ventana.
        """
        vol = self.volumenes()
        for week in range(25, 31):          # 25-30: semanas de carga
            previas = [vol[j] for j in range(week - 4, week) if j in vol]
            with self.subTest(week=week, km=vol[week]):
                self.assertLessEqual((vol[week] - max(previas)) / max(previas), 0.20)

    def test_pico_descargas_y_afinado(self):
        vol = self.volumenes()
        self.assertAlmostEqual(max(vol.values()), vol[30], delta=0.1)   # la semana más larga
        self.assertGreaterEqual(vol[30], 60)
        for descarga in (21, 25, 28):
            self.assertLess(vol[descarga], vol[descarga + 1])
        self.assertLess(vol[31], vol[30])
        self.assertLess(vol[32], vol[31])

    def test_una_sola_tirada_de_30_o_mas(self):
        largas = [w.get("larga") or "" for w in db.WEEKS[20:]]
        con_30 = [x for x in largas if re.search(r"\b3\d\s*(?:[-–]\s*\d+)?\s*km", x)]
        self.assertEqual(len(con_30), 1, con_30)


class CoherenciaConDashboard(unittest.TestCase):
    """Los km de la tabla del dashboard y los del plan tienen que cuadrar."""

    def test_totales_semanales_de_la_tabla(self):
        html = (Path(__file__).resolve().parent.parent / "dashboard" /
                "dashboard-kthuluh.html").read_text(encoding="utf-8")
        tabla = html[html.index("Bloque 3 — Preparación maratón"):]
        tabla = tabla[:tabla.index("</table>")]
        filas = re.findall(r'<td class="num">~(\d+) km</td>', tabla)
        self.assertEqual(len(filas), 12, "una fila por semana 21-32")
        plan = ProgresionMaraton().volumenes()
        for i, valor in enumerate(filas, start=21):
            with self.subTest(week=i):
                self.assertAlmostEqual(float(valor), round(plan[i]), delta=3)

    def test_semanas_del_plan_y_de_la_tabla_coinciden(self):
        html = (Path(__file__).resolve().parent.parent / "dashboard" /
                "dashboard-kthuluh.html").read_text(encoding="utf-8")
        tabla = html[html.index("Bloque 3 — Preparación maratón"):]
        tabla = tabla[:tabla.index("</table>")]
        for i, week in enumerate(db.WEEKS[20:32], start=21):
            calidad = week.get("calidad") or ""
            if not calidad:
                continue
            ritmos = set(re.findall(r"\d:\d{2}", calidad))
            with self.subTest(week=i):
                for ritmo in ritmos:
                    self.assertIn(ritmo.replace(":", ":"), tabla.replace("–", "-"),
                                  f"la semana {i} del plan no coincide con la tabla")


class ViabilidadMaraton(unittest.TestCase):
    def test_riegel_y_estados(self):
        # 21K en 1:36:30 (el 1:40 objetivo con margen) → ~3:26: factible.
        self.assertEqual(mg.assess(date(2026, 12, 7), None, 5790)["state"], "factible")
        # 1:40 exacto → ~3:33: justo.
        self.assertEqual(mg.assess(date(2026, 12, 7), None, 6000)["state"], "justo")
        # 1:56 (~3:59) → exigente.
        verdict = mg.assess(date(2026, 12, 7), None, 6960)
        self.assertEqual(verdict["state"], "no_factible")
        self.assertEqual(verdict["label"], "Exigente")
        self.assertIn("3:40-3:45", verdict["detail"])

    def test_prefiere_medio_maraton_y_cae_al_10k(self):
        verdict = mg.assess(date(2026, 12, 7), best_10k_s=2700, best_half_s=6000)
        self.assertEqual(verdict["base"], "21K")
        verdict = mg.assess(date(2026, 12, 7), best_10k_s=2700)
        self.assertEqual(verdict["base"], "10K")
        self.assertEqual(verdict["state"], "justo")

    def test_sin_datos_y_despues_de_la_carrera(self):
        self.assertEqual(mg.assess(date(2026, 12, 7))["state"], "sin_datos")
        self.assertEqual(mg.assess(date(2027, 5, 1), None, 6000)["state"], "pasado")

    def test_aviso_de_tirada_larga_corta(self):
        self.assertTrue(mg.long_run_verdict(31, date(2027, 4, 25), date(2027, 3, 20)))
        self.assertTrue(mg.long_run_verdict(31, date(2027, 4, 25), date(2027, 4, 1)))
        self.assertFalse(mg.long_run_verdict(22, date(2027, 4, 25), date(2027, 4, 1)))
        self.assertIsNone(mg.long_run_verdict(22, date(2027, 4, 25), date(2027, 1, 1)))
        self.assertIsNone(mg.long_run_verdict(None, date(2027, 4, 25), date(2027, 4, 1)))

    def test_ritmo_objetivo(self):
        self.assertEqual(round(mg.target_pace_s()), 299)   # 4:59/km como mucho
        self.assertEqual(mg.fmt_hms(mg.TARGET_S), "3:30:00")


if __name__ == '__main__':
    unittest.main()
