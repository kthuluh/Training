package app.training.data

import java.time.LocalDate

/** Resultado de una sincronización: lo que la UI y el correo necesitan. */
data class Sincronizacion(
    val ok: Boolean,
    val hoy: LocalDate,
    val html: String?,
    val notas: List<String>,
    val actividades: List<org.json.JSONObject>,
    val coros: String?,          // coros_data.json ya fusionado (o null)
    val raceLog: String,         // memoria de carreras para la próxima vez
    val resumenStrava: String?,  // para el correo: resumen de ayer/semana
    val error: String? = null,
    val estados: List<EstadoFuente> = emptyList(),
)

/** Estado de cada fuente, para pintarlo en Ajustes sin mentir. */
data class EstadoFuente(
    val id: String,              // strava | coros | coros_mcp | garmin
    val nombre: String,
    val conectada: Boolean,
    val detalle: String,
    val aviso: String? = null,
)
