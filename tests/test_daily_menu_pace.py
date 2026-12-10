"""Menús y evaluación de ritmos con datos simulados, nunca con credenciales."""
import copy
import unittest
from datetime import date, timedelta
from unittest import mock
from scripts import meal_plan
from scripts import daily_brief as db
from scripts import dashboard_stats as stats
from scripts import update_dashboard as ud
from scripts.daily_brief import RACES
from tests.test_dashboard import new_html, raw_activity, marked


class DailyMenus(unittest.TestCase):
    def test_three_options_per_day_within_ranges(self):
        """Tres menús completos al día y cifras dentro de lo previsto por tipo."""
        bounds = {'descanso': (2250, 2600, 280, 400), 'facil': (2500, 2850, 320, 440),
                  'fuerza': (2450, 2800, 310, 430), 'calidad': (2750, 3100, 370, 470),
                  'larga': (2800, 3150, 380, 490)}
        for i in range(14):
            today = date(2026, 11, 2) + timedelta(days=i)
            for kind, (cmin, cmax, carbmin, carbmax) in bounds.items():
                menus = meal_plan.menus_for(today, kind)
                self.assertEqual(len(menus), 3)
                self.assertEqual(len({m['label'] for m in menus}), 3)
                for menu in menus:
                    with self.subTest(day=today, kind=kind, label=menu['label']):
                        self.assertEqual(len(menu['meals']), 5)
                        self.assertTrue(cmin <= menu['kcal'] <= cmax, menu['kcal'])
                        self.assertTrue(carbmin <= menu['carbs'] <= carbmax, menu['carbs'])
                        self.assertTrue(100 <= menu['protein'] <= 190)
                        self.assertTrue(50 <= menu['fat'] <= 80)

    def test_calories_rise_with_load(self):
        """Un día de calidad come más que uno de descanso, y la tirada larga más que un rodaje."""
        d = date(2026, 11, 3)
        kcal = {k: meal_plan.menus_for(d, k)[0]['kcal']
                for k in ('descanso', 'facil', 'calidad', 'larga')}
        self.assertLess(kcal['descanso'], kcal['facil'])
        self.assertLess(kcal['facil'], kcal['calidad'])
        self.assertLessEqual(kcal['calidad'], kcal['larga'])

    def test_big_long_run_adds_carbs(self):
        normal = meal_plan.menus_for(date(2026, 11, 2), 'larga')
        big = meal_plan.menus_for(date(2026, 11, 2), 'larga', big=True)
        self.assertGreater(big[0]['carbs'], normal[0]['carbs'])
        self.assertGreater(big[0]['kcal'], normal[0]['kcal'])

    def test_varies_by_day_without_mutating_templates(self):
        base = copy.deepcopy(meal_plan.BASE)
        first = meal_plan.menus_for(date(2026, 11, 2), 'facil')
        later = meal_plan.menus_for(date(2026, 11, 3), 'facil')  # distinto día, distinto orden
        self.assertNotEqual(first, later)
        self.assertEqual(meal_plan.BASE, base)

    def test_weekend_is_free_except_race_or_eve(self):
        """Sábado y domingo no hay menú; la víspera y el día de carrera sí."""
        # Fin de semana sin carrera alrededor: 21-22 nov.
        self.assertEqual(meal_plan.plan_for_day(date(2026, 11, 21), 'descanso')['kind'], 'libre')
        self.assertEqual(meal_plan.plan_for_day(date(2026, 11, 22), 'larga')['kind'], 'libre')
        # Entre semana no hay día libre.
        self.assertNotEqual(meal_plan.plan_for_day(date(2026, 11, 23), 'facil')['kind'], 'libre')
        # Víspera y día de carrera: menú (y con la pauta de carga).
        self.assertNotEqual(meal_plan.plan_for_day(date(2027, 4, 24), 'descanso', race_dates=RACES)['kind'], 'libre')
        self.assertNotEqual(meal_plan.plan_for_day(date(2027, 4, 25), 'maraton', race_dates=RACES)['kind'], 'libre')
        # La maratón es domingo y aun así tiene su menú completo de 3 opciones.
        self.assertEqual(len(meal_plan.plan_for_day(date(2027, 4, 25), 'maraton', race_dates=RACES)['menus']), 3)

    def test_dashboard_three_menus_and_no_apple_recommendation(self):
        today = date(2026, 11, 4)
        html = ud.apply_dieta(new_html(), [], None, today, [])
        menu = marked(html, 'DIETA_MENU')
        self.assertIn('Mañana', menu)
        self.assertIn(((today + timedelta(days=1)).strftime('%d/%m')), menu)
        self.assertIn('Opción 1', menu)
        self.assertIn('Opción 2', menu)
        self.assertIn('Opción 3', menu)
        self.assertIn('alergias', menu)
        self.assertNotIn('Apple Salud', str(ud.build_recos([], {}, today)))
        self.assertNotIn('Apple Salud', marked(new_html(), 'RECOS'))

    def test_dashboard_free_weekend_text(self):
        friday = date(2026, 11, 20)   # sábado 21: fin de semana sin carrera
        html = ud.apply_dieta(new_html(), [], None, friday, [])
        menu = marked(html, 'DIETA_MENU')
        self.assertIn('libre', menu.lower())
        self.assertIn((friday + timedelta(days=1)).strftime('%d/%m'), menu)
        self.assertNotIn('Opción 1', menu)
        self.assertIn('pautas', menu.lower())


class PaceAnalysis(unittest.TestCase):
    def test_rodaje_pace_and_hr(self):
        yesterday = date(2026, 9, 7)
        acts = stats.normalize([raw_activity(yesterday, 8, 48, hr=138)])
        result = db.assess_adherence(yesterday + timedelta(days=1), acts)
        self.assertIn('6:00/km', result['analysis'])
        self.assertIn('dentro del rango', result['analysis'])
        self.assertIn('138 ppm', result['analysis'])
        self.assertIn('no indica el tiempo real', result['analysis'])

    def test_intervals_do_not_use_average_for_repetitions(self):
        previous = {'session_type': 'calidad', 'session_desc': '6x800m @4:20-4:25/km'}
        running = [{'name': 'Series', 'km': 8, 'moving_time': 2800, 'laps': None}]
        self.assertIn('Sin vueltas', db.analyse_training(previous, running))
        laps = [{'distance': 800, 'moving_time': 209}] * 5 + [{'distance': 800, 'moving_time': 230}]
        running[0]['laps'] = laps
        result = db.analyse_training(previous, running)
        self.assertIn('6 de 6', result)
        self.assertIn('5 de 6', result)
        self.assertIn('no corresponder', result)

    def test_larga_partial_segments_not_claimed_consecutive(self):
        previous = {'session_type': 'larga', 'session_desc': '17-19 km, con 10-12 km a 4:44-4:48/km'}
        running = [{'name': 'Larga', 'km': 17, 'moving_time': 5200,
                    'laps': [{'distance': 1000, 'moving_time': 285}] * 3}]
        result = db.analyse_training(previous, running)
        self.assertIn('3.0 km', result)
        self.assertIn('No se comprueba si son consecutivas', result)

    def test_laps_fetch_failure_does_not_block_yesterday(self):
        today = date(2026, 9, 10)  # ayer calidad
        raw = [raw_activity(today - timedelta(days=1), 8, 48)]
        raw[0]['id'] = 123
        with mock.patch.object(db.requests, 'get', side_effect=db.requests.ConnectionError):
            db.enrich_yesterday_laps(raw, 'secret', today)
        self.assertNotIn('laps', raw[0])
        result = db.assess_adherence(today, stats.normalize(raw))
        self.assertIn('Sin vueltas', result['analysis'])

    def test_mail_and_dashboard_same_analysis(self):
        today = date(2026, 9, 8)
        acts = stats.normalize([raw_activity(today - timedelta(days=1), 8, 48, hr=135)])
        result = db.assess_adherence(today, acts)
        html = ud.apply_adherence(new_html(), acts, today, [])
        email = db.build_email_html(today, db.get_today_plan(today),
                                    {'yesterday': 'entreno', 'week_km': 8, 'activities': acts}, None)
        for bloque in (marked(html, 'ADHERENCE'), email):
            self.assertIn(result['analysis'], bloque)
            self.assertIn(result['advice'], bloque)


class StravaLapsIntegration(unittest.TestCase):
    def test_fetch_laps_for_yesterday_only_and_normalize(self):
        today = date(2026, 9, 10)
        old = raw_activity(today - timedelta(days=2), 5, 30)
        old['id'] = 123
        quality = raw_activity(today - timedelta(days=1), 8, 42)
        quality['id'] = 456
        values = [old, quality]
        response = mock.Mock()
        response.json.return_value = [{'distance': 800, 'moving_time': 210}] * 6
        with mock.patch.object(db.requests, 'get', return_value=response) as get:
            db.enrich_yesterday_laps(values, 'token', today)
        get.assert_called_once()
        self.assertIn('/456/laps', get.call_args.args[0])
        self.assertNotIn('laps', old)
        acts = stats.normalize(values)
        result = db.assess_adherence(today, acts)
        self.assertIn('6 de 6', result['analysis'])
        self.assertIn('6 de 6 vueltas compatibles', result['analysis'])

    def test_missing_hr_and_laps_are_not_interpreted_as_success(self):
        previous = {'session_type': 'facil', 'session_desc': '8 km Z2'}
        result = db.analyse_training(previous, [{'name': 'Run', 'km': 8, 'moving_time': 2880, 'avg_hr': None}])
        self.assertIn('Sin FC registrada', result)
        previous = {'session_type': 'calidad', 'session_desc': '6x800m @4:20-4:25/km'}
        result = db.analyse_training(previous, [{'name': 'Run', 'km': 8, 'moving_time': 2880, 'laps': []}])
        self.assertIn('Sin vueltas', result)
        self.assertNotIn('cumplida', result)

    def test_daily_menus_refresh_for_each_date(self):
        """El menú del dashboard es siempre el de mañana y cambia con el día."""
        d1, d2 = date(2026, 11, 4), date(2026, 11, 5)
        manana1 = (d1 + timedelta(days=1)).strftime('%d/%m')
        manana2 = (d2 + timedelta(days=1)).strftime('%d/%m')
        html = ud.apply_dieta(new_html(), [], None, d1, [])
        self.assertIn(manana1, marked(html, 'DIETA_MENU'))
        html = ud.apply_dieta(html, [], None, d2, [])
        self.assertIn(manana2, marked(html, 'DIETA_MENU'))
        self.assertNotIn(manana1, marked(html, 'DIETA_MENU'))


if __name__ == '__main__':
    unittest.main()
