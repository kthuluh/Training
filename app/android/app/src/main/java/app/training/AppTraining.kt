package app.training

import android.app.Application
import app.training.data.CorreoConfig
import app.training.data.Settings
import app.training.engine.Asset
import app.training.work.Programador
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Arranque: copia el motor a disco (una vez por versión), programa las tareas de
 * fondo y **nada más**. No se pide ningún permiso al abrir (Android 13+ exige
 * pedir notificaciones explícitamente y aquí no se usan), no se inicializa
 * analítica y no se llama a ninguna red hasta que el usuario conecta algo o
 * pulsa actualizar.
 */
class AppTraining : Application() {
    override fun onCreate() {
        super.onCreate()
        val alcance = CoroutineScope(SupervisorJob() + Dispatchers.IO)
        alcance.launch {
            // El dashboard base (plantilla) y run.py viven en filesDir.
            Asset.prepararMotor(this@AppTraining, version = "1.0.0")
            val correo = CorreoConfig.from(Settings.read(this@AppTraining, Settings.Bloque.CORREO))
            if (correo.activo) Programador.programarTodo(this@AppTraining, correo)
        }
    }
}
