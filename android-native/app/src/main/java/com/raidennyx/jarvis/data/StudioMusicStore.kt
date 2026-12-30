package com.raidennyx.jarvis.data

import android.content.ContentValues
import android.content.Context
import android.os.Build
import android.os.Environment
import android.provider.MediaStore
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.File

/**
 * Local persistent mirror for Lyria 4 Studio Library tracks (metadata + audio bytes),
 * keeping every created song visible, playable, and downloadable across Cloud Run restarts.
 */
class StudioMusicStore(private val context: Context) {

    private val dir: File = File(context.filesDir, "studio_tracks").apply { mkdirs() }
    private val indexFile: File = File(dir, "index.json")
    private val maxTracks = 30
    private val maxBytes = 150L * 1024L * 1024L

    fun loadAll(): List<StudioTrack> = runCatching {
        if (!indexFile.isFile) return emptyList()
        val arr = JSONArray(indexFile.readText(Charsets.UTF_8))
        buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                val track = fromJson(o)
                val localFile = audioFileFor(track.id, track.ext)
                add(
                    track.copy(
                        localPath = if (localFile.isFile) localFile.absolutePath else "",
                        size = if (localFile.isFile) localFile.length() else track.size
                    )
                )
            }
        }.sortedByDescending { it.createdAtSec }
    }.getOrDefault(emptyList())

    fun saveTrack(track: StudioTrack, audioBytes: ByteArray?): StudioTrack {
        val safeId = sanitizeId(track.id)
        val ext = if (track.ext.equals("wav", ignoreCase = true)) "wav" else "mp3"
        val target = audioFileFor(safeId, ext)
        if (audioBytes != null && audioBytes.isNotEmpty()) {
            val tmp = File(dir, ".$safeId.tmp")
            tmp.writeBytes(audioBytes)
            if (!tmp.renameTo(target)) {
                tmp.copyTo(target, overwrite = true)
                tmp.delete()
            }
            // Remove alternate format file if ID changed mp3 <-> wav
            audioFileFor(safeId, if (ext == "wav") "mp3" else "wav").delete()
        }
        val stored = track.copy(
            id = safeId,
            ext = ext,
            localPath = if (target.isFile) target.absolutePath else track.localPath,
            size = if (target.isFile) target.length() else track.size
        )
        val current = loadAll().filterNot { it.id == safeId }.toMutableList()
        current.add(0, stored)
        val pruned = prune(current)
        writeIndex(pruned)
        return stored
    }

    fun deleteTrack(trackId: String) {
        val safeId = sanitizeId(trackId)
        audioFileFor(safeId, "mp3").delete()
        audioFileFor(safeId, "wav").delete()
        val remaining = loadAll().filterNot { it.id == safeId }
        writeIndex(remaining)
    }

    suspend fun exportToDeviceDownloads(track: StudioTrack, audioBytes: ByteArray?): Result<String> =
        withContext(Dispatchers.IO) {
            runCatching {
                val srcFile = track.localPath.takeIf { it.isNotBlank() }?.let(::File)
                val bytes = audioBytes ?: srcFile?.takeIf { it.isFile }?.readBytes()
                    ?: error("Track audio not available locally.")
                val ext = if (track.ext.equals("wav", ignoreCase = true)) "wav" else "mp3"
                val slug = track.title.lowercase()
                    .replace(Regex("[^a-z0-9_-]+"), "-")
                    .trim('-')
                    .take(60)
                    .ifBlank { "jarvis-track" }
                val fileName = "$slug.$ext"
                val mime = if (ext == "wav") "audio/wav" else "audio/mpeg"

                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                    val values = ContentValues().apply {
                        put(MediaStore.Downloads.DISPLAY_NAME, fileName)
                        put(MediaStore.Downloads.MIME_TYPE, mime)
                        put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/Jarvis")
                    }
                    val uri = context.contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                        ?: error("Could not create download entry.")
                    context.contentResolver.openOutputStream(uri)?.use { it.write(bytes) }
                        ?: error("Could not open output stream.")
                    "Saved to Downloads/Jarvis/$fileName"
                } else {
                    val dlDir = File(context.getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS), "Jarvis").apply { mkdirs() }
                    val out = File(dlDir, fileName)
                    out.writeBytes(bytes)
                    "Saved to ${out.name}"
                }
            }
        }

    fun loadChatHistory(): List<ChatMessage> = runCatching {
        val f = File(context.filesDir, "chat_history.json")
        if (!f.isFile) return emptyList()
        val arr = JSONArray(f.readText(Charsets.UTF_8))
        buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(
                    ChatMessage(
                        id = o.optString("id"),
                        role = if (o.optString("role") == "user") MessageRole.USER else MessageRole.ASSISTANT,
                        text = o.optString("text"),
                        source = o.optString("source", "text")
                    )
                )
            }
        }
    }.getOrDefault(emptyList())

    fun saveChatHistory(messages: List<ChatMessage>) {
        runCatching {
            val arr = JSONArray()
            messages.filter { !it.isStreaming }.takeLast(60).forEach { m ->
                arr.put(
                    JSONObject()
                        .put("id", m.id)
                        .put("role", if (m.role == MessageRole.USER) "user" else "assistant")
                        .put("text", m.text.take(4000))
                        .put("source", m.source)
                )
            }
            File(context.filesDir, "chat_history.json").writeText(arr.toString(), Charsets.UTF_8)
        }
    }

    fun clearChatHistory() {
        runCatching { File(context.filesDir, "chat_history.json").delete() }
    }

    private fun prune(items: List<StudioTrack>): List<StudioTrack> {
        val sorted = items.sortedByDescending { it.createdAtSec }.toMutableList()
        while (sorted.size > maxTracks || (sorted.size > 1 && sorted.sumOf { it.size } > maxBytes)) {
            val removed = sorted.removeAt(sorted.lastIndex)
            audioFileFor(removed.id, "mp3").delete()
            audioFileFor(removed.id, "wav").delete()
        }
        return sorted
    }

    private fun writeIndex(items: List<StudioTrack>) {
        val arr = JSONArray()
        items.forEach { t ->
            arr.put(
                JSONObject()
                    .put("id", t.id)
                    .put("title", t.title)
                    .put("prompt", t.prompt)
                    .put("model", t.model)
                    .put("ext", t.ext)
                    .put("mime_type", t.mimeType)
                    .put("size", t.size)
                    .put("lyrics", t.lyrics)
                    .put("interaction_id", t.interactionId)
                    .put("parent_track_id", t.parentTrackId)
                    .put("can_edit", t.canEdit)
                    .put("stream_url", t.streamUrl)
                    .put("download_url", t.downloadUrl)
                    .put("created_at", t.createdAtSec)
            )
        }
        indexFile.writeText(arr.toString(), Charsets.UTF_8)
    }

    private fun audioFileFor(id: String, ext: String): File =
        File(dir, "${sanitizeId(id)}.${if (ext.equals("wav", true)) "wav" else "mp3"}")

    private fun sanitizeId(raw: String): String =
        raw.replace(Regex("[^A-Za-z0-9_-]"), "").take(64).ifBlank { "track" }

    companion object {
        fun fromJson(o: JSONObject): StudioTrack {
            val id = o.optString("id")
            val ext = if (o.optString("ext", "mp3").equals("wav", true)) "wav" else "mp3"
            val model = o.optString("model", "lyria-4")
            val interId = o.optString("interaction_id")
            return StudioTrack(
                id = id,
                title = o.optString("title", "Untitled Lyria Track"),
                prompt = o.optString("prompt"),
                model = model,
                ext = ext,
                mimeType = o.optString("mime_type", if (ext == "wav") "audio/wav" else "audio/mpeg"),
                size = o.optLong("size", 0L),
                lyrics = o.optString("lyrics"),
                interactionId = interId,
                parentTrackId = o.optString("parent_track_id"),
                canEdit = o.optBoolean("can_edit", model == "lyria-4" && interId.isNotBlank()),
                streamUrl = o.optString("stream_url", "/api/music/generated/$id"),
                downloadUrl = o.optString("download_url", "/api/music/generated/$id?download=1"),
                createdAtSec = o.optLong("created_at", System.currentTimeMillis() / 1000L)
            )
        }
    }
}
