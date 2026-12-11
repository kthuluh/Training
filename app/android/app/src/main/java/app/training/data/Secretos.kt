package app.training.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Cifrado de secretos con el **Keystore de Android** (AES/GCM, clave no
 * exportable). Las contraseñas de Coros/Garmin y el token de Strava nunca se
 * escriben en claro ni salen del dispositivo.
 *
 * Si el Keystore no está disponible (emuladores raros, API < 23), se lanza una
 * excepción explícita en vez de degradar a texto plano sin avisar.
 */
object Secretos {
    private const val ALIAS = "training_secrets_v1"
    private const val ANDROID_KEYSTORE = "AndroidKeyStore"
    private const val PREF = "secretos_cifrados"

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }
        (ks.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, ANDROID_KEYSTORE)
        gen.init(
            KeyGenParameterSpec.Builder(
                ALIAS,
                KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT
            )
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setUserAuthenticationRequired(false)
                .build()
        )
        return gen.generateKey()
    }

    fun put(ctx: Context, nombre: String, valor: String?) {
        val prefs = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit()
        if (valor.isNullOrEmpty()) {
            prefs.remove(nombre).apply()
            return
        }
        val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        val cifrado = cipher.doFinal(valor.toByteArray(Charsets.UTF_8))
        val paquete = Base64.encodeToString(cipher.iv, Base64.NO_WRAP) + ":" +
            Base64.encodeToString(cifrado, Base64.NO_WRAP)
        prefs.putString(nombre, paquete).apply()
    }

    fun get(ctx: Context, nombre: String): String? {
        val paquete = ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).getString(nombre, null) ?: return null
        return try {
            val (ivB64, datosB64) = paquete.split(":", limit = 2)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding").apply {
                init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, Base64.decode(ivB64, Base64.NO_WRAP)))
            }
            String(cipher.doFinal(Base64.decode(datosB64, Base64.NO_WRAP)), Charsets.UTF_8)
        } catch (e: Exception) {
            null // clave rotada o datos corruptos: mejor pedir la credencial otra vez
        }
    }

    fun borrarTodo(ctx: Context) {
        ctx.getSharedPreferences(PREF, Context.MODE_PRIVATE).edit().clear().apply()
        try {
            KeyStore.getInstance(ANDROID_KEYSTORE).apply { load(null) }.deleteEntry(ALIAS)
        } catch (_: Exception) {
        }
    }
}
