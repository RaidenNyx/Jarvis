package com.raidennyx.jarvis.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey
import org.json.JSONArray
import org.json.JSONObject

/**
 * Android Keystore-backed encrypted local preferences for multi-provider API keys,
 * voice/UI settings, session cookie, chat history path, and offline queue.
 */
class SecurePrefs(context: Context) {

    private val prefs: SharedPreferences = createSecurePrefs(context)

    private fun createSecurePrefs(context: Context): SharedPreferences {
        return try {
            val masterKey = MasterKey.Builder(context)
                .setKeyScheme(MasterKey.KeyScheme.AES256_GCM)
                .build()
            EncryptedSharedPreferences.create(
                context,
                "jarvis_secure_prefs",
                masterKey,
                EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
                EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM
            )
        } catch (_: Throwable) {
            context.getSharedPreferences("jarvis_fallback_prefs", Context.MODE_PRIVATE)
        }
    }

    var serverUrl: String
        get() = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL)?.trim().orEmpty().ifBlank { DEFAULT_SERVER_URL }
        set(value) = prefs.edit().putString(KEY_SERVER_URL, sanitizeServerUrl(value)).apply()

    var uiMode: UiMode
        get() = UiMode.fromWire(prefs.getString(KEY_UI_MODE, UiMode.JARVIS.wire))
        set(value) = prefs.edit().putString(KEY_UI_MODE, value.wire).apply()

    var userName: String
        get() = prefs.getString(KEY_USER_NAME, "Sir")?.trim().orEmpty().ifBlank { "Sir" }
        set(value) = prefs.edit().putString(KEY_USER_NAME, value.trim().ifBlank { "Sir" }).apply()

    var userCity: String
        get() = prefs.getString(KEY_USER_CITY, "Bengaluru")?.trim().orEmpty().ifBlank { "Bengaluru" }
        set(value) = prefs.edit().putString(KEY_USER_CITY, value.trim().ifBlank { "Bengaluru" }).apply()

    var wakeWord: String
        get() = prefs.getString(KEY_WAKE_WORD, "jarvis")?.trim().orEmpty().ifBlank { "jarvis" }
        set(value) = prefs.edit().putString(KEY_WAKE_WORD, value.trim().lowercase().ifBlank { "jarvis" }).apply()

    var wakeWordEnabled: Boolean
        get() = prefs.getBoolean(KEY_WAKE_ENABLED, false)
        set(value) = prefs.edit().putBoolean(KEY_WAKE_ENABLED, value).apply()

    var bgWakeServiceEnabled: Boolean
        get() = prefs.getBoolean(KEY_BG_WAKE_ENABLED, false)
        set(value) = prefs.edit().putBoolean(KEY_BG_WAKE_ENABLED, value).apply()

    var fcmToken: String
        get() = prefs.getString(KEY_FCM_TOKEN, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_FCM_TOKEN, value.trim()).apply()

    var autoListen: Boolean
        get() = prefs.getBoolean(KEY_AUTO_LISTEN, false)
        set(value) = prefs.edit().putBoolean(KEY_AUTO_LISTEN, value).apply()

    var voiceLanguage: String
        get() = prefs.getString(KEY_VOICE_LANG, "en-GB")?.trim().orEmpty().ifBlank { "en-GB" }
        set(value) = prefs.edit().putString(KEY_VOICE_LANG, value.trim().ifBlank { "en-GB" }).apply()

    var voicePreset: String
        get() = prefs.getString(KEY_VOICE_PRESET, "jarvis")?.trim().orEmpty().ifBlank { "jarvis" }
        set(value) = prefs.edit().putString(KEY_VOICE_PRESET, value.trim().ifBlank { "jarvis" }).apply()

    var ttsBackend: String
        get() = prefs.getString(KEY_TTS_BACKEND, "auto")?.trim().orEmpty().ifBlank { "auto" }
        set(value) = prefs.edit().putString(KEY_TTS_BACKEND, value.trim().ifBlank { "auto" }).apply()

    var cloudVoiceId: String
        get() = prefs.getString(KEY_CLOUD_VOICE, "")?.trim().orEmpty()
        set(value) = prefs.edit().putString(KEY_CLOUD_VOICE, value.trim()).apply()

    var speechRate: Float
        get() = prefs.getFloat(KEY_SPEECH_RATE, 0.96f).coerceIn(0.7f, 1.4f)
        set(value) = prefs.edit().putFloat(KEY_SPEECH_RATE, value.coerceIn(0.7f, 1.4f)).apply()

    var speechPitch: Float
        get() = prefs.getFloat(KEY_SPEECH_PITCH, 0.86f).coerceIn(0.6f, 1.5f)
        set(value) = prefs.edit().putFloat(KEY_SPEECH_PITCH, value.coerceIn(0.6f, 1.5f)).apply()

    var ttsEnabled: Boolean
        get() = prefs.getBoolean(KEY_TTS_ENABLED, true)
        set(value) = prefs.edit().putBoolean(KEY_TTS_ENABLED, value).apply()

    var rememberKeys: Boolean
        get() = prefs.getBoolean(KEY_REMEMBER_KEYS, true)
        set(value) = prefs.edit().putBoolean(KEY_REMEMBER_KEYS, value).apply()

    var provider: String
        get() = prefs.getString(KEY_PROVIDER, "auto")?.trim().orEmpty().ifBlank { "auto" }
        set(value) = prefs.edit().putString(KEY_PROVIDER, value.trim().ifBlank { "auto" }).apply()

    var model: String
        get() = prefs.getString(KEY_MODEL, "")?.trim().orEmpty()
        set(value) = prefs.edit().putString(KEY_MODEL, value.trim()).apply()

    var permissionMode: String
        get() = prefs.getString(KEY_PERM_MODE, "default")?.trim().orEmpty().ifBlank { "default" }
        set(value) = prefs.edit().putString(KEY_PERM_MODE, value.trim().ifBlank { "default" }).apply()

    var lyriaModel: String
        get() = prefs.getString(KEY_LYRIA_MODEL, "lyria-4")?.trim().orEmpty().ifBlank { "lyria-4" }
        set(value) = prefs.edit().putString(KEY_LYRIA_MODEL, value.trim().ifBlank { "lyria-4" }).apply()

    var defaultMusicSource: String
        get() = prefs.getString(KEY_MUSIC_SOURCE, "youtube")?.trim().orEmpty().ifBlank { "youtube" }
        set(value) = prefs.edit().putString(KEY_MUSIC_SOURCE, if (value == "spotify") "spotify" else "youtube").apply()

    var sessionCookie: String
        get() = prefs.getString(KEY_SESSION_COOKIE, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SESSION_COOKIE, value.trim()).apply()

    var spotifyClientId: String
        get() = prefs.getString(KEY_SP_CLIENT_ID, "").orEmpty().trim()
        set(value) = prefs.edit().putString(KEY_SP_CLIENT_ID, value.trim()).apply()

    var spotifyAccessToken: String
        get() = prefs.getString(KEY_SP_ACCESS, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SP_ACCESS, value.trim()).apply()

    var spotifyRefreshToken: String
        get() = prefs.getString(KEY_SP_REFRESH, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SP_REFRESH, value.trim()).apply()

    var spotifyExpiresAtMs: Long
        get() = prefs.getLong(KEY_SP_EXPIRES, 0L)
        set(value) = prefs.edit().putLong(KEY_SP_EXPIRES, value).apply()

    var spotifyUser: String
        get() = prefs.getString(KEY_SP_USER, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SP_USER, value.trim()).apply()

    var spotifyScopes: String
        get() = prefs.getString(KEY_SP_SCOPES, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SP_SCOPES, value.trim()).apply()

    var spotifyPkceVerifier: String
        get() = prefs.getString(KEY_SP_VERIFIER, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SP_VERIFIER, value).apply()

    var spotifyPkceState: String
        get() = prefs.getString(KEY_SP_STATE, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SP_STATE, value).apply()

    fun hasSpotifyAuth(): Boolean = spotifyAccessToken.isNotBlank() || spotifyRefreshToken.isNotBlank()

    fun hasSpotifyLibraryScopes(): Boolean {
        val raw = spotifyScopes.trim()
        if (raw.isEmpty()) return false
        val set = raw.split(Regex("\\s+")).toSet()
        return set.contains("user-library-read") && set.contains("playlist-read-private")
    }

    fun clearSpotifyPkce() {
        prefs.edit().remove(KEY_SP_VERIFIER).remove(KEY_SP_STATE).apply()
    }

    fun clearSpotifyAuth() {
        prefs.edit()
            .remove(KEY_SP_ACCESS)
            .remove(KEY_SP_REFRESH)
            .remove(KEY_SP_EXPIRES)
            .remove(KEY_SP_USER)
            .remove(KEY_SP_SCOPES)
            .remove(KEY_SP_VERIFIER)
            .remove(KEY_SP_STATE)
            .apply()
    }

    fun getProviderKey(provider: String): String {
        val norm = provider.trim().lowercase()
        val modern = prefs.getString("key_$norm", "").orEmpty()
        if (modern.isNotBlank()) return modern
        // Migrate legacy Phase 1 single-key entry cleanly
        val legacyProv = prefs.getString(KEY_LEGACY_API_KEY_PROVIDER, "").orEmpty()
        if (legacyProv.equals(norm, ignoreCase = true)) {
            return prefs.getString(KEY_LEGACY_API_KEY, "").orEmpty()
        }
        return ""
    }

    fun setProviderKey(provider: String, value: String) {
        val norm = provider.trim().lowercase()
        val clean = value.trim()
        val editor = prefs.edit()
        if (clean.isBlank()) editor.remove("key_$norm") else editor.putString("key_$norm", clean)
        editor.apply()
    }

    fun allSavedProviderKeys(): Map<String, String> {
        val out = linkedMapOf<String, String>()
        for (p in JarvisCatalogs.LLM_PROVIDERS) {
            val k = getProviderKey(p)
            if (k.isNotBlank()) out[p] = k
        }
        return out
    }

    var tavilyKey: String
        get() = prefs.getString(KEY_TAVILY, "").orEmpty()
        set(value) {
            val clean = value.trim()
            val editor = prefs.edit()
            if (clean.isBlank()) editor.remove(KEY_TAVILY) else editor.putString(KEY_TAVILY, clean)
            editor.apply()
        }

    fun clearAllKeys() {
        val editor = prefs.edit()
            .remove(KEY_TAVILY)
            .remove(KEY_LEGACY_API_KEY)
            .remove(KEY_LEGACY_API_KEY_PROVIDER)
        for (p in JarvisCatalogs.LLM_PROVIDERS) {
            editor.remove("key_$p")
        }
        editor.apply()
    }

    fun loadOfflineQueue(): List<String> {
        val raw = prefs.getString(KEY_OFFLINE_QUEUE, "[]").orEmpty()
        return runCatching {
            val arr = JSONArray(raw)
            buildList {
                for (i in 0 until arr.length()) {
                    val s = arr.optString(i).trim()
                    if (s.isNotBlank()) add(s)
                }
            }
        }.getOrDefault(emptyList())
    }

    fun saveOfflineQueue(items: List<String>) {
        val arr = JSONArray()
        items.takeLast(20).forEach { arr.put(it) }
        prefs.edit().putString(KEY_OFFLINE_QUEUE, arr.toString()).apply()
    }

    fun exportNonSecretSettingsJson(): String = JSONObject()
        .put("ui_mode", uiMode.wire)
        .put("user_name", userName)
        .put("user_city", userCity)
        .put("wake_word", wakeWord)
        .put("voice_language", voiceLanguage)
        .put("voice_preset", voicePreset)
        .put("tts_provider", ttsBackend)
        .put("cloud_tts_voice", cloudVoiceId)
        .put("speech_rate", speechRate.toDouble())
        .put("speech_pitch", speechPitch.toDouble())
        .put("lyria_model", lyriaModel)
        .put("music_source", defaultMusicSource)
        .put("provider", provider)
        .put("model", model)
        .put("permission_mode", permissionMode)
        .toString(2)

    fun importNonSecretSettingsJson(raw: String): Boolean = runCatching {
        val o = JSONObject(raw)
        if (o.has("ui_mode")) uiMode = UiMode.fromWire(o.optString("ui_mode"))
        if (o.has("user_name")) userName = o.optString("user_name")
        if (o.has("user_city")) userCity = o.optString("user_city")
        if (o.has("wake_word")) wakeWord = o.optString("wake_word")
        if (o.has("voice_language")) voiceLanguage = o.optString("voice_language")
        if (o.has("voice_preset")) voicePreset = o.optString("voice_preset")
        if (o.has("tts_provider")) ttsBackend = o.optString("tts_provider")
        if (o.has("cloud_tts_voice")) cloudVoiceId = o.optString("cloud_tts_voice")
        if (o.has("speech_rate")) speechRate = o.optDouble("speech_rate", 0.96).toFloat()
        if (o.has("speech_pitch")) speechPitch = o.optDouble("speech_pitch", 0.86).toFloat()
        if (o.has("lyria_model")) lyriaModel = o.optString("lyria_model")
        if (o.has("music_source")) defaultMusicSource = o.optString("music_source")
        if (o.has("provider")) provider = o.optString("provider")
        if (o.has("model")) model = o.optString("model")
        if (o.has("permission_mode")) permissionMode = o.optString("permission_mode")
        true
    }.getOrDefault(false)

    companion object {
        const val DEFAULT_SERVER_URL = "https://jarvis-hud.cloud.run"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_UI_MODE = "ui_mode"
        private const val KEY_USER_NAME = "user_name"
        private const val KEY_USER_CITY = "user_city"
        private const val KEY_WAKE_WORD = "wake_word"
        private const val KEY_WAKE_ENABLED = "wake_enabled"
        private const val KEY_BG_WAKE_ENABLED = "bg_wake_enabled"
        private const val KEY_FCM_TOKEN = "fcm_token"
        private const val KEY_AUTO_LISTEN = "auto_listen"
        private const val KEY_VOICE_LANG = "voice_language"
        private const val KEY_VOICE_PRESET = "voice_preset"
        private const val KEY_TTS_BACKEND = "tts_backend"
        private const val KEY_CLOUD_VOICE = "cloud_voice"
        private const val KEY_SPEECH_RATE = "speech_rate"
        private const val KEY_SPEECH_PITCH = "speech_pitch"
        private const val KEY_TTS_ENABLED = "tts_enabled"
        private const val KEY_REMEMBER_KEYS = "remember_keys"
        private const val KEY_PROVIDER = "provider"
        private const val KEY_MODEL = "model"
        private const val KEY_PERM_MODE = "permission_mode"
        private const val KEY_LYRIA_MODEL = "lyria_model"
        private const val KEY_MUSIC_SOURCE = "music_source"
        private const val KEY_TAVILY = "tavily_api_key"
        private const val KEY_LEGACY_API_KEY_PROVIDER = "api_key_provider"
        private const val KEY_LEGACY_API_KEY = "api_key"
        private const val KEY_SESSION_COOKIE = "jarvis_sid"
        private const val KEY_OFFLINE_QUEUE = "offline_queue"
        private const val KEY_SP_CLIENT_ID = "spotify_client_id"
        private const val KEY_SP_ACCESS = "spotify_access_token"
        private const val KEY_SP_REFRESH = "spotify_refresh_token"
        private const val KEY_SP_EXPIRES = "spotify_expires_at_ms"
        private const val KEY_SP_USER = "spotify_user_label"
        private const val KEY_SP_SCOPES = "spotify_scopes"
        private const val KEY_SP_VERIFIER = "spotify_pkce_verifier"
        private const val KEY_SP_STATE = "spotify_pkce_state"

        fun sanitizeServerUrl(raw: String): String {
            val cleaned = raw.trim().trimEnd('/')
            return if (cleaned.startsWith("https://", ignoreCase = true)) cleaned else DEFAULT_SERVER_URL
        }
    }
}
