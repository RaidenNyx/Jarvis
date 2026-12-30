package com.raidennyx.jarvis.voice

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import com.raidennyx.jarvis.data.JarvisCatalogs
import java.util.Locale
import java.util.UUID

/**
 * Native Android SpeechRecognizer + TextToSpeech controller with:
 * - Push-to-talk (PTT) dictation
 * - Wake-word continuous listening loop (English, Japanese katakana aliases, or custom wake word)
 * - Customizable speech rate / pitch and auto-listen callback
 * - Safe fallback TTS when Cloud TTS (/api/voice/tts) is unavailable
 */
class VoiceEngine(
    private val context: Context,
    private val onPartialResult: (String) -> Unit,
    private val onFinalResult: (spoken: String, fromWake: Boolean) -> Unit,
    private val onWakeDetected: (commandRemainder: String) -> Unit,
    private val onError: (message: String, fromWake: Boolean) -> Unit,
    private val onSpeakingChanged: (Boolean) -> Unit,
    private val onSpeechDone: () -> Unit
) {
    private val mainHandler = Handler(Looper.getMainLooper())
    private var speechRecognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var activeLocale: Locale = Locale.UK
    private var speechRate: Float = 0.96f
    private var speechPitch: Float = 0.86f

    private var wakeModeEnabled = false
    private var wakeWord = "jarvis"
    private var currentLangCode = "en-GB"
    private var listeningForCommandAfterWake = false
    private var activeSessionIsWake = false
    private var wakePaused = false
    private var consecutiveWakeErrors = 0
    private var isListeningNow = false
    private var isReleased = false

    private val restartWakeRunnable = Runnable {
        if (!isReleased && wakeModeEnabled && !wakePaused && !isListeningNow) {
            beginRecognition(fromWake = true)
        }
    }

    init {
        initTts()
    }

    private fun initTts() {
        runCatching {
            tts = TextToSpeech(context.applicationContext) { status ->
                ttsReady = status == TextToSpeech.SUCCESS
                if (ttsReady) {
                    runCatching {
                        tts?.language = activeLocale
                        tts?.setSpeechRate(speechRate)
                        tts?.setPitch(speechPitch)
                        tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                            override fun onStart(utteranceId: String?) {
                                mainHandler.post { onSpeakingChanged(true) }
                            }

                            override fun onDone(utteranceId: String?) {
                                mainHandler.post {
                                    onSpeakingChanged(false)
                                    onSpeechDone()
                                }
                            }

                            @Deprecated("Deprecated in Java")
                            override fun onError(utteranceId: String?) {
                                mainHandler.post {
                                    onSpeakingChanged(false)
                                    onSpeechDone()
                                }
                            }

                            override fun onError(utteranceId: String?, errorCode: Int) {
                                mainHandler.post {
                                    onSpeakingChanged(false)
                                    onSpeechDone()
                                }
                            }
                        })
                    }
                }
            }
        }
    }

    fun setLanguageCode(code: String) {
        currentLangCode = code.trim().ifBlank { "en-GB" }
        val loc = localeForCode(currentLangCode)
        activeLocale = loc
        if (ttsReady) {
            tts?.language = loc
        }
    }

    fun setVoiceTuning(rate: Float, pitch: Float) {
        speechRate = rate.coerceIn(0.7f, 1.4f)
        speechPitch = pitch.coerceIn(0.6f, 1.5f)
        if (ttsReady) {
            tts?.setSpeechRate(speechRate)
            tts?.setPitch(speechPitch)
        }
    }

    fun setWakeConfig(enabled: Boolean, customWakeWord: String) {
        wakeWord = customWakeWord.trim().lowercase().ifBlank { "jarvis" }
        val changed = wakeModeEnabled != enabled
        wakeModeEnabled = enabled
        if (!enabled) {
            listeningForCommandAfterWake = false
            mainHandler.removeCallbacks(restartWakeRunnable)
            if (activeSessionIsWake && isListeningNow) {
                cancelListening()
            }
        } else if (changed && !wakePaused && !isListeningNow) {
            consecutiveWakeErrors = 0
            scheduleWakeRestart(400L)
        }
    }

    fun setWakePaused(paused: Boolean) {
        wakePaused = paused
        if (paused) {
            mainHandler.removeCallbacks(restartWakeRunnable)
            if (activeSessionIsWake && isListeningNow) {
                cancelListening()
            }
        } else if (wakeModeEnabled && !isListeningNow && !isReleased) {
            consecutiveWakeErrors = 0
            scheduleWakeRestart(550L)
        }
    }

    fun startListening(languageCode: String): Boolean {
        setLanguageCode(languageCode)
        stopSpeaking()
        listeningForCommandAfterWake = false
        mainHandler.removeCallbacks(restartWakeRunnable)
        return beginRecognition(fromWake = false)
    }

    private fun beginRecognition(fromWake: Boolean): Boolean {
        if (isReleased) return false
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            if (!fromWake) onError("Speech recognition service unavailable on this device.", false)
            return false
        }
        activeSessionIsWake = fromWake
        isListeningNow = true
        mainHandler.post {
            ensureRecognizer()
            val tag = localeForCode(currentLangCode).toLanguageTag()
            val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
                putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
                putExtra(RecognizerIntent.EXTRA_LANGUAGE, tag)
                putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
                putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 3)
            }
            runCatching {
                speechRecognizer?.startListening(intent)
            }.onFailure {
                isListeningNow = false
                if (!fromWake) onError("Could not start microphone listener.", false)
            }
        }
        return true
    }

    private fun ensureRecognizer() {
        if (speechRecognizer != null) return
        speechRecognizer = SpeechRecognizer.createSpeechRecognizer(context).apply {
            setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) {}
                override fun onBeginningOfSpeech() {}
                override fun onRmsChanged(rmsdB: Float) {}
                override fun onBufferReceived(buffer: ByteArray?) {}
                override fun onEndOfSpeech() {
                    isListeningNow = false
                }

                override fun onError(error: Int) {
                    isListeningNow = false
                    val isSilentTimeout = error == SpeechRecognizer.ERROR_NO_MATCH ||
                        error == SpeechRecognizer.ERROR_SPEECH_TIMEOUT
                    if (activeSessionIsWake) {
                        if (isSilentTimeout) {
                            consecutiveWakeErrors = 0
                            scheduleWakeRestart(450L)
                        } else if (error == SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS) {
                            wakeModeEnabled = false
                            onError("Microphone permission required for wake word.", true)
                        } else {
                            consecutiveWakeErrors++
                            if (consecutiveWakeErrors < 6) {
                                val backoff = (700L * consecutiveWakeErrors).coerceAtMost(4000L)
                                scheduleWakeRestart(backoff)
                            } else {
                                onError("Wake listener paused after repeated mic errors.", true)
                            }
                        }
                        return
                    }
                    val msg = when (error) {
                        SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> ""
                        SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Microphone permission required."
                        SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Speech service network error."
                        else -> "Voice input error ($error)."
                    }
                    onError(msg, false)
                    if (wakeModeEnabled && !wakePaused) scheduleWakeRestart(650L)
                }

                override fun onResults(results: Bundle?) {
                    isListeningNow = false
                    consecutiveWakeErrors = 0
                    val candidates = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION).orEmpty()
                    val best = candidates.firstOrNull().orEmpty().trim()
                    if (activeSessionIsWake) {
                        if (listeningForCommandAfterWake) {
                            listeningForCommandAfterWake = false
                            if (best.isNotBlank()) onFinalResult(best, true)
                            else scheduleWakeRestart(450L)
                            return
                        }
                        val match = candidates.firstNotNullOfOrNull { matchWakePhrase(it, wakeWord) }
                        if (match != null) {
                            val remainder = match
                            if (remainder.isNotBlank()) {
                                onFinalResult(remainder, true)
                            } else {
                                listeningForCommandAfterWake = true
                                onWakeDetected("")
                                scheduleWakeRestart(220L)
                            }
                        } else {
                            scheduleWakeRestart(420L)
                        }
                        return
                    }
                    if (best.isNotBlank()) {
                        onFinalResult(best, false)
                    } else {
                        onError("", false)
                    }
                    if (wakeModeEnabled && !wakePaused) scheduleWakeRestart(650L)
                }

                override fun onPartialResults(partialResults: Bundle?) {
                    val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                        ?.firstOrNull().orEmpty().trim()
                    if (partial.isNotBlank() && (!activeSessionIsWake || listeningForCommandAfterWake)) {
                        onPartialResult(partial)
                    }
                }

                override fun onEvent(eventType: Int, params: Bundle?) {}
            })
        }
    }

    private fun scheduleWakeRestart(delayMs: Long) {
        if (isReleased || !wakeModeEnabled || wakePaused) return
        mainHandler.removeCallbacks(restartWakeRunnable)
        mainHandler.postDelayed(restartWakeRunnable, delayMs)
    }

    fun stopListening() {
        mainHandler.post {
            runCatching { speechRecognizer?.stopListening() }
            isListeningNow = false
        }
    }

    fun cancelListening() {
        mainHandler.post {
            runCatching { speechRecognizer?.cancel() }
            isListeningNow = false
        }
    }

    fun speak(rawText: String, rateOverride: Float? = null, pitchOverride: Float? = null) {
        if (!ttsReady) {
            onSpeechDone()
            return
        }
        val cleaned = cleanForSpeech(rawText)
        if (cleaned.isBlank()) {
            onSpeechDone()
            return
        }
        tts?.setSpeechRate((rateOverride ?: speechRate).coerceIn(0.7f, 1.4f))
        tts?.setPitch((pitchOverride ?: speechPitch).coerceIn(0.6f, 1.5f))
        tts?.language = activeLocale
        tts?.speak(cleaned, TextToSpeech.QUEUE_FLUSH, null, "jarvis-${UUID.randomUUID()}")
    }

    fun stopSpeaking() {
        if (ttsReady) tts?.stop()
        onSpeakingChanged(false)
    }

    fun release() {
        isReleased = true
        mainHandler.removeCallbacks(restartWakeRunnable)
        runCatching {
            speechRecognizer?.destroy()
        }
        speechRecognizer = null
        runCatching {
            tts?.stop()
            tts?.shutdown()
        }
        tts = null
        ttsReady = false
    }

    private fun cleanForSpeech(text: String): String =
        text
            .replace(Regex("""```[\s\S]*?```"""), " code snippet ")
            .replace(Regex("""!\[[^\]]*\]\([^)]+\)"""), "")
            .replace(Regex("""\[([^\]]+)\]\([^)]+\)"""), "$1")
            .replace(Regex("""[*_`#~]+"""), "")
            .replace(Regex("""https?://\S+"""), "")
            .replace(Regex("""\s+"""), " ")
            .trim()
            .take(900)

    companion object {
        fun localeForCode(code: String): Locale {
            val clean = code.trim()
            return if (clean.isBlank() || clean.equals("auto", ignoreCase = true)) {
                Locale.UK
            } else {
                Locale.forLanguageTag(clean)
            }
        }

        /**
         * Matches English/custom wake words and Japanese katakana/hiragana aliases.
         * Returns the spoken command remainder (possibly empty string if only the wake word was said),
         * or null when no wake word matched.
         */
        fun matchWakePhrase(rawTranscript: String, customWakeWord: String): String? {
            val text = rawTranscript.trim()
            if (text.isBlank()) return null
            val lower = text.lowercase()
            val wake = customWakeWord.trim().lowercase().ifBlank { "jarvis" }

            val prefixes = listOf("hey ", "ok ", "okay ", "hi ", "yo ", "ヘイ", "ねえ", "ねぇ", "おーい", "おい", "オーケー", "オッケー")
            val candidates = buildList {
                add(wake)
                if (wake == "jarvis") {
                    add("j.a.r.v.i.s")
                    add("jarv")
                    addAll(JarvisCatalogs.JP_WAKE_ALIASES)
                }
            }

            for (alias in candidates) {
                val idx = lower.indexOf(alias)
                if (idx < 0) continue
                // Guard prefix match for ASCII wake words so we only match start or polite greeting + wake word
                val before = lower.substring(0, idx).trim()
                val isJp = alias.any { it.code > 0x3000 }
                val allowedBefore = before.isEmpty() ||
                    before.length <= 16 && prefixes.any { before == it.trim() || before.endsWith(it.trim()) }
                if (!isJp && idx > 0 && !allowedBefore) continue
                if (!isJp) {
                    val endIdx = idx + alias.length
                    if (idx > 0 && lower[idx - 1].isLetterOrDigit()) continue
                    if (endIdx < lower.length && lower[endIdx].isLetterOrDigit()) continue
                }
                val after = text.substring(idx + alias.length)
                    .trimStart(' ', ',', '.', '!', '?', ':', ';', '、', '。', '！', '？', 'ー')
                    .trim()
                return after
            }
            return null
        }
    }
}
