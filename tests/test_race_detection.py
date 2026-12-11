"""Detección de carreras: por nombre, sin límite de año y con memoria en el HTML.

La regla es que el Historial se actualice solo: cualquier cursa nueva que
aparezca en Strava entra sin tocar el código, y lo ya detectado no se pierde si
un día Strava devuelve menos historial.
"""
import unittest
from datetime import date, timedelta

from scripts import dashboard_stats as stats
from scripts import update_dashboard as ud
from tests.test_dashboard import raw_activity, new_html, marked, clean_html


class TestRacesByName(unittest.TestCase):
    def test_detecta_por_nombre_y_respeta_tipos(self):
        today = date(2026, 11, 4)
        raw = [
            raw_activity(date(2026, 10, 31), 10.1, 48, name='El Tast de la Mitja'),
            raw_activity(date(2026, 10, 30), 10, 50, name='CURSA Bombers'),
            raw_activity(date(2026, 10, 29), 10, 50, name='Cursa Diagonal', workout_type=1),
            raw_activity(date(2026, 10, 28), 10, 50, name='cursa popular'),
            raw_activity(date(2026, 10, 27), 10, 50, name='Rodaje tranquilo'),
            raw_activity(date(2026, 10, 26), 10, 50, type_='Ride', name='Cursa bici'),
            raw_activity(date(2026, 11, 5), 10, 50, name='Cursa futura'),
            raw_activity(date(2026, 10, 25), 0, 50, name='Cursa sin distancia'),
        ]
        acts = stats.normalize(raw)
        html, _ = ud.apply_historial(clean_html(), acts, None, today, [])
        races = marked(html, 'RACES')
        self.assertIn('El Tast de la Mitja (identificada por nombre)', races)
        self.assertIn('CURSA Bombers (identificada por nombre)', races)
        self.assertIn('cursa popular (identificada por nombre)', races)
        self.assertEqual(races.count('Cursa Diagonal'), 1)
        self.assertNotIn('Cursa Diagonal (identificada por nombre)', races)
        for name in ('Rodaje tranquilo', 'Cursa bici', 'Cursa futura', 'Cursa sin distancia'):
            self.assertNotIn(name, races)
        # Orden: de la más reciente a la más antigua.
        self.assertLess(races.index('El Tast'), races.index('CURSA Bombers'))

    def test_nombres_habituales_de_carrera_popular(self):
        """Sin la palabra «cursa»: media maratón, maratón, 10K, trail, cross…"""
        nombres = [
            'Mitja de Granollers', 'Jean Bouin', 'Marato Sevilla 2026',
            '10K Diagonal', '10 k de la Merce', 'Trail de Collserola',
            'Cross de Sants', 'Carrera de la Dona', 'Media Maratón de BCN',
        ]
        raw = [raw_activity(date(2026, 1, 10) + timedelta(days=i), 10, 50, name=n)
               for i, n in enumerate(nombres)]
        acts = stats.normalize(raw)
        detectadas = {r['name'].replace(' (identificada por nombre)', '')
                      for r in stats.races(acts)}
        self.assertEqual(detectadas, set(nombres))

    def test_no_inventa_carreras_en_rodajes(self):
        nombres = ['Rodaje suave', 'Trote 8 km', 'Series 4x1000', 'Tirada larga 20 km',
                   'Recuperación', 'Caminata por el parque', 'Media hora de bici']
        raw = [raw_activity(date(2026, 3, 1) + timedelta(days=i), 10, 50, name=n)
               for i, n in enumerate(nombres)]
        acts = stats.normalize(raw)
        self.assertEqual(stats.races(acts), [])

    def test_nombres_automaticos_de_strava_no_son_carreras(self):
        """«Carrera de mañana/tarde/noche» es como Strava llama a un rodaje."""
        nombres = ['Carrera de mañana', 'Carrera de tarde', 'Carrera de noche',
                   'Carrera de la mañana', 'Morning Run', 'Evening Run', 'Run',
                   '10K Z2', '10K Z2 progresivo', 'Mitja de Granollers simulada',
                   'Trail en rodaje suave']
        for nombre in nombres:
            with self.subTest(nombre=nombre):
                self.assertIsNone(stats.as_race_name(nombre))
                self.assertFalse(stats.looks_like_race(
                    {'is_run': True, 'km': 10.0, 'name': nombre}))

    def test_los_nombres_reales_de_carrera_si_pasan(self):
        for nombre in ['Carrera de la Dona', 'Cursa Bombers', 'El Tast de la Mitja',
                       'Mitja de Granollers', 'Marató de Barcelona', 'Jean Bouin',
                       '10 k de la Merce', 'Trail de Collserola', 'Carrera popular']:
            with self.subTest(nombre=nombre):
                self.assertEqual(stats.as_race_name(nombre), nombre)

    def test_ventana_de_12_meses_no_el_ano_natural(self):
        """Una cursa de diciembre no desaparece del Historial el 1 de enero."""
        raw = [raw_activity(date(2025, 12, 31), 10, 50, name='Cursa de Sant Silvestre')]
        acts = stats.normalize(raw)
        self.assertEqual([r['date'] for r in stats.races(acts)], [date(2025, 12, 31)])
        html, _ = ud.apply_historial(clean_html(), acts, None, date(2026, 1, 12), [])
        self.assertIn('Cursa de Sant Silvestre', marked(html, 'RACES'))
        # Pasados 12 meses, se cae de la ventana (sigue en la memoria del HTML).
        html, _ = ud.apply_historial(clean_html(), acts, None, date(2027, 1, 12), [])
        self.assertNotIn('Cursa de Sant Silvestre', marked(html, 'RACES'))

    def test_actividad_con_nombre_peligroso_se_escapa(self):
        raw = [raw_activity(date(2026, 11, 1), 10, 50, name='Cursa <script>alert(1)</script>')]
        html, _ = ud.apply_historial(clean_html(), stats.normalize(raw), None, date(2026, 11, 4), [])
        races = marked(html, 'RACES')
        self.assertIn('Cursa &lt;script&gt;', races)
        self.assertNotIn('<script>', races)


class TestMemoriaDeCarreras(unittest.TestCase):
    def test_detecta_una_carrera_nueva_y_la_guarda(self):
        today = date(2026, 12, 7)
        previa = [
            raw_activity(date(2026, 11, 8), 10.1, 48, name='Cursa Bombers'),
        ]
        html, _ = ud.apply_historial(clean_html(), stats.normalize(previa), None, today, [])
        html = ud.apply_race_log(html, ud.merge_races(stats.races(stats.normalize(previa)),
                                                      ud.parse_race_log(html), today), today, [])
        self.assertEqual(len(ud.parse_race_log(html)), 1)

        # Un día después Strava ya trae la carrera del domingo.
        nuevo = previa + [raw_activity(date(2026, 12, 6), 21.1, 105, name='Mitja de Mataró')]
        acts = stats.normalize(nuevo)
        guardadas = ud.parse_race_log(html)
        fusion = ud.merge_races(stats.races(acts), guardadas, today)
        nuevas = ud.new_races(fusion, guardadas, today)
        self.assertEqual([r['name'] for r in nuevas], ['Mitja de Mataró (identificada por nombre)'])

        notes = []
        html, _ = ud.apply_historial(html, acts, None, today, notes)
        html = ud.apply_race_log(html, fusion, today, notes)
        self.assertIn('carrera nueva detectada', " ".join(notes))
        races = marked(html, 'RACES')
        self.assertIn('Mitja de Mataró', races)
        self.assertIn('Cursa Bombers', races)

    def test_no_duplica_la_misma_carrera(self):
        today = date(2026, 12, 7)
        detectada = [{'date': date(2026, 12, 6), 'name': 'Cursa de Nadal', 'km': 10.0, 'time_s': 3000}]
        guardada = [{'date': date(2026, 12, 6), 'name': 'Cursa de Nadal', 'km': 10.1, 'time_s': 3000}]
        fusion = ud.merge_races(detectada, guardada, today)
        self.assertEqual(len(fusion), 1)
        self.assertFalse(fusion[0].get('kept'))

    def test_una_carrera_guardada_sobrevive_si_strava_no_la_trae(self):
        today = date(2026, 12, 7)
        guardada = [{'date': date(2026, 5, 31), 'name': 'Marxa d’Arenys', 'km': 10.0, 'time_s': 3300}]
        fusion = ud.merge_races([], guardada, today)
        self.assertEqual([r['name'] for r in fusion], ['Marxa d’Arenys'])
        self.assertTrue(fusion[0]['kept'])

    def test_se_descartan_las_muy_antiguas_y_las_futuras(self):
        today = date(2026, 12, 7)
        guardada = [
            {'date': today - timedelta(days=500), 'name': 'Vieja', 'km': 10.0, 'time_s': None},
            {'date': today + timedelta(days=3), 'name': 'Futura', 'km': 10.0, 'time_s': None},
            {'date': date(2026, 2, 15), 'name': 'Marato Sevilla', 'km': 42.2, 'time_s': 12000},
        ]
        fusion = ud.merge_races([], guardada, today)
        self.assertEqual([r['name'] for r in fusion], ['Marato Sevilla'])

    def test_el_html_guarda_y_relee_la_lista(self):
        races = [{'date': date(2026, 12, 6), 'name': "Cursa d'Osona", 'km': 10.0, 'time_s': 3000}]
        notes = []
        html = ud.apply_race_log(clean_html(), races, date(2026, 12, 7), notes)
        leidas = ud.parse_race_log(html)
        self.assertEqual(leidas, races)
        self.assertIn('carreras guardadas: 1', notes)
        # El JSON va en un <script type="application/json">: nada de HTML vivo.
        self.assertIn('<script type="application/json"', html)
        self.assertNotIn('<script>alert', html)


if __name__ == '__main__':
    unittest.main()
