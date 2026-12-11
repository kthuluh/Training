package app.training.data

import org.json.JSONArray
import org.json.JSONObject

/**
 * Conector de **Strava** (API oficial v3), con OAuth 2.0 + PKCE.
 *
 * Lo que la app pide y por qué:
 *  - `activity:read_all` para ver todo el historial, no solo lo público;
 *  - `read_all` para el perfil y los totales.
 *
 * El refresh token caduca a los 6 meses **si no se usa**; al usarlo se renueva,
 * así que la app lo refresca en cada sincronización y guarda el nuevo (cifrado).
 * Los `client_secret` de tu propia app de Strava no viajan: con PKCE no hace
 * falta, y eso es justo lo que permite distribuir un APK sin secretos dentro.
 */
object Strava {
    const val API = "https://www.strava.com/api/v3"
    private const val TOKEN_URL = "https://www.strava.com/oauth/token"

    class ErrorStrava(mensaje: String, val reunir: Boolean = false) : Exception(mensaje)

    class Tokens(val access: String, val refresh: String, val expiresAt: Long, val atleta: JSONObject?)

    suspend fun canjearCodigo(clientId: String, code: String, verifier: String): Tokens {
        val resp = Http.postForm(
            TOKEN_URL,
            mapOf(
                "client_id" to clientId,
                "code" to code,
                "code_verifier" to verifier,
                "grant_type" to "authorization_code",
            ),
        )
        if (!resp.ok()) throw ErrorStrava("Strava no canjeó el código (HTTP ${resp.code}). Prueba a reconectar.")
        return leer(resp.json())
    }

    suspend fun refrescar(clientId: String, refresh: String): Tokens {
        val resp = Http.postForm(
            TOKEN_URL,
            mapOf(
                "client_id" to clientId,
                "refresh_token" to refresh,
                "grant_type" to "refresh_token",
            ),
        )
        if (!resp.ok()) {
            throw ErrorStrava("Strava no renovó el token (HTTP ${resp.code}): hay que volver a conectar.", reunir = true)
        }
        return leer(resp.json())
    }

    private fun leer(j: JSONObject): Tokens {
        val access = j.optString("access_token")
        if (access.isBlank()) throw ErrorStrava("Strava devolvió un token vacío")
        return Tokens(
            access = access,
            refresh = j.optString("refresh_token"),
            expiresAt = j.optLong("expires_at", 0L),
            atleta = j.optJSONObject("athlete"),
        )
    }

    /**
     * Actividades de los últimos [dias], con las vueltas de las que parecen
     * series o carreras (el motor las usa para el análisis de ritmos).
     * Devuelve la misma forma que la API de Strava: el motor Python solo necesita
     * los campos `name`, `sport_type`, `distance`, `moving_time`, `start_date_local`…
     */
    suspend fun actividades(tokens: Tokens, dias: Int = 365): List<JSONObject> {
        val hasta = System.currentTimeMillis() / 1000
        val desde = hasta - dias.toLong() * 86400
        val salida = mutableListOf<JSONObject>()
        var pagina = 1
        while (pagina <= 12) {
            val resp = Http.get(
                "$API/athlete/activities?after=$desde&before=$hasta&per_page=200&page=$pagina",
                bearer = tokens.access,
            )
            if (resp.code == 401) throw ErrorStrava("El token de Strava ha caducado", reunir = true)
            if (!resp.ok()) throw ErrorStrava("Strava respondió HTTP ${resp.code} al listar actividades")
            val arr = JSONArray(resp.body.ifBlank { "[]" })
            if (arr.length() == 0) break
            for (i in 0 until arr.length()) {
                val a = arr.optJSONObject(i) ?: continue
                // Solo las que aportan algo al plan: a pie o fuerza.
                val tipo = a.optString("sport_type", a.optString("type", "")).lowercase()
                if (tipo in TIPOS_CON_VUELTAS || tipo.contains("run") || tipo.contains("walk") || tipo.contains("hike")) {
                    if (a.optDouble("distance", 0.0) > 8000) {
                        a.put("laps", vueltas(tokens.access, a.optLong("id")))
                    }
                }
                salida += a
            }
            if (arr.length() < 200) break
            pagina += 1
        }
        return salida
    }

    private val TIPOS_CON_VUELTAS = setOf("run", "trailrun", "virtualrun", "walk", "hike")

    private suspend fun vueltas(access: String, id: Long): JSONArray? = try {
        val resp = Http.get("$API/activities/$id/laps", bearer = access)
        if (resp.ok()) JSONArray(resp.body) else null
    } catch (e: Exception) {
        null // sin vueltas se sigue: solo se pierde el detalle de ritmos
    }

    /** Resumen para el correo (mismo texto que `daily_brief.get_strava_summary`). */
    fun resumen(acts: List<JSONObject>, hoy: java.time.LocalDate): JSONObject {
        val ayer = acts.firstOrNull {
            it.optString("start_date_local").startsWith(hoy.minusDays(1).toString())
        }
        val desde = hoy.minusDays(7).toString()
        val semana = acts.filter { it.optString("start_date_local").take(10) >= desde }
            .sumOf { it.optDouble("distance", 0.0) } / 1000.0
        val texto = if (ayer == null) "Sin actividades ayer."
        else {
            val km = ayer.optDouble("distance", 0.0) / 1000
            val min = ayer.optDouble("moving_time", 0.0) / 60
            val ritmo = if (km > 0.1) min / km else 0.0
            "${ayer.optString("name")} (${ayer.optString("sport_type")}): " +
                "%.1f km, %d:%02d/km".format(km, (ritmo).toInt(), ((ritmo * 60) % 60).toInt())
        }
        return JSONObject().put("yesterday", texto).put("week_km", Math.round(semana * 10) / 10.0)
    }
}
