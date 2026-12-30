package com.raidennyx.jarvis.data

import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.SharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.Cookie
import okhttp3.CookieJar
import okhttp3.HttpUrl
import okhttp3.OkHttpClient
import okhttp3.Request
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

/**
 * WebSocket + HTTPS client for the live Jarvis backend (/ws + /api/health).
 * Persists the server-issued `jarvis_sid` cookie in EncryptedSharedPreferences so
 * Cloud Run multi-user sessions survive app restarts.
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

    private val httpClient = OkHttpClient.Builder()
        .cookieJar(sidCookieJar)
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.MILLISECONDS)
        .pingInterval(25, TimeUnit.SECONDS)
        .build()

    private val _events = MutableSharedFlow<JarvisSocketEvent>(extraBufferCapacity = 64)
    val events: SharedFlow<JarvisSocketEvent> = _events.asSharedFlow()

    @Volatile
    private var activeSocket: WebSocket? = null
    private val manuallyClosed = AtomicBoolean(false)
    private val reconnectAttempt = AtomicInteger(0)
    private var reconnectJob: Job? = null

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
        val baseUrl = SecurePrefs.sanitizeServerUrl(prefs.serverUrl)
        val wsUrl = baseUrl.replaceFirst(Regex("^https://", RegexOption.IGNORE_CASE), "wss://") + "/ws"
        val reqBuilder = Request.Builder().url(wsUrl)
        val sid = prefs.sessionCookie
        if (sid.isNotBlank()) {
            reqBuilder.header("Cookie", "jarvis_sid=$sid")
        }
        _events.tryEmit(JarvisSocketEvent.ConnectionChanged(false, "Connecting…"))
        activeSocket = httpClient.newWebSocket(reqBuilder.build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                reconnectAttempt.set(0)
                response.headers("Set-Cookie").forEach { header ->
                    val m = Regex("""jarvis_sid=([A-Za-z0-9_-]+)""").find(header)
                    if (m != null) prefs.sessionCookie = m.groupValues[1]
                }
                _events.tryEmit(JarvisSocketEvent.ConnectionChanged(true, "Online"))
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                try {
                    _events.tryEmit(JarvisSocketEvent.MessageReceived(JSONObject(text)))
                } catch (_: Exception) {
                    // Ignore malformed frames
                }
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) {
                if (activeSocket === webSocket) activeSocket = null
                if (!manuallyClosed.get()) {
                    scheduleReconnect("Reconnecting…")
                } else {
                    _events.tryEmit(JarvisSocketEvent.ConnectionChanged(false, "Offline"))
                }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (activeSocket === webSocket) activeSocket = null
                if (!manuallyClosed.get()) {
                    scheduleReconnect("Reconnecting…")
                }
            }
        })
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

    fun send(payload: JSONObject): Boolean {
        val ws = activeSocket ?: return false
        return ws.send(payload.toString())
    }

    fun sendMessage(text: String, source: String = "text"): Boolean =
        send(JSONObject().put("type", "message").put("text", text).put("source", source))

    fun sendInterrupt(): Boolean = send(JSONObject().put("type", "interrupt"))

    fun sendConfirm(replyId: String, toolCallIds: List<String>, confirmed: Boolean): Boolean {
        val decisions = JSONArray()
        for (id in toolCallIds) {
            decisions.put(JSONObject().put("tool_call_id", id).put("confirmed", confirmed))
        }
        return send(
            JSONObject()
                .put("type", "confirm")
                .put("reply_id", replyId)
                .put("decisions", decisions)
        )
    }

    fun sendConfigUpdate(payload: JSONObject, reqId: String = "cfg-${System.currentTimeMillis()}"): Boolean =
        send(
            JSONObject()
                .put("type", "update_config")
                .put("req_id", reqId)
                .put("payload", payload)
        )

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

    suspend fun checkHealth(): Result<JSONObject> = withContext(Dispatchers.IO) {
        runCatching {
            val baseUrl = SecurePrefs.sanitizeServerUrl(prefs.serverUrl)
            val req = Request.Builder().url("$baseUrl/api/health").get().build()
            httpClient.newBuilder().readTimeout(10, TimeUnit.SECONDS).build().newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) error("HTTP ${resp.code}")
                JSONObject(resp.body?.string().orEmpty())
            }
        }
    }
}
