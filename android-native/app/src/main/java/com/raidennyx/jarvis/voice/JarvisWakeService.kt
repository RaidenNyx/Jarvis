package com.raidennyx.jarvis.voice

import android.Manifest
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import androidx.core.app.NotificationCompat
import androidx.core.content.ContextCompat
import com.raidennyx.jarvis.MainActivity
import com.raidennyx.jarvis.data.SecurePrefs
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Foreground microphone service providing background hands-free wake-word detection
 * ("Hey Jarvis", Japanese katakana aliases, or a custom wake word) while the app is
 * backgrounded or minimized. Displays an ongoing notification with a Stop action.
 */
class JarvisWakeService : Service() {

    private val mainHandler = Handler(Looper.getMainLooper())
    private lateinit var prefs: SecurePrefs
    private var recognizer: SpeechRecognizer? = null
    private var consecutiveErrors = 0
    private var isListening = false
    private var stopped = false

    private val restartRunnable = Runnable {
        if (!stopped && !appInForeground.get() && !isListening) {
            startRecognitionCycle()
        }
    }

    override fun onCreate() {
        super.onCreate()
        prefs = SecurePrefs(this)
        createChannel()
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                prefs.bgWakeServiceEnabled = false
                stopSelfCleanly()
                return START_NOT_STICKY
            }
            ACTION_PAUSE -> {
                cancelCycle()
                return START_STICKY
            }
            ACTION_RESUME -> {
                if (!stopped && !appInForeground.get() && hasMicPermission()) {
                    scheduleRestart(400L)
                }
                return START_STICKY
            }
        }

        if (!hasMicPermission()) {
            prefs.bgWakeServiceEnabled = false
            stopSelf()
            return START_NOT_STICKY
        }

        stopped = false
        val notif = buildNotification("Listening for \"${prefs.wakeWord}\"…")
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
            val fgsType = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE
            } else {
                0
            }
            if (fgsType != 0) {
                startForeground(NOTIFICATION_ID, notif, fgsType)
            } else {
                startForeground(NOTIFICATION_ID, notif)
            }
        } else {
            startForeground(NOTIFICATION_ID, notif)
        }

        isRunning.set(true)
        if (!appInForeground.get()) {
            scheduleRestart(350L)
        }
        return START_STICKY
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onDestroy() {
        stopped = true
        isRunning.set(false)
        mainHandler.removeCallbacks(restartRunnable)
        runCatching { recognizer?.destroy() }
        recognizer = null
        super.onDestroy()
    }

    private fun stopSelfCleanly() {
        stopped = true
        isRunning.set(false)
        mainHandler.removeCallbacks(restartRunnable)
        runCatching { recognizer?.destroy() }
        recognizer = null
        stopForeground(STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    private fun cancelCycle() {
        mainHandler.removeCallbacks(restartRunnable)
        mainHandler.post {
            runCatching { recognizer?.cancel() }
            isListening = false
        }
    }

    private fun scheduleRestart(delayMs: Long) {
        if (stopped || appInForeground.get()) return
        mainHandler.removeCallbacks(restartRunnable)
        mainHandler.postDelayed(restartRunnable, delayMs)
    }

    private fun startRecognitionCycle() {
        if (stopped || appInForeground.get() || !hasMicPermission()) return
        if (!SpeechRecognizer.isRecognitionAvailable(this)) return
        mainHandler.post {
            ensureRecognizer()
            val tag = VoiceEngine.localeForCode(prefs.voiceLanguage).toLanguageTag()
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, tag)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            }
            isListening = true
            runCatching { recognizer?.startListening(intent) }.onFailure {
                isListening = false
                scheduleRestart(1200L)
            }
        }
    }

    private fun ensureRecognizer() {
        if (recognizer != null) return
        recognizer = SpeechRecognizer.createSpeechRecognizer(this).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {
                    isListening = false
                }

                override fun onError(error: Int) {
                    isListening = false
                    if (stopped || appInForeground.get()) return
                    if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                        prefs.bgWakeServiceEnabled = false
                        stopSelfCleanly()
                        return
                    }
                    val silent = error == SpeechRecognizer.ERROR_NO_MATCH ||
                        error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
                    if (silent) {
                        consecutiveErrors = 0
                        scheduleRestart(600L)
                    } else {
                        consecutiveErrors++
                        val backoff = (900L * consecutiveErrors).coerceAtMost(8000L)
                        scheduleRestart(backoff)
                    }
                }

                override fun onResults(results: Bundle?) {
                    isListening = false
                    consecutiveErrors = 0
                    val candidates = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION).orEmpty()
                    val matched = candidates.firstNotNullOfOrNull {
                        VoiceEngine.matchWakePhrase(it, prefs.wakeWord)
                    }
                    if (matched != null) {
                        launchJarvisForCommand(matched)
                    } else {
                        scheduleRestart(550L)
                    }
                }

                override fun onPartialResults(partialResults: Bundle?) {}
                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
        }
    }

    private fun launchJarvisForCommand(remainder: String) {
        val launchIntent = Intent(this, MainActivity::class.java).apply {
            action = ACTION_WAKE_COMMAND
            putExtra(EXTRA_WAKE_COMMAND, remainder)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP)
        }
        runCatching { startActivity(launchIntent) }
    }

    private fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED

    private fun createChannel() {
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                CHANNEL_ID,
                "Jarvis Background Wake Word",
                NotificationManager.IMPORTANCE_LOW
            ).apply {
                description = "Shown while Jarvis listens for your wake word in the background."
                setShowBadge(false)
            }
            val nm = getSystemService(Context.NOTIFICATION_SERVICE) as? NotificationManager
            nm?.createNotificationChannel(ch)
        }
    }

    private fun buildNotification(text: String): Notification {
        val openPi = PendingIntent.getActivity(
            this,
            10,
            Intent(this, MainActivity::class.java).apply {
                flags = Intent.FLAG_ACTIVITY_SINGLE_TOP or Intent.FLAG_ACTIVITY_CLEAR_TOP
            },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val stopPi = PendingIntent.getService(
            this,
            11,
            Intent(this, JarvisWakeService::class.java).apply { action = ACTION_STOP },
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        return NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle("J.A.R.V.I.S. Wake Word Active")
            .setContentText(text)
            .setOngoing(true)
            .setOnlyAlertOnce(true)
            .setPriority(NotificationCompat.PRIORITY_LOW)
            .setContentIntent(openPi)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, "Stop", stopPi)
            .build()
    }

    companion object {
        const val CHANNEL_ID = "jarvis_wake_channel"
        const val NOTIFICATION_ID = 2042
        const val ACTION_START = "com.raidennyx.jarvis.WAKE_START"
        const val ACTION_STOP = "com.raidennyx.jarvis.WAKE_STOP"
        const val ACTION_PAUSE = "com.raidennyx.jarvis.WAKE_PAUSE"
        const val ACTION_RESUME = "com.raidennyx.jarvis.WAKE_RESUME"
        const val ACTION_WAKE_COMMAND = "com.raidennyx.jarvis.ACTION_WAKE_COMMAND"
        const val EXTRA_WAKE_COMMAND = "wake_command"

        val isRunning = AtomicBoolean(false)
        val appInForeground = AtomicBoolean(true)

        fun start(context: Context) {
            val intent = Intent(context, JarvisWakeService::class.java).apply { action = ACTION_START }
            ContextCompat.startForegroundService(context, intent)
        }

        fun stop(context: Context) {
            if (!isRunning.get()) return
            context.startService(Intent(context, JarvisWakeService::class.java).apply { action = ACTION_STOP })
        }

        fun notifyForegroundChanged(context: Context, inForeground: Boolean) {
            appInForeground.set(inForeground)
            if (!isRunning.get()) return
            val act = if (inForeground) ACTION_PAUSE else ACTION_RESUME
            runCatching {
                context.startService(Intent(context, JarvisWakeService::class.java).apply { action = act })
            }
        }
    }
}
