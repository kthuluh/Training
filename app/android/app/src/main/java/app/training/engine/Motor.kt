package app.training.engine

import android.content.Context
import com.chaquo.python.Python
import com.chaquo.python.android.AndroidPlatform
import org.json.JSONObject

/**
 * Fachada única del motor Python para el resto de la app.
 *
 * **Cómo se ejecuta:** Chaquopy embebe CPython en el propio APK. El código de
 * `scripts/*.py` del repo se empaqueta tal cual (tarea Gradle
 * `registrarMotor`) y se importa como el paquete `scripts`: no hay copia que
 * mantener y lo que se prueba en el ordenador es literalmente lo que corre en el
 * móvil. Se eligió esto frente a un motor en JavaScript/WebAssembly porque aquí
 * no hay WebView, ni descarga de 10 MB, ni arranque de segundos: es Python
 * nativo, offline y rápido.
 *
 * **Qué NO puede hacer:** red. El motor solo calcula; descargar de Strava/Coros/
 * Garmin es trabajo de los conectores Kotlin (que sí tienen TLS moderno, JSON y
 * los tokens cifrados). Es también la razón de que el motor sea reproducible en
 * los tests: entra JSON, sale JSON.
 */
object Motor {
    @Volatile private var iniciado = false

    fun iniciar(ctx: Context) {
        if (iniciado) return
        synchronized(this) {
            if (iniciado) return
            if (!Python.isStarted()) Python.start(AndroidPlatform(ctx))
            iniciado = true
        }
    }

    /**
     * Arranca Python (si hace falta) y ejecuta una acción del motor.
     * El contrato es `app_engine.run_request(json)` → JSON: una sola puerta.
     */
    fun ejecutar(ctx: Context, request: JSONObject): JSONObject {
        iniciar(ctx)
        val modulo = Python.getInstance().getModule("scripts.app_engine")
        val respuesta = modulo.callAttr("run_request", request.toString()).toString()
        return JSONObject(respuesta)
    }

    /** Comprobación de salud que enseña Ajustes → "Probar el motor". */
    fun autodiagnostico(ctx: Context): JSONObject = ejecutar(ctx, JSONObject().put("action", "smoke"))
}
