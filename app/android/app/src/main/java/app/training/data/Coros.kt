package app.training.data

import java.security.MessageDigest
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import org.json.JSONArray
import org.json.JSONObject

/**
 * Conector de COROS (API no oficial de Training Hub), portado de
 * `scripts/coros_fetch.mjs` para que el `coros_data.json` que recibe el motor
 * Python tenga **exactamente la misma forma** en el móvil que en el servidor.
 *
 * Avisos que la UI repite tal cual (no son letra pequeña:
 *  - la API es privada y puede cambiar sin aviso;
 *  - el login desde otro sitio puede **cerrar la sesión del teléfono**;
 *  - el reloj sube los datos a Coros cuando sincroniza, así que "hoy" puede
 *    venir incompleto hasta la tarde.
 *
 * Lo que se pide: `GET analyse/query?startDay&endDay` (EvoLab: FC reposo, HRV,
 * cargas, ratio, fatiga) y `GET account/query`. Pasos y sueño no están en esa
 * respuesta; llegan por el MCP oficial ([CorosMcp]) y se superponen después.
 */
object Coros {
    private fun baseUrl(region: String): String = when (region.lowercase()) {
        "cn" -> "https://teamcnapi.coros.com"
        "en" -> "https://teamapi.coros.com"
        else -> "https://teameuapi.coros.com"
    }

    private fun md5(texto: String): String =
        MessageDigest.getInstance("MD5").digest(texto.toByteArray())
            .joinToString("") { "%02x".format(it) }

    class ErrorCoros(mensaje: String, val reunir: Boolean = false) : Exception(mensaje)

    /** Login → accessToken (se guarda cifrado en [Secretos]). */
    suspend fun login(email: String, password: String, region: String): String {
        val cuerpo = JSONObject()
            .put("account", email)
            .put("accountType", 2)
            .put("pwd", md5(password))
            .toString()
        val resp = Http.postJson(
            "${baseUrl(region)}/account/login",
            cuerpo,
            mapOf("Content-Type" to "application/json", "Accept" to "application/json"),
        )
        val env = resp.json()
        val codigo = env.optString("result", "")
        if (codigo != "0000") {
            val msg = env.optString("message", "sin mensaje")
            val pista = when {
                codigo.startsWith("10") || resp.code == 401 -> "revisa email/contraseña y la región (España = eu)"
                resp.code == 429 -> "Coros está limitando el acceso; espera un rato y reintenta"
                else -> msg
            }
            throw ErrorCoros("Coros rechazó el login (result=$codigo): $pista")
        }
        return env.getJSONObject("data").getString("accessToken")
    }

    private suspend fun get(region: String, token: String, path: String, params: Map<String, String> = emptyMap()): JSONObject {
        val q = params.entries.joinToString("&") { "${it.key}=${java.net.URLEncoder.encode(it.value, "UTF-8")}" }
        val url = "${baseUrl(region)}/$path" + if (q.isEmpty()) "" else "?$q"
        val resp = Http.get(url, headers = mapOf("accessToken" to token, "Accept" to "application/json"))
        if (resp.code == 401) throw ErrorCoros("El token de Coros ha caducado", reunir = true)
        val env = resp.json()
        if (env.optString("result") != "0000") {
            throw ErrorCoros("Coros ${'$'}path: result=${env.optString("result")} ${env.optString("message")}")
        }
        return env.optJSONObject("data") ?: JSONObject()
    }

    private fun num(v: Any?): Double? = when (v) {
        null, JSONObject.NULL -> null
        is Number -> v.toDouble()
        is String -> v.toDoubleOrNull()
        else -> null
    }

    private fun isoDesdeYmd(v: Any?): String? {
        val s = v?.toString() ?: return null
        return when {
            s.length == 8 && s.all { it.isDigit() } ->
                "${s.substring(0, 4)}-${s.substring(4, 6)}-${s.substring(6, 8)}"
            s.length >= 10 -> s.substring(0, 10)
            else -> null
        }
    }

    /**
     * Descarga los últimos [dias] días y devuelve el `coros_data.json`
     * (mismas claves que `scripts/coros_fetch.mjs`).
     */
    suspend fun descargar(token: String, region: String, dias: Int = 370): JSONObject {
        val hasta = LocalDate.now()
        val desde = hasta.minusDays((dias - 1).toLong())
        val f = DateTimeFormatter.ofPattern("yyyyMMdd")
        val data = get(region, token, "analyse/query", mapOf("startDay" to desde.format(f), "endDay" to hasta.format(f)))

        val diasJson = JSONArray()
        val porDia = linkedMapOf<String, JSONObject>()
        data.optJSONArray("dayList")?.let { lista ->
            for (i in 0 until lista.length()) {
                val d = lista.optJSONObject(i) ?: continue
                val fecha = isoDesdeYmd(num(d.opt("timestamp"))?.let {
                    // timestamp en segundos → fecha local
                    Instant.ofEpochSecond(it.toLong()).atZone(ZoneId.systemDefault()).toLocalDate()
                } ?: d.opt("day")) ?: continue
                val obj = JSONObject().apply {
                    put("date", fecha)
                    put("resting_hr", num(d.opt("rhr"))?.toInt() ?: JSONObject.NULL)
                    put("hrv", num(d.opt("avgSleepHrv"))?.toInt() ?: JSONObject.NULL)
                    put("hrv_base", num(d.opt("sleepHrvBase"))?.toInt() ?: JSONObject.NULL)
                    put("sleep_hours", JSONObject.NULL)
                    put("steps", JSONObject.NULL)
                    put("load_short", num(d.opt("t7d")) ?: JSONObject.NULL)
                    put("load_long", num(d.opt("t28d")) ?: JSONObject.NULL)
                    put("load_ratio", num(d.opt("trainingLoadRatio")) ?: JSONObject.NULL)
                    put("fatigue", num(d.opt("tiredRateNew")) ?: JSONObject.NULL)
                    put("performance", num(d.opt("performance")) ?: JSONObject.NULL)
                    put("distance_km", (num(d.opt("distance")) ?: 0.0) / 1000.0)
                    put("duration_min", (num(d.opt("duration")) ?: 0.0) / 60.0)
                    put("has_data", d.opt("rhr") != null || d.opt("avgSleepHrv") != null)
                }
                porDia[fecha] = obj
            }
        }
        porDia.toSortedMap().forEach { (_, obj) -> diasJson.put(obj) }

        val lista = (0 until diasJson.length()).map { diasJson.getJSONObject(it) }
        val conDatos = lista.filter { it.optBoolean("has_data") }
        fun media(clave: String, ventana: List<JSONObject>): Double? {
            val v = ventana.mapNotNull { num(it.opt(clave)) }
            return if (v.isEmpty()) null else Math.round(v.average() * 100.0) / 100.0
        }
        val ultimos14 = conDatos.takeLast(14)
        val latest = conDatos.lastOrNull()

        val semanas = linkedMapOf<String, MutableList<JSONObject>>()
        lista.forEach { d ->
            val fecha = LocalDate.parse(d.getString("date"))
            val lunes = fecha.minusDays((fecha.dayOfWeek.value - 1).toLong()).toString()
            semanas.getOrPut(lunes) { mutableListOf() }.add(d)
        }
        val weeks = JSONArray()
        semanas.forEach { (lunes, ds) ->
            weeks.put(JSONObject().apply {
                put("week_start", lunes)
                put("resting_hr", media("resting_hr", ds) ?: JSONObject.NULL)
                put("hrv", media("hrv", ds) ?: JSONObject.NULL)
                put("load_ratio", media("load_ratio", ds) ?: JSONObject.NULL)
                put("n_days", ds.count { it.optBoolean("has_data") })
            })
        }

        return JSONObject().apply {
            put("schema_version", 1)
            put("generated_at", Instant.now().toString())
            put("source", "CONEXIÓN COROS directa (API no oficial) · app Android")
            put("region", region)
            put("date", latest?.optString("date") ?: JSONObject.NULL)
            put("latest", latest ?: JSONObject.NULL)
            put("latest_14", JSONObject().apply {
                put("resting_hr_avg", media("resting_hr", ultimos14) ?: JSONObject.NULL)
                put("resting_hr_min", ultimos14.mapNotNull { num(it.opt("resting_hr")) }.minOrNull() ?: JSONObject.NULL)
                put("resting_hr_max", ultimos14.mapNotNull { num(it.opt("resting_hr")) }.maxOrNull() ?: JSONObject.NULL)
                put("hrv_avg", media("hrv", ultimos14) ?: JSONObject.NULL)
                put("sleep_hours_avg", JSONObject.NULL)
                put("steps_avg", JSONObject.NULL)
                put("n_days", ultimos14.size)
            })
            put("days", diasJson)
            put("weeks", weeks)
            put("available", JSONObject().apply {
                put("resting_hr", lista.any { num(it.opt("resting_hr")) != null })
                put("hrv", lista.any { num(it.opt("hrv")) != null })
                put("sleep_hours", false)   // las completa el MCP oficial
                put("steps", false)
                put("load_ratio", lista.any { num(it.opt("load_ratio")) != null })
                put("sleep_phases", false)
            })
            put("warnings", JSONArray().apply {
                put("Datos de COROS por la API no oficial: si el reloj no ha sincronizado, el día de hoy puede venir incompleto.")
                if (!lista.any { num(it.opt("avgSleepHrv")) != null || num(it.opt("hrv")) != null })
                    put("Tu cuenta no expone HRV nocturna por esta vía (o EvoLab aún no tiene modelo válido).")
            })
            put("resting_hr", latest?.opt("resting_hr") ?: JSONObject.NULL)
            put("sleep_hours", JSONObject.NULL)
            put("hrv", latest?.opt("hrv") ?: JSONObject.NULL)
        }
    }
}
