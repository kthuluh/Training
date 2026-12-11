package app.training.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

/**
 * Paleta del dashboard web, llevada a Compose: naranja de acento, tinta
 * neutra y verde/rojo solo para estados. El objetivo es que la app y el
 * dashboard no parezcan dos productos distintos.
 */
private val Naranja = Color(0xFFE8663C)
private val Tinta = Color(0xFF14161A)
private val Papel = Color(0xFFF4F1EC)
private val PapelOscuro = Color(0xFF15171B)
private val Verde = Color(0xFF2E7D5B)
private val Rojo = Color(0xFFB3261E)

private val Claro = lightColorScheme(
    primary = Naranja,
    onPrimary = Color.White,
    secondary = Verde,
    background = Papel,
    onBackground = Tinta,
    surface = Color.White,
    onSurface = Tinta,
    surfaceVariant = Color(0xFFEAE5DE),
    error = Rojo,
)

private val Oscuro = darkColorScheme(
    primary = Naranja,
    onPrimary = Color.Black,
    secondary = Color(0xFF7BC4A2),
    background = PapelOscuro,
    onBackground = Color(0xFFEDEAE4),
    surface = Color(0xFF1E2126),
    onSurface = Color(0xFFEDEAE4),
    surfaceVariant = Color(0xFF2A2E35),
    error = Color(0xFFFFB4AB),
)

private val Tipos = Typography(
    headlineMedium = TextStyle(fontSize = 28.sp, fontWeight = FontWeight.SemiBold, lineHeight = 34.sp),
    titleLarge = TextStyle(fontSize = 20.sp, fontWeight = FontWeight.SemiBold),
    titleMedium = TextStyle(fontSize = 16.sp, fontWeight = FontWeight.Medium),
    bodyLarge = TextStyle(fontSize = 16.sp, lineHeight = 22.sp),
    bodyMedium = TextStyle(fontSize = 14.sp, lineHeight = 20.sp),
    labelLarge = TextStyle(fontSize = 14.sp, fontWeight = FontWeight.Medium),
)

@Composable
fun TemaEntrenamiento(contenido: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = if (isSystemInDarkTheme()) Oscuro else Claro,
        typography = Tipos,
        content = contenido,
    )
}
