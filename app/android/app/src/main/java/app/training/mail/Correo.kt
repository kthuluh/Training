package app.training.mail

import android.content.Context
import app.training.data.CorreoConfig
import app.training.data.Secretos
import java.util.Properties
import jakarta.mail.Message
import jakarta.mail.Session
import jakarta.mail.Transport
import jakarta.mail.internet.InternetAddress
import jakarta.mail.internet.MimeBodyPart
import jakarta.mail.internet.MimeMessage
import jakarta.mail.internet.MimeMultipart

/**
 * Envío del correo diario **desde el móvil** (SMTP con contraseña de
 * aplicación). Nada pasa por un servidor intermedio: el móvil habla directo con
 * Gmail/Outlook.
 *
 * Decisiones y límites, para que no sorprendan:
 *  - **STARTTLS obligatorio** (puerto 587) o SSL (465). Si el servidor no ofrece
 *    TLS, se aborta: no se manda en claro una contraseña ni datos de salud.
 *  - La contraseña de aplicación se guarda cifrada con el Keystore
 *    ([Secretos]); no se escribe en preferencias ni en logs.
 *  - Android puede **retrasar** `WorkManager` si el móvil está en reposo (Doze);
 *    el correo puede llegar con minutos de retraso y, si el móvil está apagado,
 *    no llega. Es la contrapartida de no usar un servidor. Para el envío
 *    puntual ("Mandar ahora") no hay problema.
 *  - Se usa Jakarta Mail (antes JavaMail) con PKIX estándar de Android.
 */
object Correo {
    private const val KEY_PASS = "smtp_pass"

    fun guardarPassword(ctx: Context, pass: String) = Secretos.put(ctx, KEY_PASS, pass)
    fun password(ctx: Context): String? = Secretos.get(ctx, KEY_PASS)

    class ErrorCorreo(mensaje: String) : Exception(mensaje)

    suspend fun enviar(ctx: Context, cfg: CorreoConfig, asunto: String, html: String, textoPlano: String) {
        val usuario = cfg.usuario
        val pass = password(ctx)
            ?: throw ErrorCorreo("Falta la contraseña de aplicación del correo (Ajustes → Correo).")
        val destino = cfg.destino.ifBlank { usuario }
        if (destino.isBlank()) throw ErrorCorreo("Falta el destinatario del correo.")

        val props = Properties().apply {
            put("mail.smtp.host", cfg.servidor)
            put("mail.smtp.port", cfg.puerto.toString())
            put("mail.smtp.auth", "true")
            put("mail.smtp.starttls.enable", (cfg.puerto != 465).toString())
            put("mail.smtp.starttls.required", (cfg.puerto != 465).toString())
            put("mail.smtp.ssl.enable", (cfg.puerto == 465).toString())
            put("mail.smtp.ssl.checkserveridentity", "true")
            put("mail.smtp.connectiontimeout", "20000")
            put("mail.smtp.timeout", "30000")
            put("mail.smtp.writetimeout", "30000")
        }
        val sesion = Session.getInstance(props, object : jakarta.mail.Authenticator() {
            override fun getPasswordAuthentication() =
                jakarta.mail.PasswordAuthentication(usuario, pass)
        })

        val mensaje = MimeMessage(sesion).apply {
            setFrom(InternetAddress(usuario))
            setRecipients(Message.RecipientType.TO, InternetAddress.parse(destino))
            this.subject = asunto
            val alternativo = MimeMultipart("alternative").apply {
                addBodyPart(MimeBodyPart().apply { setText(textoPlano, "utf-8") })
                addBodyPart(MimeBodyPart().apply { setContent(html, "text/html; charset=utf-8") })
            }
            setContent(alternativo)
        }
        try {
            Transport.send(mensaje)
        } catch (e: jakarta.mail.AuthenticationFailedException) {
            throw ErrorCorreo("El servidor rechazó el usuario/contraseña. En Gmail hace falta una " +
                "contraseña de aplicación (no la de la cuenta) y tener la verificación en 2 pasos activa.")
        } catch (e: Exception) {
            throw ErrorCorreo("No se pudo enviar el correo (${e.javaClass.simpleName}): ${e.message}")
        }
    }
}
