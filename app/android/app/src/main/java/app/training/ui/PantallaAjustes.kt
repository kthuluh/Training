package app.training.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import app.training.data.DiaEntreno

/**
 * Todo lo que se configuró en el asistente, editable después, más las
 * operaciones que tienen que existir siempre en una app que guarda datos
 * sensibles: probar el motor, borrar todo y ver qué se guarda y dónde.
 */
@Composable
fun PantallaAjustes(estado: EstadoApp) {
    val perfil by estado.perfil.collectAsState()
    val fuentes by estado.fuentes.collectAsState()
    val estados by estado.estadosFuentes.collectAsState()
    val stravaOk by estado.stravaAutorizada.collectAsState()
    val ctx = LocalContext.current
    var borrarDialogo by remember { mutableStateOf(false) }

    Column(
        Modifier.verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("Ajustes", style = MaterialTheme.typography.headlineMedium)

        // ---------- Objetivo ----------
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Objetivo", style = MaterialTheme.typography.titleLarge)
                listOf(
                    "10K" to "10 km", "21K" to "Media maratón",
                    "maraton" to "Maratón", "mantenimiento" to "Mantenimiento",
                ).forEach { (id, etiqueta) ->
                    Row(
                        Modifier.fillMaxWidth().toggleable(id == perfil.objetivo, true, null) {
                            estado.guardarPerfil(perfil.copy(objetivo = id))
                        }.padding(vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Checkbox(id == perfil.objetivo, onCheckedChange = {
                            estado.guardarPerfil(perfil.copy(objetivo = id))
                        })
                        Text(etiqueta)
                    }
                }
                if (perfil.objetivo != "mantenimiento") {
                    OutlinedTextField(
                        value = perfil.fechaObjetivo ?: "", onValueChange = {
                            estado.guardarPerfil(perfil.copy(fechaObjetivo = it.ifBlank { null }))
                        },
                        label = { Text("Fecha de la carrera (AAAA-MM-DD)") },
                        singleLine = true, modifier = Modifier.fillMaxWidth(),
                    )
                }
            }
        }

        // ---------- Días ----------
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Días de entreno", style = MaterialTheme.typography.titleLarge)
                val nombres = listOf("L", "M", "X", "J", "V", "S", "D")
                // Scroll horizontal: siete botones no caben en un móvil estrecho
                // y cortarlos rompería el acceso al domingo.
                Row(
                    Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    nombres.forEachIndexed { dow, letra ->
                        val activo = perfil.dias.any { it.dow == dow }
                        OutlinedButton(
                            onClick = {
                                val nuevos = if (activo) perfil.dias.filter { it.dow != dow }
                                else perfil.dias + DiaEntreno(dow, tipoDe(dow, perfil.objetivo))
                                estado.guardarPerfil(perfil.copy(dias = nuevos.sortedBy { it.dow }))
                            },
                        ) { Text(letra) }
                    }
                }
                Text(
                    "Con 3–4 días el plan reparte fácil/calidad/tirada larga; si hay pocos días, " +
                        "el motor reduce el volumen en vez de amontonar sesiones.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }

        // ---------- Fuentes ----------
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Fuentes de datos", style = MaterialTheme.typography.titleLarge)
                estados.forEach { e ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text(if (e.conectada) "●" else "○",
                            color = if (e.conectada) MaterialTheme.colorScheme.secondary
                            else MaterialTheme.colorScheme.outline)
                        Column(Modifier.padding(start = 8.dp)) {
                            Text(e.nombre, style = MaterialTheme.typography.titleMedium)
                            Text(e.detalle, style = MaterialTheme.typography.bodyMedium)
                            e.aviso?.let {
                                Text(it, style = MaterialTheme.typography.bodyMedium,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                            }
                        }
                    }
                }
                if (estados.isEmpty()) {
                    Text(
                        "Aún no se ha sincronizado ninguna. Conecta abajo y pulsa \"Actualizar ahora\".",
                        style = MaterialTheme.typography.bodyMedium,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
                Spacer(Modifier.height(10.dp))
                var pass by remember { mutableStateOf("") }
                var usuario by remember { mutableStateOf("") }
                var tipo by remember { mutableStateOf<String?>(null) }

                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { tipo = "strava" }) { Text("Strava") }
                    OutlinedButton(onClick = { tipo = "coros" }) { Text("COROS") }
                    OutlinedButton(onClick = { tipo = "garmin" }) { Text("Garmin") }
                }
                when (tipo) {
                    "strava" -> {
                        Text(
                            if (stravaOk)
                                "Strava ya autorizado. Puedes volver a conectar si cambias de cuenta."
                            else
                                "Se abre el navegador para autorizar con tu cuenta de Strava (OAuth).",
                            style = MaterialTheme.typography.bodyMedium,
                        )
                        OutlinedTextField(
                            value = usuario, onValueChange = { usuario = it },
                            label = { Text("Tu Client ID de Strava") }, singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Text(
                            "Se crea gratis en strava.com/settings/api (Authorization Callback Domain: " +
                                "app.training). Sin client_secret: este APK no lleva secretos.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        Button(onClick = {
                            estado.guardarFuentes(fuentes.copy(stravaActiva = true, stravaClientId = usuario.trim()))
                            app.training.data.OAuthFlow.iniciarStrava(ctx, usuario.trim())
                        }, enabled = usuario.isNotBlank()) { Text("Abrir autorización") }
                    }
                    "coros" -> {
                        OutlinedTextField(
                            value = usuario, onValueChange = { usuario = it },
                            label = { Text("Email de COROS") }, singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = pass, onValueChange = { pass = it },
                            label = { Text("Contraseña de COROS") }, singleLine = true,
                            visualTransformation = PasswordVisualTransformation(),
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Button(onClick = {
                            estado.guardarSecreto("coros_pass", pass)
                            estado.guardarFuentes(fuentes.copy(corosActiva = true, corosEmail = usuario.trim()))
                        }, enabled = usuario.isNotBlank() && pass.isNotBlank()) { Text("Guardar y conectar") }
                        Text("Cifrada con el Keystore de Android; nunca sale del móvil.",
                            style = MaterialTheme.typography.bodyMedium)
                    }
                    "garmin" -> {
                        OutlinedTextField(
                            value = usuario, onValueChange = { usuario = it },
                            label = { Text("Email de Garmin") }, singleLine = true,
                            modifier = Modifier.fillMaxWidth(),
                        )
                        OutlinedTextField(
                            value = pass, onValueChange = { pass = it },
                            label = { Text("Contraseña de Garmin") }, singleLine = true,
                            visualTransformation = PasswordVisualTransformation(),
                            modifier = Modifier.fillMaxWidth(),
                        )
                        Button(onClick = {
                            estado.guardarSecreto("garmin_pass", pass)
                            estado.guardarFuentes(fuentes.copy(garminActiva = true, garminEmail = usuario.trim()))
                        }, enabled = usuario.isNotBlank() && pass.isNotBlank()) { Text("Guardar y conectar") }
                        Text(
                            "Garmin no tiene API pública: si tu cuenta usa MFA o bloquea el login, usa " +
                                "Strava como fuente y deja Garmin desconectado.",
                            style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        }

        // ---------- Motor ----------
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Motor de entrenamiento", style = MaterialTheme.typography.titleLarge)
                Text(
                    "El plan, las recomendaciones y el correo se calculan con el mismo Python que la " +
                        "web, dentro del móvil (Chaquopy). No hace red.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(8.dp))
                val ok = estado.motorOk.collectAsState().value
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { estado.probarMotor() }) { Text("Probar el motor") }
                    OutlinedButton(onClick = { estado.sincronizar() }) { Text("Actualizar ahora") }
                }
                ok?.let {
                    Text(
                        if (it) "Motor OK: plan, semanas y plantilla del dashboard cargados."
                        else "El motor no responde. Prueba a reinstalar la app o enviar un informe.",
                        color = if (it) MaterialTheme.colorScheme.secondary else MaterialTheme.colorScheme.error,
                        style = MaterialTheme.typography.bodyMedium,
                    )
                }
            }
        }

        // ---------- Privacidad ----------
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Privacidad", style = MaterialTheme.typography.titleLarge)
                Text(
                    "Todo se guarda en el almacenamiento privado de esta app: nada se sube, nada se " +
                        "comparte y no hay servidor. Los tokens y contraseñas van cifrados con el Keystore.",
                    style = MaterialTheme.typography.bodyMedium,
                )
                Spacer(Modifier.height(8.dp))
                OutlinedButton(onClick = { borrarDialogo = true }) { Text("Borrar todos mis datos") }
            }
        }

        if (borrarDialogo) {
            AlertDialog(
                onDismissRequest = { borrarDialogo = false },
                title = { Text("¿Borrar todo?") },
                text = {
                    Text("Se borran el perfil, los tokens, la última copia del dashboard y la contraseña " +
                        "del correo. Esto no se puede deshacer.")
                },
                confirmButton = {
                    TextButton(onClick = {
                        borrarDialogo = false
                        estado.borrarTodo()
                    }) { Text("Borrar") }
                },
                dismissButton = {
                    TextButton(onClick = { borrarDialogo = false }) { Text("Cancelar") }
                },
            )
        }
    }
}
