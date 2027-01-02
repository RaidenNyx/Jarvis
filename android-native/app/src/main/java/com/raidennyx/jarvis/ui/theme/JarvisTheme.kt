package com.raidennyx.jarvis.ui.theme

import android.app.Activity
import android.content.Context
import android.content.ContextWrapper
import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.rotate
import androidx.compose.ui.platform.LocalView
import androidx.core.view.WindowCompat
import com.raidennyx.jarvis.data.UiMode
import kotlin.math.sin

data class JarvisPalette(
    val background: Color,
    val backgroundAlt: Color,
    val surface: Color,
    val surfaceStrong: Color,
    val border: Color,
    val accent: Color,
    val accentSecondary: Color,
    val accentSoft: Color,
    val textPrimary: Color,
    val textMuted: Color,
    val danger: Color,
    val ok: Color,
    val warn: Color,
    val isDark: Boolean
)

val ClassicGraphitePalette = JarvisPalette(
    background = Color(0xFF070B12),
    backgroundAlt = Color(0xFF0B1220),
    surface = Color(0xFF101827),
    surfaceStrong = Color(0xFF172235),
    border = Color(0x24FFFFFF),
    accent = Color(0xFF38BDF8),
    accentSecondary = Color(0xFF818CF8),
    accentSoft = Color(0x2238BDF8),
    textPrimary = Color(0xFFEEF6FC),
    textMuted = Color(0xFF93A7BE),
    danger = Color(0xFFF87171),
    ok = Color(0xFF34D399),
    warn = Color(0xFFFBBF24),
    isDark = true
)

val AnimeSakuraPalette = JarvisPalette(
    background = Color(0xFFFDF5F8),
    backgroundAlt = Color(0xFFF9EAF1),
    surface = Color(0xFFFFFFFF),
    surfaceStrong = Color(0xFFF7E4EC),
    border = Color(0x2CDB4D84),
    accent = Color(0xFFDB4D84),
    accentSecondary = Color(0xFF9333EA),
    accentSoft = Color(0x20DB4D84),
    textPrimary = Color(0xFF281F2D),
    textMuted = Color(0xFF725F79),
    danger = Color(0xFFDC2626),
    ok = Color(0xFF059669),
    warn = Color(0xFFD97706),
    isDark = false
)

val LocalJarvisPalette = staticCompositionLocalOf { ClassicGraphitePalette }

private tailrec fun Context.findActivity(): Activity? = when (this) {
    is Activity -> this
    is ContextWrapper -> baseContext.findActivity()
    else -> null
}

@Composable
fun JarvisTheme(mode: UiMode, content: @Composable () -> Unit) {
    val target = if (mode == UiMode.ANIME) AnimeSakuraPalette else ClassicGraphitePalette
    val animSpec = tween<Color>(durationMillis = 360)
    val bg by animateColorAsState(target.background, animSpec, label = "bg")
    val bgAlt by animateColorAsState(target.backgroundAlt, animSpec, label = "bgAlt")
    val surface by animateColorAsState(target.surface, animSpec, label = "surface")
    val surfaceStrong by animateColorAsState(target.surfaceStrong, animSpec, label = "surfaceStrong")
    val accent by animateColorAsState(target.accent, animSpec, label = "accent")
    val textPrimary by animateColorAsState(target.textPrimary, animSpec, label = "textPrimary")
    val textMuted by animateColorAsState(target.textMuted, animSpec, label = "textMuted")

    val view = LocalView.current
    if (!view.isInEditMode) {
        SideEffect {
            val window = view.context.findActivity()?.window ?: return@SideEffect
            val controller = WindowCompat.getInsetsController(window, view)
            controller.isAppearanceLightStatusBars = !target.isDark
            controller.isAppearanceLightNavigationBars = !target.isDark
        }
    }

    val palette = target.copy(
        background = bg,
        backgroundAlt = bgAlt,
        surface = surface,
        surfaceStrong = surfaceStrong,
        accent = accent,
        textPrimary = textPrimary,
        textMuted = textMuted
    )

    val colorScheme = if (target.isDark) {
        darkColorScheme(
            primary = palette.accent,
            onPrimary = Color(0xFF04131D),
            primaryContainer = palette.accentSoft,
            onPrimaryContainer = palette.accent,
            secondary = palette.accentSecondary,
            onSecondary = Color.White,
            secondaryContainer = palette.accentSoft,
            onSecondaryContainer = palette.accent,
            background = palette.background,
            onBackground = palette.textPrimary,
            surface = palette.surface,
            onSurface = palette.textPrimary,
            surfaceVariant = palette.surfaceStrong,
            onSurfaceVariant = palette.textMuted,
            surfaceContainerLowest = palette.background,
            surfaceContainerLow = palette.backgroundAlt,
            surfaceContainer = palette.surface,
            surfaceContainerHigh = palette.surfaceStrong,
            surfaceContainerHighest = palette.surfaceStrong,
            outline = palette.border,
            outlineVariant = palette.border,
            error = palette.danger
        )
    } else {
        lightColorScheme(
            primary = palette.accent,
            onPrimary = Color.White,
            primaryContainer = palette.accentSoft,
            onPrimaryContainer = palette.accent,
            secondary = palette.accentSecondary,
            onSecondary = Color.White,
            secondaryContainer = palette.accentSoft,
            onSecondaryContainer = palette.accent,
            background = palette.background,
            onBackground = palette.textPrimary,
            surface = palette.surface,
            onSurface = palette.textPrimary,
            surfaceVariant = palette.surfaceStrong,
            onSurfaceVariant = palette.textMuted,
            surfaceContainerLowest = palette.background,
            surfaceContainerLow = palette.backgroundAlt,
            surfaceContainer = palette.surface,
            surfaceContainerHigh = palette.surfaceStrong,
            surfaceContainerHighest = palette.surfaceStrong,
            outline = palette.border,
            outlineVariant = palette.border,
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

private data class PetalSpec(
    val xFrac: Float,
    val speed: Float,
    val sizeDp: Float,
    val phase: Float,
    val drift: Float,
    val alpha: Float
)

/**
 * Subtle drifting sakura petals shown only in Anime Pearl-Sakura mode.
 */
@Composable
fun SakuraPetalsOverlay(modifier: Modifier = Modifier) {
    val petals = remember {
        listOf(
            PetalSpec(0.10f, 1.0f, 10f, 0.10f, 0.04f, 0.34f),
            PetalSpec(0.24f, 0.78f, 8f, 0.42f, 0.05f, 0.28f),
            PetalSpec(0.41f, 1.15f, 11f, 0.71f, 0.03f, 0.32f),
            PetalSpec(0.58f, 0.85f, 9f, 0.25f, 0.06f, 0.26f),
            PetalSpec(0.73f, 1.08f, 10f, 0.88f, 0.04f, 0.30f),
            PetalSpec(0.89f, 0.92f, 8f, 0.56f, 0.05f, 0.24f),
            PetalSpec(0.17f, 0.68f, 7f, 0.93f, 0.03f, 0.22f),
            PetalSpec(0.65f, 1.22f, 8f, 0.35f, 0.04f, 0.25f)
        )
    }
    val transition = rememberInfiniteTransition(label = "sakura")
    val progress by transition.animateFloat(
        initialValue = 0f,
        targetValue = 1f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 16000, easing = LinearEasing),
            repeatMode = RepeatMode.Restart
        ),
        label = "petalProgress"
    )

    Canvas(modifier = modifier.fillMaxSize()) {
        val w = size.width
        val h = size.height
        if (w <= 0f || h <= 0f) return@Canvas
        for (p in petals) {
            val t = (progress * p.speed + p.phase) % 1f
            val y = -30f + t * (h + 60f)
            val x = (p.xFrac + sin(t * 6.28318f + p.phase * 10f) * p.drift) * w
            val angle = (t * 360f + p.phase * 180f) % 360f
            val px = p.sizeDp * density
            rotate(degrees = angle, pivot = Offset(x, y)) {
                drawOval(
                    color = Color(0xFFF472B6).copy(alpha = p.alpha),
                    topLeft = Offset(x - px * 0.6f, y - px * 0.35f),
                    size = Size(px * 1.2f, px * 0.7f)
                )
            }
        }
    }
}
