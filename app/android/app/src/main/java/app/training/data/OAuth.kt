package app.training.data

import android.content.Context
import android.content.Intent
import android.net.Uri
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/**
 * OAuth 2.0 con PKCE para Strava y COROS (MCP). El truco para no necesitar
 * servidor de retorno: redirect URI personalizada
 * `app.training://oauth/<proveedor>`, que Android entrega a la app.
 *
 * El `state` va en DataStore y se comprueba al volver: si no cuadra, se
 * descarta la respuesta (evita CSRF y respuestas cruzadas entre proveedores).
 */
object OAuth {
    const val SCHEME = "app.training"

    fun redirect(proveedor: String) = "$SCHEME://oauth/$proveedor"

    class Pkce(val verifier: String, val challenge: String)

    fun nuevoPkce(): Pkce {
        val bytes = ByteArray(32).also { SecureRandom().nextBytes(it) }
        val verifier = (Base64.getUrlEncoder().withoutPadding().encodeToString(bytes))
            .filter { it.isLetterOrDigit() || it in "-._~" }
            .take(64)
        val digest = MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray())
        val challenge = Base64.getUrlEncoder().withoutPadding().encodeToString(digest)
        return Pkce(verifier, challenge)
    }

    fun nuevoState(): String =
        Base64.getUrlEncoder().withoutPadding()
            .encodeToString(ByteArray(16).also { SecureRandom().nextBytes(it) })

    /** Abre el navegador del sistema (no un WebView: el usuario ve la URL real). */
    fun abrir(context: Context, url: String) {
        context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
    }

    fun stravaAutorizacion(clientId: String, state: String, challenge: String, scope: String = "read_all,activity:read_all"): String {
        val params = listOf(
            "client_id" to clientId,
            "redirect_uri" to redirect("strava"),
            "response_type" to "code",
            "approval_prompt" to "auto",
            "scope" to scope,
            "state" to state,
            "code_challenge" to challenge,
            "code_challenge_method" to "S256",
        ).joinToString("&") { "${Uri.encode(it.first)}=${Uri.encode(it.second)}" }
        return "https://www.strava.com/oauth/authorize?$params"
    }
}
