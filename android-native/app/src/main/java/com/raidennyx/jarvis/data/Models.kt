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
    STUDIO("Studio"),
    SYSTEMS("Systems"),
    ARCHIVE("Archive"),
    SETTINGS("Settings")
}

enum class ArchiveSection(val label: String) {
    NOTES("Notes"),
    MEMORY("Memory"),
    TASKS("Tasks"),
    LOG("Log")
}

enum class HudPhase {
    IDLE,
    LISTENING,
    THINKING,
    SPEAKING,
    LIVE,
    ERROR
}

enum class MessageRole {
    USER,
    ASSISTANT
}

data class SourceChip(
    val title: String,
    val url: String,
    val source: String = ""
)

data class ImageCard(
    val title: String,
    val url: String,
    val thumbnail: String = ""
)

data class LaunchAction(
    val label: String,
    val url: String,
    val prompt: String = "",
    val note: String = "",
    val connectSpotify: Boolean = false,
    val youtubeFallbackQuery: String = ""
)

data class StudioTrack(
    val id: String,
    val title: String,
    val prompt: String,
    val model: String = "lyria-4",
    val ext: String = "mp3",
    val mimeType: String = "audio/mpeg",
    val size: Long = 0L,
    val lyrics: String = "",
    val interactionId: String = "",
    val parentTrackId: String = "",
    val canEdit: Boolean = false,
    val streamUrl: String = "",
    val downloadUrl: String = "",
    val createdAtSec: Long = System.currentTimeMillis() / 1000L,
    val localPath: String = "",
    val localOnly: Boolean = false
)

data class MediaItem(
    val id: String,
    val title: String,
    val channel: String = "",
    val duration: String = "",
    val url: String = "",
    val source: String = "youtube", // youtube | spotify
    val playlistId: String = ""
)

enum class VideoMode {
    CLOSED,
    NORMAL,
    MINIMIZED,
    MAXIMIZED
}

data class AttachmentChip(
    val id: String,
    val name: String,
    val kind: String,
    val sizeBytes: Long,
    val summary: String = "",
    val uploading: Boolean = false
)

data class ChatMessage(
    val id: String,
    val role: MessageRole,
    val text: String,
    val source: String = "text",
    val isStreaming: Boolean = false,
    val sources: List<SourceChip> = emptyList(),
    val images: List<ImageCard> = emptyList(),
    val track: StudioTrack? = null,
    val launchAction: LaunchAction? = null,
    val attachmentNames: List<String> = emptyList(),
    val toolTraces: List<String> = emptyList()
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

data class TaskItem(
    val id: String,
    val subject: String,
    val description: String = "",
    val state: String = "pending"
)

data class ActivityEntry(
    val id: String,
    val text: String,
    val tone: String = "info", // info | ok | warn | err
    val timeLabel: String = ""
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
    val memoryText: String = "—",
    val uptimeSeconds: Long = 0L,
    val processCount: Int = 0,
    val runtime: String = "cloud"
)

data class ServerConfig(
    val mode: String = "local",
    val activeProvider: String = "",
    val activeModel: String = "",
    val permissionMode: String = "default",
    val userName: String = "Sir",
    val userCity: String = "Bengaluru",
    val wakeWord: String = "jarvis",
    val voiceLanguage: String = "en-GB",
    val voicePreset: String = "jarvis",
    val ttsBackend: String = "auto",
    val lyriaModel: String = "lyria-4",
    val configuredProviders: Set<String> = emptySet(),
    val configuredSearchTavily: Boolean = false
)

data class CompanionState(
    val connected: Boolean = false,
    val hostname: String = "",
    val os: String = "",
    val pairingToken: String = "",
    val pairingCommand: String = ""
)

data class JarvisUiState(
    val serverUrl: String = "https://jarvis-hud.cloud.run",
    val connected: Boolean = false,
    val connectionLabel: String = "Connecting…",
    val uiMode: UiMode = UiMode.JARVIS,
    val activeTab: NavTab = NavTab.HUD,
    val archiveSection: ArchiveSection = ArchiveSection.NOTES,
    val hudPhase: HudPhase = HudPhase.IDLE,
    val statusHint: String = "Tap the orb to speak or type below",
    val interimTranscript: String = "",
    val liveVoiceActive: Boolean = false,
    val wakeWordEnabled: Boolean = false,
    val autoListen: Boolean = false,
    val messages: List<ChatMessage> = emptyList(),
    val pendingAttachments: List<AttachmentChip> = emptyList(),
    val pendingConfirm: PendingConfirmation? = null,
    val telemetry: SystemTelemetry = SystemTelemetry(),
    val timers: List<TimerItem> = emptyList(),
    val reminders: List<ReminderItem> = emptyList(),
    val notes: List<NoteItem> = emptyList(),
    val memories: List<MemoryItem> = emptyList(),
    val tasks: List<TaskItem> = emptyList(),
    val activityLog: List<ActivityEntry> = emptyList(),
    val studioTracks: List<StudioTrack> = emptyList(),
    val studioEditTrack: StudioTrack? = null,
    val studioGenerating: Boolean = false,
    val studioStatus: String = "",
    val studioStatusIsError: Boolean = false,
    val activeTrack: StudioTrack? = null,
    val trackPlaying: Boolean = false,
    val trackPosMs: Long = 0L,
    val trackDurMs: Long = 0L,
    val lyricsVisible: Boolean = false,
    val activeVideo: MediaItem? = null,
    val videoQueue: List<MediaItem> = emptyList(),
    val videoMode: VideoMode = VideoMode.CLOSED,
    val kokoroOpen: Boolean = false,
    val kokoroUrl: String = "https://kokoro20.netlify.app/",
    val serverConfig: ServerConfig = ServerConfig(),
    val providerChoice: String = "auto",
    val modelChoice: String = "",
    val permissionMode: String = "default",
    val userNameInput: String = "Sir",
    val userCityInput: String = "Bengaluru",
    val wakeWordInput: String = "jarvis",
    val voiceLanguage: String = "en-GB",
    val voicePreset: String = "jarvis",
    val ttsBackend: String = "auto",
    val cloudVoiceId: String = "",
    val speechRate: Float = 0.96f,
    val speechPitch: Float = 0.86f,
    val ttsEnabled: Boolean = true,
    val rememberKeys: Boolean = true,
    val lyriaModel: String = "lyria-4",
    val defaultMusicSource: String = "youtube",
    val spotifyClientId: String = "",
    val spotifyConnected: Boolean = false,
    val spotifyUserLabel: String = "",
    val spotifyHasLibraryScopes: Boolean = false,
    val savedProviders: Set<String> = emptySet(),
    val hasTavilyKey: Boolean = false,
    val companion: CompanionState = CompanionState(),
    val bgWakeServiceEnabled: Boolean = false,
    val firebaseConfigured: Boolean = false,
    val firebaseUserEmail: String = "",
    val firebaseUserName: String = "",
    val fcmTokenPresent: Boolean = false,
    val pushStatus: String = "Local timer & reminder notifications enabled",
    val offlineQueueCount: Int = 0,
    val feedbackMessage: String? = null,
    val nowMs: Long = System.currentTimeMillis()
)

object JarvisCatalogs {
    val LLM_PROVIDERS = listOf("gemini", "openai", "anthropic", "deepseek", "dashscope")
    val PERMISSION_MODES = listOf("default", "accept_edits", "explore", "bypass")
    val TTS_BACKENDS = listOf(
        "auto" to "Auto",
        "edge" to "Edge Neural (Free)",
        "gemini" to "Gemini TTS",
        "openai" to "OpenAI TTS",
        "dashscope" to "DashScope Qwen",
        "browser" to "Device TTS"
    )
    val LANGUAGES = listOf(
        "auto" to "Auto",
        "en-GB" to "English (UK)",
        "en-US" to "English (US)",
        "en-IN" to "English (IN)",
        "ja-JP" to "Japanese (日本語)",
        "hi-IN" to "Hindi (हिन्दी)",
        "es-ES" to "Spanish",
        "fr-FR" to "French",
        "de-DE" to "German",
        "ko-KR" to "Korean",
        "zh-CN" to "Chinese",
        "pt-BR" to "Portuguese",
        "it-IT" to "Italian",
        "ar-SA" to "Arabic",
        "ru-RU" to "Russian",
        "ta-IN" to "Tamil",
        "bn-IN" to "Bengali",
        "id-ID" to "Indonesian"
    )
    val VOICE_PRESETS = listOf(
        "jarvis" to "J.A.R.V.I.S. (UK)",
        "anime_bright" to "Anime Heroine",
        "anime_soft" to "Anime Sweet",
        "anime_tsundere" to "Anime Tsundere",
        "anime_senpai" to "Anime Senpai",
        "anime_shonen" to "Shonen Hero",
        "anime_cool" to "Cool Strategist",
        "warm" to "Warm Neutral"
    )
    val LYRIA_MODELS = listOf(
        "lyria-4" to "Lyria 4 · Full (48kHz, edits)",
        "lyria-3.5" to "Lyria 3.5 · Full (~3m)",
        "lyria-3-clip-preview" to "Lyria 3 Clip · 30s loop"
    )
    val QUICK_PROMPTS = listOf(
        "Morning briefing",
        "Open Kokoro",
        "Trending on Kokoro",
        "System diagnostics",
        "Weather today",
        "Make a chill lo-fi beat",
        "Play anime piano"
    )
    val JP_WAKE_ALIASES = listOf(
        "ジャービス", "ジャーヴィス", "ジャビス", "ジャヴィス",
        "じゃーびす", "じゃびす", "チャービス", "ジェービス",
        "ジャーブス", "シャービス"
    )
}
