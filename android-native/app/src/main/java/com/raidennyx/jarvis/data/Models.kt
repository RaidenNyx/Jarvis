package com.raidennyx.jarvis.data

enum class UiMode(val wire: String, val label: String) {
    JARVIS("jarvis", "Classic"),
    ANIME("anime", "Anime");

    companion object {
        fun fromWire(value: String?): UiMode =
            if (value.equals("anime", ignoreCase = true)) ANIME else JARVIS
    }
}

enum class NavTab(val label: String) {
    HUD("HUD"),
    SYSTEMS("Systems"),
    ARCHIVE("Archive"),
    SETTINGS("Settings")
}

enum class HudPhase {
    IDLE,
    LISTENING,
    THINKING,
    SPEAKING,
    ERROR
}

enum class MessageRole {
    USER,
    ASSISTANT
}

data class ChatMessage(
    val id: String,
    val role: MessageRole,
    val text: String,
    val source: String = "text",
    val isStreaming: Boolean = false
)

data class PendingToolCall(
    val id: String,
    val name: String,
    val inputSummary: String
)

data class PendingConfirmation(
    val replyId: String,
    val toolCalls: List<PendingToolCall>
)

data class TimerItem(
    val id: String,
    val label: String,
    val durationSeconds: Int,
    val endsAtMs: Long
)

data class ReminderItem(
    val id: String,
    val text: String,
    val dueAt: String,
    val completed: Boolean
)

data class NoteItem(
    val id: String,
    val title: String,
    val content: String
)

data class MemoryItem(
    val id: String,
    val fact: String,
    val category: String
)

data class SystemTelemetry(
    val hostname: String = "—",
    val os: String = "—",
    val cpuPercent: Float = 0f,
    val memoryPercent: Float = 0f,
    val diskPercent: Float = 0f,
    val uptimeSeconds: Long = 0L,
    val runtime: String = "cloud"
)

data class ServerConfig(
    val mode: String = "local",
    val activeProvider: String = "",
    val activeModel: String = "",
    val userName: String = "Sir",
    val voiceLanguage: String = "en-GB",
    val ttsBackend: String = "auto",
    val configuredProviders: Set<String> = emptySet()
)

data class JarvisUiState(
    val serverUrl: String = "https://jarvis-hud.cloud.run",
    val connected: Boolean = false,
    val connectionLabel: String = "Connecting…",
    val uiMode: UiMode = UiMode.JARVIS,
    val activeTab: NavTab = NavTab.HUD,
    val hudPhase: HudPhase = HudPhase.IDLE,
    val statusHint: String = "Tap the orb to speak or type below",
    val interimTranscript: String = "",
    val messages: List<ChatMessage> = emptyList(),
    val pendingConfirm: PendingConfirmation? = null,
    val telemetry: SystemTelemetry = SystemTelemetry(),
    val timers: List<TimerItem> = emptyList(),
    val reminders: List<ReminderItem> = emptyList(),
    val notes: List<NoteItem> = emptyList(),
    val memories: List<MemoryItem> = emptyList(),
    val serverConfig: ServerConfig = ServerConfig(),
    val providerChoice: String = "auto",
    val modelChoice: String = "",
    val userNameInput: String = "Sir",
    val voiceLanguage: String = "en-GB",
    val ttsEnabled: Boolean = true,
    val hasSavedApiKey: Boolean = false,
    val savedKeyProvider: String = "gemini",
    val feedbackMessage: String? = null,
    val nowMs: Long = System.currentTimeMillis()
)
