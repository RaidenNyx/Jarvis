package com.raidennyx.jarvis

import android.app.Application
import android.content.Intent
import java.io.File
import java.io.PrintWriter
import java.io.StringWriter
import kotlin.system.exitProcess

/**
 * Installs a global uncaught-exception handler before any Activity/ViewModel runs
 * so unexpected device-specific crashes show a readable diagnostic screen instead
 * of silently closing to the launcher.
 */
class JarvisApplication : Application() {

    override fun onCreate() {
        super.onCreate()
        val prev = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { thread, throwable ->
            val sw = StringWriter()
            throwable.printStackTrace(PrintWriter(sw))
            val report = buildString {
                appendLine("J.A.R.V.I.S. Native v${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})")
                appendLine("Thread: ${thread.name}")
                appendLine("Error: ${throwable.javaClass.name}: ${throwable.message}")
                appendLine()
                append(sw.toString())
            }.take(16_000)

            runCatching {
                File(filesDir, CRASH_FILE_NAME).writeText(report, Charsets.UTF_8)
            }

            val launched = runCatching {
                val i = Intent(this, CrashActivity::class.java).apply {
                    putExtra(CrashActivity.EXTRA_REPORT, report)
                    addFlags(
                        Intent.FLAG_ACTIVITY_NEW_TASK or
                            Intent.FLAG_ACTIVITY_CLEAR_TASK or
                            Intent.FLAG_ACTIVITY_EXCLUDE_FROM_RECENTS
                    )
                }
                startActivity(i)
                true
            }.getOrDefault(false)

            if (!launched && prev != null) {
                prev.uncaughtException(thread, throwable)
            } else {
                android.os.Process.killProcess(android.os.Process.myPid())
                exitProcess(10)
            }
        }
    }

    companion object {
        const val CRASH_FILE_NAME = "last_crash.txt"
    }
}
