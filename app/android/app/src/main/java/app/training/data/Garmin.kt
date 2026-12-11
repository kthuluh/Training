package app.training.data

import org.json.JSONObject

/**
 * Conector de **Garmin**: el más frágil de los tres, y se dice tal cual en la UI.
 *
 * Garmin no ofrece una API pública a particulares (su Health API exige acuerdo
 * de empresa). Este conector usa el flujo web de Garmin Connect (login de la
 * web + `connectapi`), el mismo que usan las librerías comunitarias:
 *
 *  - si la cuenta tiene **MFA**, el flujo automático no puede terminar: se pide
 *    el código en la app y se reintenta (una vez por sesión);
 *  - Garmin puede devolver `429` y **bloquear temporalmente** el usuario si se
 *    hacen muchos logins seguidos: aquí se hace uno y se reutiliza la sesión;
 *  - si Garmin cambia el flujo (pasa), el conector se rompe hasta actualizar la
 *    app. Por eso el orden recomendado es: **Strava primero** (oficial y
 *    estable) y Garmin solo si no usas Strava.
 *
 * Lo que se pide: actividades recientes (para el historial y el plan) y, si el
 * endpoint responde, métricas diarias (pasos, sueño, FC en reposo). Si algo no
 * está, se devuelve sin ese dato; nunca se inventan cifras.
 */
object Garmin {
    private const val SSO = "https://sso.garmin.com/sso"
    private const val CONNECT = "https://connectapi.garmin.com"

    class ErrorGarmin(mensaje: String, val necesitaMfa: Boolean = false, val reunir: Boolean = false) : Exception(mensaje)

    /** Paso 1: pide el ticket de SSO. Lanza [ErrorGarmin] con `necesitaMfa` si hace falta código. */
    suspend fun login(email: String, password: String): String {
        val params = "?id=ga&service=https%3A%2F%2Fconnect.garmin.com%2Fmodern&gauthHost=https%3A%2F%2Fsso.garmin.com%2Fsso"
        val resp = Http.postForm(
            "$SSO/signin$params",
            mapOf(
                "username" to email,
                "password" to password,
                "embed" to "false",
                "_eventId" to "submit",
                "displayNameRequired" to "false",
            ),
            headers = mapOf(
                "User-Agent" to "Mozilla/5.0 (Android 14; Mobile) TrainingApp/1.0",
                "Accept" to "text/html",
            ),
        )
        val cuerpo = resp.body
        val ticket = Regex("ticket=([A-Za-z0-9\\-]+)").find(cuerpo)?.groupValues?.get(1)
        val autenticado = cuerpo.contains("displayName")
        when {
            ticket != null -> return ticket
            cuerpo.contains("mfa", ignoreCase = true) || cuerpo.contains("verificationCode", ignoreCase = true) ->
                throw ErrorGarmin("Garmin pide un código de verificación (MFA). Actívalo en Ajustes y reintenta.", necesitaMfa = true)
            !autenticado -> throw ErrorGarmin("Garmin no aceptó el usuario o la contraseña (o el flujo cambió).", reunir = true)
            else -> throw ErrorGarmin("Garmin respondió sin ticket de sesión: el flujo web ha cambiado.", reunir = true)
        }
    }

    /** Paso 2 (solo con MFA): reenvía el código de verificación. */
    suspend fun loginConMfa(email: String, password: String, codigo: String): String {
        val params = "?id=ga&service=https%3A%2F%2Fconnect.garmin.com%2Fmodern&gauthHost=https%3A%2F%2Fsso.garmin.com%2Fsso"
        val resp = Http.postForm(
            "$SSO/verifyMfaLogin$params",
            mapOf("mfaMethod" to "email", "mfaVerificationCode" to codigo, "rememberMyBrowser" to "false", "_eventId" to "submit"),
            headers = mapOf("User-Agent" to "Mozilla/5.0 (Android 14; Mobile) TrainingApp/1.0"),
        )
        return Regex("ticket=([A-Za-z0-9\\-]+)").find(resp.body)?.groupValues?.get(1)
            ?: throw ErrorGarmin("El código de Garmin no fue aceptado.", reunir = true)
    }

    /** Cambia el ticket por OAuth1 (los endpoints de Connect lo exigen). */
    suspend fun oauth1(ticket: String): Map<String, String> {
        val resp = Http.get(
            "$CONNECT/oauth-service/oauth/preauthorized?ticket=$ticket&accepts-mfa-tokens=true",
            headers = mapOf("User-Agent" to "Mozilla/5.0 (Android 14; Mobile) TrainingApp/1.0"),
        )
        if (!resp.ok()) throw ErrorGarmin("Garmin no entregó el token OAuth1 (HTTP ${resp.code}).", reunir = true)
        return parseOauth1(resp.body)
    }

    fun parseOauth1(texto: String): Map<String, String> =
        texto.split("&").mapNotNull { par ->
            val i = par.indexOf('=')
            if (i <= 0) null else par.substring(0, i) to par.substring(i + 1)
        }.toMap()

    private suspend fun get(oauth: Map<String, String>, path: String): Http.Resp = Http.get(
        "$CONNECT$path",
        headers = mapOf(
            "Authorization" to "OAuth " + oauth.entries.joinToString(",") { "${it.key}=\"${it.value}\"" },
            "User-Agent" to "Garmin Connect/5.0 (Android)",
        ),
    )

    /** Actividades recientes, con la forma de Strava para que el motor las entienda igual. */
    suspend fun actividades(oauth: Map<String, String>, dias: Int = 365): List<JSONObject> {
        val hasta = java.time.LocalDate.now()
        val desde = hasta.minusDays(dias.toLong())
        val resp = get(oauth, "/activitylist-service/activities/search/activities?limit=200&startDate=${desde}&endDate=$hasta")
        if (!resp.ok()) throw ErrorGarmin("Garmin no devolvió actividades (HTTP ${resp.code}).", reunir = true)
        val arr = org.json.JSONArray(resp.body.ifBlank { "[]" })
        val salida = mutableListOf<JSONObject>()
        for (i in 0 until arr.length()) {
            val g = arr.optJSONObject(i) ?: continue
            val tipo = g.optString("activityType", "").lowercase()
            salida += JSONObject().apply {
                put("id", g.optString("activityId"))
                put("name", g.optString("activityName", "Actividad"))
                put("sport_type", if (tipo.contains("run")) "Run" else if (tipo.contains("walk")) "Walk" else "Other")
                put("type", getString("sport_type"))
                put("distance", g.optDouble("distance", 0.0))
                put("moving_time", (g.optDouble("duration", 0.0)))
                put("elapsed_time", (g.optDouble("elapsedDuration", g.optDouble("duration", 0.0))))
                put("start_date_local", g.optString("startTimeLocal").replace(" ", "T"))
                put("total_elevation_gain", g.optDouble("elevationGain", 0.0))
                put("average_heartrate", if (g.has("averageHR")) g.optDouble("averageHR") else JSONObject.NULL)
                put("workout_type", JSONObject.NULL)
                put("origen", "garmin")
            }
        }
        return salida
    }

    /** Métricas diarias (pasos, sueño, FC reposo). Devuelve los mapas por fecha. */
    suspend fun salud(oauth: Map<String, String>, hoy: java.time.LocalDate, dias: Int = 30): JSONObject {
        val sueno = JSONObject()
        val pasos = JSONObject()
        val rhr = JSONObject()
        for (i in 0 until dias) {
            val d = hoy.minusDays(i.toLong()).toString()
            try {
                val s = get(oauth, "/wellness-service/wellness/dailySleepData?date=$d&nonSleepBufferMinutes=60")
                if (s.ok()) {
                    val j = JSONObject(s.body)
                    (j.optJSONObject("dailySleepDTO")?.opt("sleepTimeSeconds") as? Number)?.let {
                        if (it.toDouble() > 0) sueno.put(d, Math.round(it.toDouble() / 360.0) / 10.0)
                    }
                }
            } catch (_: Exception) { }
            try {
                val p = get(oauth, "/usersummary-service/usersummary/daily?calendarDate=$d")
                if (p.ok()) {
                    val j = JSONObject(p.body)
                    (j.opt("totalSteps") as? Number)?.let { pasos.put(d, it.toInt()) }
                    (j.opt("restingHeartRate") as? Number)?.let { rhr.put(d, it.toInt()) }
                }
            } catch (_: Exception) { }
        }
        return JSONObject().put("sueno", sueno).put("pasos", pasos).put("rhr", rhr)
    }
}
