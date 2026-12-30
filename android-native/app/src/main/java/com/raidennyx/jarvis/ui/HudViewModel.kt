package com.raidennyx.jarvis.ui

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.raidennyx.jarvis.data.ChatMessage
import com.raidennyx.jarvis.data.HudPhase
import com.raidennyx.jarvis.data.JarvisClient
import com.raidennyx.jarvis.data.JarvisSocketEvent
import com.raidennyx.jarvis.data.JarvisUiState
import com.raidennyx.jarvis.data.MemoryItem
import com.raidennyx.jarvis.data.MessageRole
import com.raidennyx.jarvis.data.NavTab
import com.raidennyx.jarvis.data.NoteItem
import com.raidennyx.jarvis.data.PendingConfirmation
import com.raidennyx.jarvis.data.PendingToolCall
import com.raidennyx.jarvis.data.ReminderItem
import com.raidennyx.jarvis.data.SecurePrefs
import com.raidennyx.jarvis.data.ServerConfig
import com.raidennyx.jarvis.data.SystemTelemetry
import com.raidennyx.jarvis.data.TimerItem
import com.raidennyx.jarvis.data.UiMode
import com.raidennyx.jarvis.voice.VoiceEngine
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject
import java.util.UUID

class HudViewModel(application: Application) : AndroidViewModel(application) {

    private val prefs = SecurePrefs(application)
    private val client = JarvisClient(prefs, viewModelScope)

    private val _state = MutableStateFlow(
        JarvisUiState(
            serverUrl = prefs.serverUrl,
            uiMode = prefs.uiMode,
            providerChoice = prefs.provider,
            modelChoice = prefs.model,
            userNameInput = prefs.userName,
            voiceLanguage = prefs.voiceLanguage,
            ttsEnabled = prefs.ttsEnabled,
            hasSavedApiKey = prefs.apiKey.isNotBlank(),
            savedKeyProvider = prefs.apiKeyProvider
        )
    )
    val state: StateFlow<JarvisUiState> = _state.asStateFlow()

    private val voice = VoiceEngine(
        context = application,
        onPartialResult = { partial ->
            _state.update { it.copy(interimTranscript = partial, hudPhase = HudPhase.LISTENING) }
        },
        onFinalResult = { spoken ->
            _state.update { it.copy(interimTranscript = "", hudPhase = HudPhase.THINKING) }
            sendMessage(spoken, source = "voice")
        },
        onError = { err ->
            _state.update {
                it.copy(
                    interimTranscript = "",
                    hudPhase = if (err.isBlank()) HudPhase.IDLE else HudPhase.ERROR,
                    statusHint = if (err.isBlank()) defaultHint(it.uiMode) else err,
                    feedbackMessage = err.ifBlank { null }
                )
            }
        },
        onSpeakingChanged = { speaking ->
            _state.update { st ->
                if (speaking) {
                    st.copy(hudPhase = HudPhase.SPEAKING, statusHint = "Speaking… tap orb to interrupt")
                } else if (st.hudPhase == HudPhase.SPEAKING) {
                    st.copy(hudPhase = HudPhase.IDLE, statusHint = defaultHint(st.uiMode))
                } else {
                    st
                }
            }
        }
    )

    private var activeAssistantId: String? = null
    private var syncedLocalKeyOnConnect = false

    init {
        voice.setLanguageCode(prefs.voiceLanguage)
        viewModelScope.launch {
            client.events.collect { handleSocketEvent(it) }
        }
        viewModelScope.launch {
            while (true) {
                delay(1000)
                if (_state.value.timers.isNotEmpty()) {
                    _state.update { it.copy(nowMs = System.currentTimeMillis()) }
                }
            }
        }
        client.connect()
    }

    private fun defaultHint(mode: UiMode): String =
        if (mode == UiMode.ANIME) "オーブをタップして話すか、下にメッセージを入力" else "Tap the orb to speak or type below"

    fun selectTab(tab: NavTab) {
        _state.update { it.copy(activeTab = tab) }
    }

    fun toggleUiMode() {
        val nextMode = if (_state.value.uiMode == UiMode.JARVIS) UiMode.ANIME else UiMode.JARVIS
        val nextLang = if (nextMode == UiMode.ANIME) "ja-JP" else "en-GB"
        prefs.uiMode = nextMode
        prefs.voiceLanguage = nextLang
        voice.setLanguageCode(nextLang)
        _state.update {
            it.copy(
                uiMode = nextMode,
                voiceLanguage = nextLang,
                statusHint = defaultHint(nextMode)
            )
        }
        client.sendConfigUpdate(
            JSONObject()
                .put("ui_mode", nextMode.wire)
                .put("voice_language", nextLang)
        )
    }

    fun toggleMic() {
        val cur = _state.value
        if (cur.hudPhase == HudPhase.SPEAKING) {
            voice.stopSpeaking()
            client.sendInterrupt()
        }
        if (cur.hudPhase == HudPhase.LISTENING) {
            voice.stopListening()
            _state.update {
                it.copy(
                    hudPhase = HudPhase.IDLE,
                    interimTranscript = "",
                    statusHint = defaultHint(it.uiMode)
                )
            }
            return
        }
        val started = voice.startListening(cur.voiceLanguage)
        if (started) {
            _state.update {
                it.copy(
                    hudPhase = HudPhase.LISTENING,
                    interimTranscript = "",
                    statusHint = if (it.uiMode == UiMode.ANIME) "聞いています…" else "Listening… speak now"
                )
            }
        }
    }

    fun interrupt() {
        voice.stopSpeaking()
        voice.stopListening()
        client.sendInterrupt()
        _state.update { it.copy(hudPhase = HudPhase.IDLE, interimTranscript = "", statusHint = defaultHint(it.uiMode)) }
    }

    fun sendMessage(rawText: String, source: String = "text") {
        val clean = rawText.trim()
        if (clean.isEmpty()) return
        voice.stopSpeaking()
        val userMsg = ChatMessage(
            id = "u-${UUID.randomUUID()}",
            role = MessageRole.USER,
            text = clean,
            source = source
        )
        activeAssistantId = null
        _state.update {
            it.copy(
                messages = (it.messages + userMsg).takeLast(80),
                hudPhase = HudPhase.THINKING,
                statusHint = if (it.uiMode == UiMode.ANIME) "考えています…" else "Thinking…",
                pendingConfirm = null
            )
        }
        val sent = client.sendMessage(clean, source = source)
        if (!sent) {
            _state.update {
                it.copy(
                    hudPhase = HudPhase.ERROR,
                    statusHint = "Reconnecting to Jarvis server…",
                    feedbackMessage = "Not connected to server yet — retrying."
                )
            }
        }
    }

    fun respondConfirm(approved: Boolean) {
        val pending = _state.value.pendingConfirm ?: return
        val ids = pending.toolCalls.map { it.id }
        client.sendConfirm(pending.replyId, ids, approved)
        _state.update {
            it.copy(
                pendingConfirm = null,
                hudPhase = if (approved) HudPhase.THINKING else HudPhase.IDLE,
                statusHint = if (approved) "Executing approved action…" else "Action denied"
            )
        }
    }

    fun addTimer(seconds: Int, label: String) {
        if (!client.createTimer(seconds, label.ifBlank { "Timer" })) {
            _state.update { it.copy(feedbackMessage = "Offline — cannot start timer yet.") }
        }
    }

    fun cancelTimer(id: String) {
        client.deleteTimer(id)
    }

    fun addReminder(text: String, due: String) {
        if (text.isBlank()) return
        if (!client.createReminder(text.trim(), due.trim())) {
            _state.update { it.copy(feedbackMessage = "Offline — cannot save reminder yet.") }
        }
    }

    fun completeReminder(id: String) {
        client.completeReminder(id)
    }

    fun deleteReminder(id: String) {
        client.deleteReminder(id)
    }

    fun addNote(title: String, content: String) {
        if (content.isBlank()) return
        client.createNote(title.trim().ifBlank { content.trim().take(32) }, content.trim())
    }

    fun deleteNote(id: String) {
        client.deleteNote(id)
    }

    fun addMemory(fact: String) {
        if (fact.isBlank()) return
        client.createMemory(fact.trim(), "general")
    }

    fun deleteMemory(id: String) {
        client.deleteMemory(id)
    }

    fun saveSettings(
        serverUrl: String,
        userName: String,
        provider: String,
        model: String,
        apiKeyProvider: String,
        newApiKey: String,
        voiceLanguage: String,
        ttsEnabled: Boolean
    ) {
        val safeUrl = SecurePrefs.sanitizeServerUrl(serverUrl)
        val urlChanged = safeUrl != prefs.serverUrl
        prefs.serverUrl = safeUrl
        prefs.userName = userName
        prefs.provider = provider
        prefs.model = model
        prefs.apiKeyProvider = apiKeyProvider
        prefs.voiceLanguage = voiceLanguage
        prefs.ttsEnabled = ttsEnabled
        if (newApiKey.isNotBlank()) {
            prefs.apiKey = newApiKey.trim()
        }
        voice.setLanguageCode(voiceLanguage)

        val payload = JSONObject()
            .put("user_name", prefs.userName)
            .put("provider", prefs.provider)
            .put("voice_language", prefs.voiceLanguage)
            .put("ui_mode", prefs.uiMode.wire)
        if (prefs.model.isNotBlank()) payload.put("model", prefs.model)
        if (newApiKey.isNotBlank()) {
            payload.put("api_key", newApiKey.trim())
            payload.put("api_key_provider", apiKeyProvider)
        }

        _state.update {
            it.copy(
                serverUrl = safeUrl,
                userNameInput = prefs.userName,
                providerChoice = prefs.provider,
                modelChoice = prefs.model,
                voiceLanguage = prefs.voiceLanguage,
                ttsEnabled = ttsEnabled,
                hasSavedApiKey = prefs.apiKey.isNotBlank(),
                savedKeyProvider = prefs.apiKeyProvider,
                feedbackMessage = "Settings encrypted & saved."
            )
        }

        if (urlChanged) {
            syncedLocalKeyOnConnect = false
            client.connect()
        } else {
            client.sendConfigUpdate(payload)
        }
    }

    fun clearSavedApiKey() {
        prefs.apiKey = ""
        _state.update { it.copy(hasSavedApiKey = false, feedbackMessage = "Saved API key cleared from this device.") }
    }

    fun testConnection() {
        viewModelScope.launch {
            _state.update { it.copy(feedbackMessage = "Checking server health…") }
            client.checkHealth()
                .onSuccess { json ->
                    val rev = json.optString("revision").ifBlank { "local" }
                    _state.update { it.copy(feedbackMessage = "Connected · mode=${json.optString("mode")} · rev=$rev") }
                }
                .onFailure { err ->
                    _state.update { it.copy(feedbackMessage = "Health check failed: ${err.message}") }
                }
        }
    }

    fun clearFeedback() {
        _state.update { it.copy(feedbackMessage = null) }
    }

    fun onMicPermissionDenied() {
        _state.update {
            it.copy(
                hudPhase = HudPhase.ERROR,
                statusHint = "Allow microphone permission to speak",
                feedbackMessage = "Microphone permission is required for voice input."
            )
        }
    }

    private fun handleSocketEvent(evt: JarvisSocketEvent) {
        when (evt) {
            is JarvisSocketEvent.ConnectionChanged -> {
                _state.update { it.copy(connected = evt.connected, connectionLabel = evt.label) }
                if (!evt.connected) syncedLocalKeyOnConnect = false
            }
            is JarvisSocketEvent.MessageReceived -> handleJsonFrame(evt.json)
        }
    }

    private fun handleJsonFrame(msg: JSONObject) {
        when (msg.optString("type")) {
            "state_snapshot" -> {
                val cfg = parseConfig(msg.optJSONObject("config"))
                val tel = msg.optJSONObject("telemetry")
                _state.update {
                    it.copy(
                        serverConfig = cfg,
                        telemetry = parseTelemetry(tel?.optJSONObject("system")),
                        timers = parseTimers(tel?.optJSONArray("timers")),
                        memories = parseMemories(msg.optJSONArray("memories")),
                        notes = parseNotes(msg.optJSONArray("notes")),
                        reminders = parseReminders(msg.optJSONArray("reminders"))
                    )
                }
                maybeRestoreSavedApiKey(cfg)
            }
            "telemetry" -> {
                _state.update {
                    it.copy(
                        telemetry = parseTelemetry(msg.optJSONObject("system")),
                        timers = parseTimers(msg.optJSONArray("timers"))
                    )
                }
            }
            "data_sync" -> {
                _state.update { st ->
                    st.copy(
                        memories = msg.optJSONArray("memories")?.let(::parseMemories) ?: st.memories,
                        notes = msg.optJSONArray("notes")?.let(::parseNotes) ?: st.notes,
                        reminders = msg.optJSONArray("reminders")?.let(::parseReminders) ?: st.reminders
                    )
                }
            }
            "config_updated" -> {
                val cfg = parseConfig(msg.optJSONObject("config"))
                _state.update { it.copy(serverConfig = cfg) }
            }
            "config_ack" -> {
                val ok = msg.optBoolean("ok", false)
                val cfg = parseConfig(msg.optJSONObject("config"))
                _state.update {
                    it.copy(
                        serverConfig = if (ok) cfg else it.serverConfig,
                        feedbackMessage = if (ok) {
                            "Synced · ${if (cfg.mode == "llm") "${cfg.activeProvider} (${cfg.activeModel})" else "Local Command Mode"}"
                        } else {
                            msg.optString("error", "Config update rejected.")
                        }
                    )
                }
            }
            "error_toast" -> {
                val err = msg.optString("message").ifBlank { "Server error." }
                _state.update { it.copy(feedbackMessage = err) }
            }
            "agent_event" -> {
                val inner = msg.optJSONObject("event") ?: return
                handleAgentEvent(inner)
            }
        }
    }

    private fun maybeRestoreSavedApiKey(cfg: ServerConfig) {
        if (syncedLocalKeyOnConnect) return
        val savedKey = prefs.apiKey
        val savedProv = prefs.apiKeyProvider
        if (savedKey.isBlank() || cfg.configuredProviders.contains(savedProv)) return
        syncedLocalKeyOnConnect = true
        val payload = JSONObject()
            .put("api_key", savedKey)
            .put("api_key_provider", savedProv)
            .put("provider", prefs.provider)
            .put("user_name", prefs.userName)
            .put("voice_language", prefs.voiceLanguage)
            .put("ui_mode", prefs.uiMode.wire)
        if (prefs.model.isNotBlank()) payload.put("model", prefs.model)
        client.sendConfigUpdate(payload, reqId = "restore-key")
    }

    private fun handleAgentEvent(evt: JSONObject) {
        when (evt.optString("type")) {
            "TEXT_BLOCK_DELTA" -> {
                val delta = evt.optString("delta")
                if (delta.isEmpty()) return
                val curId = activeAssistantId ?: ("a-${UUID.randomUUID()}").also { activeAssistantId = it }
                _state.update { st ->
                    val existingIdx = st.messages.indexOfFirst { it.id == curId }
                    val updated = if (existingIdx >= 0) {
                        st.messages.toMutableList().apply {
                            val old = this[existingIdx]
                            this[existingIdx] = old.copy(text = old.text + delta, isStreaming = true)
                        }
                    } else {
                        (st.messages + ChatMessage(curId, MessageRole.ASSISTANT, delta, isStreaming = true)).takeLast(80)
                    }
                    st.copy(messages = updated, hudPhase = HudPhase.THINKING, statusHint = "Responding…")
                }
            }
            "TOOL_CALL_START" -> {
                val tool = evt.optString("tool_call_name", "tool")
                _state.update { it.copy(hudPhase = HudPhase.THINKING, statusHint = "Running $tool…") }
            }
            "REQUIRE_USER_CONFIRM" -> {
                val replyId = evt.optString("reply_id")
                val arr = evt.optJSONArray("tool_calls") ?: JSONArray()
                val calls = buildList {
                    for (i in 0 until arr.length()) {
                        val obj = arr.optJSONObject(i) ?: continue
                        add(
                            PendingToolCall(
                                id = obj.optString("id"),
                                name = obj.optString("name", "tool"),
                                inputSummary = obj.opt("input")?.toString().orEmpty().take(180)
                            )
                        )
                    }
                }
                if (replyId.isNotBlank() && calls.isNotEmpty()) {
                    _state.update {
                        it.copy(
                            pendingConfirm = PendingConfirmation(replyId, calls),
                            hudPhase = HudPhase.IDLE,
                            statusHint = "Approval required to run tool"
                        )
                    }
                }
            }
            "REPLY_END" -> {
                val finishedId = activeAssistantId
                activeAssistantId = null
                var finalReply = ""
                _state.update { st ->
                    val updated = st.messages.map {
                        if (it.id == finishedId) {
                            finalReply = it.text
                            it.copy(isStreaming = false)
                        } else {
                            it
                        }
                    }
                    st.copy(messages = updated, hudPhase = HudPhase.IDLE, statusHint = defaultHint(st.uiMode))
                }
                if (_state.value.ttsEnabled && finalReply.isNotBlank() && _state.value.pendingConfirm == null) {
                    voice.speak(finalReply, isAnime = _state.value.uiMode == UiMode.ANIME)
                }
            }
            "INTERRUPTED" -> {
                activeAssistantId = null
                _state.update { it.copy(hudPhase = HudPhase.IDLE, statusHint = "Interrupted") }
            }
            "ERROR" -> {
                activeAssistantId = null
                val msg = evt.optString("message", "Something went wrong.")
                _state.update {
                    it.copy(
                        hudPhase = HudPhase.ERROR,
                        statusHint = msg.take(80),
                        feedbackMessage = msg
                    )
                }
            }
        }
    }

    private fun parseConfig(obj: JSONObject?): ServerConfig {
        if (obj == null) return ServerConfig()
        val configured = mutableSetOf<String>()
        val provObj = obj.optJSONObject("configured_providers")
        if (provObj != null) {
            val keys = provObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                if (provObj.optBoolean(k, false)) configured.add(k)
            }
        }
        return ServerConfig(
            mode = obj.optString("mode", "local"),
            activeProvider = obj.optString("active_provider"),
            activeModel = obj.optString("active_model"),
            userName = obj.optString("user_name", "Sir"),
            voiceLanguage = obj.optString("voice_language", "en-GB"),
            ttsBackend = obj.optString("active_tts_backend", "auto"),
            configuredProviders = configured
        )
    }

    private fun parseTelemetry(obj: JSONObject?): SystemTelemetry {
        if (obj == null) return SystemTelemetry()
        return SystemTelemetry(
            hostname = obj.optString("hostname", "—"),
            os = obj.optString("os", "—"),
            cpuPercent = obj.optDouble("cpu_percent", 0.0).toFloat(),
            memoryPercent = obj.optDouble("memory_percent", 0.0).toFloat(),
            diskPercent = obj.optDouble("disk_percent", 0.0).toFloat(),
            uptimeSeconds = obj.optLong("uptime_seconds", 0L),
            runtime = obj.optString("runtime", "cloud")
        )
    }

    private fun parseTimers(arr: JSONArray?): List<TimerItem> {
        if (arr == null) return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(
                    TimerItem(
                        id = o.optString("id"),
                        label = o.optString("label", "Timer"),
                        durationSeconds = o.optInt("duration_seconds", 60),
                        endsAtMs = o.optLong("ends_at_ms", System.currentTimeMillis())
                    )
                )
            }
        }
    }

    private fun parseReminders(arr: JSONArray?): List<ReminderItem> {
        if (arr == null) return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(
                    ReminderItem(
                        id = o.optString("id"),
                        text = o.optString("text"),
                        dueAt = o.optString("due_at"),
                        completed = o.optBoolean("completed", false)
                    )
                )
            }
        }
    }

    private fun parseNotes(arr: JSONArray?): List<NoteItem> {
        if (arr == null) return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(NoteItem(o.optString("id"), o.optString("title", "Note"), o.optString("content")))
            }
        }
    }

    private fun parseMemories(arr: JSONArray?): List<MemoryItem> {
        if (arr == null) return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(MemoryItem(o.optString("id"), o.optString("fact"), o.optString("category", "general")))
            }
        }
    }

    override fun onCleared() {
        super.onCleared()
        voice.release()
        client.disconnect()
    }
}
