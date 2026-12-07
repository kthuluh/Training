"""¿Es factible bajar de 3:30 en la maratón del 25 de abril de 2027?

Módulo puro (sin red, sin HTML) que compara tu marca de referencia con el
ritmo objetivo y traduce la diferencia a un semáforo. Lo usan el correo
(`daily_brief.py`) y el dashboard (`update_dashboard.py`) con **la misma**
función, para que no puedan dar veredictos distintos.

Criterio (Riegel, exponente 1,06 sobre la mejor media de los últimos 12
meses): el tiempo equivalente de maratón se calcula a partir de tu mejor 21K
si existe y, si no, de tu mejor 10K. Un maratón real suele salir entre un 1%
y un 4% más lento que esa estimación, así que:

* ≤ 3:26 estimado  → FACTIBLE: margen de 4 min o más.
* ≤ 3:35 estimado  → JUSTO: el margen es de 5 min como mucho; depende de que
  el bloque de volumen (60-70 km/sem y tiradas de 30-32 km) salga entero.
* > 3:35 estimado  → NO FACTIBLE ahora: apunta a 3:40-3:45 y revalora tras la
  Mitja de Granollers de enero.

El veredicto **no cambia el plan**: el plan está construido para intentarlo y
las recomendaciones explican qué revisar. Es una orientación, no una garantía.
"""
from datetime import date

TARGET_S = 3 * 3600 + 30 * 60          # 3:30:00
MARATHON_KM = 42.195
RIEGEL_EXP = 1.06
FACTIBLE_S = 3 * 3600 + 26 * 60        # ≤ 3:26 estimado
JUSTO_S = 3 * 3600 + 35 * 60           # ≤ 3:35 estimado


def target_pace_s():
    """Segundos por km del objetivo (298 s = 4:58/km)."""
    return TARGET_S / MARATHON_KM


def fmt_hms(seconds):
    seconds = int(round(seconds))
    return f"{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}"


def equivalent_marathon(best_10k_s=None, best_half_s=None):
    """Tiempo equivalente de maratón (s) y la distancia usada ('21K'/'10K')."""
    if best_half_s:
        return best_half_s * (MARATHON_KM / 21.0975) ** RIEGEL_EXP, "21K"
    if best_10k_s:
        return best_10k_s * (MARATHON_KM / 10.0) ** RIEGEL_EXP, "10K"
    return None, None


def assess(today, best_10k_s=None, best_half_s=None, race_date=None):
    """Dict con el veredicto, listo para pintar en el correo y el dashboard.

    Claves: `state` ('factible' | 'justo' | 'no_factible' | 'sin_datos' |
    'pasado'), `label`, `estimated_s`, `base`, `margin_s`, `detail`.
    """
    race_date = race_date or date(2027, 4, 25)
    if today > race_date:
        return {"state": "pasado", "label": "Maratón disputada",
                "estimated_s": None, "base": None, "margin_s": None,
                "detail": "El objetivo ya se intentó el 25 de abril de 2027."}

    estimated, base = equivalent_marathon(best_10k_s, best_half_s)
    if estimated is None:
        return {
            "state": "sin_datos", "label": "Sin marca de referencia",
            "estimated_s": None, "base": None, "margin_s": None,
            "detail": ("No hay un 10K o un 21K de los últimos 12 meses en Strava; "
                       "sin marca de referencia no se puede estimar la viabilidad. "
                       "El ritmo objetivo es 4:58/km."),
        }

    margin = estimated - TARGET_S     # negativo = vas sobrado
    estimated = int(round(estimated))
    margin = int(round(margin))
    pace = int(round(target_pace_s()))
    pace_txt = f"{pace // 60}:{pace % 60:02d}/km"
    weeks = max(0, round((race_date - today).days / 7))

    if estimated <= FACTIBLE_S:
        state, label = "factible", "Factible"
        detail = (f"Tu mejor {base} equivale a un maratón de ~{fmt_hms(estimated)} "
                  f"(Riegel), {fmt_hms(-margin)} más rápido que el objetivo de 3:30 "
                  f"({pace_txt}). Hay margen: el reto es aguantar el volumen, no el ritmo.")
    elif estimated <= JUSTO_S:
        state, label = "justo", "Justo"
        detail = (f"Tu mejor {base} equivale a ~{fmt_hms(estimated)} (Riegel), a "
                  f"{margin // 60} min del objetivo de 3:30 ({pace_txt}). Es factible, pero sin "
                  f"margen para fallos: el pico de 60-70 km/sem y las tiradas de 30-32 km tienen "
                  f"que salir enteros y llegar sano a abril.")
    else:
        state, label = "no_factible", "Exigente"
        detail = (f"Tu mejor {base} equivale a ~{fmt_hms(estimated)} (Riegel), "
                  f"{margin // 60} min por encima del objetivo de 3:30 ({pace_txt}). Ahora mismo "
                  f"3:30 no es un objetivo realista; el plan está pensado para intentarlo, pero el "
                  f"objetivo B (3:40-3:45) es el escenario probable. Revalora después de la Mitja "
                  f"de Granollers de enero.")

    return {"state": state, "label": label, "estimated_s": estimated, "base": base,
            "margin_s": margin, "detail": detail, "weeks_left": weeks,
            "target_s": TARGET_S, "target_pace_s": int(round(pace))}


def long_run_verdict(longest_km, race_date, today=None):
    """¿La tirada larga más larga hecha basta para el bloque de maratón?

    Regla simple y explícita: a falta de menos de 6 semanas para la maratón
    conviene haber hecho al menos 30 km. No es una regla fisiológica, es una
    señal de que el pico de volumen se ha completado.
    """
    today = today or date.today()
    if longest_km is None:
        return None
    weeks = (race_date - today).days / 7
    if weeks < 6:
        return longest_km >= 30
    return None
