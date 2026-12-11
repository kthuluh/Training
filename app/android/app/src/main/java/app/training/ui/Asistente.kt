package app.training.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.Checkbox
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import app.training.data.DiaEntreno
import app.training.data.Fuentes
import app.training.data.Perfil

/**
 * Primer arranque, en cuatro pasos cortos. El objetivo no es pedir todo lo
 * posible, sino lo **necesario** para que el dashboard tenga sentido:
 *
 *  1. Objetivo (con la opción explícita de "mantenimiento", que no exige nada).
 *  2. Días que puedes entrenar (los que no marques serán descanso).
 *  3. Plataformas (opcional, se pueden dejar todas sin conectar).
 *  4. Privacidad: se explica en la propia pantalla, antes de conectar nada.
 *
 * Todo lo que se escribe se queda en el móvil; no hay "Crear cuenta", ni email
 * obligatorio, ni servidor.
 */
@Composable
fun Asistente(estado: EstadoApp) {
    var paso by remember { mutableStateOf(0) }
    var objetivo by remember { mutableStateOf("21K") }
    var fechaObjetivo by remember { mutableStateOf("") }
    var marcaDist by remember { mutableStateOf("") }
    var marcaTiempo by remember { mutableStateOf("") }
    var dias by remember { mutableStateOf(setOf(0, 2, 3, 6)) }
    var fuentes by remember { mutableStateOf(Fuentes.VACIO) }
    var passCoros by remember { mutableStateOf("") }
    var passGarmin by remember { mutableStateOf("") }
    var peso by remember { mutableStateOf("") }
    var fcReposo by remember { mutableStateOf("") }
    var fcMax by remember { mutableStateOf("") }
    var nombre by remember { mutableStateOf("") }

    Scaffold { pad ->
        Column(
            Modifier
                .fillMaxSize()
                .padding(pad)
                .padding(horizontal = 20.dp)
                .verticalScroll(rememberScrollState()),
        ) {
            Spacer(Modifier.height(24.dp))
            Text("Tu entrenamiento, solo en tu móvil", style = MaterialTheme.typography.headlineMedium)
            Spacer(Modifier.height(6.dp))
            Text(
                "Sin cuentas ni servidores: los datos se guardan aquí y los borras cuando quieras.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(16.dp))
            LinearProgressIndicator(
                progress = { (paso + 1) / 4f },
                modifier = Modifier.fillMaxWidth(),
            )
            Spacer(Modifier.height(20.dp))

            when (paso) {
                0 -> TarjetaObjetivo(
                    objetivo, { objetivo = it }, fechaObjetivo, { fechaObjetivo = it },
                    marcaDist, { marcaDist = it }, marcaTiempo, { marcaTiempo = it },
                )
                1 -> TarjetaDias(dias) { dias = it }
                2 -> TarjetaFuentes(
                    fuentes, { fuentes = it }, passCoros, { passCoros = it },
                    passGarmin, { passGarmin = it },
                )
                else -> TarjetaPrivacidadYPerfil(
                    peso, { peso = it }, fcReposo, { fcReposo = it }, fcMax, { fcMax = it },
                    nombre, { nombre = it },
                )
            }

            Spacer(Modifier.height(24.dp))
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                if (paso > 0) TextButton(onClick = { paso -= 1 }) { Text("Atrás") } else Spacer(Modifier.height(1.dp))
                Button(
                    onClick = {
                        if (paso < 3) {
                            paso += 1
                        } else {
                            if (passCoros.isNotBlank()) estado.guardarSecreto("coros_pass", passCoros)
                            if (passGarmin.isNotBlank()) estado.guardarSecreto("garmin_pass", passGarmin)
                            estado.guardarFuentes(fuentes)
                            estado.guardarPerfil(
                                Perfil(
                                    objetivo = objetivo,
                                    fechaObjetivo = fechaObjetivo.ifBlank { null },
                                    marcaDistancia = marcaDist.ifBlank { null },
                                    marcaSegundos = parseTiempo(marcaTiempo),
                                    dias = dias.map { DiaEntreno(it, tipoDe(it, objetivo)) },
                                    pesoKg = peso.replace(",", ".").toDoubleOrNull(),
                                    fcReposo = fcReposo.toIntOrNull(),
                                    fcMax = fcMax.toIntOrNull(),
                                    nombre = nombre,
                                )
                            ) { estado.sincronizar() }
                        }
                    },
                ) { Text(if (paso < 3) "Siguiente" else "Crear mi dashboard") }
            }
            Spacer(Modifier.height(32.dp))
        }
    }
}

/** 10K → fácil/calidad/larga; 21K y maratón igual; mantenimiento, todo fácil. */
fun tipoDe(dow: Int, objetivo: String): String = when {
    objetivo == "mantenimiento" -> "facil"
    dow == 6 -> "larga"
    dow == 2 -> "calidad"
    else -> "facil"
}

fun parseTiempo(texto: String): Int? {
    val limpio = texto.trim().replace('.', ':')
    val partes = limpio.split(":").mapNotNull { it.toIntOrNull() }
    return when (partes.size) {
        2 -> partes[0] * 60 + partes[1]
        3 -> partes[0] * 3600 + partes[1] * 60 + partes[2]
        else -> null
    }
}

@Composable
private fun TarjetaObjetivo(
    objetivo: String, setObjetivo: (String) -> Unit,
    fecha: String, setFecha: (String) -> Unit,
    marcaDist: String, setMarcaDist: (String) -> Unit,
    marcaTiempo: String, setMarcaTiempo: (String) -> Unit,
) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Text("¿Para qué entrenas?", style = MaterialTheme.typography.titleLarge)
            Spacer(Modifier.height(12.dp))
            listOf(
                "10K" to "Mejorar en 10 km",
                "21K" to "Media maratón",
                "maraton" to "Maratón",
                "mantenimiento" to "Solo mantenerme (sin objetivo)",
            ).forEach { (id, etiqueta) ->
                Row(
                    Modifier
                        .fillMaxWidth()
                        .toggleable(selected = objetivo == id, enabled = true, role = null) { setObjetivo(id) }
                        .padding(vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Checkbox(checked = objetivo == id, onCheckedChange = { setObjetivo(id) })
                    Text(etiqueta)
                }
            }
            if (objetivo != "mantenimiento") {
                Spacer(Modifier.height(10.dp))
                OutlinedTextField(
                    value = fecha, onValueChange = setFecha,
                    label = { Text("Fecha de la carrera (AAAA-MM-DD, opcional)") },
                    singleLine = true, modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = marcaDist, onValueChange = setMarcaDist,
                        label = { Text("Mejor marca") }, singleLine = true,
                        modifier = Modifier.weight(1f),
                    )
                    OutlinedTextField(
                        value = marcaTiempo, onValueChange = setMarcaTiempo,
                        label = { Text("Tiempo mm:ss") }, singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.weight(1f),
                    )
                }
                Text(
                    "La marca es opcional: sin ella el plan sale igual, pero sin previsión de tiempo.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
    }
}

@Composable
private fun TarjetaDias(dias: Set<Int>, setDias: (Set<Int>) -> Unit) {
    val nombres = listOf("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Text("¿Qué días puedes entrenar?", style = MaterialTheme.typography.titleLarge)
            Text(
                "Los días sin marcar serán descanso. Con 3–4 días se puede preparar un 10K o una media; " +
                    "para maratón conviene 4–5.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(12.dp))
            nombres.forEachIndexed { dow, nombre ->
                Row(
                    Modifier
                        .fillMaxWidth()
                        .toggleable(selected = dow in dias, enabled = true, role = null) {
                            setDias(if (dow in dias) dias - dow else dias + dow)
                        }
                        .padding(vertical = 4.dp),
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    Checkbox(checked = dow in dias, onCheckedChange = {
                        setDias(if (dow in dias) dias - dow else dias + dow)
                    })
                    Text(nombre)
                }
            }
        }
    }
}

@Composable
private fun TarjetaFuentes(
    fuentes: Fuentes, setFuentes: (Fuentes) -> Unit,
    passCoros: String, setPassCoros: (String) -> Unit,
    passGarmin: String, setPassGarmin: (String) -> Unit,
) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Text("De dónde salen tus entrenos", style = MaterialTheme.typography.titleLarge)
            Text(
                "Puedes conectar una sola o ninguna: sin conexión, el dashboard sale con el plan y tú " +
                    "apuntas los entrenos a mano.",
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = fuentes.stravaActiva, onCheckedChange = {
                    setFuentes(fuentes.copy(stravaActiva = it))
                })
                Spacer(Modifier.height(1.dp))
                Column(Modifier.padding(start = 8.dp)) {
                    Text("Strava", style = MaterialTheme.typography.titleMedium)
                    Text("Oficial y lo más fiable. Se autoriza en el navegador.", style = MaterialTheme.typography.bodyMedium)
                }
            }
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = fuentes.corosActiva, onCheckedChange = {
                    setFuentes(fuentes.copy(corosActiva = it))
                })
                Column(Modifier.padding(start = 8.dp)) {
                    Text("COROS", style = MaterialTheme.typography.titleMedium)
                    Text("FC reposo, HRV, carga y sueño. API no oficial.", style = MaterialTheme.typography.bodyMedium)
                }
            }
            if (fuentes.corosActiva) {
                OutlinedTextField(
                    value = fuentes.corosEmail, onValueChange = {
                        setFuentes(fuentes.copy(corosEmail = it))
                    },
                    label = { Text("Email de COROS") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth().padding(start = 8.dp),
                )
                OutlinedTextField(
                    value = passCoros, onValueChange = setPassCoros,
                    label = { Text("Contraseña de COROS") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth().padding(start = 8.dp),
                )
                Text(
                    "Aviso: la API de COROS no es oficial y un login desde otro sitio puede cerrar la " +
                        "sesión del móvil. Se guarda cifrada en este dispositivo.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Switch(checked = fuentes.garminActiva, onCheckedChange = {
                    setFuentes(fuentes.copy(garminActiva = it))
                })
                Column(Modifier.padding(start = 8.dp)) {
                    Text("Garmin", style = MaterialTheme.typography.titleMedium)
                    Text("Solo si no usas Strava: conexión no oficial y puede pedir código MFA.", style = MaterialTheme.typography.bodyMedium)
                }
            }
            if (fuentes.garminActiva) {
                OutlinedTextField(
                    value = fuentes.garminEmail, onValueChange = {
                        setFuentes(fuentes.copy(garminEmail = it))
                    },
                    label = { Text("Email de Garmin") }, singleLine = true,
                    modifier = Modifier.fillMaxWidth().padding(start = 8.dp),
                )
                OutlinedTextField(
                    value = passGarmin, onValueChange = setPassGarmin,
                    label = { Text("Contraseña de Garmin") }, singleLine = true,
                    visualTransformation = PasswordVisualTransformation(),
                    modifier = Modifier.fillMaxWidth().padding(start = 8.dp),
                )
            }
        }
    }
}

@Composable
private fun TarjetaPrivacidadYPerfil(
    peso: String, setPeso: (String) -> Unit,
    fcReposo: String, setFcReposo: (String) -> Unit,
    fcMax: String, setFcMax: (String) -> Unit,
    nombre: String, setNombre: (String) -> Unit,
) {
    Column {
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Datos opcionales", style = MaterialTheme.typography.titleLarge)
                Text(
                    "Sirven para afinar las zonas de pulso y la dieta. Puedes dejarlos en blanco.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
                Spacer(Modifier.height(8.dp))
                OutlinedTextField(value = nombre, onValueChange = setNombre, label = { Text("¿Cómo te llamas?") },
                    singleLine = true, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(value = peso, onValueChange = setPeso, label = { Text("Peso (kg)") },
                        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                        modifier = Modifier.weight(1f))
                    OutlinedTextField(value = fcReposo, onValueChange = setFcReposo, label = { Text("FC reposo") },
                        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.weight(1f))
                    OutlinedTextField(value = fcMax, onValueChange = setFcMax, label = { Text("FC máx") },
                        singleLine = true, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        modifier = Modifier.weight(1f))
                }
            }
        }
        Spacer(Modifier.height(12.dp))
        Card(Modifier.fillMaxWidth()) {
            Column(Modifier.padding(16.dp)) {
                Text("Lo que NO hace la app", style = MaterialTheme.typography.titleLarge)
                Spacer(Modifier.height(6.dp))
                listOf(
                    "No hay cuentas ni servidores: tus datos no salen del móvil.",
                    "No hay analítica ni publicidad, y no se comparte nada con terceros.",
                    "Los entrenos se piden solo a la plataforma que conectes, y de ahí no se copian a otro sitio.",
                    "Puedes borrarlo todo cuando quieras desde Ajustes → Borrar mis datos.",
                ).forEach { Text("• $it", style = MaterialTheme.typography.bodyMedium) }
            }
        }
    }
}
