package com.raidennyx.jarvis

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Color
import android.graphics.Typeface
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import java.io.File

/**
 * Pure framework Activity (zero Compose/Media3/Firebase dependencies) running in :crash
 * process so startup exceptions always display cleanly with a one-tap Copy button.
 */
class CrashActivity : Activity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val report = intent?.getStringExtra(EXTRA_REPORT)
            ?: runCatching { File(filesDir, JarvisApplication.CRASH_FILE_NAME).readText() }.getOrNull()
            ?: "Unknown crash (no stack trace captured)."

        val pad = (16 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#070B12"))
            setPadding(pad, pad * 2, pad, pad)
        }

        val title = TextView(this).apply {
            text = "J.A.R.V.I.S. stopped unexpectedly"
            setTextColor(Color.parseColor("#F87171"))
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
        }
        val subtitle = TextView(this).apply {
            text = "Tap Copy Error below and share it so we can fix it immediately."
            setTextColor(Color.parseColor("#93A7BE"))
            textSize = 13f
            setPadding(0, pad / 2, 0, pad)
        }
        val copyBtn = Button(this).apply {
            text = "Copy Error Report"
            setOnClickListener {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                cm?.setPrimaryClip(ClipData.newPlainText("Jarvis Crash", report))
                Toast.makeText(this@CrashActivity, "Error report copied", Toast.LENGTH_SHORT).show()
            }
        }
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            )
            setPadding(0, pad, 0, 0)
        }
        val traceView = TextView(this).apply {
            text = report
            setTextColor(Color.parseColor("#EEF6FC"))
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }
        scroll.addView(traceView)

        root.addView(title)
        root.addView(subtitle)
        root.addView(copyBtn)
        root.addView(scroll)
        setContentView(root)
    }

    companion object {
        const val EXTRA_REPORT = "crash_report"
    }
}
