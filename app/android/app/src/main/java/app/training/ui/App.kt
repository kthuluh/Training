package app.training.ui

import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalContext

/** Rutas de la app: el asistente solo la primera vez (si no hay perfil). */
@Composable
fun App() {
    val ctx = LocalContext.current
    val estado = remember { EstadoApp(ctx) }
    val cargando by estado.cargando.collectAsState()

    LaunchedEffect(Unit) { estado.cargar() }
    if (cargando) {
        PantallaCarga()
        return
    }
    TemaEntrenamiento {
        if (!estado.hayPerfil) {
            Asistente(estado)
        } else {
            Navegacion(estado)
        }
    }
}
