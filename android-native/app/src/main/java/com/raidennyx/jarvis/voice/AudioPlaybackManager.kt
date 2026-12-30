package com.raidennyx.jarvis.voice

import android.content.Context
import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.io.File

/**
 * Lazy Media3 ExoPlayer controller for Lyria 4 generated tracks and cloud TTS audio.
 * Players are constructed on first playback rather than during Activity launch so
 * cold startup is fast and resilient against device codec quirks.
 */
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
    private val tempTtsFile = File(appContext.cacheDir, "jarvis_cloud_tts.audio")

    private fun ensureMusicPlayer(): ExoPlayer? {
        musicPlayer?.let { return it }
        return runCatching {
            ExoPlayer.Builder(appContext).build().apply {
                addListener(object : Player.Listener {
                    override fun onIsPlayingChanged(isPlaying: Boolean) {
                        emitProgress()
                        if (isPlaying) startProgressLoop() else stopProgressLoop()
                    }

                    override fun onPlaybackStateChanged(playbackState: Int) {
                        emitProgress()
                        if (playbackState == Player.STATE_ENDED) onTrackEnded()
                    }

                    override fun onPlayerError(error: PlaybackException) {
                        stopProgressLoop()
                        onPlaybackError(error.message ?: "Playback error")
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
            ExoPlayer.Builder(appContext).build().apply {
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

    fun playStreamUrl(url: String) {
        val p = ensureMusicPlayer() ?: return
        p.setMediaItem(MediaItem.fromUri(url))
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

    fun playTtsBytes(bytes: ByteArray, onDone: () -> Unit) {
        stopTts()
        val p = ensureTtsPlayer()
        if (p == null) {
            onDone()
            return
        }
        runCatching {
            tempTtsFile.writeBytes(bytes)
            ttsDoneCallback = onDone
            p.setMediaItem(MediaItem.fromUri(Uri.fromFile(tempTtsFile)))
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
        tempTtsFile.delete()
    }
}
