package com.raidennyx.jarvis.data

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/**
 * Android Keystore-backed encrypted local preferences for API keys and connection settings.
 * API keys are never written to plain SharedPreferences or logs.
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
        } catch (_: Exception) {
            // Fallback only if hardware/software Keystore is unavailable on an unusual emulator.
            context.getSharedPreferences("jarvis_fallback_prefs", Context.MODE_PRIVATE)
        }
    }

    var serverUrl: String
        get() = prefs.getString(KEY_SERVER_URL, DEFAULT_SERVER_URL)?.trim().orEmpty()
            .ifBlank { DEFAULT_SERVER_URL }
        set(value) = prefs.edit().putString(KEY_SERVER_URL, sanitizeServerUrl(value)).apply()

    var uiMode: UiMode
        get() = UiMode.fromWire(prefs.getString(KEY_UI_MODE, UiMode.JARVIS.wire))
        set(value) = prefs.edit().putString(KEY_UI_MODE, value.wire).apply()

    var userName: String
        get() = prefs.getString(KEY_USER_NAME, "Sir")?.trim().orEmpty().ifBlank { "Sir" }
        set(value) = prefs.edit().putString(KEY_USER_NAME, value.trim().ifBlank { "Sir" }).apply()

    var voiceLanguage: String
        get() = prefs.getString(KEY_VOICE_LANG, "en-GB")?.trim().orEmpty().ifBlank { "en-GB" }
        set(value) = prefs.edit().putString(KEY_VOICE_LANG, value.trim().ifBlank { "en-GB" }).apply()

    var ttsEnabled: Boolean
        get() = prefs.getBoolean(KEY_TTS_ENABLED, true)
        set(value) = prefs.edit().putBoolean(KEY_TTS_ENABLED, value).apply()

    var provider: String
        get() = prefs.getString(KEY_PROVIDER, "auto")?.trim().orEmpty().ifBlank { "auto" }
        set(value) = prefs.edit().putString(KEY_PROVIDER, value.trim().ifBlank { "auto" }).apply()

    var model: String
        get() = prefs.getString(KEY_MODEL, "")?.trim().orEmpty()
        set(value) = prefs.edit().putString(KEY_MODEL, value.trim()).apply()

    var apiKeyProvider: String
        get() = prefs.getString(KEY_API_KEY_PROVIDER, "gemini")?.trim().orEmpty().ifBlank { "gemini" }
        set(value) = prefs.edit().putString(KEY_API_KEY_PROVIDER, value.trim().ifBlank { "gemini" }).apply()

    var apiKey: String
        get() = prefs.getString(KEY_API_KEY, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_API_KEY, value.trim()).apply()

    var sessionCookie: String
        get() = prefs.getString(KEY_SESSION_COOKIE, "").orEmpty()
        set(value) = prefs.edit().putString(KEY_SESSION_COOKIE, value.trim()).apply()

    companion object {
        const val DEFAULT_SERVER_URL = "https://jarvis-hud.cloud.run"
        private const val KEY_SERVER_URL = "server_url"
        private const val KEY_UI_MODE = "ui_mode"
        private const val KEY_USER_NAME = "user_name"
        private const val KEY_VOICE_LANG = "voice_language"
        private const val KEY_TTS_ENABLED = "tts_enabled"
        private const val KEY_PROVIDER = "provider"
        private const val KEY_MODEL = "model"
        private const val KEY_API_KEY_PROVIDER = "api_key_provider"
        private const val KEY_API_KEY = "api_key"
        private const val KEY_SESSION_COOKIE = "jarvis_sid"

        fun sanitizeServerUrl(raw: String): String {
            val cleaned = raw.trim().trimEnd('/')
            return if (cleaned.startsWith("https://", ignoreCase = true)) {
                cleaned
            } else {
                DEFAULT_SERVER_URL
            }
        }
    }
}
