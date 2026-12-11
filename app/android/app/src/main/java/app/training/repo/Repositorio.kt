package app.training.repo

import android.content.Context
import app.training.data.CorreoConfig
import app.training.data.Fuentes
import app.training.data.Perfil
import app.training.data.Settings
import app.training.data.Sincronizacion
import app.training.engine.Asset
import app.training.engine.Motor
import java.io.File
import java.time.LocalDate
import org.json.JSONArray
import org.json.JSONObject

/**
 * El único sitio que junta las tres piezas: **conectores → motor → caché**.
 *
 * Flujo de una sincronización:
 *  1. `Fuentes.sincronizar` descarga de Strava/Coros/Garmin (o de las que haya).
 *  2. Se llama al motor Python con ese JSON + el perfil del usuario + la memoria
 *     de carreras de la vez anterior.
 *  3. El motor devuelve el dashboard HTML, las notas de lo que hizo y el nuevo
 *     `race_log`; se guarda todo en el móvil.
 *
 * Si no hay red o una fuente falla, se conserva el último dashboard bueno y se
 * devuelve con un aviso: nunca se borra lo que ya se veía.
 */
object Repositorio {
    /** Versión del motor copiado a disco; cambiarla fuerza recopia del asset. */
    const val VERSION_MOTOR = "1.0.0"

    private const val KEY_RACE = "race_log"

    /**
     * Perfil → lo que el motor espera en `config`.
     *
     * Aquí viaja también la **ruta del dashboard empaquetado**: el motor corre
     * dentro del APK y abre la plantilla como fichero, así que el HTML sale del
     * asset copiado a `filesDir` (con Chart.js ya dentro), no de una ruta del
     * repo que en el móvil no existe.
     */
    private fun configDe(ctx: Context, perfil: Perfil): JSONObject = JSONObject().apply {
        put("template_path", File(Asset.prepararMotor(ctx, VERSION_MOTOR), "dashboard/dashboard-kthuluh.html").absolutePath)
        put("objetivo", perfil.objetivo)
        put("fecha_objetivo", perfil.fechaObjetivo ?: JSONObject.NULL)
        put("marca_distancia", perfil.marcaDistancia ?: JSONObject.NULL)
        put("marca_segundos", perfil.marcaSegundos ?: JSONObject.NULL)
        put("dias", JSONArray().apply {
            perfil.dias.forEach { d -> put(JSONObject().put("dow", d.dow).put("tipo", d.tipo)) }
        })
        put("peso_kg", perfil.pesoKg ?: JSONObject.NULL)
        put("fc_reposo", perfil.fcReposo ?: JSONObject.NULL)
        put("fc_max", perfil.fcMax ?: JSONObject.NULL)
        put("nombre", perfil.nombre)
        put("app", "android")
    }

    /**
     * Sincroniza y guarda. Se llama desde la UI (con indicador) y desde el worker.
     * Devuelve el resultado o lanza con un mensaje claro para la UI.
     */
    suspend fun sincronizarYGuardar(ctx: Context, perfil: Perfil, fuentes: Fuentes): Sincronizacion {
        val hoy = LocalDate.now()
        val res = try {
            Fuentes.sincronizar(ctx, fuentes, dias = 365)
        } catch (e: Exception) {
            // Sin datos nuevos no se puede regenerar, pero el último dashboard
            // bueno se conserva y se dice por qué.
            return Sincronizacion(
                ok = false, hoy = hoy, html = leerHtml(Settings.read(ctx, Settings.Bloque.CACHE)),
                notas = listOf("No se pudo sincronizar: ${e.message}"),
                actividades = emptyList(), coros = null,
                raceLog = raceLog(ctx), resumenStrava = null, error = e.message,
                estados = emptyList(),
            )
        }
        val raceLog = raceLog(ctx)
        val request = JSONObject().apply {
            put("action", "dashboard")
            put("today", hoy.toString())
            put("activities", JSONArray().apply { res.actividades.forEach { put(it) } })
            put("coros", res.coros ?: JSONObject.NULL)
            put("race_log", JSONArray(raceLog.ifBlank { "[]" }))
            put("config", configDe(ctx, perfil))
        }
        val salida = Motor.ejecutar(ctx, request)
        if (!salida.optBoolean("ok")) {
            val error = salida.optString("error", "error desconocido del motor")
            return Sincronizacion(
                ok = false, hoy = hoy, html = leerHtml(Settings.read(ctx, Settings.Bloque.CACHE)),
                notas = listOf("El motor falló: $error"), actividades = res.actividades,
                coros = res.coros?.toString(), raceLog = raceLog, resumenStrava = null, error = error,
                estados = res.estados,
            )
        }
        val notas = mutableListOf<String>()
        salida.optJSONArray("notes")?.let { for (i in 0 until it.length()) notas += it.optString(i) }
        // Los avisos de las fuentes van en la misma lista, pero marcados, para
        // que la UI pueda destacar solo los que impiden tener datos frescos.
        res.estados.filter { !it.conectada }.forEach {
            notas += "⚠ ${it.nombre}: ${it.aviso ?: it.detalle}"
        }

        val nuevoRaceLog = salida.optString("race_log", raceLog)
        val resumen = app.training.data.Strava.resumen(res.actividades, hoy).toString()
        val sinc = Sincronizacion(
            ok = true, hoy = hoy, html = salida.optString("html"),
            notas = notas, actividades = res.actividades, coros = res.coros?.toString(),
            raceLog = nuevoRaceLog, resumenStrava = resumen, estados = res.estados,
        )
        guardar(ctx, sinc)
        return sinc
    }

    private suspend fun guardar(ctx: Context, s: Sincronizacion) {
        val cache = JSONObject().apply {
            put("html", s.html ?: "")
            put("fecha", s.hoy.toString())
            put("notas", JSONArray().apply { s.notas.forEach { put(it) } })
            put("resumen_strava", s.resumenStrava ?: JSONObject.NULL)
        }
        Settings.write(ctx, Settings.Bloque.CACHE, cache.toString())
        ctx.getSharedPreferences("training_repo", Context.MODE_PRIVATE).edit()
            .putString(KEY_RACE, s.raceLog).apply()
    }

    fun raceLog(ctx: Context): String =
        ctx.getSharedPreferences("training_repo", Context.MODE_PRIVATE).getString(KEY_RACE, "[]") ?: "[]"

    private fun leerHtml(cacheJson: String): String? = try {
        JSONObject(cacheJson).optString("html").takeIf { it.isNotBlank() }
    } catch (e: Exception) {
        null
    }

    /** Último dashboard guardado (para abrir la app al instante, sin red). */
    suspend fun ultimoHtml(ctx: Context): Pair<String?, LocalDate?> {
        val cache = Settings.read(ctx, Settings.Bloque.CACHE)
        return try {
            val o = JSONObject(cache)
            val fecha = o.optString("fecha").takeIf { it.isNotBlank() }?.let { LocalDate.parse(it) }
            o.optString("html").takeIf { it.isNotBlank() } to fecha
        } catch (e: Exception) {
            null to null
        }
    }

    suspend fun ultimasNotas(ctx: Context): List<String> = try {
        val arr = JSONObject(Settings.read(ctx, Settings.Bloque.CACHE)).optJSONArray("notas") ?: JSONArray()
        (0 until arr.length()).map { arr.optString(it) }
    } catch (e: Exception) {
        emptyList()
    }

    /** Correo de hoy: (asunto, html, texto) generado por el motor con la caché. */
    suspend fun correoDeHoy(ctx: Context, cfg: CorreoConfig): Triple<String, String, String> {
        val perfil = Perfil.from(Settings.read(ctx, Settings.Bloque.PERFIL))
        val cache = JSONObject(Settings.read(ctx, Settings.Bloque.CACHE))
        val request = JSONObject().apply {
            put("action", "email")
            put("today", LocalDate.now().toString())
            put("activities", JSONArray())
            put("coros", JSONObject.NULL)
            put("strava_summary", cache.opt("resumen_strava") ?: JSONObject.NULL)
            put("config", configDe(ctx, perfil))
        }
        val salida = Motor.ejecutar(ctx, request)
        if (!salida.optBoolean("ok")) {
            throw IllegalStateException("El motor no pudo preparar el correo: ${salida.optString("error")}")
        }
        return Triple(
            salida.optString("subject", "Entreno de hoy"),
            salida.optString("html"),
            salida.optString("text", "Sin texto"),
        )
    }
}
