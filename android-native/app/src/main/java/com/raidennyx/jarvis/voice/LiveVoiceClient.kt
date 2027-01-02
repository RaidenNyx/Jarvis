package com.raidennyx.jarvis.voice

import android.annotation.SuppressLint
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.media.audiofx.NoiseSuppressor
import android.util.Base64
import com.raidennyx.jarvis.data.JarvisClient
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONObject
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Native bidirectional Gemini Live Voice client using AudioRecord (16kHz PCM16 with hardware AEC/NS)
 * and low-latency AudioTrack (24kHz PCM16 playback + instant barge-in flush) over /ws/live.
 */
class LiveVoiceClient(
    private val client: JarvisClient,
    private val scope: CoroutineScope,
    private val onStatus: (String) -> Unit,
    private val onTranscript: (role: String, text: String) -> Unit,
    private val onTurnComplete: () -> Unit = {},
    private val onError: (String) -> Unit,
    private val onActiveChanged: (Boolean) -> Unit
) {
    private val inputRate = 16000
    private val outputRate = 24000
    private val active = AtomicBoolean(false)

    @Volatile
    private var socket: WebSocket? = null
    private var recordJob: Job? = null
    private var audioRecord: AudioRecord? = null
    private var audioTrack: AudioTrack? = null
    private var aec: AcousticEchoCanceler? = null
    private var ns: NoiseSuppressor? = null

    fun isActive(): Boolean = active.get()

    fun start(): Boolean {
        if (active.get()) return true
        active.set(true)
        onActiveChanged(true)
        onStatus("Connecting Gemini Live voice…")

        val reqBuilder = Request.Builder().url(client.wsUrl("/ws/live"))
        val cookie = client.authCookieHeader()
        if (cookie.isNotBlank()) reqBuilder.header("Cookie", cookie)

        var ready = false
        var receivedError = false
        socket = client.httpClient.newWebSocket(reqBuilder.build(), object : WebSocketListener() {
            override fun onMessage(webSocket: WebSocket, text: String) {
                val msg = runCatching { JSONObject(text) }.getOrNull() ?: return
                when (msg.optString("type")) {
                    "ready" -> {
                        ready = true
                        val voice = msg.optString("voice", "audio")
                        onStatus("Gemini Live active ($voice) — speak anytime")
                        initOutputTrack()
                        startMicLoop(webSocket)
                    }
                    "audio" -> {
                        val b64 = msg.optString("data")
                        if (b64.isNotBlank()) {
                            val pcm = runCatching { Base64.decode(b64, Base64.DEFAULT) }.getOrNull()
                            if (pcm != null && pcm.isNotEmpty()) {
                                audioTrack?.write(pcm, 0, pcm.size)
                            }
                        }
                    }
                    "interrupted" -> {
                        runCatching {
                            audioTrack?.pause()
                            audioTrack?.flush()
                            audioTrack?.play()
                        }
                        onStatus("Interrupted — listening")
                    }
                    "input_transcript" -> msg.optString("text").takeIf { it.isNotBlank() }?.let {
                        onTranscript("user", it)
                    }
                    "output_transcript" -> msg.optString("text").takeIf { it.isNotBlank() }?.let {
                        onTranscript("assistant", it)
                    }
                    "status" -> msg.optString("message").takeIf { it.isNotBlank() }?.let(onStatus)
                    "interaction_status" -> {
                        if (msg.optString("interaction_status") == "IN_PROGRESS") onStatus("Thinking…")
                    }
                    "turn_complete" -> {
                        if (msg.optString("interaction_status") == "IN_PROGRESS") {
                            onStatus("Thinking…")
                        } else {
                            onTurnComplete()
                            onStatus("Gemini Live active — speak anytime")
                        }
                    }
                    "error" -> {
                        receivedError = true
                        onError(msg.optString("message", "Gemini Live voice error."))
                        stop(sendStop = false)
                    }
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (!receivedError) {
                    receivedError = true
                    onError("Could not connect to Gemini Live voice socket.")
                }
                stop(sendStop = false)
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (!ready && !receivedError && reason.isNotBlank()) {
                    onError("Live session closed: $reason")
                }
                stop(sendStop = false)
            }
        })
        return true
    }

    private fun initOutputTrack() {
        runCatching {
            val minBuf = AudioTrack.getMinBufferSize(
                outputRate,
                AudioFormat.CHANNEL_OUT_MONO,
                AudioFormat.ENCODING_PCM_16BIT
            ).coerceAtLeast(4096)
            audioTrack = AudioTrack.Builder()
                .setAudioAttributes(
                    AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                        .build()
                )
                .setAudioFormat(
                    AudioFormat.Builder()
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                        .setSampleRate(outputRate)
                        .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                        .build()
                )
                .setBufferSizeInBytes(minBuf * 2)
                .setTransferMode(AudioTrack.MODE_STREAM)
                .build().apply { play() }
        }
    }

    @SuppressLint("MissingPermission")
    private fun startMicLoop(ws: WebSocket) {
        recordJob?.cancel()
        recordJob = scope.launch(Dispatchers.IO) {
            try {
                val minBuf = AudioRecord.getMinBufferSize(
                    inputRate,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT
                ).coerceAtLeast(3200)
                val recorder = AudioRecord(
                    MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                    inputRate,
                    AudioFormat.CHANNEL_IN_MONO,
                    AudioFormat.ENCODING_PCM_16BIT,
                    minBuf * 2
                )
                if (recorder.state != AudioRecord.STATE_INITIALIZED) {
                    recorder.release()
                    onError("Could not initialize microphone for Gemini Live.")
                    stop(sendStop = false)
                    return@launch
                }
                audioRecord = recorder
                if (AcousticEchoCanceler.isAvailable()) {
                    aec = AcousticEchoCanceler.create(recorder.audioSessionId)?.apply { enabled = true }
                }
                if (NoiseSuppressor.isAvailable()) {
                    ns = NoiseSuppressor.create(recorder.audioSessionId)?.apply { enabled = true }
                }
                recorder.startRecording()
                val buf = ByteArray(2048)
                while (isActive && active.get()) {
                    val read = recorder.read(buf, 0, buf.size)
                    if (read > 0) {
                        val b64 = Base64.encodeToString(buf, 0, read, Base64.NO_WRAP)
                        val frame = JSONObject()
                            .put("type", "audio")
                            .put("data", b64)
                            .put("sample_rate", inputRate)
                        ws.send(frame.toString())
                    }
                }
            } catch (e: Exception) {
                if (active.get()) onError("Live mic stream error: ${e.message}")
            }
        }
    }

    fun sendText(text: String): Boolean {
        if (!active.get() || text.isBlank()) return false
        return socket?.send(JSONObject().put("type", "text").put("text", text).toString()) == true
    }

    fun stop(sendStop: Boolean = true) {
        if (!active.getAndSet(false) && socket == null) return
        recordJob?.cancel()
        recordJob = null
        runCatching { aec?.release() }; aec = null
        runCatching { ns?.release() }; ns = null
        runCatching {
            audioRecord?.stop()
            audioRecord?.release()
        }
        audioRecord = null
        runCatching {
            audioTrack?.pause()
            audioTrack?.flush()
            audioTrack?.stop()
            audioTrack?.release()
        }
        audioTrack = null
        val old = socket
        socket = null
        runCatching {
            if (sendStop) old?.send(JSONObject().put("type", "stop").toString())
            old?.close(1000, "Client stopped")
        }
        onActiveChanged(false)
    }
}
