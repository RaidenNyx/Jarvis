package com.raidennyx.jarvis.ui.theme

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import com.raidennyx.jarvis.data.UiMode

data class JarvisPalette(
    val background: Color,
    val surface: Color,
    val surfaceStrong: Color,
    val border: Color,
    val accent: Color,
    val accentSoft: Color,
    val textPrimary: Color,
    val textMuted: Color,
    val danger: Color,
    val ok: Color,
    val isDark: Boolean
)

val ClassicGraphitePalette = JarvisPalette(
    background = Color(0xFF070B12),
    surface = Color(0xFF0F1622),
    surfaceStrong = Color(0xFF152031),
    border = Color(0x26FFFFFF),
    accent = Color(0xFF38BDF8),
    accentSoft = Color(0x2638BDF8),
    textPrimary = Color(0xFFEEF6FC),
    textMuted = Color(0xFF93A7BE),
    danger = Color(0xFFF87171),
    ok = Color(0xFF34D399),
    isDark = true
)

val AnimeSakuraPalette = JarvisPalette(
    background = Color(0xFFFDF5F8),
    surface = Color(0xFFFFFFFF),
    surfaceStrong = Color(0xFFF9EAF0),
    border = Color(0x2EDB4D84),
    accent = Color(0xFFDB4D84),
    accentSoft = Color(0x1FDB4D84),
    textPrimary = Color(0xFF281F2D),
    textMuted = Color(0xFF725F79),
    danger = Color(0xFFDC2626),
    ok = Color(0xFF059669),
    isDark = false
)

val LocalJarvisPalette = staticCompositionLocalOf { ClassicGraphitePalette }

@Composable
fun JarvisTheme(mode: UiMode, content: @Composable () -> Unit) {
    val palette = if (mode == UiMode.ANIME) AnimeSakuraPalette else ClassicGraphitePalette
    val colorScheme = if (palette.isDark) {
        darkColorScheme(
            primary = palette.accent,
            secondary = palette.accent,
            background = palette.background,
            surface = palette.surface,
            onPrimary = Color(0xFF04131D),
            onBackground = palette.textPrimary,
            onSurface = palette.textPrimary,
            error = palette.danger
        )
    } else {
        lightColorScheme(
            primary = palette.accent,
            secondary = palette.accent,
            background = palette.background,
            surface = palette.surface,
            onPrimary = Color.White,
            onBackground = palette.textPrimary,
            onSurface = palette.textPrimary,
            error = palette.danger
        )
    }
    CompositionLocalProvider(LocalJarvisPalette provides palette) {
        MaterialTheme(
            colorScheme = colorScheme,
            content = content
        )
    }
}
