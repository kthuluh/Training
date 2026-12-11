"""Dieta diaria: 3 opciones por día, fáciles y con ingredientes de andar por casa.

Reglas que sigue este módulo (las pidió el atleta y las comprueba
`tests/test_diet.py`):

* **3 opciones completas por día**, no platos intercambiables: se elige una y
  se sigue entera.
* **Sábado y domingo son libres** (no se propone menú), salvo el día de
  carrera, el día anterior a una carrera y las dos semanas de recuperación de
  la maratón. En los días libres se dan solo unas pautas simples ("come
  normal, sin pasarse, con hidratos en la comida").
* **Todo se entiende sin báscula**: se usan medidas de casa (1 vaso, 1 puño,
  1 cucharada, 1 lata, 1 yogur) con los gramos entre paréntesis.
* La dieta que se envía es la de **mañana** (para poder comprar/preparar hoy).
* Los números son orientativos y se calculan con 4/4/9 kcal por gramo.

Los valores por 100 g salen de tablas genéricas; no es una prescripción
médica ni tiene en cuenta alergias (el correo y el dashboard lo dicen).
"""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# Alimentos: nombre casero, proteína, hidratos y grasa por 100 g/ml
# ---------------------------------------------------------------------------
FOODS = {
    "avena": ("copos de avena (en seco)", 13.5, 60, 7),
    "leche": ("leche semidesnatada", 3.4, 4.8, 1.5),
    "platano": ("plátano", 1.1, 23, 0.3),
    "pan": ("pan (barra o molde)", 9, 50, 3),
    "pan_integral": ("pan integral", 10, 45, 3.5),
    "aceite": ("aceite de oliva", 0, 0, 100),
    "arroz": ("arroz cocido", 2.7, 28, 0.3),
    "pasta": ("pasta cocida", 5, 30, 1),
    "pollo": ("pechuga de pollo cocinada", 31, 0, 3.6),
    "pavo": ("fiambre de pavo", 20, 2, 2),
    "verduras": ("verduras variadas", 2, 5, 0.3),
    "ensalada": ("ensalada (lechuga, tomate, cebolla)", 1.2, 3, 0.2),
    "yogur": ("yogur natural", 5, 6, 2),
    "nueces": ("nueces", 15, 14, 65),
    "salmon": ("salmón cocinado", 22, 0, 12),
    "atun": ("atún al natural (lata escurrida)", 24, 0, 1),
    "patata": ("patata cocida", 2, 20, 0.1),
    "huevo": ("huevo (sin cáscara)", 13, 1, 10),
    "manzana": ("manzana", 0.3, 14, 0.2),
    "pera": ("pera", 0.4, 15, 0.1),
    "lentejas": ("lentejas cocidas", 9, 20, 0.4),
    "garbanzos": ("garbanzos cocidos", 9, 27, 2.6),
    "miel": ("miel", 0.3, 82, 0),
    "naranja": ("naranja", 1, 12, 0.2),
    "queso": ("queso fresco batido", 8, 4, 4),
    "tortita": ("tortitas de maíz", 8, 75, 4),
    "crema_cacahuete": ("crema de cacahuete", 25, 20, 50),
    "datiles": ("dátiles", 2, 75, 0.4),
    "garbanzo_harina": ("harina de garbanzo", 22, 58, 6),
    "boniato": ("boniato cocido", 1.6, 20, 0.1),
    "frijoles": ("alubias blancas cocidas", 9.7, 25, 0.5),
    "sardinas": ("sardinas en lata", 25, 0, 11),
    "tomate": ("tomate triturado", 1.2, 4, 0.2),
    "queso_curado": ("queso curado", 26, 1, 33),
}

MEAL_NAMES = ("Desayuno", "Media mañana", "Comida", "Merienda", "Cena")


def _c(**kwargs):
    return dict(kwargs)


# ---------------------------------------------------------------------------
# Plantillas: 3 opciones para días de entrenamiento normal (fácil / calidad)
# Cada opción es un día completo: desayuno, media mañana, comida, merienda, cena.
# ---------------------------------------------------------------------------
OPCIONES_BASE = [
    # 1 · "de toda la vida": avena, pollo con arroz, salmón con patata
    [
        _c(avena=80, leche=320, platano=130),
        _c(pan=80, pavo=90, nueces=15),
        _c(arroz=310, pollo=180, verduras=200, aceite=12),
        _c(yogur=200, nueces=20, miel=10),
        _c(patata=360, salmon=130, verduras=200, aceite=10),
    ],
    # 2 · "tuppers y nevera": tostadas con huevo, lentejas, tortilla
    [
        _c(pan_integral=120, huevo=100, naranja=200, aceite=10),
        _c(yogur=230, avena=55, platano=120),
        _c(lentejas=360, arroz=150, verduras=200, aceite=15, queso=45),
        _c(manzana=180, nueces=28),
        _c(huevo=120, pan=110, ensalada=200, queso=80, aceite=15),
    ],
    # 3 · "rápido y sin cocinar mucho": yogur con avena, pasta, atún
    [
        _c(yogur=270, avena=70, miel=10, platano=130),
        _c(tortita=40, crema_cacahuete=25),
        _c(pasta=340, atun=120, tomate=150, verduras=150, aceite=15),
        _c(pera=180, datiles=40, nueces=18),
        _c(boniato=300, sardinas=120, ensalada=200, aceite=15, pan=55, queso=40),
    ],
]
def _scale(option, factor):
    """Multiplica las cantidades de una opción (para días de más o menos carga)."""
    out = []
    for comida in option:
        out.append({k: round(v * factor) for k, v in comida.items() if k != "aceite"})
    return out


def _add(option, comida_idx, **extra):
    option = deepcopy(option)
    for key, value in extra.items():
        option[comida_idx][key] = option[comida_idx].get(key, 0) + value
    return option


def _options_for(kind, big=False):
    """Ajusta las 3 opciones base al tipo de día."""
    if kind == "descanso":
        base = [_scale(op, 0.92) for op in OPCIONES_BASE]
    elif kind == "facil":
        base = [_scale(op, 1.0) for op in OPCIONES_BASE]
        base = [_add(op, 2, arroz=40) for op in base]
    elif kind == "fuerza":
        base = [_scale(op, 0.98) for op in OPCIONES_BASE]
        base = [_add(op, 2, arroz=20) for op in base]
    elif kind == "calidad":
        base = [_scale(op, 1.06) for op in OPCIONES_BASE]
        base = [_add(_add(op, 0, miel=10), 2, arroz=60) for op in base]
    elif kind == "larga":
        base = [_scale(op, 1.06) for op in OPCIONES_BASE]
        base = [_add(_add(op, 0, miel=15, platano=50), 2, arroz=70) for op in base]
    else:
        base = [_scale(op, 1.0) for op in OPCIONES_BASE]

    if big:  # tiradas de 26 km o más
        base = [_add(_add(op, 0, pan=40), 2, arroz=80) for op in base]

    if kind == "maraton":
        # Día de carrera: desayuno 3 h antes, recarga después.
        base = [_scale(op, 1.12) for op in OPCIONES_BASE]
        base = [_add(_add(op, 0, miel=20, platano=80), 2, arroz=90) for op in base]
    elif kind == "postmaraton":
        base = [_scale(op, 0.95) for op in OPCIONES_BASE]
        base = [_add(op, 2, arroz=60) for op in base]
    return base


def _fmt_amount(key, amount):
    """Cantidades con medida de casa, sin báscula."""
    label = FOODS[key][0]
    if key == "aceite":
        return f"{max(1, round(amount / 15))} cucharada(s) de {label}"
    if key == "leche":
        return f"{amount} ml de {label} (1 vaso son 250 ml)"
    if key == "huevo":
        return f"{max(1, round(amount / 55))} huevo(s)"
    if key == "yogur":
        return f"{amount} g de {label}"
    if key in ("pan", "pan_integral"):
        return f"{amount} g de {label} ({max(1, round(amount / 40))} rebanadas de 40 g)"
    return f"{amount} g de {label}"


def _fmt_food(key, amount):
    """Gramos primero y medida de casa entre paréntesis: más claro de leer."""
    label = FOODS[key][0]
    if key == "aceite":
        return f"{amount} g de aceite de oliva ({max(1, round(amount / 15))} cucharadas)"
    if key == "huevo":
        return f"{max(1, round(amount / 55))} huevo(s) ({amount} g)"
    if key in ("pan", "pan_integral"):
        return f"{amount} g de {label} ({max(1, round(amount / 40))} rebanadas)"
    if key == "leche":
        return f"{amount} ml de {label}"
    return f"{amount} g de {label}"


def _totals(option):
    p = c = f = 0.0
    for comida in option:
        for key, amount in comida.items():
            if key not in FOODS or not amount:
                continue
            _, pp, cc, ff = FOODS[key]
            p += amount * pp / 100
            c += amount * cc / 100
            f += amount * ff / 100
    return round(p), round(c), round(f), round(4 * p + 4 * c + 9 * f)


def _render(option):
    meals = []
    for name, comida in zip(MEAL_NAMES, option):
        parts = [_fmt_food(k, v) for k, v in comida.items() if k in FOODS and v]
        meals.append((name, " + ".join(parts)))
    p, c, f, kcal = _totals(option)
    return {"meals": meals, "protein": p, "carbs": c, "fat": f, "kcal": kcal}


# ---------------------------------------------------------------------------
# Fin de semana libre
# ---------------------------------------------------------------------------
LIBRE = {
    "title": "Día libre: come normal, sin pesar nada",
    "pautas": [
        "3 comidas + 1-2 tentempiés, sin saltarte el desayuno.",
        "Hidratos en la comida principal (arroz, pasta, patata o pan) y verdura en comida y cena.",
        "Proteína en cada comida: huevos, pollo, pescado, legumbres o yogur.",
        "Si hay alcohol, que sea poco y nunca el día antes de una tirada larga.",
    ],
}


def is_free_day(day, kind, race_dates=(), force=False):
    """¿Toca menú o día libre? Sábado/domingo salvo carrera, víspera o petición."""
    if force:
        return False
    if kind in ("maraton", "postmaraton"):
        return False
    if any(abs((day - r).days) <= 1 for r in race_dates):
        return False
    return day.weekday() >= 5


def big_long_run(description):
    """¿La tirada de hoy necesita la pauta de hidratos ampliada? (>= 26 km)."""
    if not description:
        return False
    if "maratón" in description.lower() or "marathon" in description.lower():
        return False
    m = re.search(r"(\d{2,3})\s*(?:[-–]\s*(\d{2,3}))?\s*km", description)
    if not m:
        return False
    try:
        high = float((m.group(2) or m.group(1)).replace(",", "."))
    except ValueError:
        return False
    return high >= 26


def option_labels():
    return ("Opción 1 · de toda la vida",
            "Opción 2 · tuppers y nevera",
            "Opción 3 · rápida, sin cocinar mucho")


# Alias histórico: la primera opción es la base "de toda la vida" y no debe
# mutarse al calcular variantes (hay un test que lo comprueba).
BASE = OPCIONES_BASE


def menus_for(day, session_type, big=False):
    """Las 3 opciones completas del día, con macros calculados."""
    if session_type not in ("descanso", "facil", "calidad", "larga", "fuerza",
                            "maraton", "postmaraton", "libre"):
        raise ValueError("tipo de sesión desconocido")
    if session_type == "libre":
        return []
    options = _options_for(session_type, big=big)
    # Alterna el orden para que no salga siempre la misma opción primero.
    if day.toordinal() % 2:
        options = options[1:] + options[:1]
    out = []
    for label, option in zip(option_labels(), options):
        menu = _render(option)
        menu["label"] = label
        out.append(menu)
    return out


def plan_for_day(day, session_type, description="", race_dates=()):
    """Qué dieta toca ese día: menús o día libre, con su contexto."""
    big = session_type == "larga" and big_long_run(description)
    if is_free_day(day, session_type, race_dates=race_dates):
        return {"kind": "libre", "title": LIBRE["title"], "pautas": LIBRE["pautas"],
                "menus": [], "big": False}
    return {"kind": session_type, "title": None, "pautas": [], "menus": menus_for(day, session_type, big=big),
            "big": big}


def tomorrow_diet(today, plan_for_date, race_dates=()):
    """Dieta del día siguiente (lo que se envía en el correo de hoy).

    `plan_for_date` es una función `date -> (session_type, description)`; se
    pasa para no importar `daily_brief` aquí (evita el ciclo de imports).
    """
    d = today + timedelta(days=1)
    kind, desc = plan_for_date(d)
    if kind is None:
        return {"date": d, "kind": None, "title": "Sin plan", "pautas": [], "menus": [], "big": False}
    out = plan_for_day(d, kind, desc, race_dates=race_dates)
    out["date"] = d
    return out
