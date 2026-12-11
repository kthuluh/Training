package app.training.data

import org.json.JSONArray
import org.json.JSONObject

/** Un día de entrenamiento elegido por el usuario (0 = lunes … 6 = domingo). */
data class DiaEntreno(val dow: Int, val tipo: String) // facil | calidad | larga | fuerza | descanso

/** Lo que se pregunta en el asistente de primer arranque y luego en Ajustes. */
data class Perfil(
    val objetivo: String,          // "10K" | "21K" | "maraton" | "mantenimiento"
    val fechaObjetivo: String?,    // "2027-04-25" o null
    val marcaDistancia: String?,   // "10K" | "21K" | null
    val marcaSegundos: Int?,       // 2940 = 49:00
    val dias: List<DiaEntreno>,
    val pesoKg: Double?,
    val fcReposo: Int?,
    val fcMax: Int?,
    val nombre: String,
) {
    fun toJson(): String = JSONObject().apply {
        put("objetivo", objetivo)
        put("fecha_objetivo", fechaObjetivo)
        put("marca_distancia", marcaDistancia)
        put("marca_segundos", marcaSegundos)
        put("peso_kg", pesoKg)
        put("fc_reposo", fcReposo)
        put("fc_max", fcMax)
        put("nombre", nombre)
        put("dias", JSONArray().apply {
            dias.forEach { d -> put(JSONObject().put("dow", d.dow).put("tipo", d.tipo)) }
        })
    }.toString()

    companion object {
        val VACIO = Perfil("mantenimiento", null, null, null, emptyList(), null, null, null, "")
        fun from(json: String): Perfil = try {
            val o = JSONObject(json)
            val dias = mutableListOf<DiaEntreno>()
            o.optJSONArray("dias")?.let { arr ->
                for (i in 0 until arr.length()) {
                    val d = arr.getJSONObject(i)
                    dias += DiaEntreno(d.optInt("dow"), d.optString("tipo", "facil"))
                }
            }
            Perfil(
                objetivo = o.optString("objetivo", "mantenimiento"),
                fechaObjetivo = o.optString("fecha_objetivo").takeIf { it.isNotBlank() && it != "null" },
                marcaDistancia = o.optString("marca_distancia").takeIf { it.isNotBlank() && it != "null" },
                marcaSegundos = o.optInt("marca_segundos").takeIf { o.has("marca_segundos") && !o.isNull("marca_segundos") },
                dias = dias,
                pesoKg = o.optDouble("peso_kg").takeIf { !o.isNaN() },
                fcReposo = o.optInt("fc_reposo").takeIf { it > 0 },
                fcMax = o.optInt("fc_max").takeIf { it > 0 },
                nombre = o.optString("nombre", ""),
            )
        } catch (e: Exception) {
            VACIO
        }

        fun esManteniniento(p: Perfil) = p.objetivo == "mantenimiento" || p.objetivo.isBlank()
    }
}

/** Credenciales y estado de cada plataforma. Los secretos NO van en este JSON. */
data class Fuentes(
    val stravaActiva: Boolean,
    val stravaClientId: String,
    val corosActiva: Boolean,
    val corosEmail: String,
    val corosRegion: String,          // eu | en | cn
    val corosMcpActiva: Boolean,
    val garminActiva: Boolean,
    val garminEmail: String,
) {
    fun toJson(): String = JSONObject().apply {
        put("strava_activa", stravaActiva)
        put("strava_client_id", stravaClientId)
        put("coros_activa", corosActiva)
        put("coros_email", corosEmail)
        put("coros_region", corosRegion)
        put("coros_mcp_activa", corosMcpActiva)
        put("garmin_activa", garminActiva)
        put("garmin_email", garminEmail)
    }.toString()

    companion object {
        val VACIO = Fuentes(false, "", false, "", "eu", false, false, "")
        fun from(json: String): Fuentes = try {
            val o = JSONObject(json)
            Fuentes(
                stravaActiva = o.optBoolean("strava_activa"),
                stravaClientId = o.optString("strava_client_id"),
                corosActiva = o.optBoolean("coros_activa"),
                corosEmail = o.optString("coros_email"),
                corosRegion = o.optString("coros_region", "eu"),
                corosMcpActiva = o.optBoolean("coros_mcp_activa"),
                garminActiva = o.optBoolean("garmin_activa"),
                garminEmail = o.optString("garmin_email"),
            )
        } catch (e: Exception) {
            VACIO
        }
    }
}

/** Configuración del correo diario. La contraseña vive cifrada en [Secretos]. */
data class CorreoConfig(
    val activo: Boolean,
    val servidor: String,
    val puerto: Int,
    val usuario: String,
    val destino: String,
    val hora: String,        // "07:00"
    val diasSemana: Set<Int>, // 1=lunes … 7=domingo (ISO)
) {
    fun toJson(): String = JSONObject().apply {
        put("activo", activo)
        put("servidor", servidor)
        put("puerto", puerto)
        put("usuario", usuario)
        put("destino", destino)
        put("hora", hora)
        put("dias", JSONArray(diasSemana.sorted()))
    }.toString()

    companion object {
        val VACIO = CorreoConfig(false, "smtp.gmail.com", 587, "", "", "07:00", (1..7).toSet())
        fun from(json: String): CorreoConfig = try {
            val o = JSONObject(json)
            val dias = mutableSetOf<Int>()
            o.optJSONArray("dias")?.let { for (i in 0 until it.length()) dias += it.getInt(i) }
            CorreoConfig(
                activo = o.optBoolean("activo"),
                servidor = o.optString("servidor", "smtp.gmail.com"),
                puerto = o.optInt("puerto", 587),
                usuario = o.optString("usuario"),
                destino = o.optString("destino"),
                hora = o.optString("hora", "07:00"),
                diasSemana = dias.ifEmpty { (1..7).toSet() },
            )
        } catch (e: Exception) {
            VACIO
        }
    }
}
