package app.training

import android.content.Intent
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.lifecycle.lifecycleScope
import app.training.data.Fuentes
import app.training.data.Settings
import app.training.ui.App
import kotlinx.coroutines.launch

/**
 * Única actividad. Además de pintar la app, recibe la vuelta de OAuth (Strava)
 * por `app.training://oauth/strava?code=…&state=…` y se la pasa al canjeador.
 *
 * No hay pantalla de login ni de registro: si hay perfil guardado se abre el
 * dashboard; si no, el asistente. Todo lo demás vive en Compose.
 */
class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        setContent { App() }
        intent?.let { revisarIntents(it) }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        revisarIntents(intent)
    }

    private fun revisarIntents(intent: Intent?) {
        val data = intent?.data ?: return
        if (data.scheme != "app.training") return
        val proveedor = data.host ?: data.pathSegments.firstOrNull()
        if (proveedor == "oauth" || data.pathSegments.firstOrNull() == "oauth") {
            val nombre = data.pathSegments.getOrNull(1) ?: return
            when (nombre) {
                "strava" -> {
                    val code = data.getQueryParameter("code")
                    val state = data.getQueryParameter("state")
                    lifecycleScope.launch {
                        val clientId = Fuentes.from(Settings.read(this@MainActivity, Settings.Bloque.FUENTES)).stravaClientId
                        val msg = app.training.data.OAuthFlow.completarStrava(
                            this@MainActivity, code, state, clientId)
                        // Se avisa por el log y la UI lo detecta al refrescar el estado.
                        android.util.Log.i("OAuth", msg)
                    }
                }
            }
        }
    }
}
