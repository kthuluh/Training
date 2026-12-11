package app.training.data

import android.content.Context

/**
 * Flujo OAuth de Strava de principio a fin, con PKCE y sin `client_secret`.
 *
 *  1. `iniciarStrava` genera `state` + `verifier`, los guarda y abre el navegador.
 *  2. El sistema devuelve `app.training://oauth/strava?code=…&state=…` a
 *     [MainActivity], que llama a `completarStrava`.
 *  3. Si el `state` no coincide con el guardado, se descarta (evita que otra app
 *     o una pestaña antigua inyecte un código).
 *
 * El `refresh_token` se guarda cifrado; a partir de ahí la app renueva el
 * `access_token` sola en cada sincronización.
 */
object OAuthFlow {
    private const val PREF = "oauth_tmp"
    private const val KEY_STATE = "state"
    private const val KEY_VERIFIER = "verifier"
    private const val KEY_PROVEEDOR = "proveedor"

    fun iniciarStrava(ctx: Context, clientId: String) {
        val pkce = OAuth.nuevoPkce()
        val state = OAuth.nuevoState()
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
            .putString(KEY_STATE, state)
            .putString(KEY_VERIFIER, pkce.verifier)
            .putString(KEY_PROVEEDOR, "strava")
            .apply()
        OAuth.abrir(ctx, OAuth.stravaAutorizacion(clientId, state, pkce.challenge))
    }

    /**
     * Canjea el código al volver del navegador. Devuelve un mensaje para la UI
     * (nunca lanza: la actividad que la llama no puede permitirse un crash).
     */
    suspend fun completarStrava(ctx: Context, code: String?, state: String?, clientId: String): String {
        val prefs = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE)
        val esperado = prefs.getString(KEY_STATE, null)
        val verifier = prefs.getString(KEY_VERIFIER, null)
        prefs.edit().clear().apply()
        if (code.isNullOrBlank() || esperado == null || state != esperado || verifier == null) {
            return "Autorización cancelada o no válida. Inténtalo otra vez."
        }
        return try {
            val tokens = Strava.canjearCodigo(clientId, code, verifier)
            Fuentes.guardarStrava(ctx, tokens)
            val nombre = tokens.atleta?.optString("firstname").orEmpty()
            "Strava conectado${if (nombre.isNotBlank()) " ($nombre)" else ""}"
        } catch (e: Exception) {
            "Strava: ${e.message}"
        }
    }

    /**
     * Refresh del token guardado (lo llama [Fuentes] antes de pedir actividades).
     * El token nuevo se persiste solo si Strava manda uno distinto.
     */
    suspend fun accessToken(ctx: Context, clientId: String): String {
        val refresh = Secretos.get(ctx, "strava_refresh")
            ?: throw IllegalStateException("Strava no está autorizado")
        val tokens = Strava.refrescar(clientId, refresh)
        if (tokens.refresh.isNotBlank() && tokens.refresh != refresh) Fuentes.guardarStrava(ctx, tokens)
        return tokens.access
    }
}
