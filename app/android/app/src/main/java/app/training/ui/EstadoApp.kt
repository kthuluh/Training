package app.training.ui

import android.content.Context
import app.training.data.CorreoConfig
import app.training.data.EstadoFuente
import app.training.data.Fuentes
import app.training.data.Perfil
import app.training.data.Secretos
import app.training.data.Settings
import app.training.data.Sincronizacion
import app.training.mail.Correo
import app.training.repo.Repositorio
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.LocalDate

/**
 * Estado de toda la app en un solo sitio (sin librerías de inyección).
 *
 * La UI solo llama a métodos de aquí y observa `StateFlow`s; la lógica pesada
 * (red, Python, SMTP) va siempre en `Dispatchers.IO`, así que el hilo principal
 * nunca se bloquea (era el riesgo real: Python tarda en arrancar).
 */
class EstadoApp(private val ctx: Context) {
    private val alcance = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)

    val cargando = MutableStateFlow(true)
    val trabajando = MutableStateFlow(false)
    val mensaje = MutableStateFlow<String?>(null)
    val perfil = MutableStateFlow(Perfil.VACIO)
    val fuentes = MutableStateFlow(Fuentes.VACIO)
    val correo = MutableStateFlow(CorreoConfig.VACIO)
    val html = MutableStateFlow<String?>(null)
    val fechaDashboard = MutableStateFlow<LocalDate?>(null)
    val notas = MutableStateFlow<List<String>>(emptyList())
    val estadosFuentes = MutableStateFlow<List<EstadoFuente>>(emptyList())
    val hayPerfil = MutableStateFlow(false)
    val tieneCorosPass = MutableStateFlow(false)
    val tieneGarminPass = MutableStateFlow(false)
    val tieneSmPass = MutableStateFlow(false)
    val stravaAutorizada = MutableStateFlow(false)
    val motorOk = MutableStateFlow<Boolean?>(null)

    suspend fun cargar() {
        withContext(Dispatchers.IO) {
            perfil.value = Perfil.from(Settings.read(ctx, Settings.Bloque.PERFIL))
            fuentes.value = Fuentes.from(Settings.read(ctx, Settings.Bloque.FUENTES))
            correo.value = CorreoConfig.from(Settings.read(ctx, Settings.Bloque.CORREO))
            hayPerfil.value = perfil.value != Perfil.VACIO
            val (h, f) = Repositorio.ultimoHtml(ctx)
            html.value = h
            fechaDashboard.value = f
            notas.value = Repositorio.ultimasNotas(ctx)
            tieneCorosPass.value = !Secretos.get(ctx, "coros_pass").isNullOrBlank()
            tieneGarminPass.value = !Secretos.get(ctx, "garmin_pass").isNullOrBlank()
            tieneSmPass.value = !Correo.password(ctx).isNullOrBlank()
            stravaAutorizada.value = !Secretos.get(ctx, "strava_refresh").isNullOrBlank()
        }
        cargando.value = false
    }

    fun guardarPerfil(p: Perfil, alTerminar: (() -> Unit)? = null) {
        alcance.launch {
            withContext(Dispatchers.IO) { Settings.write(ctx, Settings.Bloque.PERFIL, p.toJson()) }
            perfil.value = p
            hayPerfil.value = p != Perfil.VACIO
            alTerminar?.invoke()
        }
    }

    fun guardarFuentes(f: Fuentes) {
        alcance.launch {
            withContext(Dispatchers.IO) { Settings.write(ctx, Settings.Bloque.FUENTES, f.toJson()) }
            fuentes.value = f
        }
    }

    fun guardarCorreo(c: CorreoConfig) {
        alcance.launch {
            withContext(Dispatchers.IO) { Settings.write(ctx, Settings.Bloque.CORREO, c.toJson()) }
            correo.value = c
            app.training.work.Programador.programarTodo(ctx, c)
        }
    }

    fun guardarSecreto(nombre: String, valor: String?) {
        alcance.launch {
            withContext(Dispatchers.IO) { Secretos.put(ctx, nombre, valor) }
            when (nombre) {
                "coros_pass" -> tieneCorosPass.value = !valor.isNullOrBlank()
                "garmin_pass" -> tieneGarminPass.value = !valor.isNullOrBlank()
                "smtp_pass" -> tieneSmPass.value = !valor.isNullOrBlank()
                "strava_refresh" -> stravaAutorizada.value = !valor.isNullOrBlank()
            }
        }
    }

    fun sincronizar(mostrarMensaje: Boolean = true) {
        if (trabajando.value) return
        alcance.launch {
            trabajando.value = true
            val resultado = withContext(Dispatchers.IO) {
                try {
                    Repositorio.sincronizarYGuardar(ctx, perfil.value, fuentes.value)
                } catch (e: Exception) {
                    Sincronizacion(false, LocalDate.now(), html.value, listOf(e.message ?: "error"),
                        emptyList(), null, Repositorio.raceLog(ctx), null, e.message)
                }
            }
            html.value = resultado.html ?: html.value
            fechaDashboard.value = resultado.hoy
            notas.value = resultado.notas
            if (resultado.estados.isNotEmpty()) estadosFuentes.value = resultado.estados
            if (mostrarMensaje) {
                mensaje.value = if (resultado.ok) "Dashboard actualizado" else
                    "No se pudo actualizar: ${resultado.error ?: resultado.notas.firstOrNull()}"
            }
            trabajando.value = false
        }
    }

    fun enviarCorreoAhora() {
        alcance.launch {
            trabajando.value = true
            mensaje.value = try {
                val (asunto, cuerpo, texto) = withContext(Dispatchers.IO) {
                    Repositorio.correoDeHoy(ctx, correo.value)
                }
                withContext(Dispatchers.IO) { Correo.enviar(ctx, correo.value, asunto, cuerpo, texto) }
                "Correo enviado a ${correo.value.destino.ifBlank { correo.value.usuario }}"
            } catch (e: Exception) {
                "No se pudo enviar: ${e.message}"
            }
            trabajando.value = false
        }
    }

    fun probarMotor() {
        alcance.launch {
            motorOk.value = null
            motorOk.value = withContext(Dispatchers.IO) {
                try {
                    app.training.engine.Motor.autodiagnostico(ctx).optBoolean("ok")
                } catch (e: Exception) {
                    mensaje.value = "Motor: ${e.message}"
                    false
                }
            }
        }
    }

    fun borrarTodo() {
        alcance.launch {
            withContext(Dispatchers.IO) { Settings.wipe(ctx) }
            perfil.value = Perfil.VACIO
            fuentes.value = Fuentes.VACIO
            correo.value = CorreoConfig.VACIO
            html.value = null
            notas.value = emptyList()
            hayPerfil.value = false
            mensaje.value = "Datos borrados de este móvil"
        }
    }

    fun limpiarMensaje() { mensaje.value = null }
}
