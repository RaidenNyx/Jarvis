package com.raidennyx.jarvis.voice

import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import java.util.Locale
import java.util.UUID

/**
 * Native Android push-to-talk SpeechRecognizer + TextToSpeech controller.
 * Automatically adapts recognition and synthesis locale between English and Japanese.
 */
class VoiceEngine(
    private val context: Context,
    private val onPartialResult: (String) -> Unit,
    private val onFinalResult: (String) -> Unit,
    private val onError: (String) -> Unit,
    private val onSpeakingChanged: (Boolean) -> Unit
) {
    private var speechRecognizer: SpeechRecognizer? = null
    private var tts: TextToSpeech? = null
    private var ttsReady = false
    private var activeLocale: Locale = Locale.UK

    init {
        initTts()
    }

    private fun initTts() {
        tts = TextToSpeech(context.applicationContext) { status ->
            ttsReady = status == TextToSpeech.SUCCESS
            if (ttsReady) {
                tts?.language = activeLocale
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) = onSpeakingChanged(true)
                    override fun onDone(utteranceId: String?) = onSpeakingChanged(false)
                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) = onSpeakingChanged(false)
                    override fun onError(utteranceId: String?, errorCode: Int) = onSpeakingChanged(false)
                })
            }
        }
    }

    fun setLanguageCode(code: String) {
        val loc = localeForCode(code)
        activeLocale = loc
        if (ttsReady) {
            tts?.language = loc
        }
    }

    fun startListening(languageCode: String): Boolean {
        if (!SpeechRecognizer.isRecognitionAvailable(context)) {
            onError("Speech recognition service unavailable on this device.")
            return false
        }
        stopSpeaking()
        if (speechRecognizer == null) {
            speechRecognizer = SpeechRecognizer.createSpeechRecognizer(context).apply {
                setRecognitionListener(object : RecognitionListener {
                    override fun onReadyForSpeech(params: Bundle?) {}
                    override fun onBeginningOfSpeech() {}
                    override fun onRmsChanged(rmsdB: Float) {}
                    override fun onBufferReceived(buffer: ByteArray?) {}
                    override fun onEndOfSpeech() {}
                    override fun onError(error: Int) {
                        val msg = when (error) {
                            SpeechRecognizer.ERROR_NO_MATCH, SpeechRecognizer.ERROR_SPEECH_TIMEOUT -> ""
                            SpeechRecognizer.ERROR_INSUFFICIENT_PERMISSIONS -> "Microphone permission required."
                            SpeechRecognizer.ERROR_NETWORK, SpeechRecognizer.ERROR_NETWORK_TIMEOUT -> "Speech service network error."
                            else -> "Voice input error ($error)."
                        }
                        onError(msg)
                    }

                    override fun onResults(results: Bundle?) {
                        val best = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
                        if (best.isNotBlank()) onFinalResult(best) else onError("")
                    }

                    override fun onPartialResults(partialResults: Bundle?) {
                        val partial = partialResults?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)?.firstOrNull().orEmpty()
                        if (partial.isNotBlank()) onPartialResult(partial)
                    }

                    override fun onEvent(eventType: Int, params: Bundle?) {}
                })
            }
        }
        val tag = localeForCode(languageCode).toLanguageTag()
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, tag)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, true)
            putExtra(RecognizerIntent.EXTRA_MAX_RESULTS, 1)
        }
        speechRecognizer?.startListening(intent)
        return true
    }

    fun stopListening() {
        speechRecognizer?.stopListening()
    }

    fun speak(rawText: String, isAnime: Boolean) {
        if (!ttsReady) return
        val cleaned = cleanForSpeech(rawText)
        if (cleaned.isBlank()) return
        tts?.setPitch(if (isAnime) 1.18f else 0.94f)
        tts?.setSpeechRate(if (isAnime) 1.06f else 0.98f)
        tts?.language = activeLocale
        tts?.speak(cleaned, TextToSpeech.QUEUE_FLUSH, null, "jarvis-${UUID.randomUUID()}")
    }

    fun stopSpeaking() {
        if (ttsReady) tts?.stop()
        onSpeakingChanged(false)
    }

    fun release() {
        speechRecognizer?.destroy()
        speechRecognizer = null
        tts?.stop()
        tts?.shutdown()
        tts = null
        ttsReady = false
    }

    private fun cleanForSpeech(text: String): String =
        text
            .replace(Regex("""```[\s\S]*?```"""), " code snippet ")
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
    }
}
