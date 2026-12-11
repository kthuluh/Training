package app.training.work

import android.content.Context
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import app.training.data.CorreoConfig
import app.training.data.Fuentes
import app.training.data.Perfil
import app.training.data.Settings
import app.training.mail.Correo
import app.training.repo.Repositorio
import java.time.Duration
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.LocalTime

/**
 * Tareas de fondo: **actualizar el dashboard** (cada mañana y al abrir la app) y
 * **mandar el correo** (a la hora elegida).
 *
 * `WorkManager` es lo que usa Android para trabajo diferible: sobrevive a
 * reinicios del móvil y espera a tener red. No es un cron exacto (Android puede
 * retrasarlo minutos u horas con el móvil en reposo); se dice en Ajustes, y por
 * eso "Actualizar ahora" y "Mandar correo ahora" existen siempre.
 */
object Programador {
    private const val DASHBOARD = "actualizar_dashboard"
    private const val CORREO = "correo_diario"

    fun programarTodo(ctx: Context, correo: CorreoConfig) {
        val wm = WorkManager.getInstance(ctx)
        // Dashboard: cada 6 h con red. En la práctica se refresca por la mañana
        // y cuando abras la app; esto es la red de seguridad.
        wm.enqueueUniquePeriodicWork(
            DASHBOARD,
            ExistingPeriodicWorkPolicy.UPDATE,
            PeriodicWorkRequestBuilder<DashboardWorker>(Duration.ofHours(6))
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build(),
        )
        if (correo.activo) {
            val ahora = LocalDateTime.now()
            var obj = LocalDateTime.of(LocalDate.now(), LocalTime.parse(correo.hora))
            if (!obj.isAfter(ahora)) obj = obj.plusDays(1)
            wm.enqueueUniquePeriodicWork(
                CORREO,
                ExistingPeriodicWorkPolicy.UPDATE,
                PeriodicWorkRequestBuilder<CorreoWorker>(Duration.ofDays(1))
                    .setInitialDelay(Duration.between(ahora, obj))
                    .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                    .build(),
            )
        } else {
            wm.cancelUniqueWork(CORREO)
        }
    }

    fun actualizarAhora(ctx: Context) {
        WorkManager.getInstance(ctx).enqueueUniqueWork(
            "${DASHBOARD}_ya", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<DashboardWorker>().build(),
        )
    }

    fun correoAhora(ctx: Context) {
        WorkManager.getInstance(ctx).enqueueUniqueWork(
            "${CORREO}_ya", ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<CorreoWorker>()
                .setConstraints(Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build())
                .build(),
        )
    }
}

/** Sincroniza fuentes y regenera el dashboard; guarda el HTML y las notas. */
class DashboardWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = try {
        val perfil = Perfil.from(Settings.read(applicationContext, Settings.Bloque.PERFIL))
        val fuentes = Fuentes.from(Settings.read(applicationContext, Settings.Bloque.FUENTES))
        Repositorio.sincronizarYGuardar(applicationContext, perfil, fuentes)
        Result.success()
    } catch (e: Exception) {
        // Nunca "success" con un fallo silencioso, pero sin bucles infinitos:
        // tras cuatro intentos se rinde y el dashboard que se ve sigue siendo
        // el último bueno.
        if (runAttemptCount < 4) Result.retry() else Result.failure()
    }
}

/** Genera y envía el correo del día si toca (día de la semana incluido). */
class CorreoWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = try {
        val cfg = CorreoConfig.from(Settings.read(applicationContext, Settings.Bloque.CORREO))
        val hoy = LocalDate.now()
        if (!cfg.activo || hoy.dayOfWeek.value !in cfg.diasSemana) return Result.success()
        val sobre = Repositorio.correoDeHoy(applicationContext, cfg)
        Correo.enviar(applicationContext, cfg, sobre.first, sobre.second, sobre.third)
        Result.success()
    } catch (e: Exception) {
        // Igual que arriba: reintenta un par de veces por si es la red, y luego
        // deja de intentarlo (el correo del día ya no tiene sentido más tarde).
        if (runAttemptCount < 3) Result.retry() else Result.failure()
    }
}
