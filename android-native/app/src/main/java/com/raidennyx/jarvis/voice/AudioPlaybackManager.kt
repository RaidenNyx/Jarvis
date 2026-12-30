package com.raidennyx.jarvis.voice

import android.content.Context
import android.net.Uri
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import java.io.File

/**
 * Media3 ExoPlayer controller for Lyria 4 generated tracks (offline files + HTTP streams)
 * and synthesized cloud TTS audio playback.
 */
class AudioPlaybackManager(
    context: Context,
    private val scope: CoroutineScope,
    private val onProgress: (isPlaying: Boolean, posMs: Long, durMs: Long) -> Unit,
    private val onTrackEnded: () -> Unit,
    private val onPlaybackError: (String) -> Unit
) {
    private val musicPlayer: ExoPlayer = ExoPlayer.Builder(context.applicationContext).build()
    private val ttsPlayer: ExoPlayer = ExoPlayer.Builder(context.applicationContext).build()
    private var progressJob: Job? = null
    private var ttsDoneCallback: (() -> Unit)? = null
    private val tempTtsFile = File(context.cacheDir, "jarvis_cloud_tts.audio")

    init {
        musicPlayer.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                emitProgress()
                if (isPlaying) startProgressLoop() else stopProgressLoop()
            }

            override fun onPlaybackStateChanged(playbackState: Int) {
                emitProgress()
                if (playbackState == Player.STATE_ENDED) onTrackEnded()
            }

            override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                stopProgressLoop()
                onPlaybackError(error.message ?: "Playback error")
            }
        })
        ttsPlayer.addListener(object : Player.Listener {
            override fun onPlaybackStateChanged(playbackState: Int) {
                if (playbackState == Player.STATE_ENDED) {
                    val cb = ttsDoneCallback
                    ttsDoneCallback = null
                    cb?.invoke()
                }
            }

            override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                val cb = ttsDoneCallback
                ttsDoneCallback = null
                cb?.invoke()
            }
        })
    }

    fun playLocalFile(filePath: String) {
        val f = File(filePath)
        if (!f.isFile) {
            onPlaybackError("Audio file missing on device.")
            return
        }
        musicPlayer.setMediaItem(MediaItem.fromUri(Uri.fromFile(f)))
        musicPlayer.prepare()
        musicPlayer.playWhenReady = true
    }

    fun playStreamUrl(url: String) {
        musicPlayer.setMediaItem(MediaItem.fromUri(url))
        musicPlayer.prepare()
        musicPlayer.playWhenReady = true
    }

    fun togglePlayPause() {
        if (musicPlayer.isPlaying) musicPlayer.pause() else musicPlayer.play()
    }

    fun pause() {
        musicPlayer.pause()
    }

    fun stopMusic() {
        stopProgressLoop()
        musicPlayer.stop()
        musicPlayer.clearMediaItems()
        onProgress(false, 0L, 0L)
    }

    fun seekTo(posMs: Long) {
        musicPlayer.seekTo(posMs.coerceAtLeast(0L))
        emitProgress()
    }

    fun playTtsBytes(bytes: ByteArray, onDone: () -> Unit) {
        stopTts()
        runCatching {
            tempTtsFile.writeBytes(bytes)
            ttsDoneCallback = onDone
            ttsPlayer.setMediaItem(MediaItem.fromUri(Uri.fromFile(tempTtsFile)))
            ttsPlayer.prepare()
            ttsPlayer.playWhenReady = true
        }.onFailure {
            ttsDoneCallback = null
            onDone()
        }
    }

    fun stopTts() {
        ttsDoneCallback = null
        ttsPlayer.stop()
        ttsPlayer.clearMediaItems()
    }

    private fun startProgressLoop() {
        progressJob?.cancel()
        progressJob = scope.launch {
            while (musicPlayer.isPlaying) {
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
        onProgress(
            musicPlayer.isPlaying,
            musicPlayer.currentPosition.coerceAtLeast(0L),
            musicPlayer.duration.coerceAtLeast(0L)
        )
    }

    fun release() {
        stopProgressLoop()
        musicPlayer.release()
        ttsPlayer.release()
        tempTtsFile.delete()
    }
}
