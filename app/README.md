# App Android de entrenamiento

La misma app que el dashboard web, pero **todo en el móvil**: pide objetivo y
días de entreno, descarga las actividades de Strava / COROS / Garmin, genera el
dashboard con el **mismo motor Python** del repo (Chaquopy, dentro del APK) y
manda el correo diario por SMTP. No hay servidor, ni cuenta, ni datos fuera del
teléfono.

```
app/android/            proyecto Gradle (Kotlin + Compose + Chaquopy)
  app/src/main/java/app/training/
    data/               conectores (Strava, COROS, Garmin, MCP), ajustes, secretos
    engine/             fachada de Python (Chaquopy) y copia del motor a disco
    mail/               envío SMTP (Jakarta Mail)
    repo/               conectores → motor → caché
    ui/                 Compose: asistente, dashboard (WebView), correo, ajustes
    work/               WorkManager: dashboard diario y correo
app/preparar_motor.py   empaqueta scripts/ + dashboard/ (Chart.js dentro)
app/chequear_kotlin.py  chequeo estático (paréntesis, imports, manifest)
.github/workflows/apk.yml  compila el APK y lo deja como artefacto
```

## Instalar el APK

1. GitHub → **Actions** → *APK Android* → última ejecución correcta.
2. Descarga el artefacto `entrenamiento-apk` y descomprime `app-debug.apk`.
3. En el móvil: abre el `.apk` y permite "instalar apps desconocidas" para el
   navegador o el gestor de archivos. Es una app **fuera de Google Play** a
   propósito: no requiere cuenta ni revisión, y el binario se puede auditar.
4. La primera pantalla pide objetivo (o **mantenimiento** si no hay carrera),
   días y, si quieres, las plataformas. Nada es obligatorio salvo el objetivo.

Requisitos: Android 8.0 o superior, ARM de 64 bits (cualquier móvil de los
últimos años) o x86_64 (emulador). Ocupa ~25 MB: CPython va dentro.

## Conectar cada plataforma

| Plataforma | Qué hace falta | Nota |
|---|---|---|
| **Strava** | Client ID propio (gratis, `strava.com/settings/api`) y autorizar en el navegador | Lo más fiable: trae vueltas y FC. Sin `client_secret`, el APK no lleva secretos. |
| **COROS** | email y contraseña | API no oficial: FC reposo, HRV, carga, sueño. Un login puede cerrar la sesión del móvil. |
| **COROS MCP** | refresh token del MCP oficial | Sueño y pasos "oficiales"; mejor que la API no oficial. |
| **Garmin** | email y contraseña (y código MFA si lo pide) | Solo si no tienes Strava. Garmin puede bloquear el login automatizado. |

Si no conectas nada, la app funciona igual: el plan y el dashboard salen, y el
historial queda vacío hasta que apuntes entrenos o conectes una fuente.

## Correo diario

Se manda **desde el móvil** (Ajustes → Correo): servidor, puerto, tu correo,
contraseña de aplicación y hora. En Gmail hay que activar la verificación en dos
pasos y crear una "contraseña de aplicación"; la contraseña normal no vale.

Límites, dichos claros: Android puede retrasar la tarea con el móvil en reposo
(Doze) y, si el móvil está apagado a esa hora, ese día no hay correo. Si quieres
garantía de entrega, el workflow de GitHub (`daily-brief.yml`) sigue siendo la
opción: un servidor no duerme.

## Privacidad (lo que de verdad ocurre)

- Los datos viven en el almacenamiento privado de la app: `DataStore` para el
  perfil y la caché, Keystore de Android para tokens y contraseñas.
- `allowBackup=false` y reglas de extracción vacías: ni la copia en la nube de
  Google ni la transferencia entre móviles se llevan los datos.
- No hay analítica, publicidad ni telemetría. El único tráfico de red es el de
  las plataformas que conectes, el SMTP y nada más.
- El dashboard se pinta desde la caché local (`loadDataWithBaseURL`, con
  JavaScript habilitado para Chart.js pero **sin** acceso a ficheros ni red desde
  el WebView: `blockNetworkLoads`).
- "Borrar todos mis datos" elimina preferencias, secretos y caché.

## Cómo se compila

```bash
python3 app/preparar_motor.py     # copia scripts/ + dashboard/ con Chart.js dentro
python3 app/chequear_kotlin.py    # chequeo estático (no necesita SDK)
cd app/android && gradle assembleDebug
```

En GitHub Actions no hace falta nada más: el workflow `apk.yml` hace los tres
pasos con JDK 17, Gradle 8.9 y Python 3.11, y falla a propósito si el dashboard
empaquetado vuelve a pedir algo por red o si el motor no importa.

## Qué no tiene (y por qué)

- **Sin Google Play**: publicar exige cuenta de desarrollador y revisión; el APK
  se instala desde el artefacto del workflow.
- **Sin servidor ni sincronización entre móviles**: es la condición de "solo en
  el móvil". Cambiar de teléfono implica volver a conectar las fuentes.
- **Sin notificaciones**: no se piden permisos que no se usan.
- **COROS/Garmin por API no oficial**: pueden romperse cuando las plataformas
  cambien el login; Strava (OAuth oficial) es la vía estable.
