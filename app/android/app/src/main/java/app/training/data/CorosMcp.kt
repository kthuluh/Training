package app.training.data

import org.json.JSONArray
import org.json.JSONObject

/**
 * Cliente mínimo del **MCP oficial de COROS** (mcp.coros.com), portado de
 * `scripts/coros_mcp.py`, para dos cosas que la API de EvoLab no da: **horas de
 * sueño** y **pasos diarios**.
 *
 * Flujo: refresh token → access token (OAuth) → initialize → tools/list →
 * tools/call con `querySleepData` / `queryDailyHealthData`. El parseo es
 * deliberadamente tolerante (minutos/segundos/horas, fechas YYYYMMDD o ISO,
 * listas anidadas) porque COROS no documenta la forma exacta: si un día cambia,
 * se devuelve lo que se pueda leer en vez de romper el dashboard.
 *
 * El refresh token se guarda cifrado en [Secretos] y se renueva en cada uso.
 */
object CorosMcp {
    private const val DEFAULT_ISSUER = "https://mcpeu.coros.com"

    class ErrorMcp(mensaje: String, val reunir: Boolean = false) : Exception(mensaje)

    /** Un POST JSON con cabeceras (se usa para refresh y para MCP). */
    private suspend fun post(url: String, cuerpo: String, headers: Map<String, String>): Http.Resp =
        Http.postJson(url, cuerpo, headers + ("Content-Type" to "application/json"))

    data class Tokens(val access: String, val refresh: String?)

    suspend fun refresh(issuer: String, clientId: String, refreshToken: String): Tokens {
        val url = "${issuer.trimEnd('/')}/oauth2/token"
        val form = mapOf(
            "grant_type" to "refresh_token",
            "refresh_token" to refreshToken,
            "client_id" to clientId,
        )
        val resp = Http.postForm(url, form, headers = mapOf("Accept" to "application/json"))
        if (!resp.ok()) {
            throw ErrorMcp("COROS MCP no renovó el token (HTTP ${resp.code}). Hay que volver a autorizar.", reunir = true)
        }
        val j = resp.json()
        val access = j.optString("access_token")
        if (access.isBlank()) throw ErrorMcp("COROS MCP devolvió un token vacío", reunir = true)
        return Tokens(access, j.optString("refresh_token").takeIf { it.isNotBlank() })
    }

    private suspend fun rpc(issuer: String, access: String, cuerpo: JSONObject): JSONObject {
        val resp = post(
            "${issuer.trimEnd('/')}/mcp",
            cuerpo.toString(),
            mapOf("Authorization" to "Bearer $access", "Accept" to "application/json, text/event-stream"),
        )
        if (!resp.ok()) throw ErrorMcp("COROS MCP HTTP ${resp.code}")
        val texto = resp.body.trim()
        // Puede volver como JSON o como un único evento SSE ("data: {...}").
        val json = if (texto.startsWith("{")) texto else
            texto.lineSequence().firstOrNull { it.startsWith("data:") }?.removePrefix("data:")?.trim()
                ?: throw ErrorMcp("COROS MCP devolvió algo que no es JSON")
        return JSONObject(json)
    }

    private suspend fun iniciar(issuer: String, access: String) {
        rpc(issuer, access, JSONObject().apply {
            put("jsonrpc", "2.0"); put("id", 1); put("method", "initialize")
            put("params", JSONObject().apply {
                put("protocolVersion", "2025-03-26")
                put("capabilities", JSONObject())
                put("clientInfo", JSONObject().put("name", "training-android").put("version", "1.0"))
            })
        })
    }

    private suspend fun herramienta(issuer: String, access: String, nombre: String, args: JSONObject): JSONArray {
        val r = rpc(issuer, access, JSONObject().apply {
            put("jsonrpc", "2.0"); put("id", 2); put("method", "tools/call")
            put("params", JSONObject().put("name", nombre).put("arguments", args))
        })
        val content = r.optJSONObject("result")?.optJSONArray("content") ?: return JSONArray()
        // El contenido llega como [{type:"text", text:"{...json...}"}]
        for (i in 0 until content.length()) {
            val t = content.getJSONObject(i).optString("text")
            if (t.isBlank()) continue
            return try {
                val parsed = JSONObject(t)
                parsed.optJSONArray("days") ?: parsed.optJSONArray("list") ?: parsed.optJSONArray("data") ?: JSONArray().put(parsed)
            } catch (e: Exception) {
                JSONArray()
            }
        }
        return JSONArray()
    }

    private fun horasDe(nodo: JSONObject): Double? {
        for (clave in listOf("sleepHours", "totalSleepHours", "durationHours", "hours")) {
            (nodo.opt(clave) as? Number)?.let { return it.toDouble() }
        }
        for (clave in listOf("sleepDuration", "totalSleep", "duration", "sleepTime")) {
            (nodo.opt(clave) as? Number)?.let { v ->
                val d = v.toDouble()
                // Heurística documentada en coros_mcp.py: > 24 → minutos, > 600 → segundos.
                return when {
                    d > 86400 -> d / 86400.0
                    d > 600 -> d / 3600.0
                    d > 24 -> d / 60.0
                    else -> d
                }
            }
        }
        return null
    }

    private fun fechaDe(nodo: JSONObject): String? {
        for (clave in listOf("date", "day", "happenDay", "startTime", "timestamp")) {
            val v = nodo.opt(clave) ?: continue
            val s = v.toString()
            if (s.length == 8 && s.all { it.isDigit() }) return "${s.substring(0, 4)}-${s.substring(4, 6)}-${s.substring(6, 8)}"
            if (s.length >= 10 && s[4] == '-') return s.substring(0, 10)
            (v as? Number)?.let {
                val ms = if (it.toLong() > 1e12) it.toLong() else it.toLong() * 1000
                return java.time.Instant.ofEpochMilli(ms).atZone(java.time.ZoneId.systemDefault()).toLocalDate().toString()
            }
        }
        return null
    }

    class Datos(val sueno: Map<String, Double>, val pasos: Map<String, Int>)

    /** Descarga sueño y pasos de los últimos [dias]. Tolera que falte cualquiera de los dos. */
    suspend fun descargar(issuer: String, clientId: String, refreshToken: String, dias: Int = 120): Datos {
        val tokens = refresh(issuer, clientId, refreshToken)
        val access = tokens.access
        iniciar(issuer, access)
        val desde = java.time.LocalDate.now().minusDays((dias - 1).toLong()).toString()
        val sueno = linkedMapOf<String, Double>()
        val pasos = linkedMapOf<String, Int>()
        for (nombre in listOf("querySleepData", "queryDailyHealthData")) {
            val filas = try {
                herramienta(issuer, access, nombre, JSONObject().put("startDate", desde))
            } catch (e: Exception) {
                continue
            }
            for (i in 0 until filas.length()) {
                val nodo = filas.optJSONObject(i) ?: continue
                val fecha = fechaDe(nodo) ?: continue
                if (nombre == "querySleepData") {
                    horasDe(nodo)?.let { if (it in 1.0..14.0) sueno[fecha] = it }
                } else {
                    (nodo.opt("steps") as? Number)?.toInt()?.let { if (it in 100..100000) pasos[fecha] = it }
                }
            }
        }
        if (sueno.isEmpty() && pasos.isEmpty()) {
            throw ErrorMcp("El MCP oficial no devolvió ni sueño ni pasos (¿la cuenta no los expone?)")
        }
        return Datos(sueno, pasos)
    }
}
