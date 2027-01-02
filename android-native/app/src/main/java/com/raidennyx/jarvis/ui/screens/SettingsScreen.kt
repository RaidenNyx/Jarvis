package com.raidennyx.jarvis.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.ExpandLess
import androidx.compose.material.icons.rounded.ExpandMore
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.raidennyx.jarvis.data.JarvisCatalogs
import com.raidennyx.jarvis.data.JarvisUiState
import com.raidennyx.jarvis.ui.theme.LocalJarvisPalette
import java.util.Locale

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun SettingsScreen(
    state: JarvisUiState,
    onSave: (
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
    ) -> Unit,
    onClearAllKeys: () -> Unit,
    onTestConnection: () -> Unit,
    onTestVoice: () -> Unit,
    onPairCompanion: () -> Unit,
    onRevokeCompanion: () -> Unit,
    onTestPush: () -> Unit,
    onToggleBgWakeService: (Boolean) -> Unit,
    onFirebaseSignIn: () -> Unit,
    onFirebaseSignOut: () -> Unit,
    onConnectSpotify: (clientId: String) -> Unit = {},
    onDisconnectSpotify: () -> Unit = {},
    onExportSettings: () -> Unit,
    onImportSettings: () -> Unit,
    onOpenUrl: (String) -> Unit,
    onFeedback: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    val clipboard = LocalClipboardManager.current

    var serverUrl by remember(state.serverUrl) { mutableStateOf(state.serverUrl) }
    var userName by remember(state.userNameInput) { mutableStateOf(state.userNameInput) }
    var userCity by remember(state.userCityInput) { mutableStateOf(state.userCityInput) }
    var provider by remember(state.providerChoice) { mutableStateOf(state.providerChoice) }
    var model by remember(state.modelChoice) { mutableStateOf(state.modelChoice) }
    var permissionMode by remember(state.permissionMode) { mutableStateOf(state.permissionMode) }
    var keyProvider by remember { mutableStateOf("gemini") }
    var newApiKey by remember { mutableStateOf("") }
    var newTavilyKey by remember { mutableStateOf("") }
    var rememberKeys by remember(state.rememberKeys) { mutableStateOf(state.rememberKeys) }

    var voiceLang by remember(state.voiceLanguage) { mutableStateOf(state.voiceLanguage) }
    var voicePreset by remember(state.voicePreset) { mutableStateOf(state.voicePreset) }
    var ttsBackend by remember(state.ttsBackend) { mutableStateOf(state.ttsBackend) }
    var cloudVoiceId by remember(state.cloudVoiceId) { mutableStateOf(state.cloudVoiceId) }
    var speechRate by remember(state.speechRate) { mutableFloatStateOf(state.speechRate) }
    var speechPitch by remember(state.speechPitch) { mutableFloatStateOf(state.speechPitch) }
    var ttsEnabled by remember(state.ttsEnabled) { mutableStateOf(state.ttsEnabled) }
    var wakeWord by remember(state.wakeWordInput) { mutableStateOf(state.wakeWordInput) }
    var wakeEnabled by remember(state.wakeWordEnabled) { mutableStateOf(state.wakeWordEnabled) }
    var autoListen by remember(state.autoListen) { mutableStateOf(state.autoListen) }

    var lyriaModel by remember(state.lyriaModel) { mutableStateOf(state.lyriaModel) }
    var defaultMusicSource by remember(state.defaultMusicSource) { mutableStateOf(state.defaultMusicSource) }
    var spotifyClientId by remember(state.spotifyClientId) { mutableStateOf(state.spotifyClientId) }

    fun commit() {
        onSave(
            serverUrl, userName, userCity, provider, model, permissionMode,
            keyProvider, newApiKey, newTavilyKey, rememberKeys,
            voiceLang, voicePreset, ttsBackend, cloudVoiceId,
            speechRate, speechPitch, ttsEnabled, wakeWord, wakeEnabled, autoListen,
            lyriaModel, defaultMusicSource
        )
        newApiKey = ""
        newTavilyKey = ""
    }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp)
    ) {
        item {
            SettingsSectionCard(title = "Connection & Profile", initiallyExpanded = true) {
                OutlinedTextField(
                    value = serverUrl,
                    onValueChange = { serverUrl = it },
                    label = { Text("Server URL (HTTPS)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(
                        value = userName,
                        onValueChange = { userName = it },
                        label = { Text("Your Name") },
                        singleLine = true,
                        modifier = Modifier.weight(1f)
                    )
                    OutlinedTextField(
                        value = userCity,
                        onValueChange = { userCity = it },
                        label = { Text("City") },
                        singleLine = true,
                        modifier = Modifier.weight(1f)
                    )
                }
                Text("Permission Mode", style = MaterialTheme.typography.labelMedium, color = palette.textMuted)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    JarvisCatalogs.PERMISSION_MODES.forEach { pm ->
                        FilterChip(
                            selected = permissionMode == pm,
                            onClick = { permissionMode = pm },
                            label = { Text(pm.replace('_', ' '), fontSize = 11.sp) }
                        )
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = onTestConnection) { Text("Health Check") }
                    Button(onClick = ::commit) { Text("Save & Sync") }
                }
            }
        }

        item {
            SettingsSectionCard(title = "Encrypted API Key Vault", initiallyExpanded = true) {
                Text(
                    "Active: ${if (state.serverConfig.mode == "llm") "${state.serverConfig.activeProvider} (${state.serverConfig.activeModel})" else "Local Command Mode"}",
                    style = MaterialTheme.typography.bodySmall,
                    color = palette.accent
                )
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    JarvisCatalogs.LLM_PROVIDERS.forEach { p ->
                        val saved = p in state.savedProviders || p in state.serverConfig.configuredProviders
                        FilterChip(
                            selected = keyProvider == p,
                            onClick = { keyProvider = p },
                            label = { Text(if (saved) "● $p" else p, fontSize = 11.sp) }
                        )
                    }
                }
                OutlinedTextField(
                    value = newApiKey,
                    onValueChange = { newApiKey = it },
                    label = { Text("Add / replace $keyProvider API key") },
                    visualTransformation = PasswordVisualTransformation(),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    (listOf("auto") + JarvisCatalogs.LLM_PROVIDERS).forEach { p ->
                        FilterChip(
                            selected = provider == p,
                            onClick = { provider = p },
                            label = { Text("Use: $p", fontSize = 11.sp) }
                        )
                    }
                }
                OutlinedTextField(
                    value = model,
                    onValueChange = { model = it },
                    label = { Text("Model override (optional)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                OutlinedTextField(
                    value = newTavilyKey,
                    onValueChange = { newTavilyKey = it },
                    label = { Text(if (state.hasTavilyKey || state.serverConfig.configuredSearchTavily) "Tavily Search key (● saved)" else "Tavily Search key (optional)") },
                    visualTransformation = PasswordVisualTransformation(),
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text("Remember keys (AES-256 Keystore)", style = MaterialTheme.typography.bodySmall, color = palette.textPrimary)
                    Switch(checked = rememberKeys, onCheckedChange = { rememberKeys = it })
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = ::commit) { Text("Save Vault") }
                    OutlinedButton(onClick = onClearAllKeys) { Text("Clear Keys", color = palette.danger) }
                    OutlinedButton(onClick = onExportSettings) { Text("Export JSON") }
                    OutlinedButton(onClick = onImportSettings) { Text("Import JSON") }
                }
            }
        }

        item {
            SettingsSectionCard(title = "Voice & Language", initiallyExpanded = false) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text("Spoken replies (TTS)", style = MaterialTheme.typography.bodyMedium, color = palette.textPrimary)
                    Switch(checked = ttsEnabled, onCheckedChange = { ttsEnabled = it })
                }
                DropdownSelector("Language", JarvisCatalogs.LANGUAGES, voiceLang) { voiceLang = it }
                DropdownSelector("Voice Preset", JarvisCatalogs.VOICE_PRESETS, voicePreset) { voicePreset = it }
                DropdownSelector("TTS Backend", JarvisCatalogs.TTS_BACKENDS, ttsBackend) { ttsBackend = it }
                OutlinedTextField(
                    value = cloudVoiceId,
                    onValueChange = { cloudVoiceId = it },
                    label = { Text("Cloud Voice ID override (optional)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Text("Rate: ${String.format(Locale.ROOT, "%.2f×", speechRate)}", style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                Slider(value = speechRate, onValueChange = { speechRate = it }, valueRange = 0.7f..1.4f)
                Text("Pitch: ${String.format(Locale.ROOT, "%.2f×", speechPitch)}", style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                Slider(value = speechPitch, onValueChange = { speechPitch = it }, valueRange = 0.6f..1.5f)
                OutlinedTextField(
                    value = wakeWord,
                    onValueChange = { wakeWord = it },
                    label = { Text("Wake word (e.g. jarvis)") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text("Hands-free wake word (in-app)", style = MaterialTheme.typography.bodySmall, color = palette.textPrimary)
                    Switch(checked = wakeEnabled, onCheckedChange = { wakeEnabled = it })
                }
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Text("Auto-listen after reply", style = MaterialTheme.typography.bodySmall, color = palette.textPrimary)
                    Switch(checked = autoListen, onCheckedChange = { autoListen = it })
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = onTestVoice) { Text("Test Voice") }
                    Button(onClick = ::commit) { Text("Save Voice") }
                }
            }
        }

        item {
            SettingsSectionCard(title = "Music, Spotify & Lyria", initiallyExpanded = true) {
                Text("Default Playback Source", style = MaterialTheme.typography.labelMedium, color = palette.textMuted)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(
                        selected = defaultMusicSource == "youtube",
                        onClick = { defaultMusicSource = "youtube" },
                        label = { Text("YouTube (in-chat)", fontSize = 12.sp) }
                    )
                    FilterChip(
                        selected = defaultMusicSource == "spotify",
                        onClick = { defaultMusicSource = "spotify" },
                        label = { Text("Spotify (in-chat)", fontSize = 12.sp) }
                    )
                }

                Text("Spotify In-Chat Connection (PKCE)", style = MaterialTheme.typography.labelMedium, color = palette.textMuted)
                val statusText = when {
                    !state.spotifyConnected -> "Not connected. Create a Spotify Developer app, add the Redirect URI below, paste its Client ID, and tap Connect."
                    !state.spotifyHasLibraryScopes -> "Connected: ${state.spotifyUserLabel.ifBlank { "Spotify account" }} — disconnect & reconnect to enable Liked Songs & playlists."
                    else -> "Connected: ${state.spotifyUserLabel.ifBlank { "Spotify account" }} (Liked Songs & playlists ready)."
                }
                Text(
                    text = statusText,
                    style = MaterialTheme.typography.bodySmall,
                    color = when {
                        !state.spotifyConnected -> palette.textMuted
                        !state.spotifyHasLibraryScopes -> palette.warn
                        else -> palette.ok
                    }
                )
                OutlinedTextField(
                    value = spotifyClientId,
                    onValueChange = { spotifyClientId = it },
                    label = { Text("Spotify App Client ID") },
                    singleLine = true,
                    modifier = Modifier.fillMaxWidth()
                )
                Surface(
                    shape = RoundedCornerShape(10.dp),
                    color = palette.surfaceStrong,
                    border = BorderStroke(1.dp, palette.border)
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 10.dp, vertical = 6.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text("Redirect URI", style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                            Text(
                                com.raidennyx.jarvis.data.SpotifyClient.REDIRECT_URI,
                                style = MaterialTheme.typography.bodySmall.copy(fontWeight = FontWeight.Medium),
                                color = palette.textPrimary
                            )
                        }
                        OutlinedButton(
                            onClick = {
                                clipboard.setText(AnnotatedString(com.raidennyx.jarvis.data.SpotifyClient.REDIRECT_URI))
                                onFeedback("Spotify Redirect URI copied.")
                            },
                            contentPadding = PaddingValues(horizontal = 8.dp),
                            modifier = Modifier.height(32.dp)
                        ) {
                            Icon(Icons.Rounded.ContentCopy, null, modifier = Modifier.size(14.dp))
                        }
                    }
                }
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (state.spotifyConnected) {
                        OutlinedButton(onClick = onDisconnectSpotify) {
                            Text("Disconnect Spotify", color = palette.danger, fontSize = 12.sp)
                        }
                    } else {
                        Button(
                            onClick = { onConnectSpotify(spotifyClientId) },
                            colors = androidx.compose.material3.ButtonDefaults.buttonColors(
                                containerColor = androidx.compose.ui.graphics.Color(0xFF1DB954),
                                contentColor = androidx.compose.ui.graphics.Color.White
                            )
                        ) {
                            Text("Connect Spotify", fontSize = 12.sp)
                        }
                    }
                    OutlinedButton(onClick = { onOpenUrl("https://developer.spotify.com/dashboard") }) {
                        Text("Spotify Dashboard", fontSize = 12.sp)
                        Spacer(Modifier.width(4.dp))
                        Icon(Icons.AutoMirrored.Rounded.OpenInNew, null, modifier = Modifier.size(14.dp))
                    }
                }

                Text("Default Lyria Model", style = MaterialTheme.typography.labelMedium, color = palette.textMuted)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    JarvisCatalogs.LYRIA_MODELS.forEach { (id, label) ->
                        FilterChip(
                            selected = lyriaModel == id,
                            onClick = { lyriaModel = id },
                            label = { Text(label.substringBefore(" ·"), fontSize = 11.sp) }
                        )
                    }
                }
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { onOpenUrl("https://flowmusic.google/") }) {
                        Text("Open Flow Music")
                        Spacer(Modifier.width(4.dp))
                        Icon(Icons.AutoMirrored.Rounded.OpenInNew, null, modifier = Modifier.size(14.dp))
                    }
                    Button(onClick = ::commit) { Text("Save") }
                }
            }
        }

        item {
            SettingsSectionCard(title = "Desktop Companion PC", initiallyExpanded = false) {
                val cs = state.companion
                Text(
                    text = if (cs.connected) "Connected: ${cs.hostname} (${cs.os})" else "No desktop PC currently connected.",
                    style = MaterialTheme.typography.bodySmall,
                    color = if (cs.connected) palette.ok else palette.textMuted
                )
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(onClick = onPairCompanion) { Text("Pair PC") }
                    OutlinedButton(onClick = onRevokeCompanion) { Text("Revoke", color = palette.danger) }
                }
                if (cs.pairingCommand.isNotBlank()) {
                    Surface(
                        shape = RoundedCornerShape(10.dp),
                        color = palette.surfaceStrong,
                        border = BorderStroke(1.dp, palette.border)
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(10.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(
                                cs.pairingCommand,
                                style = MaterialTheme.typography.labelSmall,
                                color = palette.textPrimary,
                                modifier = Modifier.weight(1f)
                            )
                            OutlinedButton(
                                onClick = {
                                    clipboard.setText(AnnotatedString(cs.pairingCommand))
                                    onFeedback("Pairing command copied.")
                                },
                                contentPadding = PaddingValues(horizontal = 8.dp)
                            ) {
                                Icon(Icons.Rounded.ContentCopy, null, modifier = Modifier.size(14.dp))
                            }
                        }
                    }
                }
            }
        }

        item {
            SettingsSectionCard(title = "Background Wake Word & Widget", initiallyExpanded = true) {
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Column(modifier = Modifier.weight(1f)) {
                        Text("Always-on Wake Service", style = MaterialTheme.typography.bodyMedium, color = palette.textPrimary)
                        Text(
                            "Listens for \"${state.wakeWordInput}\" in the background with an ongoing notification. Pauses automatically while the app is open.",
                            style = MaterialTheme.typography.labelSmall,
                            color = palette.textMuted
                        )
                    }
                    Switch(
                        checked = state.bgWakeServiceEnabled,
                        onCheckedChange = onToggleBgWakeService
                    )
                }
                Text(
                    "Tip: Long-press your home screen → Widgets → J.A.R.V.I.S. for one-tap Speak, Briefing, and Studio buttons.",
                    style = MaterialTheme.typography.labelSmall,
                    color = palette.textMuted
                )
            }
        }

        item {
            SettingsSectionCard(title = "Google Account, Cloud Sync & FCM", initiallyExpanded = true) {
                if (state.firebaseConfigured) {
                    if (state.firebaseUserEmail.isNotBlank()) {
                        Text(
                            "Signed in: ${state.firebaseUserName.ifBlank { state.firebaseUserEmail }} (${state.firebaseUserEmail})",
                            style = MaterialTheme.typography.bodySmall,
                            color = palette.ok
                        )
                        Text(
                            "Firestore sync active on jarvis-db (Memories, Notes, Reminders).",
                            style = MaterialTheme.typography.labelSmall,
                            color = palette.textMuted
                        )
                        OutlinedButton(onClick = onFirebaseSignOut) { Text("Sign Out") }
                    } else {
                        Text(
                            "Sign in with Google to sync Memories, Notes, and Reminders across devices via Firestore (jarvis-db).",
                            style = MaterialTheme.typography.bodySmall,
                            color = palette.textMuted
                        )
                        Button(onClick = onFirebaseSignIn) { Text("Sign in with Google") }
                    }
                } else {
                    Text(
                        "Firebase drop-in ready — add google-services.json under android-native/app/ and rebuild to activate native Google Sign-In, jarvis-db sync, and FCM push.",
                        style = MaterialTheme.typography.bodySmall,
                        color = palette.warn
                    )
                    Text(
                        "Project: inspired-superstate-ftpdm · DB: jarvis-db\nPackages: com.raidennyx.jarvis.native (debug), com.raidennyx.jarvis (release)",
                        style = MaterialTheme.typography.labelSmall,
                        color = palette.textMuted
                    )
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedButton(onClick = {
                            clipboard.setText(AnnotatedString(com.raidennyx.jarvis.BuildConfig.DEBUG_SHA1))
                            onFeedback("Copied Debug SHA-1 fingerprint.")
                        }) {
                            Icon(Icons.Rounded.ContentCopy, null, modifier = Modifier.size(14.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Debug SHA-1", fontSize = 11.sp)
                        }
                        OutlinedButton(onClick = {
                            clipboard.setText(AnnotatedString(com.raidennyx.jarvis.BuildConfig.RELEASE_SHA1))
                            onFeedback("Copied Release SHA-1 fingerprint.")
                        }) {
                            Icon(Icons.Rounded.ContentCopy, null, modifier = Modifier.size(14.dp))
                            Spacer(Modifier.width(4.dp))
                            Text("Release SHA-1", fontSize = 11.sp)
                        }
                    }
                }
                Spacer(Modifier.height(4.dp))
                Text(state.pushStatus, style = MaterialTheme.typography.bodySmall, color = palette.textMuted)
                if (state.fcmTokenPresent) {
                    Text("FCM token stored securely on device.", style = MaterialTheme.typography.labelSmall, color = palette.ok)
                }
                OutlinedButton(onClick = onTestPush) { Text("Test Alert Notification") }
            }
        }
    }
}

@Composable
private fun SettingsSectionCard(
    title: String,
    initiallyExpanded: Boolean,
    content: @Composable () -> Unit
) {
    val palette = LocalJarvisPalette.current
    var expanded by remember { mutableStateOf(initiallyExpanded) }
    Card(
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = palette.surface),
        border = BorderStroke(1.dp, palette.border)
    ) {
        Column(modifier = Modifier.fillMaxWidth()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .clickable { expanded = !expanded }
                    .padding(horizontal = 14.dp, vertical = 12.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    title,
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = palette.textPrimary
                )
                Icon(
                    if (expanded) Icons.Rounded.ExpandLess else Icons.Rounded.ExpandMore,
                    contentDescription = null,
                    tint = palette.textMuted
                )
            }
            AnimatedVisibility(visible = expanded) {
                Column(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(start = 14.dp, end = 14.dp, bottom = 14.dp),
                    verticalArrangement = Arrangement.spacedBy(10.dp)
                ) {
                    content()
                }
            }
        }
    }
}

@Composable
private fun DropdownSelector(
    label: String,
    options: List<Pair<String, String>>,
    selectedId: String,
    onSelect: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    var open by remember { mutableStateOf(false) }
    val selectedLabel = options.firstOrNull { it.first == selectedId }?.second ?: selectedId
    Box(modifier = Modifier.fillMaxWidth()) {
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .clickable { open = true },
            shape = RoundedCornerShape(12.dp),
            color = palette.surfaceStrong,
            border = BorderStroke(1.dp, palette.border)
        ) {
            Row(
                modifier = Modifier.padding(horizontal = 12.dp, vertical = 11.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Column {
                    Text(label, style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                    Text(selectedLabel, style = MaterialTheme.typography.bodyMedium, color = palette.textPrimary)
                }
                Icon(Icons.Rounded.ExpandMore, contentDescription = null, tint = palette.textMuted)
            }
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { (id, text) ->
                DropdownMenuItem(
                    text = { Text(text) },
                    onClick = {
                        onSelect(id)
                        open = false
                    }
                )
            }
        }
    }
}
