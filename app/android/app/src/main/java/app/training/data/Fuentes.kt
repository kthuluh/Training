package app.training.data

import android.content.Context
import java.time.LocalDate
import org.json.JSONArray
import org.json.JSONObject

/**
 * Orquesta las tres fuentes y devuelve **una sola** lista de actividades y un
 * solo `coros_data.json`. Las reglas, que importan porque el usuario es el mismo
 * en las tres:
 *
 * 1. **Deduplicación**: la misma salida subida a Strava, Garmin y Coros se
 *    queda una vez. Se compara el inicio (±5 min) y la distancia (±2 %), no el
 *    nombre (cambia según la plataforma). Gana la de mejor calidad de datos:
 *    Strava (tiene vueltas y FC) > Garmin > Coros.
 * 2. **Métricas fisiológicas**: el sueño y los pasos se piden primero al MCP
 *    oficial de COROS (lo más fiable); si no hay, a Garmin. La FC reposo de
 *    EvoLab manda sobre la de Garmin.
 * 3. **Nada bloquea**: si un conector falla, se anota el aviso y se sigue con
 *    los demás. Un fallo de Garmin no puede dejar la app sin dashboard.
 */
object Fuentes {
    private const val KEY_STRAVA_REFRESH = "strava_refresh"
    private const val KEY_STRAVA_ATLETA = "strava_atleta"
    private const val KEY_COROS_TOKEN = "coros_token"
    private const val KEY_COROS_MCP_REFRESH = "coros_mcp_refresh"
    private const val KEY_COROS_PASS = "coros_pass"
    private const val KEY_GARMIN_PASS = "garmin_pass"
    private const val KEY_GARMIN_OAUTH = "garmin_oauth"

    data class Resultado(
        val actividades: List<JSONObject>,
        val coros: JSONObject?,
        val estados: List<EstadoFuente>,
    )

    suspend fun guardarStrava(ctx: Context, tokens: Strava.Tokens) {
        Secretos.put(ctx, KEY_STRAVA_REFRESH, tokens.refresh)
        tokens.atleta?.let { Secretos.put(ctx, KEY_STRAVA_ATLETA, it.toString()) }
    }

    suspend fun stravaConectada(ctx: Context) = !Secretos.get(ctx, KEY_STRAVA_REFRESH).isNullOrBlank()

    suspend fun guardarCorosPass(ctx: Context, password: String) = Secretos.put(ctx, KEY_COROS_PASS, password)
    suspend fun guardarGarminPass(ctx: Context, password: String) = Secretos.put(ctx, KEY_GARMIN_PASS, password)
    suspend fun guardarCorosMcpRefresh(ctx: Context, refresh: String) = Secretos.put(ctx, KEY_COROS_MCP_REFRESH, refresh)
    suspend fun guardarGarminOauth(ctx: Context, oauth: Map<String, String>) =
        Secretos.put(ctx, KEY_GARMIN_OAUTH, JSONObject(oauth).toString())

    /** Sincroniza todo. `dias` = ventana de historial; `forzar` = ignora la caché. */
    suspend fun sincronizar(ctx: Context, fuentes: Fuentes, dias: Int = 365): Resultado {
        val actividades = mutableListOf<JSONObject>()
        val estados = mutableListOf<EstadoFuente>()
        var corosData: JSONObject? = null

        // ---------- Strava ----------
        if (fuentes.stravaActiva) {
            try {
                val refresh = Secretos.get(ctx, KEY_STRAVA_REFRESH)
                if (refresh.isNullOrBlank()) {
                    estados += EstadoFuente("strava", "Strava", false, "Sin autorizar",
                        "Conecta Strava para que el historial se rellene solo.")
                } else {
                    val tokens = Strava.refrescar(fuentes.stravaClientId, refresh)
                    if (tokens.refresh.isNotBlank()) guardarStrava(ctx, tokens)
                    val acts = Strava.actividades(tokens, dias)
                    actividades += acts
                    estados += EstadoFuente("strava", "Strava", true,
                        "${acts.size} actividades de los últimos $dias días")
                }
            } catch (e: Exception) {
                estados += EstadoFuente("strava", "Strava", false, "Error", e.message)
            }
        }

        // ---------- Coros (EvoLab no oficial) ----------
        if (fuentes.corosActiva) {
            try {
                var token = Secretos.get(ctx, KEY_COROS_TOKEN)
                val pass = Secretos.get(ctx, KEY_COROS_PASS)
                if (token.isNullOrBlank()) {
                    if (pass.isNullOrBlank()) throw IllegalStateException("Falta la contraseña de Coros")
                    token = Coros.login(fuentes.corosEmail, pass, fuentes.corosRegion)
                    Secretos.put(ctx, KEY_COROS_TOKEN, token)
                }
                corosData = try {
                    Coros.descargar(token, fuentes.corosRegion, minOf(dias, 370))
                } catch (e: Coros.ErrorCoros) {
                    if (!e.reunir) throw e
                    // Token caducado: un login nuevo (el único que se hace).
                    val nuevo = Coros.login(fuentes.corosEmail, pass ?: "", fuentes.corosRegion)
                    Secretos.put(ctx, KEY_COROS_TOKEN, nuevo)
                    Coros.descargar(nuevo, fuentes.corosRegion, minOf(dias, 370))
                }
                val diasConDato = corosData?.optJSONArray("days")?.length() ?: 0
                estados += EstadoFuente("coros", "COROS (EvoLab)", true,
                    "$diasConDato días con FC/HRV/carga",
                    "API no oficial: el login puede cerrar la sesión del móvil.")
            } catch (e: Exception) {
                estados += EstadoFuente("coros", "COROS (EvoLab)", false, "Error", e.message)
            }
        }

        // ---------- COROS MCP oficial (sueño y pasos) ----------
        if (fuentes.corosMcpActiva) {
            try {
                val refresh = Secretos.get(ctx, KEY_COROS_MCP_REFRESH)
                    ?: throw IllegalStateException("Falta autorizar el MCP oficial de COROS")
                val datos = CorosMcp.descargar(System.getProperty("coros.mcp.issuer") ?: "https://mcpeu.coros.com",
                    System.getProperty("coros.mcp.clientId") ?: "", refresh, minOf(dias, 120))
                corosData = superponer(corosData, datos.sueno, datos.pasos)
                estados += EstadoFuente("coros_mcp", "COROS MCP oficial", true,
                    "${datos.sueno.size} noches y ${datos.pasos.size} días de pasos")
            } catch (e: Exception) {
                estados += EstadoFuente("coros_mcp", "COROS MCP oficial", false, "Error", e.message)
            }
        }

        // ---------- Garmin ----------
        if (fuentes.garminActiva) {
            try {
                var oauth = Secretos.get(ctx, KEY_GARMIN_OAUTH)?.let { parseOauth(it) }
                if (oauth == null) {
                    val pass = Secretos.get(ctx, KEY_GARMIN_PASS)
                        ?: throw IllegalStateException("Falta la contraseña de Garmin")
                    oauth = Garmin.oauth1(Garmin.login(fuentes.garminEmail, pass))
                    guardarGarminOauth(ctx, oauth)
                }
                val acts = Garmin.actividades(oauth, dias)
                actividades += acts
                val salud = Garmin.salud(oauth, LocalDate.now(), minOf(dias, 30))
                corosData = superponer(corosData, mapa(salud.optJSONObject("sueno")), mapaInt(salud.optJSONObject("pasos")),
                    rhr = mapaInt(salud.optJSONObject("rhr")))
                estados += EstadoFuente("garmin", "Garmin", true,
                    "${acts.size} actividades",
                    "Conexión no oficial: Garmin puede pedir MFA o bloquear temporalmente el login.")
            } catch (e: Garmin.ErrorGarmin) {
                estados += EstadoFuente("garmin", "Garmin", false, "Error",
                    if (e.necesitaMfa) "Garmin pide MFA: introduce el código en Ajustes → Garmin." else e.message)
            } catch (e: Exception) {
                estados += EstadoFuente("garmin", "Garmin", false, "Error", e.message)
            }
        }

        val unicas = deduplicar(actividades)
        return Resultado(unicas, corosData, estados)
    }

    private fun mapa(j: JSONObject?): Map<String, Double> {
        if (j == null) return emptyMap()
        return j.keys().asSequence().mapNotNull { k -> (j.opt(k) as? Number)?.let { k to it.toDouble() } }.toMap()
    }

    private fun mapaInt(j: JSONObject?): Map<String, Int> {
        if (j == null) return emptyMap()
        return j.keys().asSequence().mapNotNull { k -> (j.opt(k) as? Number)?.let { k to it.toInt() } }.toMap()
    }

    private fun parseOauth(json: String): Map<String, String> = try {
        val o = JSONObject(json)
        o.keys().asSequence().associateWith { o.optString(it) }
    } catch (e: Exception) {
        emptyMap()
    }

    /**
     * Fusiona sueño/pasos/FC reposo en el `coros_data.json`, con **la misma
     * forma** que produce `coros_data.overlay_sleep`/`overlay_steps` en Python:
     * días ordenados, `latest_14` recalculado y fechas de origen explícitas.
     */
    fun superponer(base: JSONObject?, sueno: Map<String, Double>, pasos: Map<String, Int>,
                   rhr: Map<String, Int> = emptyMap()): JSONObject {
        val out = base?.let { JSONObject(it.toString()) } ?: JSONObject().apply {
            put("schema_version", 1); put("days", JSONArray()); put("available", JSONObject())
        }
        val porFecha = linkedMapOf<String, JSONObject>()
        out.optJSONArray("days")?.let { arr ->
            for (i in 0 until arr.length()) {
                val d = arr.optJSONObject(i) ?: continue
                porFecha[d.optString("date")] = JSONObject(d.toString())
            }
        }
        fun dia(fecha: String) = porFecha.getOrPut(fecha) { JSONObject().put("date", fecha).put("has_data", true) }
        sueno.forEach { (f, h) -> dia(f).put("sleep_hours", h) }
        pasos.forEach { (f, n) -> dia(f).put("steps", n) }
        rhr.forEach { (f, n) -> if (dia(f).opt("resting_hr") == null) dia(f).put("resting_hr", n) }
        val ordenados = JSONArray(); porFecha.toSortedMap().values.forEach { ordenados.put(it) }
        out.put("days", ordenados)
        out.put("available", JSONObject(out.optJSONObject("available")?.toString() ?: "{}").apply {
            if (sueno.isNotEmpty()) put("sleep_hours", true)
            if (pasos.isNotEmpty()) put("steps", true)
            if (rhr.isNotEmpty()) put("resting_hr", true)
        })
        if (sueno.isNotEmpty()) { out.put("sleep_date", sueno.keys.max()); out.put("sleep_source", "COROS MCP oficial") }
        if (pasos.isNotEmpty()) { out.put("steps_date", pasos.keys.max()) }
        val l14 = JSONObject(out.optJSONObject("latest_14")?.toString() ?: "{}")
        if (pasos.isNotEmpty()) l14.put("steps_avg", Math.round(pasos.values.average() * 10) / 10.0)
        if (sueno.isNotEmpty()) l14.put("sleep_hours_avg", Math.round(sueno.values.average() * 100) / 100.0)
        out.put("latest_14", l14)
        // `date` raíz: última noche con FC/HRV; el motor mide frescura con la
        // fecha real de los datos, así que esto es solo informativo.
        if (!out.has("date")) {
            sueno.keys.maxOrNull()?.let { out.put("date", it) }
        }
        return out
    }

    /**
     * Une actividades de varias plataformas. Clave: inicio (±5 min) y distancia
     * (±2 %). Se conserva la primera que llega, y el orden de llamada es
     * Strava → Garmin, así que gana la de más calidad de datos (Strava trae
     * vueltas y FC). Coros no se usa como fuente de actividades: EvoLab da
     * métricas, no entrenos detallados.
     */
    fun deduplicar(acts: List<JSONObject>): List<JSONObject> {
        val salida = mutableListOf<JSONObject>()
        for (a in acts) {
            val t = epoch(a.optString("start_date_local")) ?: continue
            val km = a.optDouble("distance", 0.0) / 1000.0
            val duplicada = salida.any { b ->
                val tb = epoch(b.optString("start_date_local")) ?: return@any false
                val kmb = b.optDouble("distance", 0.0) / 1000.0
                Math.abs(t - tb) <= 300 && (km <= 0.0 || kmb <= 0.0 || Math.abs(km - kmb) <= maxOf(0.2, km * 0.02))
            }
            if (!duplicada) salida += a
        }
        return salida.sortedBy { it.optString("start_date_local") }
    }

    private fun epoch(iso: String): Long? = try {
        java.time.LocalDateTime.parse(iso.substring(0, 19)).atZone(java.time.ZoneId.systemDefault()).toEpochSecond()
    } catch (e: Exception) {
        null
    }
}
