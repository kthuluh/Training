"""Punto de entrada del motor fuera de la app (pruebas en el ordenador o consola).

Dentro del APK, Kotlin llama a `scripts.app_engine.run_request(json)`
directamente. Este fichero sirve para ejecutar lo mismo sin Android:

    python app/android/app/src/main/assets/motor/run.py '{"action": "smoke"}'

Necesita que `app/preparar_motor.py` se haya ejecutado antes (crea
`src/main/python/scripts`).
"""
import json
import os
import sys

AQUI = os.path.dirname(os.path.abspath(__file__))
PYTHON = os.path.abspath(os.path.join(AQUI, "..", "..", "python"))
sys.path.insert(0, PYTHON)

from scripts import app_engine  # noqa: E402

if __name__ == "__main__":
    peticion = sys.argv[1] if len(sys.argv) > 1 else '{"action": "smoke"}'
    salida = json.loads(app_engine.run_request(peticion))
    if salida.get("action") == "dashboard" or "html" in salida:
        html = salida.get("html", "")
        destino = os.path.join(AQUI, "salida.html")
        with open(destino, "w", encoding="utf-8") as fh:
            fh.write(html)
        print(f"dashboard escrito en {destino} ({len(html)} bytes)")
        print("notas:", (salida.get("notes") or [])[:5])
    else:
        print(json.dumps(salida, ensure_ascii=False, indent=2))
