"""Fechas de las carreras, fases del plan y objetivo de maratón."""
import re
import unittest
from datetime import date
from pathlib import Path
from scripts import daily_brief as db
from scripts import meal_plan
from scripts import marathon_goal as mg
from scripts import training_plan as tp
from scripts import dashboard_stats as stats


class RacePlanTests(unittest.TestCase):
    def test_race_days_and_diet(self):
        for day, name, diet_kind in [(date(2026, 11, 8), "Bombers", "larga"),
                                     (date(2026, 11, 29), "Jean Bouin", "larga"),
                                     (date(2027, 1, 24), "Granollers", "larga"),
                                     (date(2027, 4, 25), "Maratón de Madrid", "maraton")]:
            with self.subTest(day=day):
                plan = db.get_today_plan(day)
                self.assertIn(name, plan['session_desc'])
                self.assertEqual(plan['session_type'], diet_kind)
                html = db.build_email_html(day, plan, {'yesterday': '—', 'week_km': 0}, None)
                self.assertIn(name, html)
                # La sesión del día lleva su calentamiento y su bloque principal.
                self.assertIn(plan["session"]["warmup"], html)
                self.assertIn(plan["session"]["title"], html)

    def test_extended_plan(self):
        # 33 semanas: 1-13 resumidas (ya realizadas) y 14-33 día a día.
        self.assertEqual(len(db.WEEKS_HISTORICO) + len(db.WEEKS), tp.PLAN_WEEKS)
        self.assertEqual(len(db._all_weeks()), tp.PLAN_WEEKS)
        self.assertEqual(db.get_today_plan(date(2027, 1, 10))["week_num"], 18)
        self.assertEqual(db.get_today_plan(date(2027, 1, 17))["week_num"], 19)
        self.assertEqual(db.get_today_plan(date(2027, 1, 24))["week_num"], 20)
        self.assertEqual(db.get_today_plan(date(2027, 4, 19))["week_num"], 33)
        self.assertEqual(db.get_today_plan(date(2027, 4, 25))["week_num"], 33)
        self.assertNotIn("Granollers", db.get_today_plan(date(2027, 1, 10))["session_desc"])
        self.assertIn("Plan completado", db.get_today_plan(date(2027, 5, 20))["session_desc"])

    def test_recuperacion_y_detalle(self):
        # Los días posteriores a las carreras son de descanso.
        for day in (date(2026, 11, 11), date(2026, 12, 2)):
            self.assertEqual(db.get_today_plan(day)['session_type'], 'descanso')
        # Desde la semana 14 el plan es día a día: la tirada del 13 dic es 12 km.
        self.assertIn('12 km', db.get_today_plan(date(2026, 12, 13))['session_desc'])
        # Y el detalle completo existe (no solo el titular).
        sesion = db.get_today_plan(date(2026, 12, 13))['session']
        self.assertTrue(sesion['warmup'])
        self.assertTrue(sesion['main'])
        self.assertTrue(sesion['checks'])

    def test_bloque_maraton_y_fases(self):
        casos = {21: ("Maratón", "Maratón (recuperación)"), 25: ("Maratón", "Maratón (descarga)"),
                 26: ("Maratón", "Maratón (pico)"), 30: ("Maratón", "Maratón (pico)"),
                 31: ("Maratón", "Maratón (afinado)"), 33: ("Maratón", "Maratón (carrera)")}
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
        self.assertEqual(len(sabado["session"]["main"]), 1)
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
        self.assertIn("Maratón de Madrid", html)
        self.assertIn("42,195", html)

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
        return {w["week_num"]: tp.total_km_week(w) for w in tp.WEEKS}

    @staticmethod
    def mid(rango):
        return sum(rango) / 2

    def test_sin_picos_frente_a_la_media_movil(self):
        """Ninguna semana de carga supera en >20 % el máximo de las 4 anteriores.

        Las descargas suben el salto respecto a la semana previa a propósito,
        por eso se compara con la ventana, no con la semana anterior.
        """
        vol = {n: self.mid(r) for n, r in self.volumenes().items()}
        for week in range(24, 33):
            if tp.WEEKS[week - tp.FIRST_WEEK]["fase"].startswith("Maratón (descarga"):
                continue          # las descargas no son picos, son respiro
            previas = [vol[j] for j in range(week - 4, week) if j in vol]
            with self.subTest(week=week, km=round(vol[week], 1)):
                self.assertLessEqual((vol[week] - max(previas)) / max(previas), 0.20)

    def test_pico_descargas_y_afinado(self):
        """Una sola semana pico (la 30), descargas antes y afinado al final."""
        vol = {n: self.mid(r) for n, r in self.volumenes().items()}
        pico = max(vol, key=vol.get)
        self.assertEqual(pico, 30, vol)
        self.assertGreaterEqual(vol[30], 60)
        # Descargas: menos km que la semana anterior y que la siguiente.
        for descarga in (17, 25, 28):
            with self.subTest(week=descarga):
                self.assertLess(vol[descarga], vol[descarga - 1])
                self.assertLess(vol[descarga], vol[descarga + 1])
        # Afinado: de la 30 a la 32 baja cada semana.
        self.assertLess(vol[31], vol[30])
        self.assertLess(vol[32], vol[31])
        self.assertLess(vol[32], 32)

    def test_una_sola_tirada_de_30_o_mas(self):
        largas = [w["sessions"][6]["summary"] for w in tp.WEEKS]
        con_30 = [x for x in largas if re.search(r"\b3\d\s*(?:[-–]\s*\d+)?\s*km", x)]
        self.assertEqual(len(con_30), 1, con_30)
        self.assertIn("30-32 km", con_30[0])

    def test_dos_fuerzas_por_semana(self):
        """La fuerza es parte del plan: martes y viernes, no un extra opcional."""
        for week in tp.WEEKS:
            with self.subTest(week=week["week_num"]):
                kinds = [s["kind"] for s in week["sessions"].values()]
                self.assertEqual(kinds.count("fuerza"), 2)
                self.assertEqual(week["sessions"][1]["kind"], "fuerza")   # martes
                self.assertEqual(week["sessions"][4]["kind"], "fuerza")   # viernes
                for dia in (1, 4):
                    sesion = week["sessions"][dia]
                    self.assertTrue(sesion["strength"]["bloques"])
                    self.assertGreaterEqual(sesion["strength"]["duracion_min"], 20)

    def test_cuatro_carreras_por_semana(self):
        for week in tp.WEEKS:
            if week["week_num"] == 33:      # semana de la maratón
                continue
            carreras = [s for s in week["sessions"].values()
                        if s["kind"] in ("facil", "calidad", "larga", "carrera")]
            with self.subTest(week=week["week_num"]):
                self.assertLessEqual(len(carreras), 4)
                # Semanas de recuperación (tras una carrera) llevan 3; el resto, 4.
                self.assertGreaterEqual(len(carreras), 3)


class CoherenciaConDashboard(unittest.TestCase):
    """Los km de la tabla del dashboard y los del plan tienen que cuadrar."""

    def _tabla(self, titulo):
        html = (Path(__file__).resolve().parent.parent / "dashboard" /
                "dashboard-kthuluh.html").read_text(encoding="utf-8")
        tabla = html[html.index(titulo):]
        return tabla[:tabla.index("</table>")]

    def test_totales_semanales_de_la_tabla(self):
        tabla = self._tabla("Bloque 3 — Preparación maratón")
        filas = re.findall(r'<td class="num">~(\d+) km</td>', tabla)
        # Hasta la última semana del plan, la de la maratón (33) incluida:
        # acabar en la 32 dejaba la tabla una semana antes de la carrera.
        self.assertEqual(len(filas), tp.PLAN_WEEKS - 21 + 1, "una fila por semana 21-33")
        for i, valor in enumerate(filas, start=21):
            week = tp.WEEKS[i - tp.FIRST_WEEK]
            esperado = sum(tp.total_km_week(week)) / 2
            with self.subTest(week=i):
                self.assertAlmostEqual(float(valor), esperado, delta=1.0)

    def test_la_tabla_del_bloque_3_llega_a_la_semana_de_la_maraton(self):
        """El bloque 3 termina el 25 abr, no el 18: la 33 es la maratón."""
        tabla = self._tabla("Bloque 3 — Preparación maratón")
        self.assertIn(f"{tp.PLAN_WEEKS} · 19 abr", tabla)
        self.assertIn("Maratón de Madrid", tabla)
        lunes = {int(n) for n in re.findall(r"<td>(\d+) · \d+ \w+</td>", tabla)}
        self.assertEqual(min(lunes), 21)
        self.assertEqual(max(lunes), tp.PLAN_WEEKS)
        # Y las semanas son consecutivas: ni saltos ni huecos.
        self.assertEqual(sorted(lunes), list(range(21, tp.PLAN_WEEKS + 1)))

    def test_tabla_del_bloque_2(self):
        tabla = self._tabla("Bloque 2 — Preparación 21K")
        # Las filas de las semanas 14-20 se generan desde el plan; las de 9-13
        # son histórico y no llevan total numérico.
        filas = re.findall(r'<td class="num">~(\d+) km</td>', tabla)
        # La semana 20 es la Mitja y sí lleva su total aproximado (~16 km).
        self.assertEqual(len(filas), 7, "una fila por semana 14-20")
        for i, valor in enumerate(filas, start=14):
            week = tp.WEEKS[i - tp.FIRST_WEEK]
            esperado = sum(tp.total_km_week(week)) / 2
            with self.subTest(week=i):
                self.assertAlmostEqual(float(valor), esperado, delta=1.0)

    def test_bloques_2_y_3_comparten_columnas(self):
        """Bloque 2 y bloque 3 se leen igual: mismas columnas y mismas celdas."""
        from scripts import update_dashboard as ud
        for titulo in ("Bloque 2 — Preparación 21K", "Bloque 3 — Preparación maratón"):
            tabla = self._tabla(titulo)
            cabecera = re.findall(r'<th>(.*?)</th>', tabla)
            with self.subTest(tabla=titulo):
                self.assertEqual(cabecera, list(ud.CABECERAS_PLAN))
                celdas = [len(re.findall(r'<t[dh][ >]', fila))
                          for fila in re.findall(r'<tr>(.*?)</tr>', tabla, re.S)]
                self.assertEqual(set(celdas), {len(ud.CABECERAS_PLAN)},
                                 f"{titulo}: hay filas con más o menos columnas que la cabecera")

    def test_semanas_del_plan_y_de_la_tabla_coinciden(self):
        tabla = self._tabla("Bloque 3 — Preparación maratón")
        for week in tp.WEEKS[7:]:
            calidad = week["sessions"][2].get("summary") or ""
            if not calidad or week["sessions"][2]["kind"] != "calidad":
                continue          # sin sesión de calidad no hay ritmo que cuadrar
            ritmos = set(re.findall(r"\d:\d{2}", calidad))
            with self.subTest(week=week["week_num"]):
                for ritmo in ritmos:
                    self.assertIn(ritmo, tabla.replace("–", "-"),
                                  f"la semana {week['week_num']} del plan no coincide con la tabla")

    def test_tablas_se_generan_desde_el_plan(self):
        """`apply_plan_tables` rellena los marcadores con lo que dice el plan."""
        import sys
        sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
        from tests.test_dashboard import new_html, marked
        from scripts import update_dashboard as ud
        html = new_html()
        html = html.replace("<!--AUTO:PLAN_B3-->", "<!--AUTO:PLAN_B3-->")
        notes = []
        out = ud.apply_plan_tables(html, date(2026, 12, 14), notes)
        self.assertIn("~62 km", marked(out, "PLAN_B3"))
        self.assertIn("~33 km", marked(out, "PLAN_B2"))
        # La cabecera se regenera con las filas: no puede quedarse con menos
        # columnas (era el bug del bloque 2).
        for marker in ("PLAN_B2_HEAD", "PLAN_B3_HEAD"):
            cabecera = marked(out, marker)
            self.assertEqual(re.findall(r"<th>(.*?)</th>", cabecera), list(ud.CABECERAS_PLAN))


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
