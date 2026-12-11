package app.training.data

import android.content.Context
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.first

/**
 * Almacén único de la app. **Todo se queda en el móvil**: `DataStore` es un
 * fichero privado de la app (no sincroniza, no va a la nube, no se comparte) y
 * los tokens de sesión van además cifrados con el Keystore de Android
 * (ver [Secretos]).
 *
 * Se guarda un JSON por bloque para no tener que migrar un esquema plano:
 *  - `perfil`: objetivo, días, marca de referencia, peso…
 *  - `fuentes`: credenciales de Strava/Coros/Garmin y qué conector está activo.
 *  - `correo`: SMTP (servidor, usuario) y a quién se envía.
 *  - `cache`: última ejecución (fecha, notas, memoria de carreras).
 */
private val Context.store by preferencesDataStore(name = "training_local")

object Settings {
    private val PERFIL = stringPreferencesKey("perfil")
    private val FUENTES = stringPreferencesKey("fuentes")
    private val CORREO = stringPreferencesKey("correo")
    private val CACHE = stringPreferencesKey("cache")

    enum class Bloque(val clave: String) { PERFIL("perfil"), FUENTES("fuentes"), CORREO("correo"), CACHE("cache") }

    suspend fun read(ctx: Context, bloque: Bloque): String =
        ctx.store.data.first()[key(bloque)] ?: "{}"

    suspend fun write(ctx: Context, bloque: Bloque, json: String) {
        ctx.store.edit { it[key(bloque)] = json }
    }

    private fun key(b: Bloque): Preferences.Key<String> = when (b) {
        Bloque.PERFIL -> PERFIL
        Bloque.FUENTES -> FUENTES
        Bloque.CORREO -> CORREO
        Bloque.CACHE -> CACHE
    }

    /** Borra todo lo guardado (botón "Borrar todos mis datos"). */
    suspend fun wipe(ctx: Context) {
        ctx.store.edit { it.clear() }
        Secretos.borrarTodo(ctx)
    }
}
