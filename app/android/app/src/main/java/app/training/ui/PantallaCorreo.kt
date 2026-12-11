package app.training.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp

/**
 * Correo diario: el mismo que manda hoy el workflow de GitHub, pero enviado
 * desde el móvil por SMTP. Aquí se explica el precio de esa elección (Doze
 * puede retrasarlo) y se ofrece el envío inmediato para probarlo.
 */
@Composable
fun PantallaCorreo(estado: EstadoApp) {
    val cfg by estado.correo.collectAsState()
    var pass by remember { mutableStateOf("") }
    val tienePass by estado.tieneSmPass.collectAsState()
    val trabajando by estado.trabajando.collectAsState()

    Column(
        Modifier.verticalScroll(rememberScrollState()).padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Text("Correo diario", style = MaterialTheme.typography.headlineMedium)
        Text(
            "Se envía desde este móvil, con tu cuenta de correo. No hay servidor intermedio: si el " +
                "móvil está apagado o sin red a esa hora, ese día no llega.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Switch(checked = cfg.activo, onCheckedChange = {
                        estado.guardarCorreo(cfg.copy(activo = it))
                    })
                    Column(Modifier.padding(start = 8.dp)) {
                        Text("Enviar todos los días", style = MaterialTheme.typography.titleMedium)
                        Text("A la hora que elijas (aproximada si el móvil duerme).",
                            style = MaterialTheme.typography.bodyMedium)
                    }
                }
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = cfg.servidor, onValueChange = {
                            estado.guardarCorreo(cfg.copy(servidor = it))
                        },
                        label = { Text("Servidor SMTP") }, singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedTextField(
                        value = cfg.puerto.toString(), onValueChange = {
                            it.toIntOrNull()?.let { p -> estado.guardarCorreo(cfg.copy(puerto = p)) }
                        },
                        label = { Text("Puerto") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.weight(0.5f),
                    )
                }
                OutlinedTextField(
                    value = cfg.usuario, onValueChange = { estado.guardarCorreo(cfg.copy(usuario = it)) },
                    label = { Text("Tu correo (usuario SMTP)") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = pass, onValueChange = { pass = it },
                    label = { Text(if (tienePass) "Contraseña de aplicación (guardada)" else "Contraseña de aplicación") },
                    singleLine = true, visualTransformation = PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = cfg.destino, onValueChange = { estado.guardarCorreo(cfg.copy(destino = it)) },
                    label = { Text("Enviar a (vacío = a ti mismo)") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                OutlinedTextField(
                    value = cfg.hora, onValueChange = { estado.guardarCorreo(cfg.copy(hora = it)) },
                    label = { Text("Hora (HH:MM)") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth(),
                )
                Text(
                    "Gmail: activa la verificación en 2 pasos y crea una \"contraseña de aplicación\" " +
                        "(16 letras). No uses tu contraseña normal.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(10.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = {
                        estado.guardarSecreto("smtp_pass", pass)
                    }, enabled = pass.isNotBlank()) { Text("Guardar contraseña") }
                    Button(
                        onClick = { estado.enviarCorreoAhora() },
                        enabled = !trabajando && (tienePass || pass.isNotBlank()),
                    ) { Text(if (trabajando) "Enviando…" else "Enviar ahora") }
                }
            }
        }
        Text(
            "Consejo: si quieres el correo aunque el móvil esté apagado, sigue usando el workflow de " +
                "GitHub; esta app no sustituye a un servidor.",
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
    }
}
