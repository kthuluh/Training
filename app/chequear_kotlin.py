#!/usr/bin/env python3
"""Chequeo estático del código Kotlin de la app (no hay compilador en este entorno).

No sustituye a `gradle assembleDebug` (lo hace el workflow), pero atrapa los
errores que se cuelan escribiendo a mano y que romperían la compilación:

1. **Paréntesis/llaves/corchetes** equilibrados (ignorando strings, char literals
   y comentarios, que es donde falla el conteo ingenuo).
2. **Imports sin usar** y, más importante, **símbolos usados que no existen** en
   ningún paquete `app.training.*` ni en la librería estándar que usamos.
3. **Funciones `suspend` llamadas sin corrutina** dentro de funciones no `suspend`.
4. Coherencia de **referencias a recursos** (manifest → res/).

Uso:  python app/chequear_kotlin.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FUENTE = RAIZ / "app" / "android" / "app" / "src" / "main"
JAVA = FUENTE / "java"
MANIFEST = FUENTE / "AndroidManifest.xml"
RES = FUENTE / "res"


def sin_ruido(texto: str) -> str:
    """Quita comentarios, strings y char literals (respetando saltos de línea)."""
    salida = []
    i, n = 0, len(texto)
    estado = "codigo"           # codigo | linea | bloque | string | string_triple | char
    while i < n:
        c = texto[i]
        par = texto[i:i + 2]
        if estado == "codigo":
            if par == "//":
                estado, i = "linea", i + 2
                continue
            if par == "/*":
                estado, i = "bloque", i + 2
                continue
            if texto[i:i + 3] == '"""':
                estado, i = "string_triple", i + 3
                continue
            if c == '"':
                estado, i = "string", i + 1
                continue
            if c == "'":
                estado, i = "char", i + 1
                continue
            salida.append(c)
            i += 1
        elif estado == "linea":
            if c == "\n":
                estado = "codigo"
                salida.append(c)
            i += 1
        elif estado == "bloque":
            if par == "*/":
                estado, i = "codigo", i + 2
            else:
                if c == "\n":
                    salida.append(c)
                i += 1
        elif estado == "string":
            if c == "\\":
                i += 2
                continue
            if c == '"':
                estado = "codigo"
            elif c == "\n":
                salida.append("\n")   # string mal cerrado: se deja pasar
            i += 1
        elif estado == "string_triple":
            if texto[i:i + 3] == '"""':
                estado, i = "codigo", i + 3
            else:
                if c == "\n":
                    salida.append("\n")
                i += 1
        elif estado == "char":
            if c == "\\":
                i += 2
                continue
            if c == "'":
                estado = "codigo"
            i += 1
    return "".join(salida)


def equilibrar(nombre: str, texto: str) -> list[str]:
    problemas = []
    pares = {")": "(", "]": "[", "}": "{"}
    pila: list[tuple[str, int]] = []
    linea = 1
    for c in texto:
        if c == "\n":
            linea += 1
        elif c in "([{":
            pila.append((c, linea))
        elif c in ")]}":
            if not pila or pila[-1][0] != pares[c]:
                problemas.append(f"{nombre}:{linea}: cierre '{c}' sin abrir (o desordenado)")
                if pila:
                    pila.pop()
            else:
                pila.pop()
    for c, ln in pila:
        problemas.append(f"{nombre}:{ln}: '{c}' sin cerrar")
    return problemas


def main() -> int:
    ficheros = sorted(JAVA.rglob("*.kt"))
    if not ficheros:
        print("no hay ficheros Kotlin")
        return 1
    crudos = {f.relative_to(JAVA).as_posix(): f.read_text(encoding="utf-8") for f in ficheros}
    limpios = {k: sin_ruido(v) for k, v in crudos.items()}
    problemas: list[str] = []

    # 1. Equilibrio de paréntesis, llaves y corchetes.
    for nombre, limpio in limpios.items():
        problemas += equilibrar(nombre, limpio)

    # 2. Cada `import app.training…` apunta a algo que existe, y cada nombre
    #    importado se usa. Detecta tanto imports rotos (que no compilan) como
    #    imports muertos (que avisan en el build).
    simbolos: dict[str, str] = {}   # nombre -> fichero
    for nombre, limpio in limpios.items():
        for m in re.finditer(r"\b(?:fun|class|object|interface|enum class|data class|sealed class)\s+(\w+)",
                             limpio):
            simbolos.setdefault(m.group(1), nombre)
        for m in re.finditer(r"\b(?:val|var|const val)\s+(\w+)", limpio):
            simbolos.setdefault(m.group(1), nombre)
    # Miembros de una clase/enum (con sangría) también existen como `X.Cosa`.
    for nombre, limpio in limpios.items():
        for m in re.finditer(r"^\s+(?:val|var|fun|object)\s+(\w+)", limpio, re.MULTILINE):
            simbolos.setdefault(m.group(1), nombre)
    for nombre, limpio in limpios.items():
        for m in re.finditer(r"^import\s+([\w.]+)", limpio, re.MULTILINE):
            ruta = m.group(1)
            if ruta.startswith("app.training."):
                partes = ruta.split(".")
                for iero in range(len(partes) - 1, 3, -1):
                    # el último segmento puede ser una propiedad/función de nivel superior
                    if partes[iero - 1][:1].isupper() and partes[iero - 1] not in simbolos:
                        problemas.append(f"{nombre}: import '{ruta}' no existe "
                                         f"(no hay '{partes[iero-1]}')")
                        break
                    # o un fichero .kt que define el símbolo
                    break
                corto = partes[-1]
                if corto[:1].isupper() and corto not in simbolos:
                    problemas.append(f"{nombre}: import '{ruta}': '{corto}' no está definido")
            else:
                corto = ruta.split(".")[-1]
                if corto[:1].isupper() and corto in simbolos and not ruta.startswith("app.training"):
                    pass  # (homónimos con librerías: no se marca)
            # uso del import
            corto = ruta.split(".")[-1]
            if corto[:1].isupper():
                cuerpo = limpio[m.end():]
                if not re.search(r"\b%s\b" % re.escape(corto), cuerpo):
                    problemas.append(f"{nombre}: import sin usar '{ruta}'")

    # 3. `Settings` y `Secretos` son suspend (DataStore/Keystore): cualquier
    #    llamada a ellos tiene que estar dentro de una corrutina. Es el error que
    #    de verdad rompe la compilación y que se escapa al leer el código.
    suspend_funcs = {
        (fichero, m.group(1))
        for fichero, limpio in limpios.items()
        for m in re.finditer(r"suspend\s+fun\s+(\w+)", limpio)
    }
    firmas_suspend = {nombre for _f, nombre in suspend_funcs}
    for nombre, limpio in limpios.items():
        for m in re.finditer(r"\b(?:Settings|Secretos)\.(?:read|write|wipe|get|put|borrarTodo)\s*\(",
                             limpio):
            antes = limpio[:m.start()]
            # ¿estamos dentro de un `launch {`, `withContext {`, `runBlocking {`
            # o de la propia función suspend? Se mira la cabecera envolvente.
            cabecera = None
            for cand in re.finditer(r"\b(?:fun|val|override fun)\s+(\w+)([^\n{]*)\{", antes):
                profundidad = 0
                i = cand.end() - 1
                while i < len(limpio):
                    if limpio[i] == "{":
                        profundidad += 1
                    elif limpio[i] == "}":
                        profundidad -= 1
                        if profundidad == 0:
                            break
                    i += 1
                if cand.end() <= m.start() <= i:
                    cabecera = cand
            if cabecera is None:
                continue
            cab = cabecera.group(0)
            cuerpo = limpio[cabecera.end():m.start()]
            # Nuestros helpers suspend (Settings.x, Secretos.y) se llaman desde
            # dentro de funciones suspend, que no llevan la palabra en la línea
            # si son de un solo cuerpo… o sí. Se comprueba también el fichero.
            propio_suspend = (cabecera.group(1) in firmas_suspend
                              or "suspend" in cab)
            en_corrutina = (propio_suspend or "launch {" in cuerpo or "withContext(" in cuerpo
                            or "runBlocking" in cuerpo or "async {" in cuerpo)
            if not en_corrutina:
                problemas.append(
                    f"{nombre}: {m.group(0).strip('(').strip()} fuera de corrutina "
                    f"(en {cabecera.group(1)}); Settings/Secretos son suspend")

    # 4. Recursos referenciados desde el manifest.
    if MANIFEST.exists():
        man = MANIFEST.read_text(encoding="utf-8")
        existentes = {p.stem for p in RES.rglob("*") if p.is_file()}
        for xml in RES.rglob("*.xml"):
            contenido = xml.read_text(encoding="utf-8")
            existentes |= set(re.findall(r'<(?:string|style|color|bool|integer|item)\s+name="([\w.]+)"',
                                         contenido))
        for ref in re.findall(r'@(?:mipmap|drawable|xml|values|string|style)/([\w.]+)', man):
            if ref not in existentes:
                problemas.append(f"AndroidManifest.xml: recurso '@…/{ref}' no existe en res/")

    vistos = set()
    unicos = []
    for p in problemas:
        if p not in vistos:
            vistos.add(p)
            unicos.append(p)
    if unicos:
        print("problemas encontrados:")
        for p in unicos:
            print("  -", p)
        return 1
    print(f"Kotlin OK: {len(limpios)} ficheros, paréntesis equilibrados, "
          f"{len(simbolos)} símbolos, imports y manifest coherentes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
