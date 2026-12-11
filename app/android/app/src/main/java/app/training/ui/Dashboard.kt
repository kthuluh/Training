package app.training.ui

import android.annotation.SuppressLint
import android.view.ViewGroup
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView

/**
 * El dashboard, tal cual el de la web (mismo HTML generado por el motor), en un
 * WebView **local** que solo carga el HTML de la caché de la app.
 *
 * Detalles que importan:
 *  - `loadDataWithBaseURL` con un origen propio y sin acceso a ficheros: el HTML
 *    no puede leer nada del disco ni navegar fuera; los enlaces externos se
 *    abren en el navegador (no dentro de la app).
 *  - Chart.js va servido **desde el propio HTML** (vendorizado) en vez del CDN:
 *    con el móvil sin cobertura el dashboard se vería a medias.
 *  - Si no hay HTML todavía (primera vez sin red), se dice y se ofrece reintentar
 *    en vez de dejar una pantalla en blanco.
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun Dashboard(estado: EstadoApp) {
    val html by estado.html.collectAsState()
    val trabajando by estado.trabajando.collectAsState()
    val fecha by estado.fechaDashboard.collectAsState()
    val notas by estado.notas.collectAsState()
    val ctx = LocalContext.current

    Column(Modifier.fillMaxSize()) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text("Dashboard", style = MaterialTheme.typography.titleLarge)
                Text(
                    when {
                        trabajando -> "Actualizando con tus datos…"
                        fecha != null -> "Actualizado el ${fecha} · todo en este móvil"
                        else -> "Aún sin datos"
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            if (trabajando) CircularProgressIndicator(Modifier.padding(8.dp))
            else IconButton(onClick = { estado.sincronizar() }) {
                Icon(Icons.Filled.Refresh, contentDescription = "Actualizar ahora")
            }
        }
        if (trabajando) LinearProgressIndicator(Modifier.fillMaxWidth())
        if (notas.any { it.startsWith("⚠") }) {
            Text(
                notas.first { it.startsWith("⚠") },
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.error,
                modifier = Modifier.padding(horizontal = 16.dp),
            )
        }
        Box(Modifier.fillMaxSize()) {
            val cuerpo = html
            if (cuerpo.isNullOrBlank()) {
                Column(
                    Modifier.fillMaxSize().padding(24.dp),
                    verticalArrangement = androidx.compose.foundation.layout.Arrangement.Center,
                    horizontalAlignment = Alignment.CenterHorizontally,
                ) {
                    Text("Todavía no hay dashboard.", style = MaterialTheme.typography.titleMedium)
                    Text(
                        "Conéctate una vez para descargar tus entrenos; después se actualiza solo cada mañana.",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                    androidx.compose.material3.Button(onClick = { estado.sincronizar() }) {
                        Text("Descargar ahora")
                    }
                }
            } else {
                AndroidView(
                    modifier = Modifier.fillMaxSize(),
                    factory = { contexto ->
                        WebView(contexto).apply {
                            layoutParams = ViewGroup.LayoutParams(
                                ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT)
                            settings.javaScriptEnabled = true
                            settings.domStorageEnabled = false
                            settings.allowFileAccess = false
                            settings.allowContentAccess = false
                            settings.blockNetworkLoads = true  // el HTML ya lleva sus datos
                            webViewClient = object : WebViewClient() {
                                override fun shouldOverrideUrlLoading(
                                    view: WebView?, url: String?,
                                ): Boolean {
                                    if (url != null && (url.startsWith("http://") || url.startsWith("https://"))) {
                                        try {
                                            ctx.startActivity(android.content.Intent(
                                                android.content.Intent.ACTION_VIEW,
                                                android.net.Uri.parse(url)))
                                        } catch (_: Exception) { }
                                        return true
                                    }
                                    return false
                                }
                            }
                        }
                    },
                    update = { w ->
                        // Solo se recarga cuando cambia el HTML (no en cada
                        // recomposición). La URL base es un origen propio y
                        // `null` como encoding: el HTML ya trae su charset.
                        val huella = cuerpo.hashCode()
                        if (w.tag != huella) {
                            w.tag = huella
                            w.loadDataWithBaseURL("https://local.training.app/", cuerpo, "text/html", null, null)
                        }
                    },
                )
            }
        }
    }
}
