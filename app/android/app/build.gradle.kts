import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}

/**
 * El motor Python y el dashboard **no se editan a mano** en este módulo: se
 * generan desde `scripts/` y `dashboard/` con `app/preparar_motor.py` antes de
 * compilar. Así no pueden divergir del repo (era el requisito de tener un solo
 * motor para la web y la app).
 */
val prepararMotor by tasks.registering(Exec::class) {
    workingDir = rootProject.projectDir.parentFile   // app/
    commandLine("python3", "preparar_motor.py")
    // Solo se repite si cambian las fuentes del motor o el script.
    inputs.dir(rootProject.projectDir.parentFile.resolve("scripts"))
    inputs.dir(rootProject.projectDir.parentFile.resolve("dashboard"))
    inputs.file(layout.projectDirectory.file("src/main/assets/vendor/chart.umd.min.js"))
    inputs.file(rootProject.projectDir.parentFile.resolve("app/preparar_motor.py"))
        .withPropertyName("script")
    outputs.dir(layout.projectDirectory.dir("src/main/python"))
    outputs.dir(layout.projectDirectory.dir("src/main/assets/motor/dashboard"))
}

android {
    namespace = "app.training"
    compileSdk = 35

    defaultConfig {
        applicationId = "app.training"
        minSdk = 26            // Android 8: necesario para Keystore AES/GCM y java.time
        targetSdk = 35
        versionCode = 1
        versionName = "1.0.0"

        // Chaquopy: CPython embebido en el APK (sin red, sin descargas).
        ndk { abiFilters += listOf("arm64-v8a", "x86_64") }
    }

    buildFeatures { compose = true }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
        isCoreLibraryDesugaringEnabled = true
    }
    kotlinOptions { jvmTarget = "17" }

    packaging {
        resources.excludes += setOf(
            "META-INF/LICENSE*", "META-INF/NOTICE*", "META-INF/DEPENDENCIES",
            "META-INF/*.kotlin_module",
        )
    }

    buildTypes {
        release {
            // Firmado con una clave de depuración generada si no hay secrets:
            // el objetivo es que se pueda instalar y actualizar, no publicar en
            // Google Play (que exigiría cuenta, política y revisión).
            isMinifyEnabled = false
            signingConfig = signingConfigs.getByName("debug")
        }
    }
}

// Chaquopy empaqueta `src/main/python` y el merge de assets copia
// `assets/motor/dashboard`: los dos necesitan la preparación hecha antes.
tasks.matching { it.name == "generateDebugPythonRequirements" ||
    it.name == "generateReleasePythonRequirements" ||
    it.name.startsWith("mergeDebugAssets") ||
    it.name.startsWith("mergeReleaseAssets") }.configureEach {
    dependsOn(prepararMotor)
}

chaquopy {
    defaultConfig {
        version = "3.11"
        pip {
            // Sin paquetes de terceros a propósito: el motor es stdlib y el
            // cifrado va con `fernet.py` (Python puro). Menos dependencias =
            // menos cosas que se rompan en el móvil, y la app sigue siendo
            // auditable.
        }
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.13.1")
    implementation("androidx.activity:activity-compose:1.9.3")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.8.7")

    implementation(platform("androidx.compose:compose-bom:2024.10.01"))
    implementation("androidx.compose.ui:ui")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-extended")
    implementation("androidx.compose.ui:ui-tooling-preview")
    debugImplementation("androidx.compose.ui:ui-tooling")

    implementation("androidx.datastore:datastore-preferences:1.1.1")
    implementation("androidx.work:work-runtime-ktx:2.9.1")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    implementation("com.sun.mail:jakarta.mail:2.0.1")
    coreLibraryDesugaring("com.android.tools:desugar_jdk_libs:2.1.3")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
