"""Plan de entrenamiento detallado, día a día (semanas 14-33).

Una sola fuente de verdad para el correo y el dashboard: cada día del plan es
un dict con lo que hay que hacer, no solo el titular. La idea es que se pueda
seguir sin interpretar nada:

  kind      "facil" | "calidad" | "larga" | "descanso" | "fuerza" | "carrera"
  title     nombre corto de la sesión ("Series 6x1000 m")
  summary   una línea (la que usan las tablas y el asunto del correo)
  warmup    calentamiento, con minutos y km
  main      lista de pasos del bloque principal (uno por línea)
  cooldown  vuelta a la calma
  fuel      qué comer/beber alrededor de la sesión
  checks    qué mirar al acabar (para el análisis del día siguiente)
  strength  sesión de fuerza detallada (dict) si toca ese día
  total_km  (min, max) de carrera, o None
  rpe       esfuerzo percibido esperado

Los ritmos son los del atleta (ver RITMOS): fácil, maratón (4:58), medio
maratón (4:44) y 10K (4:30). Cualquier cambio de objetivo se hace aquí y se
propaga al correo, al dashboard y al análisis.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

# ---------------------------------------------------------------------------
# Fechas y objetivos
# ---------------------------------------------------------------------------
PLAN_START = date(2026, 9, 7)          # lunes de la semana 1
GOAL_MARATHON = date(2027, 4, 25)      # domingo, semana 33 — Maratón de Madrid
GOAL_MARATHON_TIME = "3:30:00"
GOAL_MARATHON_PACE = "4:58/km"
GOAL_MARATHON_TIME_B = "3:40-3:45"     # plan B si el pico no sale como se espera
GOAL_HALF = date(2027, 1, 24)          # Mitja de Granollers, semana 20
PLAN_WEEKS = 33

# Ritmos de referencia (segundos por km) y sus rangos en texto.
RITMOS = {
    "recuperacion": ("6:15-6:40/km", "muy suave, se puede hablar sin jadeo"),
    "facil": ("5:40-6:05/km", "cómodo, respiración nasal posible"),
    "larga": ("5:25-5:45/km", "constante, ritmo de charla corta"),
    "maraton": ("4:58/km", "ritmo objetivo de la maratón"),
    "medio": ("4:44-4:48/km", "ritmo objetivo de la media maratón"),
    "umbral": ("4:30-4:40/km", "duro pero sostenible 20-30 min"),
    "10k": ("4:20-4:30/km", "ritmo de 10K, solo en series cortas"),
}

# ---------------------------------------------------------------------------
# Fuerza en casa con mancuernas y bandas elásticas (2 días: martes y viernes)
# ---------------------------------------------------------------------------
# Cada ejercicio: (nombre, series x repeticiones, descanso, pista técnica).
# "peso" es la indicación de carga: ligero / medio / pesado, relativo a lo que
# ya levantes. Progresión: el peso sube cuando las repeticiones salen sobradas
# en la última serie; nunca se sube a la vez que el volumen de carrera.

FUERZA_A = {
    "nombre": "Fuerza A — pierna y cadera",
    "duracion_min": 40,
    "calentamiento": "5 min de bici/cinta suave + 10 sentadillas al aire + 10 puentes de glúteo + 10 círculos de cadera por lado.",
    "bloques": [
        ("Sentadilla goblet (mancuerna al pecho)", "3 x 10", "90 s", "Pecho alto, rodillas hacia fuera, baja hasta que el muslo quede paralelo. Peso medio."),
        ("Peso muerto rumano con mancuernas", "3 x 10", "90 s", "Cadera atrás, espalda recta, notar el estiramiento en el femoral. Peso medio."),
        ("Zancada búlgara (pie trasero en silla)", "3 x 8 por pierna", "60 s", "Peso en el talón de delante; si pierdes el equilibrio, baja el pie de la silla. Peso ligero."),
        ("Puente de glúteo con banda sobre las rodillas", "3 x 15", "45 s", "Aprieta el glúteo arriba 1 s; la banda empuja las rodillas hacia fuera."),
        ("Elevación de talones a una pierna", "3 x 12 por pierna", "45 s", "Sube lento 2 s, baja 3 s; apóyate en la pared si hace falta."),
        ("Plancha frontal + plancha lateral", "3 x 40 s + 30 s por lado", "45 s", "Cuerpo en línea, sin hundir la cadera; respira."),
    ],
    "estiramiento": "5 min: femoral, psoas, glúteo y gemelo, 30 s por lado.",
}

FUERZA_B = {
    "nombre": "Fuerza B — cadena posterior y core",
    "duracion_min": 40,
    "calentamiento": "5 min de remo o caminata rápida + 10 buenos días con banda + 10 remos con banda + 10 rotaciones de tronco.",
    "bloques": [
        ("Hip thrust en el suelo con mancuerna", "3 x 12", "90 s", "Barbilla al pecho, costillas abajo; empuja con el talón y aprieta el glúteo arriba. Peso medio."),
        ("Peso muerto a una pierna con mancuerna", "3 x 8 por pierna", "60 s", "Cadera nivelada, la mancuerna baja pegada a la pierna. Peso ligero."),
        ("Remo con mancuerna a una mano", "3 x 12 por lado", "60 s", "Codo pegado, no gires el tronco. Peso medio."),
        ("Sentadilla búlgara o subida al cajón", "3 x 10 por pierna", "60 s", "Sube sin impulso, controla la bajada. Peso ligero."),
        ("Face pull con banda / aperturas de banda", "3 x 15", "45 s", "Codos altos, aprieta los omóplatos; compensa la postura de correr."),
        ("Hollow hold + dead bug", "3 x 30 s + 10 por lado", "45 s", "Lumbar pegada al suelo todo el tiempo."),
    ],
    "estiramiento": "5 min: isquios, pectoral en pared, dorsal y cuello.",
}

FUERZA_MANTENIMIENTO = {
    "nombre": "Fuerza de mantenimiento (semana de carrera)",
    "duracion_min": 25,
    "calentamiento": "5 min de movilidad: cadera, tobillo, columna y hombros.",
    "bloques": [
        ("Sentadilla goblet", "2 x 8", "60 s", "Peso ligero; solo activar, no buscar fatiga."),
        ("Puente de glúteo", "2 x 12", "45 s", "Aprieta arriba 2 s."),
        ("Plancha frontal", "2 x 30 s", "30 s", "Sin llegar al fallo."),
        ("Elevación de talones", "2 x 12", "30 s", "Lento."),
    ],
    "estiramiento": "5 min de estiramientos suaves.",
}

FUERZA_SUAVE = {
    "nombre": "Fuerza suave (semana de descarga)",
    "duracion_min": 25,
    "calentamiento": "5 min de movilidad general.",
    "bloques": [
        ("Sentadilla al aire o goblet ligera", "2 x 12", "45 s", "Sin carga o muy ligera."),
        ("Puente de glúteo con banda", "2 x 15", "45 s", "Activación, no fatiga."),
        ("Remo con banda", "2 x 12", "45 s", "Postura."),
        ("Plancha lateral", "2 x 20 s por lado", "30 s", "Core."),
    ],
    "estiramiento": "5 min suaves.",
}


# ---------------------------------------------------------------------------
# Bloques de sesión de carrera
# ---------------------------------------------------------------------------

def _facil(km, titulo="Rodaje fácil Z2", extra=None):
    km_txt = km if isinstance(km, str) else f"{km:g}"
    return {
        "kind": "facil",
        "title": titulo,
        "summary": f"{km_txt} km Z2 ({RITMOS['facil'][0]})",
        "total_km": _km_range(km),
        "rpe": "3-4/10",
        "warmup": "5 min de caminata rápida o trote muy suave + movilidad de tobillo y cadera.",
        "main": [
            f"{km_txt} km a ritmo Z2 ({RITMOS['facil'][0]}): si la FC sube del techo de Z2, camina 30 s y retoma.",
            "Cadencia cómoda, hombros bajos, pasos cortos y rápidos.",
        ] + ([extra] if extra else []),
        "cooldown": "3-5 min de caminata + estiramiento de gemelo y femoral.",
        "fuel": "No hace falta nada especial; agua si hace calor.",
        "checks": ["Ritmo medio dentro de Z2", "FC media por debajo del techo de Z2", "Sensación fácil al acabar"],
    }


def _series(reps, dist_m, ritmo, rec, titulo=None, km_total=None, nota=None):
    """Series clásicas: calentamiento + repeticiones + vuelta a la calma."""
    dist_txt = f"{dist_m} m" if dist_m < 1000 else f"{dist_m // 1000} km"
    titulo = titulo or f"Series {reps}x{dist_txt}"
    km_txt = f"~{km_total} km" if km_total else "~10-12 km con calentamiento"
    return {
        "kind": "calidad",
        "title": titulo,
        "summary": f"{reps}x{dist_txt} a {ritmo}, rec. {rec}",
        "total_km": km_total,
        "rpe": "7-8/10 en las series",
        "warmup": "2 km de trote muy suave + 5 min de movilidad + 4 progresivos de 60 m (el último a ritmo de serie).",
        "main": [
            f"{reps} x {dist_txt} a {ritmo}.",
            f"Recuperación: {rec} de trote muy suave entre series (no parado).",
            "Las dos primeras series algo más conservadoras; si la última es la más rápida, la sesión está bien hecha.",
        ] + ([nota] if nota else []),
        "cooldown": "1-2 km de trote suave + estiramiento de gemelo, femoral y psoas.",
        "fuel": "Desayuno 2-3 h antes con hidratos (avena o pan). Si sales en ayunas, 1 plátano 30 min antes.",
        "checks": ["Ritmo de cada repetición dentro del rango", "Última repetición igual o más rápida que la primera", "FC al final del último rec. por debajo de Z3"],
    }


def _tempo(minutos, ritmo, rec_min, titulo=None, km_total=None, nota=None):
    titulo = titulo or f"Tempo {minutos} min"
    return {
        "kind": "calidad",
        "title": titulo,
        "summary": f"{minutos} min a {ritmo} (rec. {rec_min} min)",
        "total_km": km_total,
        "rpe": "7/10 en los bloques",
        "warmup": "2-3 km de trote fácil + movilidad + 3 progresivos.",
        "main": [
            f"{minutos} min a {ritmo}, en bloque continuo o partido con {rec_min} min de trote suave.",
            "Es un ritmo 'cómodamente duro': debes poder decir una frase corta, no conversar.",
        ] + ([nota] if nota else []),
        "cooldown": "1-2 km suaves + estiramientos.",
        "fuel": "Hidratos en la comida del día anterior y en el desayuno; agua durante.",
        "checks": ["Ritmo estable entre el primer y el último bloque", "FC estabilizada en Z3-Z4", "Sin pérdida de forma al final"],
    }


def _km_range(km):
    """'17-19' → (17.0, 19.0); 12 → (12.0, 12.0); '12-14' → (12, 14)."""
    if isinstance(km, (int, float)):
        return (float(km), float(km))
    m = re.match(r"(\d+(?:[.,]\d+)?)\s*[-–]\s*(\d+(?:[.,]\d+)?)", str(km))
    if m:
        return (float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", ".")))
    m = re.match(r"(\d+(?:[.,]\d+)?)", str(km))
    if m:
        return (float(m.group(1).replace(",", ".")), float(m.group(1).replace(",", ".")))
    return None


def _tirada(km, tramo=None, titulo=None, nota=None):
    """Tirada larga con tramo opcional a ritmo específico."""
    km_txt = km if isinstance(km, str) else f"{km:g}"
    main = [f"{km_txt} km a ritmo de tirada larga ({RITMOS['larga'][0]})."]
    if tramo:
        main.append(tramo)
    main.append("Últimos 2 km siempre suaves para bajar pulsaciones.")
    return {
        "kind": "larga",
        "title": titulo or f"Tirada larga {km_txt} km",
        "summary": f"{km_txt} km Z2" + (f" · {tramo}" if tramo else ""),
        "total_km": _km_range(km),
        "rpe": "5-6/10",
        "warmup": "10 min de caminata/trote muy suave + movilidad; sal con el desayuno hecho 2 h antes.",
        "main": main,
        "cooldown": "5 min de caminata + estiramiento completo (gemelo, femoral, psoas, glúteo).",
        "fuel": ("Gel o dátiles a partir del minuto 45-60, uno cada 40 min, con agua. "
                 "Practica lo mismo que vas a usar en la maratón."),
        "checks": ["Ritmo constante", "Sin caída de ritmo en los últimos 5 km", "Energía estable (sin pájara)"],
        "notas": [nota] if nota else [],
    }


def _descanso(texto="Descanso total. Camina 20-30 min si te apetece moverte."):
    return {
        "kind": "descanso",
        "title": "Descanso",
        "summary": texto,
        "total_km": None,
        "rpe": "—",
        "warmup": "—",
        "main": [texto],
        "cooldown": "Estiramientos suaves y movilidad 10 min si hay rigidez.",
        "fuel": "Día sin carga: raciones normales, sin pasarse.",
        "checks": ["Cómo has dormido", "Si hay molestias que no desaparecen"],
    }


def _fuerza(programa, nota=None):
    return {
        "kind": "fuerza",
        "title": programa["nombre"],
        "summary": f"{programa['nombre']} · {programa['duracion_min']} min",
        "total_km": None,
        "rpe": "6-7/10",
        "warmup": programa["calentamiento"],
        "main": [f"{nombre}: {series} (descanso {desc}) — {pista}"
                 for nombre, series, desc, pista in programa["bloques"]],
        "cooldown": programa["estiramiento"],
        "fuel": "Proteína en la comida siguiente (huevos, pollo, legumbres, yogur).",
        "checks": ["Técnica limpia en todas las series", "Sin dolor articular", "Dejar 1-2 repeticiones en reserva"],
        "strength": programa,
        "notas": [nota] if nota else [],
    }


def _carrera(nombre, distancia, objetivo, detalle=None, resumen=None):
    return {
        "kind": "carrera",
        "title": f"{nombre} — {distancia}",
        "summary": resumen or f"{nombre} · {distancia} · {objetivo}",
        "total_km": (42.195, 42.195) if "42" in distancia else None,
        "rpe": "9-10/10",
        "warmup": "20-25 min de trote + movilidad + 3 progresivos. 15 min antes, un gel y un poco de agua.",
        "main": [f"Carrera: {distancia}. Objetivo {objetivo}.",
                 "Sal 5-8 s/km más lento que el ritmo objetivo los primeros 5-10 km."],
        "cooldown": "Caminar 10 min, hidratar y comer hidratos + proteína en la hora siguiente.",
        "fuel": "Gel cada 35-40 min desde el km 5; bebe en cada avituallamiento.",
        "checks": ["Ritmo de los primeros 10 km", "Sensación en el km 30", "Hidratación y geles según lo probado"],
        "notas": [detalle] if detalle else [],
    }


# ---------------------------------------------------------------------------
# Calendario: semanas 14-33, día a día
# ---------------------------------------------------------------------------
# Lunes: rodaje fácil · Martes: fuerza A · Miércoles: calidad
# Jueves: rodaje fácil · Viernes: fuerza B · Sábado: descanso (o trote corto
# opcional) · Domingo: tirada larga / carrera.

def _semana(week_num, fase, lunes, martes, miercoles, jueves, viernes, sabado, domingo, nota=None):
    return {"week_num": week_num, "fase": fase,
            "sessions": {0: lunes, 1: martes, 2: miercoles, 3: jueves,
                         4: viernes, 5: sabado, 6: domingo},
            "nota": nota}


def _plantilla_semana(week_num, fase, km_facil_l, km_facil_j, calidad, larga,
                      fuerza_a=None, fuerza_b=None, sabado=None, nota=None,
                      lunes_extra=None, jueves_extra=None, lunes=None):
    """Monta la semana con la estructura fija de 4 carreras + 2 fuerzas."""
    return _semana(
        week_num, fase,
        (lunes if lunes is not None and lunes != "X" else _facil(km_facil_l, extra=lunes_extra)),
        _fuerza(fuerza_a or FUERZA_A),
        calidad,
        _facil(km_facil_j, extra=jueves_extra),
        _fuerza(fuerza_b or FUERZA_B),
        sabado or _descanso(),
        larga,
        nota=nota,
    )


def _build_weeks():
    semanas = []

    # ---------------- Semanas 14-20: bloque 21K (Mitja 24 ene) ------------
    semanas.append(_plantilla_semana(
        14, "21K (descarga)", 6, 6,
        _series(4, 1000, RITMOS["medio"][0], "90 s", titulo="Series 4x1000 m (descarga)",
                km_total=9, nota="Semana de descarga: las series son para recordar el ritmo, no para vaciarse."),
        _tirada(12),
        fuerza_a=FUERZA_SUAVE, fuerza_b=FUERZA_SUAVE,
        nota="Semana de descarga tras Jean Bouin: -30 % de volumen. Si vienes cansado, recorta la tirada a 10 km.",
    ))
    semanas.append(_plantilla_semana(
        15, "21K", 8, 7,
        _series(3, 3000, "4:45-4:50/km", "3 min", km_total=13,
                nota="Ritmo de media maratón: si no puedes mantenerlo en la última serie, baja 5 s/km en vez de forzar."),
        _tirada("17-19", tramo="Incluye 10-12 km seguidos a 4:44-4:48/km (ritmo objetivo de la Mitja) en la segunda mitad."),
        nota="Primera semana con ritmo específico de 21K dentro de la tirada larga.",
    ))
    semanas.append(_plantilla_semana(
        16, "21K", 9, 8,
        _series(4, 3000, "4:45-4:50/km", "3 min", km_total=14,
                nota="Un bloque más que la semana pasada, mismo ritmo."),
        _tirada("18-20", tramo="Últimos 10-12 km a 4:44-4:48/km."),
        nota="Semana más exigente del bloque 21K antes de la descarga.",
    ))
    semanas.append(_plantilla_semana(
        17, "21K (descarga)", 7, 6,
        _series(5, 1000, RITMOS["medio"][0], "90 s", titulo="Series 5x1000 m (descarga)", km_total=10),
        _tirada(13),
        fuerza_a=FUERZA_SUAVE, fuerza_b=FUERZA_SUAVE,
        nota="Descarga: -30 % de volumen para asimilar las dos semanas anteriores.",
    ))
    semanas.append(_plantilla_semana(
        18, "21K", 8, 8,
        _tempo(20, "4:50-5:00/km", 3, titulo="Tempo 2x10 min", km_total=12,
               nota="Tempo controlado: ni ritmo de 21K ni rodaje. Sirve para sostener el ritmo sin ahogar."),
        _tirada(15, tramo="Progresiva: últimos 5 km 5 s/km más rápidos que el resto."),
        nota="Vuelta a la carga tras la descarga.",
    ))
    semanas.append(_plantilla_semana(
        19, "21K (afinado)", 6, 6,
        _series(3, 1000, RITMOS["medio"][0], "2 min", titulo="3x1000 m a ritmo 21K, sin forzar", km_total=10,
                nota="Última calidad antes de la Mitja: corta, a ritmo y sin llegar al límite."),
        _tirada("10-12"),
        fuerza_a=FUERZA_SUAVE, fuerza_b=FUERZA_MANTENIMIENTO,
        nota="Semana de afinado: baja el volumen y mantén algo de chispa.",
    ))
    semanas.append(_plantilla_semana(
        20, "21K (carrera)", 5, 4,
        _series(4, 400, "4:30-4:40/km", "90 s", titulo="4x400 m suaves + 2 progresivos", km_total=7,
                nota="Muy corto: solo activar. Nada de series largas esta semana."),
        _carrera("Mitja de Granollers", "21K", "1:40:00 (4:44/km)",
                 "Sal a 4:50/km los primeros 5 km; si vas bien, aprieta a 4:40 en la segunda mitad."),
        fuerza_a=FUERZA_SUAVE, fuerza_b=FUERZA_MANTENIMIENTO,
        sabado=_descanso("Descanso o 20 min de paseo. Nada de trote el día antes de la carrera."),
        nota="Semana de la Mitja: descanso el sábado y calentamiento largo el domingo.",
    ))

    # ---------------- Semanas 21-33: bloque maratón ------------------------
    semanas.append(_semana(
        21, "Maratón (recuperación)",
        _descanso("Descanso total o paseo de 20-30 min. Sin correr si hay agujetas."),
        _fuerza(FUERZA_SUAVE, "Solo si no hay agujetas ni molestias; si las hay, movilidad y descanso."),
        _facil(4, titulo="Trote muy suave (opcional)",
               extra="Solo si no hay agujetas: 4 km a 6:20-6:40/km. Si hay molestias, descanso."),
        _facil(5, titulo="Trote muy suave"),
        _fuerza(FUERZA_SUAVE),
        _descanso(),
        _tirada("12-14", titulo="Tirada suave de recuperación"),
        # La recuperación de la Mitja no lleva calidad, pero sí rodaje del jueves.
        nota="Recuperación tras la Mitja: si hay fatiga o molestias, descansa sin culpa. Esta semana no se gana nada.",
    ))
    semanas.append(_plantilla_semana(
        22, "Maratón (desarrollo)", 6, 6,
        _series(6, 1000, RITMOS["medio"][0], "90 s", km_total=12,
                nota="Vuelta a la carga. Si la Mitja te dejó tocado, repite una semana de recuperación antes."),
        _tirada("13-15", tramo="Últimos 3 km a 5:15/km."),
        nota="Vuelta progresiva al volumen: la fuerza vuelve a ser 2 días completos.",
    ))
    semanas.append(_plantilla_semana(
        23, "Maratón (desarrollo)", 7, 7,
        _series(3, 2000, "4:40-4:45/km", "2 min", km_total=12),
        _tirada("16-17"),
    ))
    semanas.append(_plantilla_semana(
        24, "Maratón (desarrollo)", 7, 7,
        _tempo(15, "4:45-4:50/km", 5, titulo="Rodaje con 2x15 min a ritmo 21K", km_total=14),
        _tirada("18-20", tramo="Últimos 8 km a 4:58/km (ritmo maratón).",
                nota="Primera tirada con tramo largo a ritmo maratón. Si no salen cómodos, el objetivo realista baja a 3:40-3:45."),
    ))
    semanas.append(_plantilla_semana(
        25, "Maratón (descarga)", 6, 6,
        _series(5, 1000, "4:40/km", "90 s", km_total=10, titulo="5x1000 m a 4:40/km (descarga)"),
        _tirada(14),
        fuerza_a=FUERZA_SUAVE, fuerza_b=FUERZA_SUAVE,
        nota="Descarga: sirve para asimilar, no para demostrar nada.",
    ))
    semanas.append(_plantilla_semana(
        26, "Maratón (pico)", "7-8", "7-8",
        _series(3, 3000, "4:45-4:50/km", "3 min", km_total=13,
                nota="Arranca el pico: dos sesiones de 2 h o más por semana (esta calidad larga y la tirada)."),
        _tirada("22-24"),
        nota="Fuerza obligatoria en el pico: martes y viernes, sin saltarse.",
    ))
    semanas.append(_plantilla_semana(
        27, "Maratón (pico)", 8, 8,
        _tempo(10, "4:58/km", 0, titulo="12-14 km con 10 km a ritmo maratón (4:58/km)", km_total=14),
        _tirada("24-26", tramo="Últimos 8 km a 5:05/km."),
        nota="La semana más exigente del primer tramo del pico. Si el domingo acabas roto, recorta la siguiente un 20 %.",
    ))
    semanas.append(_plantilla_semana(
        28, "Maratón (descarga)", 6, 6,
        _series(3, 2000, "4:50/km", "2 min", km_total=10),
        _tirada("18-20"),
        fuerza_a=FUERZA_SUAVE, fuerza_b=FUERZA_SUAVE,
        nota="Descarga en mitad del pico: baja el volumen, mantén el ritmo.",
    ))
    semanas.append(_plantilla_semana(
        29, "Maratón (pico)", 7, 7,
        _series(2, 5000, "4:58/km", "3 min", km_total=14,
                nota="Dos bloques de 5 km a ritmo maratón: el objetivo es que el segundo salga igual de cómodo que el primero."),
        _tirada("26-28", tramo="Últimos 8 km a 5:05/km."),
        nota="Penúltima carga fuerte antes de la tirada más larga del plan.",
    ))
    semanas.append(_plantilla_semana(
        30, "Maratón (pico)", 8, 8,
        _tempo(6, "4:58/km", 3, titulo="2x6 km a 4:58/km con 3 km suaves en medio (ensayo de maratón)", km_total=15),
        _tirada("30-32", tramo="Últimos 6 km a 5:05/km.",
                titulo="Tirada larga 30-32 km (la más larga del plan)",
                nota="Estrena aquí la ropa, las zapatillas y los geles de la maratón: lo que no hayas probado, no lo estrenes el día de la carrera."),
    ))
    semanas.append(_plantilla_semana(
        31, "Maratón (afinado)", 5, 5,
        _series(3, 2000, "4:55/km", "2 min", km_total=10),
        _tirada("15-17"),
        nota="Empieza el afinado: a partir de aquí solo se recorta (unas -35 %). Nada nuevo.",
    ))
    semanas.append(_plantilla_semana(
        32, "Maratón (afinado)", 4, 5,
        _series(3, 1000, "4:50/km", "2 min", km_total=8),
        _tirada("10-12"),
        fuerza_a=FUERZA_MANTENIMIENTO, fuerza_b=FUERZA_MANTENIMIENTO,
        nota="Última semana con algo de chispa. A partir del jueves, solo rodajes cortos.",
    ))
    semanas.append(_semana(
        33, "Maratón (carrera)",
        _facil(4, titulo="4 km Z2 + 6 progresivos"),
        _fuerza(FUERZA_MANTENIMIENTO),
        _series(3, 1000, "4:50/km", "2 min", titulo="3x1000 m a 4:50/km", km_total=8,
                nota="Última calidad: corta y a ritmo, sin buscar el límite."),
        _facil(5, titulo="5 km Z2 + 4 progresivos"),
        _fuerza(FUERZA_SUAVE),
        _descanso("Descanso absoluto o 20 min de paseo. Nada de trote el día antes de la maratón."),
        _carrera("Maratón de Madrid", "42,195 km", "3:30:00 (4:58/km)",
                 "Plan A 3:30, plan B 3:40-3:45. Sal a 4:55-5:00/km los primeros 10 km y no te dejes llevar por el ambiente."),
        nota=("Semana de la maratón: nada nuevo, nada que estrenar. El sábado, descanso absoluto. "
              "Gel cada 35-40 min desde el km 5 y bebe en cada avituallamiento."),
    ))
    return semanas


WEEKS = _build_weeks()


# ---------------------------------------------------------------------------
# Histórico: semanas 1-13 (ya completadas). Se guardan con el mismo formato de
# siempre (`facil`, `calidad`, `larga`, `nota`) porque las usan la tabla del
# dashboard y los tests; el detalle día a día empieza en la semana 14.
# ---------------------------------------------------------------------------
WEEKS_HISTORICO = [
    {"facil": "7-9 km Z2 (5:50-6:05/km)", "calidad": "6x800m @4:20-4:25/km, rec. 2min trote", "larga": "12-13 km Z2"},
    {"facil": "7-9 km Z2 (5:50-6:05/km)", "calidad": "6x800m @4:20-4:25/km, rec. 2min trote", "larga": "12-13 km Z2"},
    {"facil": "8-10 km Z2", "calidad": "5x1000m @4:25-4:30/km, rec. 90s", "larga": "14 km Z2, últimos 3 km a 5:00/km"},
    {"facil": "8-10 km Z2", "calidad": "5x1000m @4:25-4:30/km, rec. 90s", "larga": "14 km Z2, últimos 3 km a 5:00/km"},
    {"facil": "8 km Z2", "calidad": "4x1600m @4:30-4:35/km, rec. 3min", "larga": "15-16 km, con 5 km a ritmo objetivo (4:28-4:32/km)"},
    {"facil": "8 km Z2", "calidad": "4x1600m @4:30-4:35/km, rec. 3min", "larga": "15-16 km, con 5 km a ritmo objetivo (4:28-4:32/km)"},
    {"facil": "7 km Z2 suave", "calidad": "3x1000m @4:18-4:22/km, rec. 3min", "larga": "10 km Z2"},
    {"facil": "5 km Z2", "calidad": "4x400m suave + 2 progresivos a ritmo objetivo", "larga": None, "nota": "¡Carrera de 10K el domingo! Objetivo: <45:00."},
    {"facil": "5 km Z2 suave", "calidad": "4x400m suave + 2 progresivos, sin forzar", "larga": "Cursa Bombers Barcelona — 10K", "nota": "Domingo 8 de noviembre: Cursa Bombers Barcelona (10K). La carrera sustituye la tirada larga."},
    {"facil": "4-5 km Z2 muy suave, solo si estás recuperado", "calidad": None, "larga": "8-10 km Z2 suave, solo si estás recuperado", "nota": "Semana de recuperación tras Bombers: prioriza descanso si persiste la fatiga."},
    {"facil": "8-9 km Z2", "calidad": "tempo semanal @4:50-5:00/km", "larga": "14 km progresiva"},
    {"facil": "5 km Z2 suave", "calidad": "4x400m suave + 2 progresivos, sin forzar", "larga": "Cursa Jean Bouin — 10K", "nota": "Domingo 29 de noviembre: Cursa Jean Bouin (10K). La carrera sustituye la tirada larga."},
    {"facil": "4-5 km Z2 muy suave, solo si estás recuperado", "calidad": None, "larga": "10-12 km Z2 suave, solo si estás recuperado", "nota": "Semana de recuperación tras Jean Bouin: prioriza descanso si persiste la fatiga."},
]


# ---------------------------------------------------------------------------
# Carreras (para el correo: sustituyen la sesión del día)
# ---------------------------------------------------------------------------
RACES = {
    date(2026, 11, 8): {"name": "Cursa Bombers Barcelona", "distance": "10K"},
    date(2026, 11, 29): {"name": "Cursa Jean Bouin", "distance": "10K"},
    GOAL_HALF: {"name": "Mitja de Granollers", "distance": "21K"},
    GOAL_MARATHON: {"name": "Maratón de Madrid", "distance": "42,195 km", "marathon": True},
}

# Días con pauta especial fuera del calendario semanal.
SPECIAL = {
    date(2026, 11, 5): _descanso("Post-carrera: descanso o 4 km muy suaves si estás recuperado."),
    date(2026, 11, 26): _descanso("Post-carrera: descanso o 4 km muy suaves si estás recuperado."),
}


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

# Fases de las 33 semanas. Las semanas 14-33 llevan su fase en WEEKS; estas
# funciones cubren también 1-13 (histórico) y las 34-35 (recuperación).
MARATHON_BUILD_WEEKS = (21, 25)
MARATHON_PEAK_WEEKS = (26, 30)
MARATHON_TAPER_WEEKS = (31, 33)


def week_summary(week_num):
    """Resumen de una semana 1-13 (formato clásico con `facil`/`calidad`/`larga`)."""
    if 1 <= week_num <= len(WEEKS_HISTORICO):
        w = WEEKS_HISTORICO[week_num - 1]
        return {"week_num": week_num, "fase": phase_for_week(week_num), **w}
    return None


def all_weeks():
    """Las 33 semanas del plan: 1-13 resumidas y 14-33 con el detalle diario."""
    return [week_summary(n) for n in range(1, FIRST_WEEK)] + WEEKS


def phase_for_week(week_num):
    """Fase legible de la semana del plan (1-33, y 34-35 = recuperación)."""
    if week_num in (34, 35):
        return "Recuperación"
    if week_num <= 8:
        return "10K"
    if week_num <= 20:
        return "21K"
    if week_num <= 25:
        return "Desarrollo maratón"
    if week_num <= 30:
        return "Pico maratón"
    return "Afinado maratón"


def bloque_for_week(week_num):
    """(bloque, fase) de una semana, para las tablas del dashboard."""
    if week_num in (34, 35):
        return ("Recuperación", "Recuperación maratón")
    if week_num <= 8:
        return ("10K", "Bloque 10K")
    if week_num <= 20:
        return ("21K", "Bloque 21K")
    return ("Maratón", phase_for_week(week_num))


def week_start(d):
    return d - timedelta(days=d.weekday())


# WEEKS[0] es la semana 14 del plan; el calendario detallado empieza ahí.
FIRST_WEEK = 14


def week_number(d):
    """Número de semana del plan (1-33) o None si está fuera."""
    if d < PLAN_START:
        return None
    n = (d - PLAN_START).days // 7 + 1
    return n if 1 <= n <= PLAN_WEEKS else None


def week_index(d):
    """Índice 0-based en WEEKS (solo semanas 14-33), o None si está fuera."""
    n = week_number(d)
    if n is None:
        return None
    idx = n - FIRST_WEEK
    return idx if 0 <= idx < len(WEEKS) else None


def detalle_desde_texto(kind, texto):
    """Sesión "de relleno" para las semanas 1-13, que solo tienen el resumen.

    Mantiene el mismo formato que las sesiones detalladas para que el correo y
    el dashboard puedan pintarlas igual, sin inventar datos que no existen.
    """
    texto = texto or "Descanso."
    if kind == "descanso":
        return {"kind": "descanso", "title": "Descanso", "summary": texto, "total_km": None,
                "rpe": "—", "warmup": "—", "main": [texto],
                "cooldown": "Movilidad suave 10 min si te apetece.", "fuel": "Día sin carga: come normal.",
                "checks": ["Cómo has dormido", "Sensación general de las piernas"]}
    return {"kind": kind, "title": texto, "summary": texto, "total_km": None,
            "rpe": "según la sesión", "warmup": "10-15 min de trote suave + movilidad.",
            "main": [f"Según el plan: {texto}"],
            "cooldown": "5 min de caminata + estiramientos suaves.",
            "fuel": "Agua; hidratos y proteína en la comida siguiente.",
            "checks": ["Ritmo medio", "Sensaciones al acabar"]}


def session_for(d):
    """Sesión detallada del día (dict) o None si el plan no cubre esa fecha."""
    idx = week_index(d)
    if idx is None:
        return None
    return WEEKS[idx]["sessions"].get(d.weekday())


def plan_for(d):
    """Plan del día con la carrera aplicada encima del calendario."""
    session = SPECIAL.get(d) or session_for(d)
    idx = week_index(d)
    if session is None or idx is None:
        return None
    week = WEEKS[idx]
    race = RACES.get(d)
    if race:
        if race.get("marathon"):
            session = _carrera(race["name"], race["distance"], "3:30:00 (4:58/km)",
                               resumen=(f"{race['name']} · {race['distance']} · objetivo 3:30:00 "
                                        f"(4:58/km): sal a 4:55-5:00/km los primeros 10 km"))
        else:
            session = _carrera(race["name"], race["distance"], "1:40:00 (4:44/km)",
                               resumen=(f"{race['name']} · {race['distance']} · objetivo 1:40:00 "
                                        f"(4:44/km)"))
    return {
        "week_num": week["week_num"],
        "fase": week["fase"],
        "bloque": ("Maratón" if week["week_num"] > 20 else "21K"),
        "nota": week["nota"],
        "session": session,
        "race": race,
    }


def rest_week(week_num, fase="Recuperación"):
    """Semana de recuperación tras la maratón (34-35)."""
    return {
        "week_num": week_num,
        "fase": fase,
        "bloque": "Recuperación maratón",
        "nota": ("No vuelvas a entrenar hasta estar 48-72 h sin agujetas y con ganas. "
                 "Si hubo molestias, alarga esta fase."),
        "session": _descanso("Recuperación: paseo suave o descanso total."),
    }


def total_km_week(week):
    """(min, max) de km de carrera de una semana, sumando las sesiones."""
    lo = hi = 0.0
    for session in week["sessions"].values():
        km = session.get("total_km")
        if isinstance(km, tuple):
            lo += km[0]
            hi += km[1]
        elif isinstance(km, (int, float)):
            lo += km
            hi += km
        elif isinstance(km, str):
            try:
                lo += float(km.replace(",", "."))
                hi += float(km.replace(",", "."))
            except ValueError:
                pass
    return round(lo), round(hi)
