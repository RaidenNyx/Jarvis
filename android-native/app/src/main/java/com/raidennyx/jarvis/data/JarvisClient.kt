package com.raidennyx.jarvis.data

import android.content.ContentResolver
import android.net.Uri
import android.provider.OpenableColumns
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.MultipartBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.json.JSONArray
import org.json.JSONObject
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

sealed class JarvisSocketEvent {
    data class ConnectionChanged(val connected: Boolean, val label: String) : JarvisSocketEvent()
    data class MessageReceived(val json: JSONObject) : JarvisSocketEvent()
}

data class SynthesizedVoiceBytes(
    val bytes: ByteArray,
    val mediaType: String,
    val backend: String
)

/**
 * Full-parity WebSocket + HTTPS client for the Jarvis backend.
 * Covers /ws, /ws/live (shared cookie/client), /api/attachments, /api/music/\*,
 * /api/voice/tts, /api/companion/\*, /api/push/test, /api/sessions/new, and /api/health.
 */
class JarvisClient(
    private val prefs: SecurePrefs,
    private val scope: CoroutineScope
) {
    private val sidCookieJar = object : CookieJar {
        override fun saveFromResponse(url: HttpUrl, cookies: List<Cookie>) {
            for (c in cookies) {
                if (c.name == "jarvis_sid" && c.value.isNotBlank()) {
                    prefs.sessionCookie = c.value
                }
            }
        }

        override fun loadForRequest(url: HttpUrl): List<Cookie> {
            val saved = prefs.sessionCookie
            if (saved.isBlank()) return emptyList()
            return listOf(
                Cookie.Builder()
                    .hostOnlyDomain(url.host)
                    .path("/")
                    .name("jarvis_sid")
                    .value(saved)
                    .secure()
                    .httpOnly()
                    .build()
            )
        }
    }

    val httpClient: OkHttpClient = OkHttpClient.Builder()
        .cookieJar(sidCookieJar)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(25, TimeUnit.SECONDS)
        .build()

    private val restClient: OkHttpClient = httpClient.newBuilder()
        .readTimeout(60, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    private val lyriaClient: OkHttpClient = httpClient.newBuilder()
        .readTimeout(310, TimeUnit.SECONDS)
        .writeTimeout(60, TimeUnit.SECONDS)
        .build()

    private val _events = MutableSharedFlow<JarvisSocketEvent>(extraBufferCapacity = 128)
    val events: SharedFlow<JarvisSocketEvent> = _events.asSharedFlow()

    @Volatile
    private var activeSocket: WebSocket? = null
    private val manuallyClosed = AtomicBoolean(false)
    private val reconnectAttempt = AtomicInteger(0)
    private var reconnectJob: Job? = null

    fun baseUrl(): String = SecurePrefs.sanitizeServerUrl(prefs.serverUrl)

    fun wsUrl(path: String): String =
        baseUrl().replaceFirst(Regex("^https://", RegexOption.IGNORE_CASE), "wss://") + path

    fun authCookieHeader(): String =
        prefs.sessionCookie.takeIf { it.isNotBlank() }?.let { "jarvis_sid=$it" }.orEmpty()

    fun connect() {
        manuallyClosed.set(false)
        reconnectJob?.cancel()
        openSocket()
    }

    fun disconnect() {
        manuallyClosed.set(true)
        reconnectJob?.cancel()
        activeSocket?.close(1000, "Client closing")
        activeSocket = null
        _events.tryEmit(JarvisSocketEvent.ConnectionChanged(false, "Offline"))
    }

    private fun openSocket() {
        activeSocket?.cancel()
        val reqBuilder = Request.Builder().url(wsUrl("/ws"))
        val cookie = authCookieHeader()
        if (cookie.isNotBlank()) reqBuilder.header("Cookie", cookie)
        _events.tryEmit(JarvisSocketEvent.ConnectionChanged(false, "Connecting…"))
        activeSocket = httpClient.newWebSocket(reqBuilder.build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                reconnectAttempt.set(0)
                saveSidFromHeaders(response)
                _events.tryEmit(JarvisSocketEvent.ConnectionChanged(true, "Online"))
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    _events.tryEmit(JarvisSocketEvent.MessageReceived(JSONObject(text)))
                } catch (_: Exception) {
                    // ignore malformed frames
                }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (activeSocket === webSocket) activeSocket = null
                if (!manuallyClosed.get()) scheduleReconnect("Reconnecting…")
                else _events.tryEmit(JarvisSocketEvent.ConnectionChanged(false, "Offline"))
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (activeSocket === webSocket) activeSocket = null
                if (!manuallyClosed.get()) scheduleReconnect("Reconnecting…")
            }
        })
    }

    private fun saveSidFromHeaders(response: Response) {
        response.headers("Set-Cookie").forEach { header ->
            val m = Regex("""jarvis_sid=([A-Za-z0-9_-]+)""").find(header)
            if (m != null) prefs.sessionCookie = m.groupValues[1]
        }
    }

    private fun scheduleReconnect(label: String) {
        _events.tryEmit(JarvisSocketEvent.ConnectionChanged(false, label))
        reconnectJob?.cancel()
        val attempt = reconnectAttempt.getAndIncrement().coerceAtMost(6)
        val backoffMs = (1500L * (1L shl attempt)).coerceAtMost(30_000L)
        reconnectJob = scope.launch {
            delay(backoffMs)
            if (!manuallyClosed.get()) openSocket()
        }
    }

    fun send(payload: JSONObject): Boolean = activeSocket?.send(payload.toString()) == true

    fun sendMessage(text: String, source: String = "text", attachmentIds: List<String> = emptyList()): Boolean {
        val obj = JSONObject().put("type", "message").put("text", text).put("source", source)
        if (attachmentIds.isNotEmpty()) {
            val arr = JSONArray()
            attachmentIds.forEach { arr.put(it) }
            obj.put("attachment_ids", arr)
        }
        return send(obj)
    }

    fun sendInterrupt(): Boolean = send(JSONObject().put("type", "interrupt"))

    fun sendNewSession(): Boolean = send(JSONObject().put("type", "new_session"))

    fun sendPermissionMode(mode: String): Boolean =
        send(JSONObject().put("type", "set_permission_mode").put("mode", mode))

    fun sendConfirm(replyId: String, toolCallIds: List<String>, confirmed: Boolean, allowAlways: Boolean = false): Boolean {
        val decisions = JSONArray()
        for (id in toolCallIds) {
            decisions.put(
                JSONObject()
                    .put("tool_call_id", id)
                    .put("confirmed", confirmed)
                    .put("allow_always", allowAlways)
            )
        }
        return send(JSONObject().put("type", "confirm").put("reply_id", replyId).put("decisions", decisions))
    }

    fun sendConfigUpdate(payload: JSONObject, reqId: String = "cfg-${System.currentTimeMillis()}"): Boolean =
        send(JSONObject().put("type", "update_config").put("req_id", reqId).put("payload", payload))

    fun createTimer(seconds: Int, label: String): Boolean =
        send(JSONObject().put("type", "create_timer").put("seconds", seconds).put("label", label))

    fun deleteTimer(id: String): Boolean =
        send(JSONObject().put("type", "delete_timer").put("id", id))

    fun createReminder(text: String, due: String): Boolean =
        send(JSONObject().put("type", "create_reminder").put("text", text).put("due", due))

    fun completeReminder(id: String): Boolean =
        send(JSONObject().put("type", "complete_reminder").put("id", id))

    fun deleteReminder(id: String): Boolean =
        send(JSONObject().put("type", "delete_reminder").put("id", id))

    fun createNote(title: String, content: String): Boolean =
        send(JSONObject().put("type", "create_note").put("title", title).put("content", content))

    fun deleteNote(id: String): Boolean =
        send(JSONObject().put("type", "delete_note").put("id", id))

    fun createMemory(fact: String, category: String = "general"): Boolean =
        send(JSONObject().put("type", "create_memory").put("fact", fact).put("category", category))

    fun deleteMemory(id: String): Boolean =
        send(JSONObject().put("type", "delete_memory").put("id", id))

    fun syncCloudMemories(items: List<MemoryItem>): Boolean {
        val arr = JSONArray()
        items.forEach { m ->
            arr.put(JSONObject().put("id", m.id).put("fact", m.fact).put("category", m.category))
        }
        return send(JSONObject().put("type", "sync_cloud_memories").put("memories", arr))
    }

    suspend fun checkHealth(): Result<JSONObject> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("${baseUrl()}/api/health").get().build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                JSONObject(resp.body?.string().orEmpty())
            }
        }
    }

    suspend fun uploadAttachment(resolver: ContentResolver, uri: Uri): Result<AttachmentChip> =
        withContext(Dispatchers.IO) {
            runCatching {
                var name = "attachment"
                resolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) name = c.getString(0)?.takeIf { it.isNotBlank() } ?: name
                }
                val mime = resolver.getType(uri) ?: "application/octet-stream"
                val bytes = resolver.openInputStream(uri)?.use { it.readBytes() }
                    ?: error("Could not read selected file.")
                if (bytes.size > 8 * 1024 * 1024) error("'$name' exceeds the 8 MB limit.")
                val body = MultipartBody.Builder()
                    .setType(MultipartBody.FORM)
                    .addFormDataPart("files", name, bytes.toRequestBody(mime.toMediaTypeOrNull()))
                    .build()
                val req = Request.Builder().url("${baseUrl()}/api/attachments").post(body).build()
                restClient.newCall(req).execute().use { resp ->
                    val txt = resp.body?.string().orEmpty()
                    val json = runCatching { JSONObject(txt) }.getOrNull()
                    if (!resp.isSuccessful) error(json?.optString("error").orEmpty().ifBlank { "Upload failed (HTTP ${resp.code})" })
                    val first = json?.optJSONArray("attachments")?.optJSONObject(0)
                        ?: error("Server returned no attachment metadata.")
                    AttachmentChip(
                        id = first.optString("id"),
                        name = first.optString("name", name),
                        kind = first.optString("kind", "file"),
                        sizeBytes = first.optLong("size", bytes.size.toLong()),
                        summary = first.optString("summary")
                    )
                }
            }
        }

    suspend fun deleteAttachment(attId: String) = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("${baseUrl()}/api/attachments/$attId").delete().build()
            restClient.newCall(req).execute().close()
        }
    }

    suspend fun listGeneratedMusic(): Result<List<StudioTrack>> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("${baseUrl()}/api/music/generated").get().build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                val arr = JSONObject(resp.body?.string().orEmpty()).optJSONArray("items") ?: JSONArray()
                buildList {
                    for (i in 0 until arr.length()) {
                        arr.optJSONObject(i)?.let { add(StudioMusicStore.fromJson(it)) }
                    }
                }
            }
        }
    }

    suspend fun searchYoutubeMusic(query: String): Result<List<MediaItem>> = withContext(Dispatchers.IO) {
        runCatching {
            val encoded = java.net.URLEncoder.encode(query.trim(), "UTF-8").replace("+", "%20")
            val req = Request.Builder().url("${baseUrl()}/api/music/search?q=$encoded").get().build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                val arr = JSONObject(resp.body?.string().orEmpty()).optJSONArray("tracks") ?: JSONArray()
                buildList {
                    for (i in 0 until arr.length()) {
                        val o = arr.optJSONObject(i) ?: continue
                        val id = o.optString("id").trim()
                        if (id.isNotBlank()) {
                            add(
                                MediaItem(
                                    id = id,
                                    title = o.optString("title", "YouTube Track"),
                                    channel = o.optString("channel", "YouTube"),
                                    duration = o.optString("duration"),
                                    url = o.optString("url").ifBlank { "https://www.youtube.com/watch?v=$id" },
                                    source = "youtube"
                                )
                            )
                        }
                    }
                }
            }
        }
    }

    suspend fun generateMusic(
        prompt: String,
        model: String,
        outputFormat: String,
        previousTrackId: String = ""
    ): Result<StudioTrack> = withContext(Dispatchers.IO) {
        runCatching {
            val payload = JSONObject()
                .put("prompt", prompt)
                .put("model", model)
                .put("output_format", outputFormat)
            if (previousTrackId.isNotBlank()) payload.put("previous_track_id", previousTrackId)
            val req = Request.Builder()
                .url("${baseUrl()}/api/music/generate")
                .post(payload.toString().toRequestBody("application/json".toMediaTypeOrNull()))
                .build()
            lyriaClient.newCall(req).execute().use { resp ->
                val txt = resp.body?.string().orEmpty()
                val json = runCatching { JSONObject(txt) }.getOrNull()
                if (!resp.isSuccessful || json?.optJSONObject("track") == null) {
                    error(json?.optString("error").orEmpty().ifBlank { "Generation failed (HTTP ${resp.code})." })
                }
                StudioMusicStore.fromJson(json.getJSONObject("track"))
            }
        }
    }

    suspend fun downloadTrackAudio(track: StudioTrack): Result<ByteArray> = withContext(Dispatchers.IO) {
        runCatching {
            val path = track.streamUrl.ifBlank { "/api/music/generated/${track.id}" }
            val url = if (path.startsWith("https://")) path else "${baseUrl()}$path"
            val req = Request.Builder().url(url).get().build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                resp.body?.bytes() ?: error("Empty audio response")
            }
        }
    }

    suspend fun deleteGeneratedMusic(trackId: String): Result<Boolean> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("${baseUrl()}/api/music/generated/$trackId").delete().build()
            restClient.newCall(req).execute().use { resp ->
                resp.isSuccessful || resp.code == 404
            }
        }
    }

    suspend fun synthesizeCloudTts(
        text: String,
        language: String,
        preset: String,
        backend: String,
        voiceId: String
    ): SynthesizedVoiceBytes? = withContext(Dispatchers.IO) {
        runCatching {
            val payload = JSONObject()
                .put("text", text)
                .put("language", language)
                .put("preset", preset)
                .put("backend", backend)
            if (voiceId.isNotBlank()) payload.put("voice_id", voiceId)
            val req = Request.Builder()
                .url("${baseUrl()}/api/voice/tts")
                .post(payload.toString().toRequestBody("application/json".toMediaTypeOrNull()))
                .build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use null
                val ctype = resp.header("Content-Type").orEmpty().lowercase()
                if (!ctype.startsWith("audio/")) return@use null
                val bytes = resp.body?.bytes() ?: return@use null
                if (bytes.isEmpty()) return@use null
                SynthesizedVoiceBytes(
                    bytes = bytes,
                    mediaType = ctype,
                    backend = resp.header("X-Jarvis-TTS-Backend").orEmpty()
                )
            }
        }.getOrNull()
    }

    suspend fun fetchCompanionStatus(): Result<CompanionState> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("${baseUrl()}/api/companion/status").get().build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                val j = JSONObject(resp.body?.string().orEmpty())
                CompanionState(
                    connected = j.optBoolean("connected", false),
                    hostname = j.optString("hostname"),
                    os = j.optString("os")
                )
            }
        }
    }

    suspend fun pairCompanion(): Result<CompanionState> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder()
                .url("${baseUrl()}/api/companion/pair")
                .post("{}".toRequestBody("application/json".toMediaTypeOrNull()))
                .build()
            restClient.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                val j = JSONObject(resp.body?.string().orEmpty())
                val tok = j.optString("token")
                CompanionState(
                    connected = false,
                    pairingToken = tok,
                    pairingCommand = j.optString("command").ifBlank {
                        "python -m jarvis.companion --server ${baseUrl()} --token $tok"
                    }
                )
            }
        }
    }

    suspend fun revokeCompanion(): Result<Boolean> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder().url("${baseUrl()}/api/companion/pair").delete().build()
            restClient.newCall(req).execute().use { it.isSuccessful }
        }
    }

    suspend fun testPushNotification(): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val req = Request.Builder()
                .url("${baseUrl()}/api/push/test")
                .post("{}".toRequestBody("application/json".toMediaTypeOrNull()))
                .build()
            restClient.newCall(req).execute().use { resp ->
                val txt = resp.body?.string().orEmpty()
                val j = runCatching { JSONObject(txt) }.getOrNull()
                if (!resp.isSuccessful) error(j?.optString("error").orEmpty().ifBlank { "HTTP ${resp.code}" })
                "Web push sent (HTTP ${j?.optInt("status_code", resp.code) ?: resp.code})"
            }
        }
    }
}
