#!/usr/bin/env python3
"""Prepara el motor Python y el dashboard para el APK.

Qué hace, y por qué cada cosa:

1. **Copia `scripts/*.py` a `app/android/app/src/main/python/scripts/`** y
   **aplana sus imports** (`import update_dashboard as ud` →
   `from . import update_dashboard as ud`, `from dashboard_stats import x` →
   `from .dashboard_stats import x`) para que el paquete se pueda importar como
   `scripts.app_engine` dentro de Chaquopy **sin tocar los ficheros del repo** y
   sin crear un paquete `dashboard_stats` distinto (el dashboard web es un HTML
   suelto, no un módulo: de ahí el choque de nombres).
2. **Copia el dashboard** a `assets/motor/dashboard/`. El motor lo lee como
   plantilla y le inyecta los datos.
3. **Mete Chart.js dentro del HTML empaquetado**: el dashboard usa
   `https://cdnjs.cloudflare.com/.../chart.umd.min.js`; en el móvil, con datos
   móviles o sin cobertura, eso deja los gráficos vacíos. Se sustituye por el
   propio fichero vendorizado (`assets/vendor/chart.umd.min.js`) **solo en la
   copia del APK**: el dashboard del repo no se toca.
4. Comprueba el resultado (`--check` en CI).

Uso:
    python app/preparar_motor.py            # prepara
    python app/preparar_motor.py --check    # solo verifica (CI)
"""

from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ANDROID = RAIZ / "app" / "android"
ASSETS = ANDROID / "app" / "src" / "main" / "assets"
DESTINO_PY = ANDROID / "app" / "src" / "main" / "python" / "scripts"
DESTINO_HTML = ASSETS / "motor" / "dashboard"
CHART = ASSETS / "vendor" / "chart.umd.min.js"

# Módulos del motor: app_engine y todo lo que importa, directa o
# indirectamente (incluidos tests de import: si falta uno, --check falla).
MODULOS = [
    "activity_report.py",
    "app_engine.py",
    "coros_data.py",
    "coros_mcp.py",
    "coros_token_store.py",
    "daily_brief.py",
    "dashboard_stats.py",
    "fernet.py",
    "marathon_goal.py",
    "meal_plan.py",
    "training_plan.py",
    "weekly_review.py",
    "update_dashboard.py",
]

# `import X`, `from X import …` y `import X as Y` de módulos hermanos.
IMPORT_HERMANO = re.compile(
    r"^(?P<sangria>\s*)(?P<from>from\s+)(?P<mod>" + "|".join(
        m.removesuffix(".py") for m in MODULOS) + r")(?P<resto>\s+import\b)",
    re.MULTILINE,
)
IMPORT_PLANO = re.compile(
    r"^(?P<sangria>\s*)import\s+(?P<mods>" + "|".join(
        m.removesuffix(".py") for m in MODULOS) + r")(?P<resto>[^\n]*)$",
    re.MULTILINE,
)
# La etiqueta completa (`<script src="…cdnjs…"></script>`), no solo el atributo:
# sustituir solo el `src` dejaba `<script <script>…`, que rompe el HTML.
# Google Fonts: en el móvil no debe depender de la red (y una fuente a medio
# cargar descoloca el layout de las tarjetas). Se quita el <link> y la familia
# pasa a la del sistema, que es lo que el usuario ya tiene instalado.
CDN_FUENTES = re.compile(
    r'<link rel="preconnect" href="https://fonts\.googleapis\.com">\s*'
    r'<link href="https://fonts\.googleapis\.com/[^"]*" rel="stylesheet">\s*'
)
FUENTES_SISTEMA = (
    "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,'Helvetica Neue',Arial,sans-serif"
)

CDN_CHART = re.compile(
    r'<script\s+src="https://cdnjs\.cloudflare\.com/ajax/libs/Chart\.js/[^"]*"\s*>\s*</script>'
)


def aplanar(texto: str) -> str:
    """Convierte imports absolutos de hermanos en relativos del paquete."""
    hermanos = {m.removesuffix(".py") for m in MODULOS}
    texto = IMPORT_HERMANO.sub(lambda m: f"{m['sangria']}{m['from']}.{m['mod']}{m['resto']}", texto)

    # `import a, b as c  # comentario` → una línea relativa por módulo.
    texto = IMPORT_PLANO.sub(lambda m: _linea(m, hermanos), texto)

    # `requests` no se empaqueta: el motor no hace red (los datos llegan de
    # Kotlin). Solo `daily_brief` lo usaba para bajar de Strava; sus funciones
    # de red no se llaman desde `app_engine.build_email`, pero el import está
    # arriba, así que se deja un sustituto que falla con un mensaje claro si
    # alguien las llama por error.
    texto = re.sub(
        r"^import requests$",
        "try:\n"
        "    import requests\n"
        "except ImportError:  # APK: sin `requests`, el motor no hace red\n"
        "    class _SinRed:\n"
        "        class RequestException(Exception):\n"
        "            pass\n\n"
        "        def __getattr__(self, nombre):\n"
        "            def fallar(*a, **k):\n"
        "                raise RuntimeError(\"el motor empaquetado no hace red\")\n"
        "            return fallar\n\n"
        "    requests = _SinRed()",
        texto,
        flags=re.MULTILINE,
    )
    return texto


def _linea(m: re.Match, hermanos: set[str]) -> str:
    """Una línea `import X [as Y]  # comentario` → `from . import X [as Y]  # …`."""
    linea = m.group(0)[len(m["sangria"]) + len("import "):]
    trozos = [t.strip() for t in linea.split(",")]
    comentario = ""
    if "#" in trozos[-1]:
        trozos[-1], _, resto = trozos[-1].partition("#")
        trozos[-1] = trozos[-1].strip()
        comentario = "  #" + resto
    salida = []
    for trozo in trozos:
        nombre, _, alias = trozo.partition(" as ")
        if nombre in hermanos:
            salida.append(f"{m['sangria']}from . import {nombre}" + (f" as {alias}" if alias else ""))
        else:  # pragma: no cover - no se esperan mezclas
            salida.append(f"{m['sangria']}import {trozo}")
    if comentario and salida:
        salida[-1] += comentario
    return "\n".join(salida)


def copiar_python() -> list[str]:
    DESTINO_PY.mkdir(parents=True, exist_ok=True)
    faltan = [n for n in MODULOS if not (RAIZ / "scripts" / n).exists()]
    if faltan:
        raise SystemExit(f"faltan módulos del motor: {', '.join(faltan)}")
    for nombre in MODULOS:
        origen = (RAIZ / "scripts" / nombre).read_text(encoding="utf-8")
        (DESTINO_PY / nombre).write_text(aplanar(origen), encoding="utf-8")
    init = DESTINO_PY / "__init__.py"
    if not init.exists():
        init.write_text('"""Motor de entrenamiento empaquetado para la app Android."""\n',
                        encoding="utf-8")
    return MODULOS


def preparar_dashboard() -> Path:
    DESTINO_HTML.mkdir(parents=True, exist_ok=True)
    html = (RAIZ / "dashboard" / "dashboard-kthuluh.html").read_text(encoding="utf-8")
    if not CHART.exists():
        raise SystemExit(
            "falta app/android/app/src/main/assets/vendor/chart.umd.min.js\n"
            "  se obtiene con: npm pack chart.js@4.4.0 && "
            "tar -xzf chart.js-4.4.0.tgz package/dist/chart.umd.js"
        )
    chart = CHART.read_text(encoding="utf-8")
    if "</script" in chart:
        raise SystemExit("chart.umd.min.js contiene '</script': no se puede incrustar")
    etiqueta = f"<script>{chart}</script>"
    html, n = CDN_CHART.subn(lambda _m: etiqueta, html)
    if n != 1:
        print(f"aviso: se esperaba 1 etiqueta de Chart.js y hay {n}", file=sys.stderr)
    html = CDN_FUENTES.sub("", html)
    html = html.replace("'Space Grotesk',sans-serif", FUENTES_SISTEMA)
    html = html.replace("'Inter',sans-serif", FUENTES_SISTEMA)
    html = html.replace("\"'Inter', sans-serif\"", f'"{FUENTES_SISTEMA}"')
    for resto in ("cdnjs.cloudflare.com", "fonts.googleapis.com", "fonts.gstatic.com"):
        if resto in html:
            raise SystemExit(f"queda una referencia de red en el dashboard del APK: {resto}")
    destino = DESTINO_HTML / "dashboard-kthuluh.html"
    destino.write_text(html, encoding="utf-8")
    return destino


def comprobar() -> None:
    problemas = []
    for nombre in MODULOS:
        copia = DESTINO_PY / nombre
        if not copia.exists():
            problemas.append(f"falta {nombre}")
            continue
        texto = copia.read_text(encoding="utf-8")
        for m in IMPORT_HERMANO.finditer(texto):
            problemas.append(f"{nombre}: import absoluto sin aplanar ({m.group(0).strip()})")
        for m in IMPORT_PLANO.finditer(texto):
            problemas.append(f"{nombre}: import plano sin aplanar ({m.group(0).strip()})")
    html_ruta = DESTINO_HTML / "dashboard-kthuluh.html"
    if not html_ruta.exists():
        problemas.append("falta el dashboard empaquetado")
    else:
        html = html_ruta.read_text(encoding="utf-8")
        if "cdnjs.cloudflare.com" in html:
            problemas.append("el dashboard empaquetado sigue apuntando al CDN")
        if "<script>" not in html:
            problemas.append("el dashboard empaquetado no lleva Chart.js incrustado")
        for resto in ("cdnjs.cloudflare.com", "fonts.googleapis.com", "Space Grotesk"):
            if resto in html:
                problemas.append(f"el dashboard empaquetado sigue usando la red: {resto}")
    if problemas:
        raise SystemExit("motor incompleto:\n  - " + "\n  - ".join(problemas))
    print(f"motor OK: {len(MODULOS)} módulos (imports relativos) + dashboard con Chart.js dentro")


def main() -> int:
    ap = argparse.ArgumentParser(description="Empaqueta el motor Python y el dashboard para el APK")
    ap.add_argument("--check", action="store_true", help="solo verifica lo ya generado")
    args = ap.parse_args()
    if not args.check:
        modulos = copiar_python()
        destino = preparar_dashboard()
        print(f"{len(modulos)} módulos → {DESTINO_PY.relative_to(RAIZ)}")
        print(f"dashboard → {destino.relative_to(RAIZ)}")
    comprobar()
    return 0


if __name__ == "__main__":
    sys.exit(main())
