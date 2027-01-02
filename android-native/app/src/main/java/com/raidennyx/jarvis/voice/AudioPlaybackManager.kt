package com.raidennyx.jarvis.voice

import android.content.Context
import android.net.Uri
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.ProgressiveMediaSource
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.io.File

/**
 * Lazy Media3 ExoPlayer controller for Lyria 4 generated tracks and cloud TTS audio.
 * Sends Jarvis session cookies for authenticated remote streams, configures proper
 * media/speech audio attributes, and rotates TTS temp files to avoid format/lock glitches.
 */
@androidx.annotation.OptIn(UnstableApi::class)
class AudioPlaybackManager(
    context: Context,
    private val scope: CoroutineScope,
    private val onProgress: (isPlaying: Boolean, posMs: Long, durMs: Long) -> Unit,
    private val onTrackEnded: () -> Unit,
    private val onPlaybackError: (String) -> Unit
) {
    private val appContext = context.applicationContext
    private var musicPlayer: ExoPlayer? = null
    private var ttsPlayer: ExoPlayer? = null
    private var progressJob: Job? = null
    private var ttsDoneCallback: (() -> Unit)? = null
    private var ttsSlot = 0
    private var activeTtsFile: File? = null

    private fun ensureMusicPlayer(): ExoPlayer? {
        musicPlayer?.let { return it }
        return runCatching {
            val attrs = AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_MUSIC)
                .build()
            ExoPlayer.Builder(appContext)
                .setAudioAttributes(attrs, true)
                .setHandleAudioBecomingNoisy(true)
                .build()
                .apply {
                    addListener(object : Player.Listener {
                        override fun onIsPlayingChanged(isPlaying: Boolean) {
                            emitProgress()
                            if (isPlaying) startProgressLoop() else stopProgressLoop()
                        }

                        override fun onPlaybackStateChanged(playbackState: Int) {
                            emitProgress()
                            if (playbackState == Player.STATE_ENDED) {
                                stopProgressLoop()
                                onProgress(false, currentPosition.coerceAtLeast(0L), duration.coerceAtLeast(0L))
                                onTrackEnded()
                            }
                        }

                        override fun onPlayerError(error: PlaybackException) {
                            stopProgressLoop()
                            onPlaybackError(error.errorCodeName.ifBlank { error.message ?: "Playback error" })
                        }
                    })
                    musicPlayer = this
                }
        }.onFailure { err ->
            onPlaybackError(err.message ?: "Audio player unavailable on this device.")
        }.getOrNull()
    }

    private fun ensureTtsPlayer(): ExoPlayer? {
        ttsPlayer?.let { return it }
        return runCatching {
            val attrs = AudioAttributes.Builder()
                .setUsage(C.USAGE_MEDIA)
                .setContentType(C.AUDIO_CONTENT_TYPE_SPEECH)
                .build()
            ExoPlayer.Builder(appContext)
                .setAudioAttributes(attrs, false)
                .build()
                .apply {
                    addListener(object : Player.Listener {
                        override fun onPlaybackStateChanged(playbackState: Int) {
                            if (playbackState == Player.STATE_ENDED) {
                                val cb = ttsDoneCallback
                                ttsDoneCallback = null
                                cb?.invoke()
                            }
                        }

                        override fun onPlayerError(error: PlaybackException) {
                            val cb = ttsDoneCallback
                            ttsDoneCallback = null
                            cb?.invoke()
                        }
                    })
                    ttsPlayer = this
                }
        }.getOrNull()
    }

    fun playLocalFile(filePath: String) {
        val f = File(filePath)
        if (!f.isFile) {
            onPlaybackError("Audio file missing on device.")
            return
        }
        val p = ensureMusicPlayer() ?: return
        p.setMediaItem(MediaItem.fromUri(Uri.fromFile(f)))
        p.prepare()
        p.playWhenReady = true
    }

    fun playStreamUrl(url: String, cookieHeader: String = "") {
        val p = ensureMusicPlayer() ?: return
        if (cookieHeader.isNotBlank() && url.startsWith("https://", ignoreCase = true)) {
            val dsFactory = DefaultHttpDataSource.Factory()
                .setUserAgent("JarvisNative/2.0")
                .setDefaultRequestProperties(mapOf("Cookie" to cookieHeader))
            val mediaSource = ProgressiveMediaSource.Factory(dsFactory)
                .createMediaSource(MediaItem.fromUri(url))
            p.setMediaSource(mediaSource)
        } else {
            p.setMediaItem(MediaItem.fromUri(url))
        }
        p.prepare()
        p.playWhenReady = true
    }

    fun togglePlayPause() {
        val p = musicPlayer ?: return
        if (p.isPlaying) p.pause() else p.play()
    }

    fun pause() {
        musicPlayer?.pause()
    }

    fun resume() {
        val p = musicPlayer ?: return
        if (p.mediaItemCount > 0) {
            if (p.playbackState == Player.STATE_ENDED) p.seekTo(0L)
            p.play()
        }
    }

    fun stopMusic() {
        stopProgressLoop()
        musicPlayer?.stop()
        musicPlayer?.clearMediaItems()
        onProgress(false, 0L, 0L)
    }

    fun seekTo(posMs: Long) {
        musicPlayer?.seekTo(posMs.coerceAtLeast(0L))
        emitProgress()
    }

    fun playTtsBytes(bytes: ByteArray, mediaType: String = "audio/mpeg", onDone: () -> Unit) {
        stopTts()
        val p = ensureTtsPlayer()
        if (p == null) {
            onDone()
            return
        }
        runCatching {
            val ext = when {
                mediaType.contains("wav", ignoreCase = true) -> "wav"
                mediaType.contains("ogg", ignoreCase = true) -> "ogg"
                mediaType.contains("mp4", ignoreCase = true) || mediaType.contains("m4a", ignoreCase = true) -> "m4a"
                else -> "mp3"
            }
            val prevFile = activeTtsFile
            ttsSlot = (ttsSlot + 1) % 2
            val nextFile = File(appContext.cacheDir, "jarvis_tts_$ttsSlot.$ext")
            nextFile.writeBytes(bytes)
            activeTtsFile = nextFile
            if (prevFile != null && prevFile != nextFile) prevFile.delete()

            ttsDoneCallback = onDone
            p.setMediaItem(MediaItem.fromUri(Uri.fromFile(nextFile)))
            p.prepare()
            p.playWhenReady = true
        }.onFailure {
            ttsDoneCallback = null
            onDone()
        }
    }

    fun stopTts() {
        ttsDoneCallback = null
        ttsPlayer?.stop()
        ttsPlayer?.clearMediaItems()
    }

    private fun startProgressLoop() {
        progressJob?.cancel()
        progressJob = scope.launch {
            while (musicPlayer?.isPlaying == true) {
                emitProgress()
                delay(500)
            }
        }
    }

    private fun stopProgressLoop() {
        progressJob?.cancel()
        progressJob = null
    }

    private fun emitProgress() {
        val p = musicPlayer ?: return
        onProgress(
            p.isPlaying,
            p.currentPosition.coerceAtLeast(0L),
            p.duration.coerceAtLeast(0L)
        )
    }

    fun release() {
        stopProgressLoop()
        runCatching { musicPlayer?.release() }
        runCatching { ttsPlayer?.release() }
        musicPlayer = null
        ttsPlayer = null
        activeTtsFile?.delete()
        activeTtsFile = null
        appContext.cacheDir.listFiles { f -> f.name.startsWith("jarvis_tts_") }?.forEach { it.delete() }
    }
}
