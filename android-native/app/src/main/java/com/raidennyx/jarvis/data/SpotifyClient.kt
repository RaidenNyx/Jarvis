package com.raidennyx.jarvis.data

import android.net.Uri
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import okhttp3.FormBody
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.concurrent.TimeUnit

data class SpotifyFetchResult(
    val tracks: List<MediaItem> = emptyList(),
    val playlistId: String = "",
    val label: String = "",
    val error: String = "" // "" | "auth" | "scope" | "not_found" | "http"
)

/**
 * Native Spotify OAuth PKCE (S256) + Web API client mirroring jarvis/web/music-player.js.
 * Uses Android Keystore-backed SecurePrefs and never sends Jarvis session cookies to Spotify.
 */
class SpotifyClient(private val prefs: SecurePrefs) {

    private val http: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(20, TimeUnit.SECONDS)
        .build()

    private val refreshMutex = Mutex()
    private val rng = SecureRandom()

    fun isConnected(): Boolean = prefs.hasSpotifyAuth()

    fun hasLibraryScopes(): Boolean = prefs.hasSpotifyLibraryScopes()

    fun clientId(): String = prefs.spotifyClientId

    fun userLabel(): String = prefs.spotifyUser

    fun disconnect() {
        prefs.clearSpotifyAuth()
    }

    fun buildAuthorizeUrl(clientIdOverride: String = ""): Result<String> = runCatching {
        val cid = clientIdOverride.trim().ifBlank { prefs.spotifyClientId }
        if (cid.isBlank()) error("Enter your Spotify App Client ID first in Settings.")
        prefs.spotifyClientId = cid

        val verifierBytes = ByteArray(48).also { rng.nextBytes(it) }
        val verifier = b64Url(verifierBytes)
        val challengeHash = MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII))
        val challenge = b64Url(challengeHash)
        val stateBytes = ByteArray(12).also { rng.nextBytes(it) }
        val state = b64Url(stateBytes)

        prefs.spotifyPkceVerifier = verifier
        prefs.spotifyPkceState = state

        val params = listOf(
            "response_type" to "code",
            "client_id" to cid,
            "scope" to SPOTIFY_SCOPES,
            "redirect_uri" to REDIRECT_URI,
            "state" to state,
            "code_challenge_method" to "S256",
            "code_challenge" to challenge
        ).joinToString("&") { (k, v) -> "$k=${enc(v)}" }
        "https://accounts.spotify.com/authorize?$params"
    }

    suspend fun handleCallback(uri: Uri): Result<String> = withContext(Dispatchers.IO) {
        runCatching {
            val code = uri.getQueryParameter("code").orEmpty()
            val returnedState = uri.getQueryParameter("state").orEmpty()
            val err = uri.getQueryParameter("error").orEmpty()
            val savedState = prefs.spotifyPkceState

            if (savedState.isBlank() || returnedState != savedState) {
                prefs.clearSpotifyPkce()
                error("Spotify sign-in state mismatch. Please try connecting again.")
            }
            if (err.isNotBlank()) {
                prefs.clearSpotifyPkce()
                error("Spotify authorization declined ($err).")
            }
            val verifier = prefs.spotifyPkceVerifier
            val cid = prefs.spotifyClientId
            if (code.isBlank() || verifier.isBlank() || cid.isBlank()) {
                prefs.clearSpotifyPkce()
                error("Incomplete Spotify callback. Please retry.")
            }

            val body = FormBody.Builder()
                .add("grant_type", "authorization_code")
                .add("code", code)
                .add("redirect_uri", REDIRECT_URI)
                .add("client_id", cid)
                .add("code_verifier", verifier)
                .build()
            val req = Request.Builder()
                .url("https://accounts.spotify.com/api/token")
                .post(body)
                .build()
            http.newCall(req).execute().use { resp ->
                val raw = resp.body?.string().orEmpty()
                val json = runCatching { JSONObject(raw) }.getOrNull() ?: JSONObject()
                if (!resp.isSuccessful || json.optString("access_token").isBlank()) {
                    prefs.clearSpotifyPkce()
                    val detail = json.optString("error_description")
                        .ifBlank { json.optString("error") }
                        .ifBlank { "HTTP ${resp.code}" }
                    error("Spotify token exchange failed: $detail")
                }
                prefs.spotifyAccessToken = json.optString("access_token")
                val refresh = json.optString("refresh_token")
                if (refresh.isNotBlank()) prefs.spotifyRefreshToken = refresh
                prefs.spotifyScopes = json.optString("scope")
                val expiresInSec = json.optLong("expires_in", 3600L)
                prefs.spotifyExpiresAtMs = System.currentTimeMillis() + expiresInSec * 1000L - 30_000L
                prefs.clearSpotifyPkce()
            }
            val profileLabel = fetchProfile()
            if (prefs.spotifyScopes.isNotBlank() && !prefs.hasSpotifyLibraryScopes()) {
                "Spotify connected ($profileLabel), but Liked Songs/playlist scopes are missing — reconnect to grant them."
            } else {
                "Spotify connected as $profileLabel."
            }
        }
    }

    suspend fun searchTracks(query: String, limit: Int = 10): SpotifyFetchResult = withContext(Dispatchers.IO) {
        val token = getValidToken() ?: return@withContext SpotifyFetchResult(error = "auth")
        val url = "https://api.spotify.com/v1/search?type=track&limit=${limit.coerceIn(1, 20)}&q=${enc(query)}"
        val req = Request.Builder().url(url).header("Authorization", "Bearer $token").build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                when (resp.code) {
                    401 -> return@withContext SpotifyFetchResult(error = "auth")
                    403 -> return@withContext SpotifyFetchResult(error = "scope")
                }
                if (!resp.isSuccessful) return@withContext SpotifyFetchResult(error = "http")
                val json = JSONObject(resp.body?.string().orEmpty())
                val arr = json.optJSONObject("tracks")?.optJSONArray("items")
                val tracks = buildList {
                    if (arr != null) {
                        for (i in 0 until arr.length()) {
                            mapTrack(arr.optJSONObject(i))?.let(::add)
                        }
                    }
                }
                SpotifyFetchResult(tracks = tracks, label = query)
            }
        }.getOrElse { SpotifyFetchResult(error = "http") }
    }

    suspend fun fetchLikedSongs(limit: Int = 50): SpotifyFetchResult = withContext(Dispatchers.IO) {
        val token = getValidToken() ?: return@withContext SpotifyFetchResult(error = "auth")
        val url = "https://api.spotify.com/v1/me/tracks?limit=${limit.coerceIn(1, 50)}"
        val req = Request.Builder().url(url).header("Authorization", "Bearer $token").build()
        runCatching {
            http.newCall(req).execute().use { resp ->
                when (resp.code) {
                    401 -> return@withContext SpotifyFetchResult(error = "auth")
                    403 -> return@withContext SpotifyFetchResult(error = "scope")
                }
                if (!resp.isSuccessful) return@withContext SpotifyFetchResult(error = "http")
                val json = JSONObject(resp.body?.string().orEmpty())
                val arr = json.optJSONArray("items")
                val tracks = buildList {
                    if (arr != null) {
                        for (i in 0 until arr.length()) {
                            val entry = arr.optJSONObject(i) ?: continue
                            val trackObj = entry.optJSONObject("track") ?: entry.optJSONObject("item")
                            mapTrack(trackObj)?.let(::add)
                        }
                    }
                }
                SpotifyFetchResult(tracks = tracks, label = "Liked Songs")
            }
        }.getOrElse { SpotifyFetchResult(error = "http") }
    }

    suspend fun fetchPlaylistTracks(name: String): SpotifyFetchResult = withContext(Dispatchers.IO) {
        val token = getValidToken() ?: return@withContext SpotifyFetchResult(error = "auth")
        val listReq = Request.Builder()
            .url("https://api.spotify.com/v1/me/playlists?limit=50")
            .header("Authorization", "Bearer $token")
            .build()
        val match = runCatching {
            http.newCall(listReq).execute().use { resp ->
                when (resp.code) {
                    401 -> return@withContext SpotifyFetchResult(error = "auth")
                    403 -> return@withContext SpotifyFetchResult(error = "scope")
                }
                if (!resp.isSuccessful) return@withContext SpotifyFetchResult(error = "http")
                val items = JSONObject(resp.body?.string().orEmpty()).optJSONArray("items")
                val targetLow = name.trim().lowercase()
                var exact: JSONObject? = null
                var partial: JSONObject? = null
                if (items != null) {
                    for (i in 0 until items.length()) {
                        val p = items.optJSONObject(i) ?: continue
                        val pName = p.optString("name").trim().lowercase()
                        if (pName == targetLow) {
                            exact = p
                            break
                        } else if (partial == null && targetLow.isNotBlank() && pName.contains(targetLow)) {
                            partial = p
                        }
                    }
                }
                exact ?: partial
            }
        }.getOrElse { return@withContext SpotifyFetchResult(error = "http") }

        val plId = match?.optString("id").orEmpty()
        if (plId.isBlank()) {
            return@withContext SpotifyFetchResult(error = "not_found", label = name)
        }
        val plLabel = match?.optString("name").orEmpty().ifBlank { name }

        // Spotify Feb 2026 Web API replaced /playlists/{id}/tracks with /playlists/{id}/items (returning `item` or `track`)
        val itemsResult = fetchPlaylistItemsEndpoint(
            "https://api.spotify.com/v1/playlists/${enc(plId)}/items?limit=50",
            token,
            plId,
            plLabel
        )
        if (itemsResult.error == "not_found") {
            return@withContext fetchPlaylistItemsEndpoint(
                "https://api.spotify.com/v1/playlists/${enc(plId)}/tracks?limit=50",
                token,
                plId,
                plLabel
            )
        }
        itemsResult
    }

    private fun fetchPlaylistItemsEndpoint(
        url: String,
        token: String,
        plId: String,
        plLabel: String
    ): SpotifyFetchResult = runCatching {
        val req = Request.Builder().url(url).header("Authorization", "Bearer $token").build()
        http.newCall(req).execute().use { resp ->
            when (resp.code) {
                401 -> return SpotifyFetchResult(error = "auth")
                403 -> return SpotifyFetchResult(error = "scope")
                404 -> return SpotifyFetchResult(error = "not_found")
            }
            if (!resp.isSuccessful) return SpotifyFetchResult(error = "http")
            val arr = JSONObject(resp.body?.string().orEmpty()).optJSONArray("items")
            val tracks = buildList {
                if (arr != null) {
                    for (i in 0 until arr.length()) {
                        val entry = arr.optJSONObject(i) ?: continue
                        val trackObj = entry.optJSONObject("item") ?: entry.optJSONObject("track")
                        mapTrack(trackObj)?.let(::add)
                    }
                }
            }
            SpotifyFetchResult(tracks = tracks, playlistId = plId, label = plLabel)
        }
    }.getOrElse { SpotifyFetchResult(error = "http") }

    private suspend fun getValidToken(): String? {
        val cached = prefs.spotifyAccessToken
        if (cached.isNotBlank() && System.currentTimeMillis() < prefs.spotifyExpiresAtMs) {
            return cached
        }
        return refreshMutex.withLock {
            val fresh = prefs.spotifyAccessToken
            if (fresh.isNotBlank() && System.currentTimeMillis() < prefs.spotifyExpiresAtMs) {
                return@withLock fresh
            }
            val refresh = prefs.spotifyRefreshToken
            val cid = prefs.spotifyClientId
            if (refresh.isBlank() || cid.isBlank()) return@withLock null
            val body = FormBody.Builder()
                .add("grant_type", "refresh_token")
                .add("refresh_token", refresh)
                .add("client_id", cid)
                .build()
            val req = Request.Builder().url("https://accounts.spotify.com/api/token").post(body).build()
            runCatching {
                http.newCall(req).execute().use { resp ->
                    val json = runCatching { JSONObject(resp.body?.string().orEmpty()) }.getOrNull() ?: JSONObject()
                    if (!resp.isSuccessful || json.optString("access_token").isBlank()) {
                        if (resp.code == 400 || json.optString("error") == "invalid_grant") {
                            prefs.clearSpotifyAuth()
                        }
                        return@use null
                    }
                    val access = json.optString("access_token")
                    prefs.spotifyAccessToken = access
                    val nextRefresh = json.optString("refresh_token")
                    if (nextRefresh.isNotBlank()) prefs.spotifyRefreshToken = nextRefresh
                    val scope = json.optString("scope")
                    if (scope.isNotBlank()) prefs.spotifyScopes = scope
                    val expiresIn = json.optLong("expires_in", 3600L)
                    prefs.spotifyExpiresAtMs = System.currentTimeMillis() + expiresIn * 1000L - 30_000L
                    access
                }
            }.getOrNull()
        }
    }

    private suspend fun fetchProfile(): String {
        val token = getValidToken() ?: return "Spotify account"
        val req = Request.Builder().url("https://api.spotify.com/v1/me").header("Authorization", "Bearer $token").build()
        return runCatching {
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful) return@use "Spotify account"
                val me = JSONObject(resp.body?.string().orEmpty())
                val name = me.optString("display_name").ifBlank { me.optString("email") }.ifBlank { "Spotify account" }
                val product = me.optString("product")
                val label = if (product.isNotBlank()) "$name · $product" else name
                prefs.spotifyUser = label
                label
            }
        }.getOrDefault("Spotify account")
    }

    private fun mapTrack(obj: JSONObject?): MediaItem? {
        if (obj == null) return null
        if (obj.optBoolean("is_local", false)) return null
        val type = obj.optString("type")
        if (type.isNotBlank() && type != "track") return null
        val id = obj.optString("id").trim()
        if (id.isBlank()) return null
        val title = obj.optString("name", "Spotify Track").trim()
        val artistsArr = obj.optJSONArray("artists")
        val artists = buildList {
            if (artistsArr != null) {
                for (i in 0 until artistsArr.length()) {
                    artistsArr.optJSONObject(i)?.optString("name")?.takeIf { it.isNotBlank() }?.let(::add)
                }
            }
        }.joinToString(", ")
        val durMs = obj.optLong("duration_ms", 0L)
        val durText = if (durMs > 0L) {
            val sec = durMs / 1000L
            "${sec / 60}:${(sec % 60).toString().padStart(2, '0')}"
        } else ""
        val url = obj.optJSONObject("external_urls")?.optString("spotify").orEmpty()
            .ifBlank { "https://open.spotify.com/track/$id" }
        return MediaItem(
            id = id,
            title = title,
            channel = artists.ifBlank { "Spotify" },
            duration = durText,
            url = url,
            source = "spotify"
        )
    }

    private fun b64Url(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_WRAP or Base64.NO_PADDING)

    private fun enc(value: String): String =
        URLEncoder.encode(value, "UTF-8").replace("+", "%20")

    companion object {
        const val REDIRECT_URI = "jarvis-native://spotify-callback"
        const val SPOTIFY_SCOPES =
            "streaming user-read-email user-read-private user-read-playback-state user-modify-playback-state user-library-read playlist-read-private playlist-read-collaborative"
    }
}
