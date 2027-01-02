package com.raidennyx.jarvis.ui

import android.app.Application
import android.content.ContentResolver
import android.content.Intent
import android.net.Uri
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import com.raidennyx.jarvis.BuildConfig
import com.raidennyx.jarvis.data.ActivityEntry
import com.raidennyx.jarvis.data.ArchiveSection
import com.raidennyx.jarvis.data.AttachmentChip
import com.raidennyx.jarvis.data.ChatMessage
import com.raidennyx.jarvis.data.CompanionState
import com.raidennyx.jarvis.data.HudPhase
import com.raidennyx.jarvis.data.ImageCard
import com.raidennyx.jarvis.data.JarvisClient
import com.raidennyx.jarvis.data.JarvisSocketEvent
import com.raidennyx.jarvis.data.JarvisUiState
import com.raidennyx.jarvis.data.LaunchAction
import com.raidennyx.jarvis.data.MediaItem
import com.raidennyx.jarvis.data.MemoryItem
import com.raidennyx.jarvis.data.MessageRole
import com.raidennyx.jarvis.data.NavTab
import com.raidennyx.jarvis.data.NoteItem
import com.raidennyx.jarvis.data.PendingConfirmation
import com.raidennyx.jarvis.data.PendingToolCall
import com.raidennyx.jarvis.data.ReminderItem
import com.raidennyx.jarvis.data.SecurePrefs
import com.raidennyx.jarvis.data.ServerConfig
import com.raidennyx.jarvis.data.SourceChip
import com.raidennyx.jarvis.data.SpotifyClient
import com.raidennyx.jarvis.data.StudioMusicStore
import com.raidennyx.jarvis.data.StudioTrack
import com.raidennyx.jarvis.data.SystemTelemetry
import com.raidennyx.jarvis.data.TaskItem
import com.raidennyx.jarvis.data.TimerItem
import com.raidennyx.jarvis.data.UiMode
import com.raidennyx.jarvis.data.VideoMode
import com.raidennyx.jarvis.firebase.CloudFirebaseManager
import com.raidennyx.jarvis.util.NotificationHelper
import com.raidennyx.jarvis.util.TextFormatters
import com.raidennyx.jarvis.voice.AudioPlaybackManager
import com.raidennyx.jarvis.voice.JarvisWakeService
import com.raidennyx.jarvis.voice.LiveVoiceClient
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

private data class ActiveToolBuffer(
    val id: String,
    val name: String,
    var input: String = "",
    var output: String = ""
)

class HudViewModel(application: Application) : AndroidViewModel(application) {

    private val prefs = SecurePrefs(application)
    private val client = JarvisClient(prefs, viewModelScope)
    private val spotify = SpotifyClient(prefs)
    private val musicStore = StudioMusicStore(application)
    private val notifications = NotificationHelper(application)
    private var liveTurnOpen = false
    private var liveTurnRole: MessageRole? = null

    private val _state = MutableStateFlow(
        JarvisUiState(
            serverUrl = prefs.serverUrl,
            uiMode = prefs.uiMode,
            wakeWordEnabled = prefs.wakeWordEnabled,
            bgWakeServiceEnabled = prefs.bgWakeServiceEnabled,
            autoListen = prefs.autoListen,
            firebaseConfigured = BuildConfig.HAS_GOOGLE_SERVICES,
            fcmTokenPresent = prefs.fcmToken.isNotBlank(),
            messages = musicStore.loadChatHistory(),
            studioTracks = musicStore.loadAll(),
            providerChoice = prefs.provider,
            modelChoice = prefs.model,
            permissionMode = prefs.permissionMode,
            userNameInput = prefs.userName,
            userCityInput = prefs.userCity,
            wakeWordInput = prefs.wakeWord,
            voiceLanguage = prefs.voiceLanguage,
            voicePreset = prefs.voicePreset,
            ttsBackend = prefs.ttsBackend,
            cloudVoiceId = prefs.cloudVoiceId,
            speechRate = prefs.speechRate,
            speechPitch = prefs.speechPitch,
            ttsEnabled = prefs.ttsEnabled,
            rememberKeys = prefs.rememberKeys,
            lyriaModel = prefs.lyriaModel,
            defaultMusicSource = prefs.defaultMusicSource,
            spotifyClientId = spotify.clientId(),
            spotifyConnected = spotify.isConnected(),
            spotifyUserLabel = spotify.userLabel(),
            spotifyHasLibraryScopes = spotify.hasLibraryScopes(),
            savedProviders = prefs.allSavedProviderKeys().keys,
            hasTavilyKey = prefs.tavilyKey.isNotBlank(),
            offlineQueueCount = prefs.loadOfflineQueue().size
        )
    )
    val state: StateFlow<JarvisUiState> = _state.asStateFlow()

    private val firebase = CloudFirebaseManager(
        context = application,
        prefs = prefs,
        onUserChanged = { user ->
            _state.update {
                it.copy(
                    firebaseUserEmail = user?.email.orEmpty(),
                    firebaseUserName = user?.displayName.orEmpty(),
                    firebaseConfigured = BuildConfig.HAS_GOOGLE_SERVICES
                )
            }
            if (user != null) addActivity("Signed in as ${user.email}", "ok")
        },
        onMemories = { items ->
            _state.update { it.copy(memories = items) }
            client.syncCloudMemories(items)
        },
        onNotes = { items -> _state.update { it.copy(notes = items) } },
        onReminders = { items -> _state.update { it.copy(reminders = items) } },
        onFcmToken = {
            _state.update { it.copy(fcmTokenPresent = true, pushStatus = "FCM background push token registered on device") }
        },
        onError = { err ->
            addActivity("Firebase: $err", "warn")
            _state.update { it.copy(feedbackMessage = err) }
        }
    )

    private val activeTools = linkedMapOf<String, ActiveToolBuffer>()
    private var activeAssistantId: String? = null
    private var activeSources = mutableListOf<SourceChip>()
    private var activeImages = mutableListOf<ImageCard>()
    private var activeTrackCard: StudioTrack? = null
    private var activeLaunchAction: LaunchAction? = null
    private var activeToolTraces = mutableListOf<String>()

    private val notifiedTimerIds = mutableSetOf<String>()
    private val failedRestoreKeys = mutableMapOf<String, String>()
    private var silentRestoreInFlight = false
    private var pendingRestoreProv: String? = null
    private var pendingRestoreSig: String? = null
    private var pendingRestoreTavilySig: String? = null
    private var pendingBriefingOnConnect = false

    private val audioPlayback = AudioPlaybackManager(
        context = application,
        scope = viewModelScope,
        onProgress = { isPlaying, posMs, durMs ->
            _state.update {
                it.copy(
                    trackPlaying = isPlaying,
                    trackPosMs = posMs,
                    trackDurMs = if (durMs > 0L) durMs else it.trackDurMs
                )
            }
        },
        onTrackEnded = { nextTrack() },
        onPlaybackError = { err ->
            addActivity("Audio playback error: $err", "err")
            _state.update { it.copy(trackPlaying = false, feedbackMessage = "Playback failed: $err") }
        }
    )

    private lateinit var voice: VoiceEngine

    private val liveVoice = LiveVoiceClient(
        client = client,
        scope = viewModelScope,
        onStatus = { status ->
            _state.update {
                if (it.liveVoiceActive) it.copy(hudPhase = HudPhase.LIVE, statusHint = status) else it
            }
        },
        onTranscript = { role, text ->
            val msgRole = if (role == "user") MessageRole.USER else MessageRole.ASSISTANT
            val clean = if (msgRole == MessageRole.ASSISTANT) TextFormatters.cleanAssistantDisplayText(text) else text.trim()
            if (clean.isNotBlank()) {
                _state.update { st ->
                    val list = st.messages.toMutableList()
                    val last = list.lastOrNull()
                    val updated = if (liveTurnOpen && liveTurnRole == msgRole && last != null && last.source == "live" && last.role == msgRole) {
                        val merged = mergeTranscriptChunk(last.text, clean)
                        list[list.lastIndex] = last.copy(text = merged)
                        list.takeLast(80)
                    } else {
                        liveTurnOpen = true
                        liveTurnRole = msgRole
                        (list + ChatMessage(
                            id = "${if (msgRole == MessageRole.USER) "lu" else "la"}-${UUID.randomUUID()}",
                            role = msgRole,
                            text = clean,
                            source = "live"
                        )).takeLast(80)
                    }
                    musicStore.saveChatHistory(updated)
                    st.copy(messages = updated)
                }
            }
        },
        onTurnComplete = {
            liveTurnOpen = false
            liveTurnRole = null
        },
        onError = { err ->
            liveTurnOpen = false
            liveTurnRole = null
            addActivity("Gemini Live: $err", "err")
            _state.update {
                it.copy(
                    liveVoiceActive = false,
                    hudPhase = HudPhase.ERROR,
                    statusHint = err.take(80),
                    feedbackMessage = err
                )
            }
        },
        onActiveChanged = { isActive ->
            if (!isActive) {
                liveTurnOpen = false
                liveTurnRole = null
            }
            if (::voice.isInitialized) voice.setWakePaused(isActive)
            _state.update { st ->
                st.copy(
                    liveVoiceActive = isActive,
                    hudPhase = if (isActive) HudPhase.LIVE else if (st.hudPhase == HudPhase.LIVE) HudPhase.IDLE else st.hudPhase,
                    statusHint = if (isActive) "Gemini Live active — speak anytime" else defaultHint(st.uiMode)
                )
            }
        }
    )

    init {
        voice = VoiceEngine(
            context = application,
            onPartialResult = { partial ->
                _state.update {
                    it.copy(
                        interimTranscript = partial,
                        hudPhase = if (it.liveVoiceActive) HudPhase.LIVE else HudPhase.LISTENING
                    )
                }
            },
            onFinalResult = { spoken, _ ->
                _state.update { it.copy(interimTranscript = "") }
                handleSpokenUtterance(spoken)
            },
            onWakeDetected = {
                _state.update {
                    it.copy(
                        hudPhase = HudPhase.LISTENING,
                        interimTranscript = "",
                        statusHint = if (it.uiMode == UiMode.ANIME) "はい、聞いています…" else "Yes — listening…"
                    )
                }
            },
            onError = { err, fromWake ->
                if (fromWake) {
                    if (err.isNotBlank()) addActivity(err, "warn")
                    _state.update {
                        it.copy(
                            wakeWordEnabled = if (err.contains("permission", true)) false else it.wakeWordEnabled,
                            feedbackMessage = err.ifBlank { null }
                        )
                    }
                } else {
                    _state.update {
                        it.copy(
                            interimTranscript = "",
                            hudPhase = if (it.liveVoiceActive) HudPhase.LIVE else if (err.isBlank()) HudPhase.IDLE else HudPhase.ERROR,
                            statusHint = if (err.isBlank()) defaultHint(it.uiMode) else err,
                            feedbackMessage = err.ifBlank { null }
                        )
                    }
                }
            },
            onSpeakingChanged = { speaking ->
                voice.setWakePaused(speaking || _state.value.liveVoiceActive)
                _state.update { st ->
                    if (speaking) {
                        st.copy(hudPhase = HudPhase.SPEAKING, statusHint = "Speaking… tap orb to interrupt")
                    } else if (st.hudPhase == HudPhase.SPEAKING) {
                        st.copy(hudPhase = HudPhase.IDLE, statusHint = defaultHint(st.uiMode))
                    } else {
                        st
                    }
                }
            },
            onSpeechDone = {
                voice.setWakePaused(_state.value.liveVoiceActive)
                _state.update { st ->
                    if (st.hudPhase == HudPhase.SPEAKING) {
                        st.copy(hudPhase = HudPhase.IDLE, statusHint = defaultHint(st.uiMode))
                    } else {
                        st
                    }
                }
                if (_state.value.autoListen && !_state.value.liveVoiceActive && _state.value.pendingConfirm == null) {
                    viewModelScope.launch {
                        delay(280)
                        if (!_state.value.liveVoiceActive && _state.value.hudPhase == HudPhase.IDLE) {
                            toggleMic()
                        }
                    }
                }
            }
        )
        voice.setLanguageCode(prefs.voiceLanguage)
        voice.setVoiceTuning(prefs.speechRate, prefs.speechPitch)
        voice.setWakeConfig(prefs.wakeWordEnabled, prefs.wakeWord)

        viewModelScope.launch {
            client.events.collect { handleSocketEvent(it) }
        }
        viewModelScope.launch {
            while (true) {
                delay(1000)
                val now = System.currentTimeMillis()
                val timers = _state.value.timers
                if (timers.isNotEmpty()) {
                    _state.update { it.copy(nowMs = now) }
                    for (t in timers) {
                        if (t.endsAtMs <= now && notifiedTimerIds.add(t.id)) {
                            onTimerCompleteAlert(t.label)
                        }
                    }
                }
            }
        }
        addActivity("Native Android client initialized", "info")
        firebase.initialize()
        client.connect()
        refreshStudioLibrary()
    }

    private fun defaultHint(mode: UiMode): String =
        if (mode == UiMode.ANIME) "オーブをタップして話すか、下にメッセージを入力" else "Tap the orb to speak or type below"

    fun selectTab(tab: NavTab) {
        _state.update { it.copy(activeTab = tab) }
        if (tab == NavTab.STUDIO) refreshStudioLibrary()
        if (tab == NavTab.SETTINGS) refreshCompanion()
    }

    fun selectArchiveSection(section: ArchiveSection) {
        _state.update { it.copy(archiveSection = section) }
    }

    fun toggleUiMode(
        modeOverride: UiMode? = null,
        presetOverride: String = "",
        languageOverride: String = "",
        persistToServer: Boolean = true
    ) {
        val nextMode = modeOverride ?: if (_state.value.uiMode == UiMode.JARVIS) UiMode.ANIME else UiMode.JARVIS
        val nextLang = languageOverride.ifBlank { if (nextMode == UiMode.ANIME) "ja-JP" else "en-GB" }
        val nextPreset = presetOverride.ifBlank { if (nextMode == UiMode.ANIME) "anime_bright" else "jarvis" }
        val nextRate = if (nextMode == UiMode.ANIME) 1.04f else 0.96f
        val nextPitch = if (nextMode == UiMode.ANIME) 1.14f else 0.86f
        prefs.uiMode = nextMode
        prefs.voiceLanguage = nextLang
        prefs.voicePreset = nextPreset
        prefs.speechRate = nextRate
        prefs.speechPitch = nextPitch
        voice.setLanguageCode(nextLang)
        voice.setVoiceTuning(nextRate, nextPitch)
        _state.update {
            it.copy(
                uiMode = nextMode,
                voiceLanguage = nextLang,
                voicePreset = nextPreset,
                speechRate = nextRate,
                speechPitch = nextPitch,
                statusHint = defaultHint(nextMode)
            )
        }
        addActivity("Switched to ${nextMode.label} mode ($nextLang)", "ok")
        if (persistToServer) {
            client.sendConfigUpdate(
                JSONObject()
                    .put("ui_mode", nextMode.wire)
                    .put("voice_language", nextLang)
                    .put("voice_preset", nextPreset)
            )
        }
    }

    fun toggleLiveVoice() {
        if (_state.value.liveVoiceActive) {
            liveVoice.stop(sendStop = true)
            addActivity("Gemini Live session stopped", "info")
        } else {
            stopAllSpeech()
            voice.cancelListening()
            audioPlayback.pause()
            if (liveVoice.start()) {
                addActivity("Starting Gemini Live voice…", "info")
            }
        }
    }

    fun toggleMic() {
        if (_state.value.liveVoiceActive) {
            liveVoice.stop(sendStop = true)
            return
        }
        val cur = _state.value
        if (cur.hudPhase == HudPhase.SPEAKING) {
            stopAllSpeech()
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

    fun toggleWakeWord(enabled: Boolean) {
        prefs.wakeWordEnabled = enabled
        voice.setWakeConfig(enabled, prefs.wakeWord)
        _state.update {
            it.copy(
                wakeWordEnabled = enabled,
                feedbackMessage = if (enabled) "Wake word listening enabled (${prefs.wakeWord})" else "Wake word disabled"
            )
        }
        addActivity("Wake word ${if (enabled) "enabled" else "disabled"}", "info")
    }

    fun interrupt() {
        stopAllSpeech()
        voice.cancelListening()
        if (_state.value.liveVoiceActive) liveVoice.stop(sendStop = true)
        client.sendInterrupt()
        _state.update { it.copy(hudPhase = HudPhase.IDLE, interimTranscript = "", statusHint = defaultHint(it.uiMode)) }
    }

    private fun stopAllSpeech() {
        audioPlayback.stopTts()
        voice.stopSpeaking()
    }

    private fun handleSpokenUtterance(spoken: String) {
        val clean = spoken.trim()
        if (clean.isEmpty()) return
        val pending = _state.value.pendingConfirm
        if (pending != null) {
            val lower = clean.lowercase()
            if (lower in setOf("yes", "approve", "allow", "confirm", "ok", "はい", "承認", "オッケー")) {
                respondConfirm(approved = true, allowAlways = false)
                return
            }
            if (lower in setOf("no", "deny", "cancel", "stop", "いいえ", "拒否", "キャンセル")) {
                respondConfirm(approved = false, allowAlways = false)
                return
            }
        }
        if (_state.value.liveVoiceActive) {
            liveVoice.sendText(clean)
            return
        }
        sendMessage(clean, source = "voice")
    }

    fun sendMessage(rawText: String, source: String = "text") {
        val clean = rawText.trim()
        val atts = _state.value.pendingAttachments.filter { !it.uploading }
        if (clean.isEmpty() && atts.isEmpty()) return
        if (_state.value.liveVoiceActive) {
            if (clean.isNotEmpty()) liveVoice.sendText(clean)
            return
        }
        stopAllSpeech()
        val promptText = clean.ifBlank { "Please analyze the attached file(s)." }
        val userMsg = ChatMessage(
            id = "u-${UUID.randomUUID()}",
            role = MessageRole.USER,
            text = promptText,
            source = source,
            attachmentNames = atts.map { it.name }
        )
        resetActiveTurnBuffers()
        _state.update { st ->
            val updated = (st.messages + userMsg).takeLast(80)
            musicStore.saveChatHistory(updated)
            st.copy(
                messages = updated,
                pendingAttachments = emptyList(),
                hudPhase = HudPhase.THINKING,
                statusHint = if (st.uiMode == UiMode.ANIME) "考えています…" else "Thinking…",
                pendingConfirm = null
            )
        }
        val sent = client.sendMessage(promptText, source = source, attachmentIds = atts.map { it.id })
        if (!sent) {
            if (atts.isEmpty()) {
                val queue = (prefs.loadOfflineQueue() + promptText).takeLast(20)
                prefs.saveOfflineQueue(queue)
                _state.update {
                    it.copy(
                        hudPhase = HudPhase.ERROR,
                        statusHint = "Offline — queued (${queue.size})",
                        offlineQueueCount = queue.size,
                        feedbackMessage = "Offline — message queued and will send on reconnect."
                    )
                }
                addActivity("Queued offline prompt (${queue.size})", "warn")
            } else {
                _state.update {
                    it.copy(
                        hudPhase = HudPhase.ERROR,
                        statusHint = "Reconnecting…",
                        feedbackMessage = "Not connected to server yet — please retry."
                    )
                }
            }
        }
    }

    fun attachUris(resolver: ContentResolver, uris: List<Uri>) {
        if (uris.isEmpty()) return
        val existingCount = _state.value.pendingAttachments.size
        val room = (5 - existingCount).coerceAtLeast(0)
        if (room == 0) {
            _state.update { it.copy(feedbackMessage = "Maximum 5 attachments per message.") }
            return
        }
        uris.take(room).forEach { uri ->
            val tempId = "tmp-${UUID.randomUUID()}"
            _state.update {
                it.copy(
                    pendingAttachments = it.pendingAttachments + AttachmentChip(
                        id = tempId,
                        name = "Uploading…",
                        kind = "file",
                        sizeBytes = 0L,
                        uploading = true
                    )
                )
            }
            viewModelScope.launch {
                client.uploadAttachment(resolver, uri)
                    .onSuccess { chip ->
                        _state.update { st ->
                            st.copy(
                                pendingAttachments = st.pendingAttachments.map {
                                    if (it.id == tempId) chip else it
                                }
                            )
                        }
                        addActivity("Attached ${chip.name}", "ok")
                    }
                    .onFailure { err ->
                        _state.update { st ->
                            st.copy(
                                pendingAttachments = st.pendingAttachments.filterNot { it.id == tempId },
                                feedbackMessage = err.message ?: "Attachment upload failed."
                            )
                        }
                        addActivity("Upload failed: ${err.message}", "err")
                    }
            }
        }
    }

    fun removeAttachment(id: String) {
        _state.update { st ->
            st.copy(pendingAttachments = st.pendingAttachments.filterNot { it.id == id })
        }
        if (!id.startsWith("tmp-")) {
            viewModelScope.launch { client.deleteAttachment(id) }
        }
    }

    fun respondConfirm(approved: Boolean, allowAlways: Boolean = false) {
        val pending = _state.value.pendingConfirm ?: return
        val ids = pending.toolCalls.map { it.id }
        client.sendConfirm(pending.replyId, ids, approved, allowAlways = allowAlways)
        addActivity(
            when {
                !approved -> "Tool call denied"
                allowAlways -> "Tool call always allowed"
                else -> "Tool call approved"
            },
            if (approved) "ok" else "warn"
        )
        _state.update {
            it.copy(
                pendingConfirm = null,
                hudPhase = if (approved) HudPhase.THINKING else HudPhase.IDLE,
                statusHint = if (approved) "Executing approved action…" else "Action denied"
            )
        }
    }

    fun newSession() {
        stopAllSpeech()
        resetActiveTurnBuffers()
        musicStore.clearChatHistory()
        client.sendNewSession()
        _state.update {
            it.copy(
                messages = emptyList(),
                pendingAttachments = emptyList(),
                pendingConfirm = null,
                hudPhase = HudPhase.IDLE,
                statusHint = defaultHint(it.uiMode),
                feedbackMessage = "Started a fresh session."
            )
        }
        addActivity("New chat session started", "info")
    }

    // --- Studio (Lyria 4 Direct Music Generation) ---

    fun refreshStudioLibrary() {
        viewModelScope.launch {
            val localTracks = musicStore.loadAll()
            client.listGeneratedMusic()
                .onSuccess { remote ->
                    val localMap = localTracks.associateBy { it.id }
                    val merged = mutableListOf<StudioTrack>()
                    val seen = mutableSetOf<String>()
                    for (rt in remote) {
                        val lt = localMap[rt.id]
                        merged.add(
                            rt.copy(
                                localPath = lt?.localPath.orEmpty(),
                                size = if (lt != null && lt.localPath.isNotBlank()) lt.size else rt.size,
                                localOnly = false
                            )
                        )
                        seen.add(rt.id)
                    }
                    for (lt in localTracks) {
                        if (lt.id !in seen && lt.localPath.isNotBlank()) {
                            merged.add(lt.copy(localOnly = true))
                        }
                    }
                    val sorted = merged.sortedByDescending { it.createdAtSec }
                    _state.update { it.copy(studioTracks = sorted) }
                }
                .onFailure {
                    _state.update { it.copy(studioTracks = localTracks.map { t -> t.copy(localOnly = t.localPath.isNotBlank()) }) }
                }
        }
    }

    fun generateOrEditTrack(prompt: String, model: String, outputFormat: String) {
        val cleanPrompt = prompt.trim()
        if (cleanPrompt.isEmpty()) {
            _state.update { it.copy(studioStatus = "Describe the song you want to create.", studioStatusIsError = true) }
            return
        }
        val editTarget = _state.value.studioEditTrack
        val effectiveModel = if (editTarget != null) "lyria-4" else model
        val effectiveFmt = if (effectiveModel == "lyria-4") outputFormat else "mp3"
        _state.update {
            it.copy(
                studioGenerating = true,
                studioStatus = if (editTarget != null) "Remixing '${editTarget.title}' with Lyria 4…" else "Composing with $effectiveModel… (30–90s)",
                studioStatusIsError = false
            )
        }
        viewModelScope.launch {
            client.generateMusic(
                prompt = cleanPrompt,
                model = effectiveModel,
                outputFormat = effectiveFmt,
                previousTrackId = editTarget?.id.orEmpty()
            ).onSuccess { track ->
                val audioBytes = client.downloadTrackAudio(track).getOrNull()
                val stored = musicStore.saveTrack(track, audioBytes)
                _state.update {
                    it.copy(
                        studioGenerating = false,
                        studioEditTrack = null,
                        studioStatus = "Created '${stored.title}'!",
                        studioStatusIsError = false,
                        feedbackMessage = "Track ready: ${stored.title}"
                    )
                }
                addActivity("Lyria track created: ${stored.title}", "ok")
                refreshStudioLibrary()
                playTrack(stored)
            }.onFailure { err ->
                val msg = err.message ?: "Generation failed."
                _state.update {
                    it.copy(
                        studioGenerating = false,
                        studioStatus = msg,
                        studioStatusIsError = true,
                        feedbackMessage = msg
                    )
                }
                addActivity("Lyria error: $msg", "err")
            }
        }
    }

    fun enterEditMode(track: StudioTrack) {
        _state.update {
            it.copy(
                activeTab = NavTab.STUDIO,
                studioEditTrack = track,
                studioStatus = "Remix mode: describe changes for '${track.title}'",
                studioStatusIsError = false
            )
        }
    }

    fun cancelEditMode() {
        _state.update { it.copy(studioEditTrack = null, studioStatus = "", studioStatusIsError = false) }
    }

    fun playTrack(track: StudioTrack) {
        _state.update { it.copy(activeTrack = track, lyricsVisible = false) }
        if (track.localPath.isNotBlank() && java.io.File(track.localPath).isFile) {
            audioPlayback.playLocalFile(track.localPath)
        } else {
            val url = if (track.streamUrl.startsWith("https://")) track.streamUrl
            else "${client.baseUrl()}${track.streamUrl.ifBlank { "/api/music/generated/${track.id}" }}"
            audioPlayback.playStreamUrl(url, client.authCookieHeader())
            // Opportunistically cache offline copy so Cloud Run restarts never lose it
            viewModelScope.launch {
                client.downloadTrackAudio(track).onSuccess { bytes ->
                    val stored = musicStore.saveTrack(track, bytes)
                    _state.update { st ->
                        st.copy(
                            activeTrack = if (st.activeTrack?.id == stored.id) stored else st.activeTrack,
                            studioTracks = st.studioTracks.map { if (it.id == stored.id) stored else it }
                        )
                    }
                }
            }
        }
    }

    fun toggleTrackPlayPause() {
        if (_state.value.activeTrack != null) {
            audioPlayback.togglePlayPause()
        }
    }

    fun seekTrack(posMs: Long) {
        audioPlayback.seekTo(posMs)
    }

    fun closeTrackPlayer() {
        audioPlayback.stopMusic()
        _state.update { it.copy(activeTrack = null, trackPlaying = false, trackPosMs = 0L, trackDurMs = 0L, lyricsVisible = false) }
    }

    fun toggleLyrics() {
        _state.update { it.copy(lyricsVisible = !it.lyricsVisible) }
    }

    fun nextTrack() {
        val list = _state.value.studioTracks
        val cur = _state.value.activeTrack ?: return
        if (list.size <= 1) return
        val idx = list.indexOfFirst { it.id == cur.id }
        val next = list[(idx + 1).mod(list.size)]
        playTrack(next)
    }

    fun prevTrack() {
        val list = _state.value.studioTracks
        val cur = _state.value.activeTrack ?: return
        if (list.size <= 1) return
        val idx = list.indexOfFirst { it.id == cur.id }
        val prev = list[(idx - 1).mod(list.size)]
        playTrack(prev)
    }

    fun downloadTrack(track: StudioTrack) {
        viewModelScope.launch {
            val bytes = if (track.localPath.isNotBlank() && java.io.File(track.localPath).isFile) null
            else client.downloadTrackAudio(track).getOrNull()
            musicStore.exportToDeviceDownloads(track, bytes)
                .onSuccess { msg ->
                    _state.update { it.copy(feedbackMessage = msg) }
                    addActivity(msg, "ok")
                }
                .onFailure { err ->
                    val msg = "Download failed: ${err.message}"
                    _state.update { it.copy(feedbackMessage = msg) }
                    addActivity(msg, "err")
                }
        }
    }

    fun deleteTrack(track: StudioTrack) {
        if (_state.value.activeTrack?.id == track.id) closeTrackPlayer()
        musicStore.deleteTrack(track.id)
        _state.update { st ->
            st.copy(
                studioTracks = st.studioTracks.filterNot { it.id == track.id },
                studioEditTrack = if (st.studioEditTrack?.id == track.id) null else st.studioEditTrack,
                feedbackMessage = "Deleted '${track.title}'."
            )
        }
        viewModelScope.launch { client.deleteGeneratedMusic(track.id) }
    }

    // --- Video / YouTube Mini & Maximizable Player ---

    fun playVideo(item: MediaItem, queue: List<MediaItem> = emptyList()) {
        audioPlayback.pause()
        _state.update {
            it.copy(
                activeVideo = item,
                videoQueue = if (queue.isNotEmpty()) queue else listOf(item),
                videoMode = VideoMode.NORMAL
            )
        }
        addActivity("Playing video: ${item.title}", "info")
    }

    fun setVideoMode(mode: VideoMode) {
        _state.update {
            if (mode == VideoMode.CLOSED) it.copy(videoMode = VideoMode.CLOSED, activeVideo = null, videoQueue = emptyList())
            else it.copy(videoMode = mode)
        }
    }

    fun nextVideo() {
        val q = _state.value.videoQueue
        val cur = _state.value.activeVideo ?: return
        if (q.size <= 1) return
        val idx = q.indexOfFirst { it.id == cur.id }
        val next = q[(idx + 1).mod(q.size)]
        _state.update { it.copy(activeVideo = next) }
    }

    fun prevVideo() {
        val q = _state.value.videoQueue
        val cur = _state.value.activeVideo ?: return
        if (q.size <= 1) return
        val idx = q.indexOfFirst { it.id == cur.id }
        val prev = q[(idx - 1).mod(q.size)]
        _state.update { it.copy(activeVideo = prev) }
    }

    // --- Spotify PKCE In-Chat Integration & YouTube Fallback ---

    private fun refreshSpotifyUiState() {
        _state.update {
            it.copy(
                spotifyClientId = spotify.clientId(),
                spotifyConnected = spotify.isConnected(),
                spotifyUserLabel = spotify.userLabel(),
                spotifyHasLibraryScopes = spotify.hasLibraryScopes()
            )
        }
    }

    fun connectSpotify(clientIdOverride: String): String? {
        val cid = clientIdOverride.trim().ifBlank { spotify.clientId() }
        if (cid.isBlank()) {
            _state.update {
                it.copy(
                    activeTab = NavTab.SETTINGS,
                    feedbackMessage = "Add your Spotify App Client ID in Settings → Music, Spotify & Lyria first."
                )
            }
            return null
        }
        return spotify.buildAuthorizeUrl(cid)
            .onSuccess { refreshSpotifyUiState() }
            .onFailure { err ->
                _state.update { it.copy(feedbackMessage = err.message ?: "Could not start Spotify sign-in.") }
            }
            .getOrNull()
    }

    fun handleSpotifyCallback(uri: Uri) {
        viewModelScope.launch {
            spotify.handleCallback(uri)
                .onSuccess { msg ->
                    refreshSpotifyUiState()
                    addActivity(msg, "ok")
                    _state.update { it.copy(feedbackMessage = msg) }
                }
                .onFailure { err ->
                    refreshSpotifyUiState()
                    val msg = err.message ?: "Spotify sign-in failed."
                    addActivity(msg, "warn")
                    _state.update { it.copy(feedbackMessage = msg) }
                }
        }
    }

    fun disconnectSpotify() {
        spotify.disconnect()
        if (_state.value.activeVideo?.source == "spotify") {
            setVideoMode(VideoMode.CLOSED)
        }
        refreshSpotifyUiState()
        addActivity("Spotify disconnected", "info")
        _state.update { it.copy(feedbackMessage = "Spotify disconnected.") }
    }

    fun openKokoro(url: String = "https://raidennyx.github.io/kokoro/") {
        val safeUrl = if (url.startsWith("https://raidennyx.github.io/kokoro", ignoreCase = true)) url
        else "https://raidennyx.github.io/kokoro/"
        _state.update { it.copy(kokoroOpen = true, kokoroUrl = safeUrl) }
        addActivity("Opened KOKORO 心 Hub", "info")
    }

    fun closeKokoro() {
        _state.update { it.copy(kokoroOpen = false) }
    }

    fun playYoutubeFallback(query: String) {
        val clean = query.trim()
        if (clean.isEmpty()) return
        _state.update { it.copy(feedbackMessage = "Searching YouTube for \"$clean\"…") }
        viewModelScope.launch {
            client.searchYoutubeMusic(clean)
                .onSuccess { items ->
                    if (items.isNotEmpty()) {
                        playVideo(items.first(), items)
                    } else {
                        _state.update { it.copy(feedbackMessage = "No embeddable YouTube results found for \"$clean\".") }
                        addActivity("No YouTube results for: $clean", "warn")
                    }
                }
                .onFailure { err ->
                    _state.update { it.copy(feedbackMessage = "YouTube search failed: ${err.message}") }
                    addActivity("YouTube fallback failed: ${err.message}", "err")
                }
        }
    }

    private fun handleSpotifyPlayRequest(
        collection: String,
        playlistName: String,
        query: String,
        shuffle: Boolean
    ) {
        val cleanQ = query.trim()
        val fallbackQ = if (collection == "liked_songs") "" else cleanQ
        val spotifySearchUrl = when (collection) {
            "liked_songs" -> "https://open.spotify.com/collection/tracks"
            "playlist" -> "https://open.spotify.com/search/${Uri.encode(playlistName.ifBlank { cleanQ })}"
            else -> "https://open.spotify.com/search/${Uri.encode(cleanQ)}"
        }

        if (!spotify.isConnected()) {
            activeLaunchAction = LaunchAction(
                label = "Open in Spotify",
                url = spotifySearchUrl,
                note = if (collection == "liked_songs") {
                    "Connect Spotify once to play your Liked Songs right inside chat."
                } else {
                    "Connect Spotify to play directly in chat, or tap Play on YouTube now."
                },
                connectSpotify = true,
                youtubeFallbackQuery = fallbackQ
            )
            addActivity("Spotify not connected — showed in-chat connect card", "info")
            return
        }

        viewModelScope.launch {
            _state.update { it.copy(feedbackMessage = "Loading Spotify ${if (collection == "liked_songs") "Liked Songs" else collection}…") }
            val result = when (collection) {
                "liked_songs" -> spotify.fetchLikedSongs(50)
                "playlist" -> spotify.fetchPlaylistTracks(playlistName.ifBlank { cleanQ })
                else -> spotify.searchTracks(cleanQ, 10)
            }
            when {
                result.error == "auth" || result.error == "scope" -> {
                    refreshSpotifyUiState()
                    val reason = if (result.error == "scope") {
                        "Reconnect Spotify to grant Liked Songs & playlist permissions."
                    } else {
                        "Spotify session expired — reconnect to play in chat."
                    }
                    postAssistantActionCard(
                        text = reason,
                        launch = LaunchAction(
                            label = "Open in Spotify",
                            url = spotifySearchUrl,
                            note = reason,
                            connectSpotify = true,
                            youtubeFallbackQuery = fallbackQ
                        )
                    )
                    addActivity(reason, "warn")
                }
                result.error == "not_found" -> {
                    val msg = "Couldn't find a Spotify playlist matching \"${result.label.ifBlank { playlistName }}\"."
                    _state.update { it.copy(feedbackMessage = msg) }
                    addActivity(msg, "warn")
                }
                result.tracks.isNotEmpty() -> {
                    val queue = if (shuffle) result.tracks.shuffled() else result.tracks
                    val first = if (collection == "playlist" && result.playlistId.isNotBlank() && !shuffle) {
                        queue.first().copy(
                            title = result.label.ifBlank { queue.first().title },
                            playlistId = result.playlistId,
                            url = "https://open.spotify.com/playlist/${result.playlistId}"
                        )
                    } else {
                        queue.first()
                    }
                    val finalQueue = if (first.playlistId.isNotBlank()) listOf(first) else queue
                    playVideo(first, finalQueue)
                    _state.update { it.copy(feedbackMessage = "Playing ${first.title} on Spotify") }
                    addActivity("Playing on Spotify: ${first.title} (${finalQueue.size} item(s))", "ok")
                }
                else -> {
                    val msg = "No playable Spotify tracks found for \"${cleanQ.ifBlank { collection }}\"."
                    _state.update { it.copy(feedbackMessage = msg) }
                    addActivity(msg, "warn")
                    if (fallbackQ.isNotBlank()) {
                        postAssistantActionCard(
                            text = msg,
                            launch = LaunchAction(
                                label = "Open in Spotify",
                                url = spotifySearchUrl,
                                note = "Try YouTube in-chat playback or open Spotify directly.",
                                youtubeFallbackQuery = fallbackQ
                            )
                        )
                    }
                }
            }
        }
    }

    private fun postAssistantActionCard(text: String, launch: LaunchAction) {
        _state.update { st ->
            val msg = ChatMessage(
                id = "sp-${UUID.randomUUID()}",
                role = MessageRole.ASSISTANT,
                text = text,
                source = "spotify",
                launchAction = launch
            )
            val updated = (st.messages + msg).takeLast(80)
            musicStore.saveChatHistory(updated)
            st.copy(messages = updated)
        }
    }

    private fun mergeTranscriptChunk(existing: String, chunk: String): String {
        val a = existing.trimEnd()
        val b = chunk.trim()
        if (a.isEmpty()) return b
        if (b.isEmpty()) return a
        val lastCh = a.last()
        val firstCh = b.first()
        val noSpaceBefore = firstCh in ",.!?;:)]}、。！？ー…"
        val cjkJoin = lastCh.code >= 0x3000 && firstCh.code >= 0x3000
        return if (noSpaceBefore || cjkJoin) "$a$b" else "$a $b"
    }

    // --- Systems & Archive CRUD ---

    fun addTimer(seconds: Int, label: String) {
        if (!client.createTimer(seconds, label.ifBlank { "Timer" })) {
            _state.update { it.copy(feedbackMessage = "Offline — cannot start timer yet.") }
        } else {
            addActivity("Started timer: ${label.ifBlank { "Timer" }} (${seconds}s)", "info")
        }
    }

    fun cancelTimer(id: String) {
        client.deleteTimer(id)
    }

    fun addReminder(text: String, due: String) {
        if (text.isBlank()) return
        if (firebase.addReminder(text.trim(), due.trim())) {
            addActivity("Saved reminder to cloud: ${text.trim().take(40)}", "ok")
            return
        }
        if (!client.createReminder(text.trim(), due.trim())) {
            _state.update { it.copy(feedbackMessage = "Offline — cannot save reminder yet.") }
        } else {
            addActivity("Added reminder: ${text.trim().take(40)}", "info")
        }
    }

    fun completeReminder(id: String) {
        if (!firebase.completeReminder(id)) client.completeReminder(id)
    }

    fun deleteReminder(id: String) {
        if (!firebase.deleteReminder(id)) client.deleteReminder(id)
    }

    fun addNote(title: String, content: String) {
        if (content.isBlank()) return
        val t = title.trim().ifBlank { content.trim().take(32) }
        val c = content.trim()
        if (!firebase.addNote(t, c)) client.createNote(t, c)
    }

    fun deleteNote(id: String) {
        if (!firebase.deleteNote(id)) client.deleteNote(id)
    }

    fun addMemory(fact: String, category: String = "general") {
        if (fact.isBlank()) return
        val f = fact.trim()
        val cat = category.ifBlank { "general" }
        if (!firebase.addMemory(f, cat)) client.createMemory(f, cat)
    }

    fun deleteMemory(id: String) {
        if (!firebase.deleteMemory(id)) client.deleteMemory(id)
    }

    // --- Settings, Multi-provider Encrypted Vault, Companion & Export/Import ---

    fun saveSettings(
        serverUrl: String,
        userName: String,
        userCity: String,
        provider: String,
        model: String,
        permissionMode: String,
        apiKeyProvider: String,
        newApiKey: String,
        newTavilyKey: String,
        rememberKeys: Boolean,
        voiceLanguage: String,
        voicePreset: String,
        ttsBackend: String,
        cloudVoiceId: String,
        speechRate: Float,
        speechPitch: Float,
        ttsEnabled: Boolean,
        wakeWord: String,
        wakeWordEnabled: Boolean,
        autoListen: Boolean,
        lyriaModel: String,
        defaultMusicSource: String
    ) {
        val safeUrl = SecurePrefs.sanitizeServerUrl(serverUrl)
        val urlChanged = safeUrl != prefs.serverUrl
        prefs.serverUrl = safeUrl
        prefs.userName = userName
        prefs.userCity = userCity
        prefs.provider = provider
        prefs.model = model
        prefs.permissionMode = permissionMode
        prefs.rememberKeys = rememberKeys
        prefs.voiceLanguage = voiceLanguage
        prefs.voicePreset = voicePreset
        prefs.ttsBackend = ttsBackend
        prefs.cloudVoiceId = cloudVoiceId
        prefs.speechRate = speechRate
        prefs.speechPitch = speechPitch
        prefs.ttsEnabled = ttsEnabled
        prefs.wakeWord = wakeWord
        prefs.wakeWordEnabled = wakeWordEnabled
        prefs.autoListen = autoListen
        prefs.lyriaModel = lyriaModel
        prefs.defaultMusicSource = defaultMusicSource

        if (rememberKeys) {
            if (newApiKey.isNotBlank()) prefs.setProviderKey(apiKeyProvider, newApiKey)
            if (newTavilyKey.isNotBlank()) prefs.tavilyKey = newTavilyKey
        } else {
            prefs.clearAllKeys()
        }

        voice.setLanguageCode(voiceLanguage)
        voice.setVoiceTuning(speechRate, speechPitch)
        voice.setWakeConfig(wakeWordEnabled, prefs.wakeWord)

        val payload = JSONObject()
            .put("user_name", prefs.userName)
            .put("user_city", prefs.userCity)
            .put("wake_word", prefs.wakeWord)
            .put("provider", prefs.provider)
            .put("voice_language", prefs.voiceLanguage)
            .put("voice_preset", prefs.voicePreset)
            .put("tts_provider", prefs.ttsBackend)
            .put("cloud_tts_voice", prefs.cloudVoiceId)
            .put("lyria_model", prefs.lyriaModel)
            .put("ui_mode", prefs.uiMode.wire)
        if (prefs.model.isNotBlank()) payload.put("model", prefs.model)
        if (newApiKey.isNotBlank()) {
            payload.put("api_key", newApiKey.trim())
            payload.put("api_key_provider", apiKeyProvider)
        }
        if (newTavilyKey.isNotBlank()) {
            payload.put("tavily_api_key", newTavilyKey.trim())
        }

        _state.update {
            it.copy(
                serverUrl = safeUrl,
                userNameInput = prefs.userName,
                userCityInput = prefs.userCity,
                providerChoice = prefs.provider,
                modelChoice = prefs.model,
                permissionMode = prefs.permissionMode,
                voiceLanguage = prefs.voiceLanguage,
                voicePreset = prefs.voicePreset,
                ttsBackend = prefs.ttsBackend,
                cloudVoiceId = prefs.cloudVoiceId,
                speechRate = prefs.speechRate,
                speechPitch = prefs.speechPitch,
                ttsEnabled = ttsEnabled,
                wakeWordInput = prefs.wakeWord,
                wakeWordEnabled = wakeWordEnabled,
                autoListen = autoListen,
                rememberKeys = rememberKeys,
                lyriaModel = prefs.lyriaModel,
                defaultMusicSource = prefs.defaultMusicSource,
                savedProviders = prefs.allSavedProviderKeys().keys,
                hasTavilyKey = prefs.tavilyKey.isNotBlank(),
                feedbackMessage = "Settings encrypted & saved."
            )
        }
        client.sendPermissionMode(permissionMode)
        if (urlChanged) {
            failedRestoreKeys.clear()
            silentRestoreInFlight = false
            client.connect()
        } else {
            client.sendConfigUpdate(payload)
        }
    }

    fun clearSavedApiKeys() {
        prefs.clearAllKeys()
        failedRestoreKeys.clear()
        _state.update {
            it.copy(
                savedProviders = emptySet(),
                hasTavilyKey = false,
                feedbackMessage = "All saved API keys cleared from this device."
            )
        }
    }

    fun testVoice() {
        val st = _state.value
        val sample = if (st.voiceLanguage.startsWith("ja")) {
            "こんにちは、ジャービスです。音声システムは正常に動作しています。"
        } else {
            "Hello ${st.userNameInput}. All voice systems are online and sounding crisp."
        }
        speakAssistantText(sample, force = true)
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

    fun refreshCompanion() {
        viewModelScope.launch {
            client.fetchCompanionStatus().onSuccess { cs ->
                _state.update { it.copy(companion = cs.copy(
                    pairingToken = it.companion.pairingToken,
                    pairingCommand = it.companion.pairingCommand
                )) }
            }
        }
    }

    fun pairCompanion() {
        viewModelScope.launch {
            client.pairCompanion()
                .onSuccess { cs ->
                    _state.update { it.copy(companion = cs, feedbackMessage = "Pairing command generated.") }
                    addActivity("Desktop companion pairing token created", "ok")
                }
                .onFailure { err ->
                    _state.update { it.copy(feedbackMessage = "Pair failed: ${err.message}") }
                }
        }
    }

    fun revokeCompanion() {
        viewModelScope.launch {
            client.revokeCompanion()
                .onSuccess {
                    _state.update { it.copy(companion = CompanionState(), feedbackMessage = "Companion token revoked.") }
                    addActivity("Desktop companion revoked", "warn")
                }
                .onFailure { err ->
                    _state.update { it.copy(feedbackMessage = "Revoke failed: ${err.message}") }
                }
        }
    }

    fun testPushNotification() {
        val localOk = notifications.notifyAlert("J.A.R.V.I.S. Alert Test", "Local timer & reminder notifications are active.")
        viewModelScope.launch {
            client.testPushNotification()
                .onSuccess { msg ->
                    _state.update { it.copy(pushStatus = msg, feedbackMessage = msg) }
                }
                .onFailure { err ->
                    val status = if (localOk) "Local alert shown (web push: ${err.message})"
                    else "Grant notification permission for local alerts."
                    _state.update { it.copy(pushStatus = status, feedbackMessage = status) }
                }
        }
    }

    fun exportSettingsJson(): String = prefs.exportNonSecretSettingsJson()

    fun importSettingsJson(raw: String) {
        val ok = prefs.importNonSecretSettingsJson(raw)
        if (!ok) {
            _state.update { it.copy(feedbackMessage = "Invalid settings JSON file.") }
            return
        }
        voice.setLanguageCode(prefs.voiceLanguage)
        voice.setVoiceTuning(prefs.speechRate, prefs.speechPitch)
        _state.update {
            it.copy(
                uiMode = prefs.uiMode,
                userNameInput = prefs.userName,
                userCityInput = prefs.userCity,
                wakeWordInput = prefs.wakeWord,
                voiceLanguage = prefs.voiceLanguage,
                voicePreset = prefs.voicePreset,
                ttsBackend = prefs.ttsBackend,
                cloudVoiceId = prefs.cloudVoiceId,
                speechRate = prefs.speechRate,
                speechPitch = prefs.speechPitch,
                lyriaModel = prefs.lyriaModel,
                defaultMusicSource = prefs.defaultMusicSource,
                providerChoice = prefs.provider,
                modelChoice = prefs.model,
                permissionMode = prefs.permissionMode,
                feedbackMessage = "Imported settings."
            )
        }
        client.sendConfigUpdate(JSONObject(raw))
    }

    fun handleSharedText(shared: String) {
        val clean = shared.trim()
        if (clean.isEmpty()) return
        selectTab(NavTab.HUD)
        sendMessage(clean, source = "share")
    }

    fun handleShortcutAction(action: String?) {
        when (action) {
            "com.raidennyx.jarvis.ACTION_LISTEN" -> {
                selectTab(NavTab.HUD)
                viewModelScope.launch {
                    delay(300)
                    toggleMic()
                }
            }
            "com.raidennyx.jarvis.ACTION_BRIEFING" -> {
                selectTab(NavTab.HUD)
                if (_state.value.connected) {
                    sendMessage("Give me my morning briefing.", source = "shortcut")
                } else {
                    pendingBriefingOnConnect = true
                }
            }
            "com.raidennyx.jarvis.ACTION_STUDIO" -> {
                selectTab(NavTab.STUDIO)
            }
        }
    }

    fun handleWakeCommand(remainder: String) {
        selectTab(NavTab.HUD)
        val clean = remainder.trim()
        if (clean.isNotBlank()) {
            sendMessage(clean, source = "wake")
        } else {
            viewModelScope.launch {
                delay(280)
                toggleMic()
            }
        }
    }

    fun setBgWakeServiceEnabled(enabled: Boolean) {
        prefs.bgWakeServiceEnabled = enabled
        if (enabled) {
            JarvisWakeService.start(getApplication())
            addActivity("Background wake-word service started", "ok")
        } else {
            JarvisWakeService.stop(getApplication())
            addActivity("Background wake-word service stopped", "info")
        }
        _state.update {
            it.copy(
                bgWakeServiceEnabled = enabled,
                feedbackMessage = if (enabled) "Background wake service enabled (${prefs.wakeWord})." else "Background wake service stopped."
            )
        }
    }

    @Volatile
    private var pendingKokoroGoogleSignIn = false

    private val _kokoroAuthResult = MutableStateFlow<Pair<String?, String?>?>(null)
    val kokoroAuthResult: StateFlow<Pair<String?, String?>?> = _kokoroAuthResult.asStateFlow()

    fun firebaseSignInIntent(): Intent? = firebase.buildSignInIntent()

    fun beginKokoroGoogleSignIn(): Intent? {
        val intent = firebase.buildSignInIntent()
        if (intent != null) {
            pendingKokoroGoogleSignIn = true
        } else {
            _kokoroAuthResult.value = Pair(null, "Google Sign-In is not configured in Jarvis.")
        }
        return intent
    }

    fun consumeKokoroAuthResult() {
        _kokoroAuthResult.value = null
    }

    fun handleFirebaseSignInResult(data: Intent?) {
        val forKokoro = pendingKokoroGoogleSignIn
        pendingKokoroGoogleSignIn = false
        if (forKokoro) {
            firebase.handleSignInResult(
                data = data,
                onIdToken = { token ->
                    _kokoroAuthResult.value = Pair(token, null)
                },
                onTokenError = { err ->
                    _kokoroAuthResult.value = Pair(null, err)
                }
            )
        } else {
            firebase.handleSignInResult(data)
        }
    }

    fun signOutFirebase() {
        firebase.signOut()
        _state.update { it.copy(feedbackMessage = "Signed out of Google / Firebase.") }
        addActivity("Signed out of Firebase Auth", "info")
    }

    fun clearFeedback() {
        _state.update { it.copy(feedbackMessage = null) }
    }

    fun showFeedback(msg: String) {
        _state.update { it.copy(feedbackMessage = msg) }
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

    // --- Socket Handling & Multi-Key Restore ---

    private fun handleSocketEvent(evt: JarvisSocketEvent) {
        when (evt) {
            is JarvisSocketEvent.ConnectionChanged -> {
                _state.update { it.copy(connected = evt.connected, connectionLabel = evt.label) }
                if (!evt.connected) {
                    silentRestoreInFlight = false
                } else {
                    addActivity("Connected to ${prefs.serverUrl}", "ok")
                    flushOfflineQueue()
                    if (pendingBriefingOnConnect) {
                        pendingBriefingOnConnect = false
                        sendMessage("Give me my morning briefing.", source = "shortcut")
                    }
                }
            }
            is JarvisSocketEvent.MessageReceived -> handleJsonFrame(evt.json)
        }
    }

    private fun flushOfflineQueue() {
        val queue = prefs.loadOfflineQueue()
        if (queue.isEmpty()) return
        val remaining = mutableListOf<String>()
        var sentCount = 0
        for (item in queue) {
            if (client.sendMessage(item, source = "queue")) sentCount++ else remaining.add(item)
        }
        prefs.saveOfflineQueue(remaining)
        _state.update { it.copy(offlineQueueCount = remaining.size) }
        if (sentCount > 0) addActivity("Flushed $sentCount queued message(s)", "ok")
    }

    private fun handleJsonFrame(msg: JSONObject) {
        when (msg.optString("type")) {
            "state_snapshot" -> {
                val cfg = parseConfig(msg.optJSONObject("config"))
                val tel = msg.optJSONObject("telemetry")
                val tasksArr = msg.optJSONObject("status")?.optJSONArray("tasks")
                val fbSignedIn = firebase.currentUser != null
                _state.update {
                    it.copy(
                        serverConfig = cfg,
                        telemetry = parseTelemetry(tel?.optJSONObject("system")),
                        timers = parseTimers(tel?.optJSONArray("timers")),
                        memories = if (fbSignedIn) it.memories else parseMemories(msg.optJSONArray("memories")),
                        notes = if (fbSignedIn) it.notes else parseNotes(msg.optJSONArray("notes")),
                        reminders = if (fbSignedIn) it.reminders else parseReminders(msg.optJSONArray("reminders")),
                        tasks = parseTasks(tasksArr)
                    )
                }
                if (fbSignedIn) client.syncCloudMemories(_state.value.memories)
                maybeRestoreNextSavedKey(cfg)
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
                val fbSignedIn = firebase.currentUser != null
                _state.update { st ->
                    st.copy(
                        memories = if (fbSignedIn) st.memories else (msg.optJSONArray("memories")?.let(::parseMemories) ?: st.memories),
                        notes = if (fbSignedIn) st.notes else (msg.optJSONArray("notes")?.let(::parseNotes) ?: st.notes),
                        reminders = if (fbSignedIn) st.reminders else (msg.optJSONArray("reminders")?.let(::parseReminders) ?: st.reminders),
                        tasks = msg.optJSONArray("tasks")?.let(::parseTasks) ?: st.tasks
                    )
                }
            }
            "config_updated" -> {
                val cfg = parseConfig(msg.optJSONObject("config"))
                _state.update { it.copy(serverConfig = cfg) }
            }
            "config_ack" -> {
                val reqId = msg.optString("req_id")
                val ok = msg.optBoolean("ok", false)
                val cfg = parseConfig(msg.optJSONObject("config"))
                if (reqId.startsWith("restore-key")) {
                    silentRestoreInFlight = false
                    if (ok) {
                        pendingRestoreProv?.let { failedRestoreKeys.remove(it) }
                        if (pendingRestoreTavilySig != null) failedRestoreKeys.remove("tavily")
                        addActivity("Restored saved ${pendingRestoreProv ?: "Tavily"} key", "ok")
                        _state.update { it.copy(serverConfig = cfg) }
                        maybeRestoreNextSavedKey(cfg)
                    } else {
                        val failKey = pendingRestoreProv ?: "tavily"
                        val sig = pendingRestoreSig ?: pendingRestoreTavilySig.orEmpty()
                        failedRestoreKeys[failKey] = sig
                        addActivity("Skipped saved $failKey key: ${msg.optString("error")}", "warn")
                        maybeRestoreNextSavedKey(_state.value.serverConfig)
                    }
                    pendingRestoreProv = null
                    pendingRestoreSig = null
                    pendingRestoreTavilySig = null
                } else {
                    _state.update {
                        it.copy(
                            serverConfig = if (ok) cfg else it.serverConfig,
                            feedbackMessage = if (ok) {
                                "Synced · ${if (cfg.mode == "llm") "${cfg.activeProvider} (${cfg.activeModel})" else "Local Mode"}"
                            } else {
                                msg.optString("error", "Config update rejected.")
                            }
                        )
                    }
                }
            }
            "timer_done" -> {
                val label = msg.optJSONObject("timer")?.optString("label").orEmpty().ifBlank { "Timer" }
                onTimerCompleteAlert(label)
            }
            "reminder_due" -> {
                val text = msg.optJSONObject("reminder")?.optString("text").orEmpty().ifBlank { "Reminder due" }
                notifications.notifyAlert("Reminder Due", text)
                addActivity("Reminder due: $text", "warn")
                _state.update { it.copy(feedbackMessage = "Reminder: $text") }
                if (_state.value.ttsEnabled && !_state.value.liveVoiceActive) {
                    speakAssistantText("Reminder: $text")
                }
            }
            "error_toast" -> {
                val err = msg.optString("message").ifBlank { "Server error." }
                addActivity(err, "err")
                _state.update { it.copy(feedbackMessage = err) }
            }
            "agent_event" -> {
                msg.optJSONObject("event")?.let(::handleAgentEvent)
            }
        }
    }

    private fun onTimerCompleteAlert(label: String) {
        notifications.notifyAlert("Timer Complete", label)
        addActivity("Timer completed: $label", "warn")
        _state.update { it.copy(feedbackMessage = "Timer complete: $label") }
        if (_state.value.ttsEnabled && !_state.value.liveVoiceActive) {
            speakAssistantText("Timer complete: $label")
        }
    }

    private fun maybeRestoreNextSavedKey(cfg: ServerConfig) {
        if (!prefs.rememberKeys || silentRestoreInFlight) return
        val saved = prefs.allSavedProviderKeys()
        for ((prov, key) in saved) {
            val sig = key.hashCode().toString()
            if (!cfg.configuredProviders.contains(prov) && failedRestoreKeys[prov] != sig) {
                silentRestoreInFlight = true
                pendingRestoreProv = prov
                pendingRestoreSig = sig
                val payload = JSONObject()
                    .put("api_key", key)
                    .put("api_key_provider", prov)
                    .put("provider", prefs.provider)
                    .put("user_name", prefs.userName)
                    .put("user_city", prefs.userCity)
                    .put("wake_word", prefs.wakeWord)
                    .put("voice_language", prefs.voiceLanguage)
                    .put("voice_preset", prefs.voicePreset)
                    .put("tts_provider", prefs.ttsBackend)
                    .put("lyria_model", prefs.lyriaModel)
                    .put("ui_mode", prefs.uiMode.wire)
                if (prefs.model.isNotBlank()) payload.put("model", prefs.model)
                client.sendConfigUpdate(payload, reqId = "restore-key-$prov")
                return
            }
        }
        val tavily = prefs.tavilyKey
        if (tavily.isNotBlank() && !cfg.configuredSearchTavily) {
            val sig = tavily.hashCode().toString()
            if (failedRestoreKeys["tavily"] != sig) {
                silentRestoreInFlight = true
                pendingRestoreTavilySig = sig
                client.sendConfigUpdate(JSONObject().put("tavily_api_key", tavily), reqId = "restore-key-tavily")
            }
        }
    }

    private fun resetActiveTurnBuffers() {
        activeTools.clear()
        activeAssistantId = null
        activeSources.clear()
        activeImages.clear()
        activeTrackCard = null
        activeLaunchAction = null
        activeToolTraces.clear()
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
                val id = evt.optString("tool_call_id").ifBlank { UUID.randomUUID().toString() }
                val tool = evt.optString("tool_call_name", "tool")
                activeTools[id] = ActiveToolBuffer(id = id, name = tool)
                _state.update { it.copy(hudPhase = HudPhase.THINKING, statusHint = "Running $tool…") }
            }
            "TOOL_CALL_DELTA" -> {
                activeTools[evt.optString("tool_call_id")]?.let { it.input += evt.optString("delta") }
            }
            "TOOL_RESULT_TEXT_DELTA" -> {
                activeTools[evt.optString("tool_call_id")]?.let { it.output += evt.optString("delta") }
            }
            "TOOL_RESULT_END" -> {
                val id = evt.optString("tool_call_id")
                val ok = evt.optString("state").equals("success", ignoreCase = true)
                val tc = activeTools.remove(id) ?: return
                activeToolTraces.add("${tc.name} · ${if (ok) "OK" else "ERR"}")
                if (ok && tc.output.isNotBlank()) handleToolOutput(tc.name, tc.output)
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
                                inputSummary = obj.opt("input")?.toString().orEmpty().take(200)
                            )
                        )
                    }
                }
                if (replyId.isNotBlank() && calls.isNotEmpty()) {
                    _state.update {
                        it.copy(
                            pendingConfirm = PendingConfirmation(replyId, calls),
                            hudPhase = HudPhase.IDLE,
                            statusHint = "Approval required — say approve or deny"
                        )
                    }
                    addActivity("Approval required: ${calls.joinToString { c -> c.name }}", "warn")
                    if (_state.value.ttsEnabled) {
                        speakAssistantText("Permission required to run ${calls.joinToString { c -> c.name }}. Say approve or deny.")
                    }
                }
            }
            "REPLY_END" -> {
                val finishedId = activeAssistantId
                val sources = activeSources.toList()
                val imagesFromTools = activeImages.toList()
                val track = activeTrackCard
                val launch = activeLaunchAction
                val traces = activeToolTraces.toList()
                var cleanDisplay = ""

                _state.update { st ->
                    val updated = st.messages.toMutableList()
                    val idx = if (finishedId != null) updated.indexOfFirst { it.id == finishedId } else -1
                    if (idx >= 0) {
                        val old = updated[idx]
                        val finalReplyRaw = old.text
                        val mdImgs = TextFormatters.extractMarkdownImages(finalReplyRaw)
                        cleanDisplay = TextFormatters.cleanAssistantDisplayText(finalReplyRaw)
                        updated[idx] = old.copy(
                            text = cleanDisplay,
                            isStreaming = false,
                            sources = sources,
                            images = (imagesFromTools + mdImgs).distinctBy { it.url }.take(6),
                            track = track,
                            launchAction = launch,
                            toolTraces = traces
                        )
                    } else if (track != null || launch != null || imagesFromTools.isNotEmpty()) {
                        updated.add(
                            ChatMessage(
                                id = "a-${UUID.randomUUID()}",
                                role = MessageRole.ASSISTANT,
                                text = "",
                                sources = sources,
                                images = imagesFromTools.take(6),
                                track = track,
                                launchAction = launch,
                                toolTraces = traces
                            )
                        )
                    }
                    val trimmed = updated.takeLast(80)
                    musicStore.saveChatHistory(trimmed)
                    st.copy(messages = trimmed, hudPhase = HudPhase.IDLE, statusHint = defaultHint(st.uiMode))
                }
                resetActiveTurnBuffers()
                if (_state.value.ttsEnabled && cleanDisplay.isNotBlank() && _state.value.pendingConfirm == null) {
                    speakAssistantText(cleanDisplay)
                }
            }
            "INTERRUPTED" -> {
                resetActiveTurnBuffers()
                _state.update { it.copy(hudPhase = HudPhase.IDLE, statusHint = "Interrupted — ready") }
                addActivity("Reply interrupted", "warn")
            }
            "ERROR" -> {
                resetActiveTurnBuffers()
                val msg = evt.optString("message", "Something went wrong.")
                addActivity("Error: $msg", "err")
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

    private fun handleToolOutput(toolName: String, rawOutput: String) {
        val parsed = runCatching { JSONObject(rawOutput) }.getOrNull() ?: return
        when (toolName) {
            "search_images" -> {
                val arr = parsed.optJSONArray("images") ?: return
                for (i in 0 until arr.length().coerceAtMost(6)) {
                    val img = arr.optJSONObject(i) ?: continue
                    val url = img.optString("url")
                    if (TextFormatters.isSafeHttpsUrl(url)) {
                        activeImages.add(
                            ImageCard(
                                title = img.optString("title", "Image").take(80),
                                url = url,
                                thumbnail = img.optString("thumbnail", url).ifBlank { url }
                            )
                        )
                    }
                }
            }
            "web_search", "get_news" -> {
                val arr = parsed.optJSONArray(if (toolName == "web_search") "results" else "headlines") ?: return
                for (i in 0 until arr.length().coerceAtMost(6)) {
                    val it = arr.optJSONObject(i) ?: continue
                    val url = it.optString("url")
                    if (TextFormatters.isSafeHttpsUrl(url)) {
                        activeSources.add(
                            SourceChip(
                                title = it.optString("title", it.optString("source", url)).take(80),
                                url = url,
                                source = it.optString("source").take(32)
                            )
                        )
                    }
                }
            }
            "play_music" -> {
                if (parsed.optString("action") != "play") return
                val src = parsed.optString("source", "youtube")
                val q = parsed.optString("query")
                if (src == "spotify") {
                    handleSpotifyPlayRequest(
                        collection = parsed.optString("collection", "track"),
                        playlistName = parsed.optString("playlist_name"),
                        query = q,
                        shuffle = parsed.optBoolean("shuffle", false)
                    )
                } else {
                    val arr = parsed.optJSONArray("tracks")
                    val items = if (arr != null) parseMediaItems(arr, "youtube") else emptyList()
                    if (items.isNotEmpty()) {
                        playVideo(items.first(), items)
                    } else {
                        val msg = "No playable YouTube tracks found for \"${q.ifBlank { "that query" }}\"."
                        _state.update { it.copy(feedbackMessage = msg) }
                        addActivity(msg, "warn")
                    }
                }
            }
            "play_video" -> {
                if (parsed.optString("action") != "play_video") return
                val arr = parsed.optJSONArray("videos")
                val items = if (arr != null) parseMediaItems(arr, "youtube") else emptyList()
                if (items.isNotEmpty()) {
                    playVideo(items.first(), items)
                } else {
                    val msg = "No embeddable YouTube video found for \"${parsed.optString("query")}\"."
                    _state.update { it.copy(feedbackMessage = msg) }
                    addActivity(msg, "warn")
                }
            }
            "control_music", "control_video" -> {
                when (parsed.optString("command").lowercase()) {
                    "minimize" -> setVideoMode(VideoMode.MINIMIZED)
                    "maximize" -> setVideoMode(VideoMode.MAXIMIZED)
                    "restore" -> setVideoMode(VideoMode.NORMAL)
                    "close", "stop" -> {
                        setVideoMode(VideoMode.CLOSED)
                        audioPlayback.pause()
                    }
                    "pause" -> audioPlayback.pause()
                    "play", "resume" -> audioPlayback.resume()
                    "next" -> if (_state.value.activeTrack != null) nextTrack() else nextVideo()
                    "previous", "prev" -> if (_state.value.activeTrack != null) prevTrack() else prevVideo()
                }
            }
            "generate_music", "edit_music" -> {
                when (parsed.optString("action")) {
                    "play_generated_music" -> {
                        val tObj = parsed.optJSONObject("track") ?: return
                        val track = StudioMusicStore.fromJson(tObj)
                        activeTrackCard = track
                        addActivity("Lyria generated: ${track.title}", "ok")
                        viewModelScope.launch {
                            val bytes = client.downloadTrackAudio(track).getOrNull()
                            val stored = musicStore.saveTrack(track, bytes)
                            refreshStudioLibrary()
                            playTrack(stored)
                        }
                    }
                    "lyria_error" -> {
                        val err = parsed.optString("error", "Lyria 4 generation failed.")
                        _state.update { it.copy(feedbackMessage = err) }
                        addActivity("Lyria error: $err", "err")
                    }
                }
            }
            "open_flow_music" -> {
                activeLaunchAction = LaunchAction(
                    label = parsed.optString("label", "Google Flow Music"),
                    url = parsed.optString("url", "https://flowmusic.google/"),
                    prompt = parsed.optString("prompt"),
                    note = parsed.optString("error")
                )
            }
            "open_kokoro" -> {
                val url = parsed.optString("url", "https://raidennyx.github.io/kokoro/")
                openKokoro(url)
            }
            "open_website" -> {
                val url = parsed.optString("url")
                if (TextFormatters.isSafeHttpsUrl(url)) {
                    activeLaunchAction = LaunchAction(
                        label = "Open ${parsed.optString("label", "Website")}",
                        url = url
                    )
                }
            }
            "open_app" -> {
                val app = parsed.optString("app", "App")
                val scheme = parsed.optString("scheme_url")
                val web = parsed.optString("web_url")
                val chosen = if (TextFormatters.isSafeLaunchUrl(scheme)) scheme else web
                if (TextFormatters.isSafeLaunchUrl(chosen)) {
                    activeLaunchAction = LaunchAction(
                        label = "Open $app",
                        url = chosen,
                        note = parsed.optString("note")
                    )
                }
            }
            "set_ui_mode" -> {
                val m = UiMode.fromWire(parsed.optString("mode"))
                toggleUiMode(
                    modeOverride = m,
                    presetOverride = parsed.optString("voice_preset"),
                    languageOverride = parsed.optString("voice_language"),
                    persistToServer = true
                )
            }
        }
    }

    private fun speakAssistantText(text: String, force: Boolean = false) {
        val st = _state.value
        if (!force && (!st.ttsEnabled || st.liveVoiceActive)) return
        val backend = st.ttsBackend.lowercase()
        if (backend == "browser") {
            voice.speak(text, st.speechRate, st.speechPitch)
            return
        }
        viewModelScope.launch {
            _state.update { it.copy(hudPhase = HudPhase.SPEAKING, statusHint = "Synthesizing voice…") }
            val audio = client.synthesizeCloudTts(
                text = text.take(800),
                language = st.voiceLanguage,
                preset = st.voicePreset,
                backend = st.ttsBackend,
                voiceId = st.cloudVoiceId
            )
            if (audio != null) {
                voice.setWakePaused(true)
                _state.update { it.copy(hudPhase = HudPhase.SPEAKING, statusHint = "Speaking (${audio.backend.ifBlank { "cloud" }})…") }
                audioPlayback.playTtsBytes(audio.bytes, audio.mediaType) {
                    voice.setWakePaused(_state.value.liveVoiceActive)
                    _state.update { cur ->
                        if (cur.hudPhase == HudPhase.SPEAKING) cur.copy(hudPhase = HudPhase.IDLE, statusHint = defaultHint(cur.uiMode))
                        else cur
                    }
                    if (_state.value.autoListen && !_state.value.liveVoiceActive && _state.value.pendingConfirm == null) {
                        toggleMic()
                    }
                }
            } else {
                voice.speak(text, st.speechRate, st.speechPitch)
            }
        }
    }

    private fun addActivity(text: String, tone: String) {
        val entry = ActivityEntry(
            id = "log-${UUID.randomUUID()}",
            text = text,
            tone = tone,
            timeLabel = TextFormatters.formatClockLabel()
        )
        _state.update { st -> st.copy(activityLog = (listOf(entry) + st.activityLog).take(80)) }
    }

    private fun parseMediaItems(arr: JSONArray, defaultSource: String): List<MediaItem> = buildList {
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            val rawId = o.optString("id")
            val rawUrl = o.optString("url")
            val id = rawId.ifBlank { TextFormatters.extractYoutubeId(rawUrl) }
            if (id.isNotBlank()) {
                add(
                    MediaItem(
                        id = id,
                        title = o.optString("title", "Media"),
                        channel = o.optString("channel"),
                        duration = o.optString("duration"),
                        url = rawUrl.ifBlank { "https://www.youtube.com/watch?v=$id" },
                        source = o.optString("source", defaultSource)
                    )
                )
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
            permissionMode = obj.optString("permission_mode", "default"),
            userName = obj.optString("user_name", "Sir"),
            userCity = obj.optString("user_city", "Bengaluru"),
            wakeWord = obj.optString("wake_word", "jarvis"),
            voiceLanguage = obj.optString("voice_language", "en-GB"),
            voicePreset = obj.optString("voice_preset", "jarvis"),
            ttsBackend = obj.optString("active_tts_backend", "auto"),
            lyriaModel = obj.optString("lyria_model", "lyria-4"),
            configuredProviders = configured,
            configuredSearchTavily = obj.optBoolean("tavily_configured", false) ||
                obj.optJSONObject("configured_search_providers")?.optBoolean("tavily", false) == true
        )
    }

    private fun parseTelemetry(obj: JSONObject?): SystemTelemetry {
        if (obj == null) return SystemTelemetry()
        val memUsed = obj.optLong("memory_used_bytes", 0L)
        val memTotal = obj.optLong("memory_total_bytes", 0L)
        return SystemTelemetry(
            hostname = obj.optString("hostname", "—"),
            os = obj.optString("os", "—"),
            cpuPercent = obj.optDouble("cpu_percent", 0.0).toFloat(),
            memoryPercent = obj.optDouble("memory_percent", 0.0).toFloat(),
            diskPercent = obj.optDouble("disk_percent", 0.0).toFloat(),
            memoryText = if (memTotal > 0) "${TextFormatters.formatBytes(memUsed)} / ${TextFormatters.formatBytes(memTotal)}" else "—",
            uptimeSeconds = obj.optLong("uptime_seconds", 0L),
            processCount = obj.optInt("process_count", 0),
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

    private fun parseTasks(arr: JSONArray?): List<TaskItem> {
        if (arr == null) return emptyList()
        return buildList {
            for (i in 0 until arr.length()) {
                val o = arr.optJSONObject(i) ?: continue
                add(
                    TaskItem(
                        id = o.optString("id"),
                        subject = o.optString("subject", "Task"),
                        description = o.optString("description"),
                        state = o.optString("state", "pending")
                    )
                )
            }
        }
    }

    override fun onCleared() {
        super.onCleared()
        firebase.release()
        liveVoice.stop(sendStop = false)
        voice.release()
        audioPlayback.release()
        client.disconnect()
    }
}
