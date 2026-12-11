package app.training.engine

import android.content.Context
import java.io.File

/**
 * Copia los ficheros del motor (Python + dashboard) del APK a una carpeta
 * privada la primera vez (o cuando cambia la versión).
 *
 * Chaquopy importa el paquete `assets/chaquopy/…` directamente para el código
 * Python, pero el **dashboard HTML** y los JSON de entrada se leen como ficheros
 * normales: por eso se copian a `filesDir/motor`.
 */
object Asset {
    fun copiarSiHaceFalta(ctx: Context, desde: String, destino: File, version: String): File {
        val marca = File(destino, ".version")
        if (marca.exists() && marca.readText() == version) return destino
        destino.deleteRecursively()
        destino.mkdirs()
        copiarDir(ctx, desde, destino)
        marca.writeText(version)
        return destino
    }

    private fun copiarDir(ctx: Context, desde: String, destino: File) {
        val hijos = ctx.assets.list(desde) ?: emptyArray()
        for (hijo in hijos) {
            val ruta = if (desde.isEmpty()) hijo else "$desde/$hijo"
            val destinoHijo = File(destino, hijo)
            val nietos = ctx.assets.list(ruta) ?: emptyArray()
            if (nietos.isNotEmpty()) {
                destinoHijo.mkdirs()
                copiarDir(ctx, ruta, destinoHijo)
            } else {
                ctx.assets.open(ruta).use { entrada ->
                    destinoHijo.outputStream().use { salida -> entrada.copyTo(salida, 64 * 1024) }
                }
            }
        }
    }

    /** Dashboard base + `run.py`: lo que el motor necesita en disco. */
    fun prepararMotor(ctx: Context, version: String): File {
        val raiz = File(ctx.filesDir, "motor")
        copiarSiHaceFalta(ctx, "motor", raiz, version)
        return raiz
    }
}
