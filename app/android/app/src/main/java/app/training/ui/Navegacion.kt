package app.training.ui

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Email
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier

/**
 * Tres destinos, sin menús escondidos:
 *  - **Dashboard**: exactamente el dashboard del repo (mismas pestañas dentro,
 *    como en la web), con el botón de actualizar y el aviso de cuándo se
 *    actualizó por última vez.
 *  - **Correo**: cuándo y a dónde se manda, y "enviar ahora".
 *  - **Ajustes**: objetivo, días, fuentes y privacidad.
 */
@Composable
fun Navegacion(estado: EstadoApp) {
    var destino by rememberSaveable { mutableStateOf("dashboard") }
    val snack = remember { SnackbarHostState() }
    val mensajeEstado by estado.mensaje.collectAsState()

    LaunchedEffect(mensajeEstado) {
        mensajeEstado?.let {
            snack.showSnackbar(it)
            estado.limpiarMensaje()
        }
    }

    Scaffold(
        snackbarHost = { SnackbarHost(snack) },
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = destino == "dashboard",
                    onClick = { destino = "dashboard" },
                    icon = { Icon(Icons.Filled.Home, contentDescription = "Dashboard") },
                    label = { Text("Dashboard") },
                )
                NavigationBarItem(
                    selected = destino == "correo",
                    onClick = { destino = "correo" },
                    icon = {
                        Icon(Icons.Filled.Email, contentDescription = "Correo")
                    },
                    label = { Text("Correo") },
                )
                NavigationBarItem(
                    selected = destino == "ajustes",
                    onClick = { destino = "ajustes" },
                    icon = { Icon(Icons.Filled.Settings, contentDescription = "Ajustes") },
                    label = { Text("Ajustes") },
                )
            }
        },
    ) { pad ->
        Box(Modifier.fillMaxSize().padding(pad)) {
            when (destino) {
                "dashboard" -> Dashboard(estado)
                "correo" -> PantallaCorreo(estado)
                else -> PantallaAjustes(estado)
            }
        }
    }
}
