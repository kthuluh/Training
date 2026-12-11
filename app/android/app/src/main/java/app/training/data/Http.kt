package app.training.data

import java.io.IOException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.FormBody
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject

/**
 * Cliente HTTP mínimo compartido por los tres conectores.
 *
 * Todo pasa por aquí a propósito: es el único sitio que abre sockets, así que
 * es fácil comprobar que la app **solo** habla con los servidores que toca
 * (Strava, Coros, Garmin, SMTP) y que nada se envía a terceros.
 */
object Http {
    val client: OkHttpClient by lazy {
        OkHttpClient.Builder()
            .followRedirects(true)
            .build()
    }

    class Resp(val code: Int, val body: String, val headers: Map<String, List<String>>) {
        fun json(): JSONObject = JSONObject(body.ifBlank { "{}" })
        fun ok(): Boolean = code in 200..299
        fun header(name: String): String? =
            headers.entries.firstOrNull { it.key.equals(name, true) }?.value?.firstOrNull()
    }

    suspend fun get(
        url: String,
        bearer: String? = null,
        headers: Map<String, String> = emptyMap(),
    ): Resp = withContext(Dispatchers.IO) {
        val b = Request.Builder().url(url).get()
        headers.forEach { (k, v) -> b.header(k, v) }
        if (bearer != null) b.header("Authorization", "Bearer $bearer")
        exec(b.build())
    }

    suspend fun postForm(
        url: String,
        fields: Map<String, String>,
        bearer: String? = null,
        headers: Map<String, String> = emptyMap(),
    ): Resp = withContext(Dispatchers.IO) {
        val form = FormBody.Builder()
        fields.forEach { (k, v) -> form.add(k, v) }
        val b = Request.Builder().url(url).post(form.build())
        headers.forEach { (k, v) -> b.header(k, v) }
        if (bearer != null) b.header("Authorization", "Bearer $bearer")
        exec(b.build())
    }

    suspend fun postJson(
        url: String,
        body: String,
        headers: Map<String, String> = emptyMap(),
    ): Resp = withContext(Dispatchers.IO) {
        val b = Request.Builder()
            .url(url)
            .post(okhttp3.RequestBody.create("application/json".let { okhttp3.MediaType.parse(it) }, body))
        headers.forEach { (k, v) -> b.header(k, v) }
        exec(b.build())
    }

    private fun exec(request: Request): Resp {
        client.newCall(request).execute().use { r ->
            val text = r.body?.string() ?: ""
            if (!r.isSuccessful && r.code >= 500) {
                throw IOException("HTTP ${r.code} en ${request.url.host}")
            }
            return Resp(r.code, text, r.headers.toMultimap())
        }
    }
}
