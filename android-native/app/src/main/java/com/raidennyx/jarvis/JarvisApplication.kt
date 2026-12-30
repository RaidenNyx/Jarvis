package com.raidennyx.jarvis

import android.app.Application
import android.content.Context
import android.content.Intent
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import kotlin.system.exitProcess

/**
 * Installs an uncaught-exception handler inside attachBaseContext() so even crashes
 * inside ContentProvider.onCreate() (before Application.onCreate()) are persisted
 * to disk and surfaced on screen instead of silently auto-closing.
 */
class JarvisApplication : Application() {

    override fun attachBaseContext(base: Context?) {
        super.attachBaseContext(base)
        if (base != null) {
            installCrashHandler(base)
        }
    }

    override fun onCreate() {
        super.onCreate()
        installCrashHandler(this)
    }

    private fun installCrashHandler(ctx: Context) {
        if (installed) return
        installed = true
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            val report = formatThrowable(thread.name, throwable)
            runCatching { android.util.Log.e("JARVIS_CRASH", report) }
            runCatching {
                File(ctx.filesDir, CRASH_FILE_NAME).writeText(report, Charsets.UTF_8)
            }
            runCatching {
                ctx.getExternalFilesDir(null)?.let { ext ->
                    File(ext, "jarvis_crash.txt").writeText(report, Charsets.UTF_8)
                }
            }
            runCatching {
                ctx.getSharedPreferences(CRASH_PREFS, Context.MODE_PRIVATE)
                    .edit()
                    .putString(CRASH_KEY, report)
                    .commit()
            }
            val launched = runCatching {
                val i = Intent(ctx, CrashActivity::class.java).apply {
                    putExtra(CrashActivity.EXTRA_REPORT, report)
                    addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TASK)
                }
                ctx.startActivity(i)
                true
            }.getOrDefault(false)

            if (!launched && prev != null) {
                prev.uncaughtException(thread, throwable)
            } else {
                // Allow Binder IPC for CrashActivity launch to complete before terminating
                runCatching { Thread.sleep(250) }
                android.os.Process.killProcess(android.os.Process.myPid())
                exitProcess(10)
            }
        }
    }

    companion object {
        const val CRASH_FILE_NAME = "last_crash.txt"
        const val CRASH_PREFS = "jarvis_crash_prefs"
        const val CRASH_KEY = "last_report"

        @Volatile
        private var installed = false

        fun formatThrowable(threadName: String, throwable: Throwable): String {
            val sw = StringWriter()
            throwable.printStackTrace(PrintWriter(sw))
            return buildString {
                appendLine("J.A.R.V.I.S. Native v${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
                appendLine("Android API: ${android.os.Build.VERSION.SDK_INT} (${android.os.Build.MANUFACTURER} ${android.os.Build.MODEL})")
                appendLine("Thread: $threadName")
                appendLine("Error: ${throwable.javaClass.name}: ${throwable.message}")
                appendLine()
                append(sw.toString())
            }.take(16_000)
        }

        fun readSavedCrash(ctx: Context): String? {
            val fileText = runCatching {
                val f = File(ctx.filesDir, CRASH_FILE_NAME)
                if (f.isFile) f.readText(Charsets.UTF_8).takeIf { it.isNotBlank() } else null
            }.getOrNull()
            if (!fileText.isNullOrBlank()) return fileText
            return runCatching {
                ctx.getSharedPreferences(CRASH_PREFS, Context.MODE_PRIVATE)
                    .getString(CRASH_KEY, null)
                    ?.takeIf { it.isNotBlank() }
            }.getOrNull()
        }

        fun clearSavedCrash(ctx: Context) {
            runCatching { File(ctx.filesDir, CRASH_FILE_NAME).delete() }
            runCatching {
                ctx.getSharedPreferences(CRASH_PREFS, Context.MODE_PRIVATE)
                    .edit()
                    .remove(CRASH_KEY)
                    .commit()
            }
        }
    }
}
