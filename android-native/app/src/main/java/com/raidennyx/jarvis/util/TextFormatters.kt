package com.raidennyx.jarvis.util

import com.raidennyx.jarvis.data.ImageCard
import java.util.Locale

object TextFormatters {

    private val mdImageRegex = Regex("""!\[([^\]]*)\]\((https://[^)\s]+)\)""")
    private val displayLatexRegex = Regex("""\$\$([\s\S]*?)\$\$|\\\[([\s\S]*?)\]""")
    private val inlineLatexRegex = Regex("""\\\(([\s\S]*?)\)|\$([^$\n]{1,120})\$""")
    private val fracRegex = Regex("""\\frac\{([^{}]+)\}\{([^{}]+)\}""")
    private val sqrtRegex = Regex("""\\sqrt\{([^{}]+)\}""")
    private val safeSchemePrefixes = listOf(
        "https://",
        "spotify:",
        "vnd.youtube:",
        "whatsapp:",
        "tg:",
        "discord:",
        "slack:",
        "mailto:",
        "tel:",
        "sms:"
    )

    fun extractMarkdownImages(text: String): List<ImageCard> {
        val seen = mutableSetOf<String>()
        val out = mutableListOf<ImageCard>()
        for (m in mdImageRegex.findAll(text)) {
            val url = m.groupValues[2]
            if (!url.startsWith("https://", ignoreCase = true) || !seen.add(url)) continue
            val title = m.groupValues[1].ifBlank { "Image" }.take(90)
            out.add(ImageCard(title = title, url = url, thumbnail = url))
            if (out.size >= 6) break
        }
        return out
    }

    fun stripMarkdownImages(text: String): String =
        mdImageRegex.replace(text, "").trim()

    /**
     * Converts LaTeX math snippets (e.g. $2 + 2 = 4$, \frac{1}{2}, \times) into clean readable prose
     * so answers never leak raw dollar signs or LaTeX backslashes on mobile screens.
     */
    fun stripLatexMath(raw: String): String {
        if (!raw.contains('$') && !raw.contains('\\')) return raw
        fun cleanExpr(expr: String): String = expr
            .replace(fracRegex, "($1 / $2)")
            .replace(sqrtRegex, "√($1)")
            .replace("\\times", "×")
            .replace("\\cdot", "·")
            .replace("\\div", "÷")
            .replace("\\pm", "±")
            .replace("\\neq", "≠")
            .replace("\\leq", "≤")
            .replace("\\geq", "≥")
            .replace("\\approx", "≈")
            .replace("\\pi", "π")
            .replace("\\infty", "∞")
            .replace("\\left", "")
            .replace("\\right", "")
            .replace(Regex("""\\text\{([^{}]*)\}"""), "$1")
            .replace(Regex("""\\mathrm\{([^{}]*)\}"""), "$1")
            .replace(Regex("""\\[a-zA-Z]+"""), "")
            .replace("{", "")
            .replace("}", "")
            .trim()

        // Skip currency patterns like "$100" when stripping inline $...$
        var out = displayLatexRegex.replace(raw) { m ->
            cleanExpr(m.groupValues[1].ifEmpty { m.groupValues[2] })
        }
        out = inlineLatexRegex.replace(out) { m ->
            val inside = m.groupValues[1].ifEmpty { m.groupValues[2] }
            if (inside.isBlank()) m.value
            else if (m.value.startsWith("$") && inside.first().isDigit() &&
                !inside.contains('=') && !inside.contains('\\') &&
                !inside.contains('+') && !inside.contains('^')
            ) {
                m.value
            } else {
                cleanExpr(inside)
            }
        }
        return out
    }

    fun cleanAssistantDisplayText(raw: String): String =
        stripLatexMath(stripMarkdownImages(raw))
            .replace(Regex("""\n{3,}"""), "\n\n")
            .trim()

    fun isSafeLaunchUrl(url: String): Boolean {
        val clean = url.trim().lowercase(Locale.ROOT)
        if (clean.isBlank()) return false
        return safeSchemePrefixes.any { clean.startsWith(it) }
    }

    fun isSafeHttpsUrl(url: String): Boolean =
        url.trim().startsWith("https://", ignoreCase = true)

    fun extractYoutubeId(raw: String): String {
        val clean = raw.trim()
        if (Regex("""^[A-Za-z0-9_-]{11}$""").matches(clean)) return clean
        val patterns = listOf(
            Regex("""[?&]v=([A-Za-z0-9_-]{11})"""),
            Regex("""youtu\.be/([A-Za-z0-9_-]{11})"""),
            Regex("""youtube\.com/(?:embed|shorts|live)/([A-Za-z0-9_-]{11})""")
        )
        for (p in patterns) {
            val m = p.find(clean)
            if (m != null) return m.groupValues[1]
        }
        return ""
    }

    fun formatDuration(ms: Long): String {
        val totalSec = (ms / 1000L).coerceAtLeast(0L)
        val m = totalSec / 60L
        val s = totalSec % 60L
        return String.format(Locale.ROOT, "%d:%02d", m, s)
    }

    fun formatCountdown(seconds: Long): String {
        val s = seconds.coerceAtLeast(0L)
        val h = s / 3600L
        val m = (s % 3600L) / 60L
        val rem = s % 60L
        return if (h > 0) {
            String.format(Locale.ROOT, "%d:%02d:%02d", h, m, rem)
        } else {
            String.format(Locale.ROOT, "%02d:%02d", m, rem)
        }
    }

    fun formatBytes(bytes: Long): String {
        if (bytes <= 0L) return "—"
        if (bytes < 1024L) return "$bytes B"
        val kb = bytes / 1024.0
        if (kb < 1024.0) return String.format(Locale.ROOT, "%.0f KB", kb)
        val mb = kb / 1024.0
        return String.format(Locale.ROOT, "%.1f MB", mb)
    }

    fun formatUptime(seconds: Long): String {
        if (seconds <= 0L) return "—"
        val d = seconds / 86400L
        val h = (seconds % 86400L) / 3600L
        val m = (seconds % 3600L) / 60L
        return when {
            d > 0 -> "${d}d ${h}h"
            h > 0 -> "${h}h ${m}m"
            else -> "${m}m"
        }
    }

    fun formatClockLabel(ms: Long = System.currentTimeMillis()): String {
        val cal = java.util.Calendar.getInstance().apply { timeInMillis = ms }
        return String.format(
            Locale.ROOT,
            "%02d:%02d",
            cal.get(java.util.Calendar.HOUR_OF_DAY),
            cal.get(java.util.Calendar.MINUTE)
        )
    }
}
