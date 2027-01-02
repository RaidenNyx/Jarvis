package com.raidennyx.jarvis.ui

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.WindowInsetsSides
import androidx.compose.foundation.layout.exclude
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.ime
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.navigationBars
import androidx.compose.foundation.layout.only
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.Send
import androidx.compose.material.icons.rounded.Add
import androidx.compose.material.icons.rounded.AttachFile
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.CheckCircle
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.FolderCopy
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.LibraryMusic
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material.icons.rounded.Timer
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.NavigationBarItemDefaults
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Scaffold
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.raidennyx.jarvis.data.ArchiveSection
import com.raidennyx.jarvis.data.HudPhase
import com.raidennyx.jarvis.data.JarvisCatalogs
import com.raidennyx.jarvis.data.JarvisUiState
import com.raidennyx.jarvis.data.NavTab
import com.raidennyx.jarvis.data.StudioTrack
import com.raidennyx.jarvis.data.UiMode
import com.raidennyx.jarvis.data.VideoMode
import com.raidennyx.jarvis.ui.components.ChatBubble
import com.raidennyx.jarvis.ui.components.ConfirmationCard
import com.raidennyx.jarvis.ui.components.FloatingMiniPlayer
import com.raidennyx.jarvis.ui.components.InAppMediaSheet
import com.raidennyx.jarvis.ui.components.VoiceOrb
import com.raidennyx.jarvis.ui.screens.KokoroHubScreen
import com.raidennyx.jarvis.ui.screens.SettingsScreen
import com.raidennyx.jarvis.ui.screens.StudioScreen
import com.raidennyx.jarvis.ui.theme.LocalJarvisPalette
import com.raidennyx.jarvis.ui.theme.SakuraPetalsOverlay
import com.raidennyx.jarvis.util.TextFormatters

@Composable
fun MainScreen(
    state: JarvisUiState,
    onSelectTab: (NavTab) -> Unit,
    onSelectArchiveSection: (ArchiveSection) -> Unit,
    onToggleMode: () -> Unit,
    onNewSession: () -> Unit,
    onOrbClick: () -> Unit,
    onToggleLiveVoice: () -> Unit,
    onInterrupt: () -> Unit,
    onSendMessage: (String) -> Unit,
    onPickAttachments: () -> Unit,
    onRemoveAttachment: (String) -> Unit,
    onConfirmDecision: (approved: Boolean, allowAlways: Boolean) -> Unit,
    onGenerateOrEditTrack: (prompt: String, model: String, format: String) -> Unit,
    onCancelEditTrack: () -> Unit,
    onRefreshStudio: () -> Unit,
    onPlayTrack: (StudioTrack) -> Unit,
    onToggleTrackPlayPause: () -> Unit,
    onSeekTrack: (Long) -> Unit,
    onPrevTrack: () -> Unit,
    onNextTrack: () -> Unit,
    onCloseTrackPlayer: () -> Unit,
    onToggleLyrics: () -> Unit,
    onDownloadTrack: (StudioTrack) -> Unit,
    onRemixTrack: (StudioTrack) -> Unit,
    onDeleteTrack: (StudioTrack) -> Unit,
    onSetVideoMode: (VideoMode) -> Unit,
    onPrevVideo: () -> Unit,
    onNextVideo: () -> Unit,
    onConnectSpotify: (String) -> Unit,
    onDisconnectSpotify: () -> Unit,
    onYoutubeFallback: (String) -> Unit,
    onOpenKokoro: (String) -> Unit = {},
    onCloseKokoro: () -> Unit = {},
    kokoroAuthResult: Pair<String?, String?>? = null,
    onKokoroRequestGoogleSignIn: () -> Unit = {},
    onConsumeKokoroAuthResult: () -> Unit = {},
    onAddTimer: (Int, String) -> Unit,
    onCancelTimer: (String) -> Unit,
    onAddReminder: (String, String) -> Unit,
    onCompleteReminder: (String) -> Unit,
    onDeleteReminder: (String) -> Unit,
    onAddNote: (String, String) -> Unit,
    onDeleteNote: (String) -> Unit,
    onAddMemory: (String) -> Unit,
    onDeleteMemory: (String) -> Unit,
    onSaveSettings: (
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
    onExportSettings: () -> Unit,
    onImportSettings: () -> Unit,
    onOpenUrl: (String) -> Unit,
    onFeedback: (String) -> Unit,
    onClearFeedback: () -> Unit
) {
    val palette = LocalJarvisPalette.current
    val snackbarHostState = remember { SnackbarHostState() }

    LaunchedEffect(state.feedbackMessage) {
        val msg = state.feedbackMessage
        if (!msg.isNullOrBlank()) {
            snackbarHostState.showSnackbar(msg)
            onClearFeedback()
        }
    }

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                androidx.compose.ui.graphics.Brush.verticalGradient(
                    colors = listOf(
                        palette.accent.copy(alpha = if (palette.isDark) 0.10f else 0.08f),
                        palette.background,
                        palette.backgroundAlt
                    )
                )
            )
    ) {
        if (state.uiMode == UiMode.ANIME) {
            SakuraPetalsOverlay()
        }

        Scaffold(
            modifier = Modifier
                .fillMaxSize()
                .imePadding(),
            containerColor = Color.Transparent,
            contentWindowInsets = WindowInsets(0, 0, 0, 0),
            snackbarHost = { SnackbarHost(snackbarHostState) },
            topBar = {
                TopHeader(
                    state = state,
                    onToggleLiveVoice = onToggleLiveVoice,
                    onToggleMode = onToggleMode,
                    onOpenKokoro = { onOpenKokoro(state.kokoroUrl) },
                    onNewSession = onNewSession
                )
            },
            bottomBar = {
                Surface(
                    color = palette.surface.copy(alpha = 0.98f),
                    border = BorderStroke(0.5.dp, palette.border),
                    shadowElevation = 6.dp
                ) {
                    Column {
                        FloatingMiniPlayer(
                            activeTrack = state.activeTrack,
                            trackPlaying = state.trackPlaying,
                            activeVideo = state.activeVideo,
                            videoMode = state.videoMode,
                            onToggleTrack = onToggleTrackPlayPause,
                            onOpenStudio = { onSelectTab(NavTab.STUDIO) },
                            onCloseTrack = onCloseTrackPlayer,
                            onExpandVideo = { onSetVideoMode(VideoMode.NORMAL) },
                            onCloseVideo = { onSetVideoMode(VideoMode.CLOSED) }
                        )
                        NavigationBar(
                            containerColor = Color.Transparent,
                            contentColor = palette.textPrimary,
                            tonalElevation = 0.dp,
                            windowInsets = WindowInsets.navigationBars
                                .only(WindowInsetsSides.Bottom)
                                .exclude(WindowInsets.ime)
                        ) {
                        val tabs: List<Pair<NavTab, ImageVector>> = listOf(
                            NavTab.HUD to Icons.Rounded.AutoAwesome,
                            NavTab.STUDIO to Icons.Rounded.LibraryMusic,
                            NavTab.SYSTEMS to Icons.Rounded.Memory,
                            NavTab.ARCHIVE to Icons.Rounded.FolderCopy,
                            NavTab.SETTINGS to Icons.Rounded.Settings
                        )
                        val itemColors = NavigationBarItemDefaults.colors(
                            selectedIconColor = palette.accent,
                            selectedTextColor = palette.accent,
                            indicatorColor = palette.accentSoft,
                            unselectedIconColor = palette.textMuted,
                            unselectedTextColor = palette.textMuted
                        )
                        tabs.forEach { (tab, icon) ->
                            NavigationBarItem(
                                selected = state.activeTab == tab,
                                onClick = { onSelectTab(tab) },
                                icon = { Icon(icon, contentDescription = tab.label) },
                                label = { Text(tab.label, fontSize = 11.sp, maxLines = 1) },
                                colors = itemColors
                            )
                            }
                        }
                    }
                }
            }
        ) { innerPadding ->
            Column(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(innerPadding)
            ) {
                state.activeVideo?.let { video ->
                    if (state.videoMode != VideoMode.CLOSED) {
                        val idx = state.videoQueue.indexOfFirst { it.id == video.id }.coerceAtLeast(0)
                        InAppMediaSheet(
                            item = video,
                            queueIndex = idx,
                            queueSize = state.videoQueue.size,
                            mode = state.videoMode,
                            onSetMode = onSetVideoMode,
                            onPrev = onPrevVideo,
                            onNext = onNextVideo,
                            onOpenExternal = onOpenUrl
                        )
                    }
                }

                Box(modifier = Modifier.weight(1f)) {
                    when (state.activeTab) {
                        NavTab.HUD -> HudTab(
                            state = state,
                            onOrbClick = onOrbClick,
                            onToggleLiveVoice = onToggleLiveVoice,
                            onInterrupt = onInterrupt,
                            onSendMessage = onSendMessage,
                            onPickAttachments = onPickAttachments,
                            onRemoveAttachment = onRemoveAttachment,
                            onConfirmDecision = onConfirmDecision,
                            onOpenUrl = onOpenUrl,
                            onPlayTrack = onPlayTrack,
                            onDownloadTrack = onDownloadTrack,
                            onRemixTrack = onRemixTrack,
                            onConnectSpotify = { onConnectSpotify(state.spotifyClientId) },
                            onYoutubeFallback = onYoutubeFallback,
                            onFeedback = onFeedback
                        )
                        NavTab.STUDIO -> StudioScreen(
                            state = state,
                            onGenerateOrEdit = onGenerateOrEditTrack,
                            onCancelEdit = onCancelEditTrack,
                            onRefreshLibrary = onRefreshStudio,
                            onPlayTrack = onPlayTrack,
                            onTogglePlayPause = onToggleTrackPlayPause,
                            onSeek = onSeekTrack,
                            onPrevTrack = onPrevTrack,
                            onNextTrack = onNextTrack,
                            onClosePlayer = onCloseTrackPlayer,
                            onToggleLyrics = onToggleLyrics,
                            onDownloadTrack = onDownloadTrack,
                            onRemixTrack = onRemixTrack,
                            onDeleteTrack = onDeleteTrack,
                            onOpenSettings = { onSelectTab(NavTab.SETTINGS) }
                        )
                        NavTab.SYSTEMS -> SystemsTab(
                            state = state,
                            onAddTimer = onAddTimer,
                            onCancelTimer = onCancelTimer,
                            onAddReminder = onAddReminder,
                            onCompleteReminder = onCompleteReminder,
                            onDeleteReminder = onDeleteReminder
                        )
                        NavTab.ARCHIVE -> ArchiveTab(
                            state = state,
                            onSelectSection = onSelectArchiveSection,
                            onAddNote = onAddNote,
                            onDeleteNote = onDeleteNote,
                            onAddMemory = onAddMemory,
                            onDeleteMemory = onDeleteMemory
                        )
                        NavTab.SETTINGS -> SettingsScreen(
                            state = state,
                            onSave = onSaveSettings,
                            onClearAllKeys = onClearAllKeys,
                            onTestConnection = onTestConnection,
                            onTestVoice = onTestVoice,
                            onPairCompanion = onPairCompanion,
                            onRevokeCompanion = onRevokeCompanion,
                            onTestPush = onTestPush,
                            onToggleBgWakeService = onToggleBgWakeService,
                            onFirebaseSignIn = onFirebaseSignIn,
                            onFirebaseSignOut = onFirebaseSignOut,
                            onConnectSpotify = onConnectSpotify,
                            onDisconnectSpotify = onDisconnectSpotify,
                            onExportSettings = onExportSettings,
                            onImportSettings = onImportSettings,
                            onOpenUrl = onOpenUrl,
                            onFeedback = onFeedback
                        )
                    }
                }
            }
        }

        if (state.kokoroOpen) {
            KokoroHubScreen(
                targetUrl = state.kokoroUrl,
                kokoroAuthResult = kokoroAuthResult,
                onRequestGoogleSignIn = onKokoroRequestGoogleSignIn,
                onConsumeAuthResult = onConsumeKokoroAuthResult,
                onNavigateSection = onOpenKokoro,
                onOpenExternal = onOpenUrl,
                onClose = onCloseKokoro
            )
        }
    }
}

@Composable
private fun TopHeader(
    state: JarvisUiState,
    onToggleLiveVoice: () -> Unit,
    onToggleMode: () -> Unit,
    onOpenKokoro: () -> Unit,
    onNewSession: () -> Unit
) {
    val palette = LocalJarvisPalette.current
    Surface(
        color = palette.surface.copy(alpha = 0.88f),
        border = BorderStroke(0.5.dp, palette.border),
        shadowElevation = 2.dp
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .statusBarsPadding()
                .padding(horizontal = 14.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(
                modifier = Modifier
                    .size(9.dp)
                    .clip(CircleShape)
                    .background(if (state.connected) palette.ok else palette.warn)
            )
            Spacer(Modifier.width(9.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = if (state.uiMode == UiMode.ANIME) "JARVIS · 桜" else "J.A.R.V.I.S.",
                    style = MaterialTheme.typography.titleSmall.copy(
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 0.8.sp
                    ),
                    color = palette.textPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = buildString {
                        append(if (state.connected) "Online" else state.connectionLabel)
                        if (state.serverConfig.mode == "llm" && state.serverConfig.activeProvider.isNotBlank()) {
                            append(" · ${state.serverConfig.activeProvider}")
                        }
                        if (state.offlineQueueCount > 0) append(" · Q:${state.offlineQueueCount}")
                    },
                    style = MaterialTheme.typography.labelSmall.copy(fontSize = 11.sp),
                    color = if (state.connected) palette.textMuted else palette.warn,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Surface(
                shape = RoundedCornerShape(10.dp),
                color = Color(0xFFC84646),
                shadowElevation = 2.dp,
                modifier = Modifier
                    .size(30.dp)
                    .clickable(onClick = onOpenKokoro)
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Text("心", color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.Bold)
                }
            }
            Spacer(Modifier.width(7.dp))
            Surface(
                shape = RoundedCornerShape(999.dp),
                color = if (state.liveVoiceActive) palette.ok.copy(alpha = 0.18f) else palette.surfaceStrong,
                border = BorderStroke(1.dp, if (state.liveVoiceActive) palette.ok else palette.border),
                modifier = Modifier.clickable(onClick = onToggleLiveVoice)
            ) {
                Row(
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    Icon(
                        Icons.Rounded.GraphicEq,
                        contentDescription = "Live Voice",
                        tint = if (state.liveVoiceActive) palette.ok else palette.accent,
                        modifier = Modifier.size(14.dp)
                    )
                    Spacer(Modifier.width(4.dp))
                    Text(
                        if (state.liveVoiceActive) "LIVE" else "Live",
                        fontSize = 11.sp,
                        fontWeight = FontWeight.SemiBold,
                        color = if (state.liveVoiceActive) palette.ok else palette.textPrimary
                    )
                }
            }
            Spacer(Modifier.width(6.dp))
            Surface(
                shape = RoundedCornerShape(999.dp),
                color = palette.accentSoft,
                border = BorderStroke(1.dp, palette.accent.copy(alpha = 0.35f)),
                modifier = Modifier.clickable(onClick = onToggleMode)
            ) {
                Text(
                    text = if (state.uiMode == UiMode.ANIME) "Anime" else "Classic",
                    fontSize = 11.sp,
                    fontWeight = FontWeight.SemiBold,
                    color = palette.accent,
                    modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp)
                )
            }
            Spacer(Modifier.width(4.dp))
            Surface(
                shape = CircleShape,
                color = palette.surfaceStrong,
                border = BorderStroke(0.5.dp, palette.border),
                modifier = Modifier
                    .size(32.dp)
                    .clickable(onClick = onNewSession)
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(Icons.Rounded.Add, contentDescription = "New Chat", tint = palette.textPrimary, modifier = Modifier.size(18.dp))
                }
            }
        }
    }
}

@Composable
private fun HudTab(
    state: JarvisUiState,
    onOrbClick: () -> Unit,
    onToggleLiveVoice: () -> Unit,
    onInterrupt: () -> Unit,
    onSendMessage: (String) -> Unit,
    onPickAttachments: () -> Unit,
    onRemoveAttachment: (String) -> Unit,
    onConfirmDecision: (Boolean, Boolean) -> Unit,
    onOpenUrl: (String) -> Unit,
    onPlayTrack: (StudioTrack) -> Unit,
    onDownloadTrack: (StudioTrack) -> Unit,
    onRemixTrack: (StudioTrack) -> Unit,
    onConnectSpotify: () -> Unit,
    onYoutubeFallback: (String) -> Unit,
    onFeedback: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    var draft by remember { mutableStateOf("") }
    val listState = rememberLazyListState()
    val density = LocalDensity.current
    val imeOpen = WindowInsets.ime.getBottom(density) > 0
    val mediaExpanded = state.activeVideo != null &&
        (state.videoMode == VideoMode.NORMAL || state.videoMode == VideoMode.MAXIMIZED)

    LaunchedEffect(state.messages.size, state.messages.lastOrNull()?.text?.length) {
        if (state.messages.isNotEmpty()) {
            listState.animateScrollToItem(state.messages.lastIndex)
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        val empty = state.messages.isEmpty()
        // Keep the chat roomy while keyboard or an embedded player is visible.
        AnimatedVisibility(visible = !imeOpen && !mediaExpanded) {
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = if (empty) 26.dp else 8.dp, bottom = 6.dp),
                horizontalAlignment = Alignment.CenterHorizontally
            ) {
                VoiceOrb(
                    phase = state.hudPhase,
                    size = if (empty) 136.dp else 56.dp,
                    onClick = onOrbClick
                )
                Spacer(Modifier.height(if (empty) 14.dp else 4.dp))
                if (empty) {
                    Text(
                        text = if (state.uiMode == UiMode.ANIME) "おかえりなさい" else "How can I help today?",
                        style = MaterialTheme.typography.headlineSmall.copy(
                            fontWeight = FontWeight.Bold,
                            letterSpacing = (-0.4).sp
                        ),
                        color = palette.textPrimary
                    )
                    Spacer(Modifier.height(4.dp))
                }
                Text(
                    text = state.interimTranscript.ifBlank { state.statusHint },
                    style = MaterialTheme.typography.bodySmall,
                    color = if (state.hudPhase == HudPhase.ERROR) palette.danger else palette.textMuted,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 24.dp)
                )
                if (state.hudPhase == HudPhase.THINKING || state.hudPhase == HudPhase.SPEAKING) {
                    TextButton(
                        onClick = onInterrupt,
                        contentPadding = PaddingValues(horizontal = 12.dp, vertical = 2.dp),
                        modifier = Modifier.height(30.dp)
                    ) {
                        Icon(Icons.Rounded.Stop, contentDescription = null, modifier = Modifier.size(15.dp), tint = palette.danger)
                        Spacer(Modifier.width(4.dp))
                        Text("Stop", color = palette.danger, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }

        if (empty && !mediaExpanded) {
            val featuredPrompts = JarvisCatalogs.QUICK_PROMPTS.take(4)
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 14.dp, vertical = 10.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp)
            ) {
                featuredPrompts.chunked(2).forEach { pair ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(8.dp)
                    ) {
                        pair.forEach { qp ->
                            Surface(
                                shape = RoundedCornerShape(16.dp),
                                color = palette.surface.copy(alpha = 0.92f),
                                border = BorderStroke(1.dp, palette.border),
                                modifier = Modifier
                                    .weight(1f)
                                    .clickable { onSendMessage(qp) }
                            ) {
                                Text(
                                    text = qp,
                                    style = MaterialTheme.typography.labelLarge.copy(
                                        fontSize = 12.5.sp,
                                        fontWeight = FontWeight.Medium
                                    ),
                                    color = palette.textPrimary,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.padding(horizontal = 13.dp, vertical = 13.dp)
                                )
                            }
                        }
                    }
                }
            }
            val morePrompts = JarvisCatalogs.QUICK_PROMPTS.drop(4)
            if (morePrompts.isNotEmpty()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .padding(horizontal = 14.dp, vertical = 2.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)
                ) {
                    morePrompts.forEach { qp ->
                        Surface(
                            shape = RoundedCornerShape(999.dp),
                            color = palette.surfaceStrong.copy(alpha = 0.8f),
                            border = BorderStroke(1.dp, palette.border),
                            modifier = Modifier.clickable { onSendMessage(qp) }
                        ) {
                            Text(
                                qp,
                                style = MaterialTheme.typography.labelMedium,
                                color = palette.textMuted,
                                modifier = Modifier.padding(horizontal = 12.dp, vertical = 7.dp)
                            )
                        }
                    }
                }
            }
        }

        LazyColumn(
            state = listState,
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
            contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(6.dp)
        ) {
            items(state.messages, key = { it.id }) { msg ->
                ChatBubble(
                    msg = msg,
                    onOpenUrl = onOpenUrl,
                    onPlayTrack = onPlayTrack,
                    onDownloadTrack = onDownloadTrack,
                    onRemixTrack = onRemixTrack,
                    onConnectSpotify = onConnectSpotify,
                    onYoutubeFallback = onYoutubeFallback,
                    onFeedback = onFeedback
                )
            }
        }

        state.pendingConfirm?.let { pending ->
            ConfirmationCard(pending = pending, onDecision = onConfirmDecision)
        }

        AnimatedVisibility(visible = state.pendingAttachments.isNotEmpty()) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .horizontalScroll(rememberScrollState())
                    .padding(horizontal = 12.dp, vertical = 4.dp),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                state.pendingAttachments.forEach { att ->
                    Surface(
                        shape = RoundedCornerShape(999.dp),
                        color = palette.surfaceStrong,
                        border = BorderStroke(1.dp, palette.border)
                    ) {
                        Row(
                            modifier = Modifier.padding(start = 10.dp, end = 4.dp, top = 4.dp, bottom = 4.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            if (att.uploading) {
                                CircularProgressIndicator(modifier = Modifier.size(12.dp), strokeWidth = 1.5.dp)
                                Spacer(Modifier.width(6.dp))
                            }
                            Text(att.name, fontSize = 11.sp, color = palette.textPrimary, maxLines = 1)
                            IconButton(onClick = { onRemoveAttachment(att.id) }, modifier = Modifier.size(22.dp)) {
                                Icon(Icons.Rounded.Close, contentDescription = "Remove", modifier = Modifier.size(13.dp), tint = palette.textMuted)
                            }
                        }
                    }
                }
            }
        }

        // Sleek elevated floating pill composer
        Surface(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 9.dp),
            shape = RoundedCornerShape(28.dp),
            color = palette.surface.copy(alpha = 0.96f),
            border = BorderStroke(
                1.dp,
                if (draft.isNotBlank()) palette.accent.copy(alpha = 0.45f) else palette.border
            ),
            shadowElevation = 6.dp
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 46.dp)
                    .padding(start = 4.dp, end = 5.dp, top = 4.dp, bottom = 4.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(onClick = onPickAttachments, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.AttachFile, contentDescription = "Attach file", tint = palette.textMuted, modifier = Modifier.size(20.dp))
                }
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .padding(horizontal = 6.dp, vertical = 8.dp),
                    contentAlignment = Alignment.CenterStart
                ) {
                    if (draft.isEmpty()) {
                        Text(
                            text = if (state.uiMode == UiMode.ANIME) "メッセージを入力…" else "Message Jarvis…",
                            fontSize = 14.sp,
                            color = palette.textMuted,
                            maxLines = 1,
                            overflow = TextOverflow.Ellipsis
                        )
                    }
                    BasicTextField(
                        value = draft,
                        onValueChange = { draft = it },
                        modifier = Modifier.fillMaxWidth(),
                        textStyle = MaterialTheme.typography.bodyMedium.copy(
                            fontSize = 14.sp,
                            color = palette.textPrimary
                        ),
                        cursorBrush = SolidColor(palette.accent),
                        maxLines = 4
                    )
                }
                IconButton(onClick = onToggleLiveVoice, modifier = Modifier.size(34.dp)) {
                    Icon(
                        Icons.Rounded.GraphicEq,
                        contentDescription = "Gemini Live",
                        tint = if (state.liveVoiceActive) palette.ok else palette.textMuted,
                        modifier = Modifier.size(20.dp)
                    )
                }
                IconButton(onClick = onOrbClick, modifier = Modifier.size(34.dp)) {
                    Icon(
                        Icons.Rounded.Mic,
                        contentDescription = "Speak",
                        tint = if (state.hudPhase == HudPhase.LISTENING) palette.accent else palette.textMuted,
                        modifier = Modifier.size(20.dp)
                    )
                }
                Spacer(Modifier.width(2.dp))
                val canSend = draft.isNotBlank() || state.pendingAttachments.any { !it.uploading }
                Surface(
                    shape = CircleShape,
                    color = if (canSend) palette.accent else palette.surfaceStrong,
                    modifier = Modifier
                        .size(36.dp)
                        .clickable(enabled = canSend) {
                            onSendMessage(draft)
                            draft = ""
                        }
                ) {
                    Box(contentAlignment = Alignment.Center) {
                        Icon(
                            imageVector = Icons.AutoMirrored.Rounded.Send,
                            contentDescription = "Send",
                            tint = if (canSend) MaterialTheme.colorScheme.onPrimary else palette.textMuted,
                            modifier = Modifier.size(17.dp)
                        )
                    }
                }
            }
        }
    }
}

@Composable
private fun SystemsTab(
    state: JarvisUiState,
    onAddTimer: (Int, String) -> Unit,
    onCancelTimer: (String) -> Unit,
    onAddReminder: (String, String) -> Unit,
    onCompleteReminder: (String) -> Unit,
    onDeleteReminder: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    var timerLabel by remember { mutableStateOf("") }
    var customMinutes by remember { mutableStateOf("") }
    var remText by remember { mutableStateOf("") }
    var remDue by remember { mutableStateOf("") }

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        item {
            Card(
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(containerColor = palette.surface),
                border = BorderStroke(1.dp, palette.border)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Text("Live Server Vitals", style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold), color = palette.textPrimary)
                    MetricBar("CPU", state.telemetry.cpuPercent, palette.accent)
                    MetricBar("Memory", state.telemetry.memoryPercent, palette.accentSecondary)
                    MetricBar("Disk", state.telemetry.diskPercent, palette.ok)
                    Text(
                        "${state.telemetry.hostname} · ${state.telemetry.os} · Up ${TextFormatters.formatUptime(state.telemetry.uptimeSeconds)} · ${state.telemetry.processCount} procs",
                        style = MaterialTheme.typography.labelSmall,
                        color = palette.textMuted
                    )
                    if (state.telemetry.memoryText != "—") {
                        Text("RAM: ${state.telemetry.memoryText}", style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                    }
                }
            }
        }

        item {
            Card(
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(containerColor = palette.surface),
                border = BorderStroke(1.dp, palette.border)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.Timer, null, tint = palette.accent, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(6.dp))
                        Text("Timers", style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold), color = palette.textPrimary)
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        OutlinedTextField(
                            value = timerLabel,
                            onValueChange = { timerLabel = it },
                            label = { Text("Label") },
                            singleLine = true,
                            modifier = Modifier.weight(1f)
                        )
                        OutlinedTextField(
                            value = customMinutes,
                            onValueChange = { customMinutes = it.filter(Char::isDigit) },
                            label = { Text("Min") },
                            singleLine = true,
                            modifier = Modifier.width(74.dp)
                        )
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        listOf(60 to "+1m", 300 to "+5m", 900 to "+15m").forEach { (sec, label) ->
                            OutlinedButton(onClick = { onAddTimer(sec, timerLabel.ifBlank { "$label Timer" }); timerLabel = "" }) {
                                Text(label, fontSize = 12.sp)
                            }
                        }
                        val mins = customMinutes.toIntOrNull()
                        if (mins != null && mins > 0) {
                            Button(onClick = {
                                onAddTimer(mins * 60, timerLabel.ifBlank { "${mins}m Timer" })
                                timerLabel = ""
                                customMinutes = ""
                            }) {
                                Text("Start")
                            }
                        }
                    }
                    state.timers.forEach { t ->
                        val rem = ((t.endsAtMs - state.nowMs) / 1000L).coerceAtLeast(0L)
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(top = 4.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(t.label, modifier = Modifier.weight(1f), color = palette.textPrimary)
                            Text(TextFormatters.formatCountdown(rem), color = palette.accent, fontWeight = FontWeight.Bold)
                            IconButton(onClick = { onCancelTimer(t.id) }, modifier = Modifier.size(32.dp)) {
                                Icon(Icons.Rounded.Close, contentDescription = "Cancel", tint = palette.danger, modifier = Modifier.size(16.dp))
                            }
                        }
                    }
                }
            }
        }

        item {
            Card(
                shape = RoundedCornerShape(18.dp),
                colors = CardDefaults.cardColors(containerColor = palette.surface),
                border = BorderStroke(1.dp, palette.border)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("Reminders", style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold), color = palette.textPrimary)
                    OutlinedTextField(value = remText, onValueChange = { remText = it }, label = { Text("Reminder text") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        OutlinedTextField(value = remDue, onValueChange = { remDue = it }, label = { Text("When (e.g. in 10m, 18:30)") }, singleLine = true, modifier = Modifier.weight(1f))
                        Button(onClick = { onAddReminder(remText, remDue); remText = ""; remDue = "" }) { Text("Add") }
                    }
                    state.reminders.forEach { r ->
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            IconButton(onClick = { onCompleteReminder(r.id) }, modifier = Modifier.size(32.dp)) {
                                Icon(Icons.Rounded.CheckCircle, null, tint = if (r.completed) palette.ok else palette.textMuted, modifier = Modifier.size(18.dp))
                            }
                            Column(modifier = Modifier.weight(1f)) {
                                Text(r.text, color = if (r.completed) palette.textMuted else palette.textPrimary, fontSize = 13.sp)
                                if (r.dueAt.isNotBlank()) Text(r.dueAt, style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                            }
                            IconButton(onClick = { onDeleteReminder(r.id) }, modifier = Modifier.size(32.dp)) {
                                Icon(Icons.Rounded.DeleteOutline, null, tint = palette.danger, modifier = Modifier.size(17.dp))
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun MetricBar(label: String, percent: Float, color: Color) {
    val palette = LocalJarvisPalette.current
    val clamped = (percent / 100f).coerceIn(0f, 1f)
    Column {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(label, style = MaterialTheme.typography.labelMedium, color = palette.textMuted)
            Text("${percent.toInt()}%", style = MaterialTheme.typography.labelMedium.copy(fontWeight = FontWeight.Bold), color = palette.textPrimary)
        }
        Spacer(Modifier.height(4.dp))
        LinearProgressIndicator(
            progress = { clamped },
            color = color,
            trackColor = palette.surfaceStrong,
            modifier = Modifier
                .fillMaxWidth()
                .height(7.dp)
                .clip(RoundedCornerShape(999.dp))
        )
    }
}

@Composable
private fun ArchiveTab(
    state: JarvisUiState,
    onSelectSection: (ArchiveSection) -> Unit,
    onAddNote: (String, String) -> Unit,
    onDeleteNote: (String) -> Unit,
    onAddMemory: (String) -> Unit,
    onDeleteMemory: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    var query by remember { mutableStateOf("") }
    var noteTitle by remember { mutableStateOf("") }
    var noteContent by remember { mutableStateOf("") }
    var memFact by remember { mutableStateOf("") }

    Column(modifier = Modifier.fillMaxSize()) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState())
                .padding(horizontal = 14.dp, vertical = 10.dp),
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            ArchiveSection.entries.forEach { sec ->
                FilterChip(
                    selected = state.archiveSection == sec,
                    onClick = { onSelectSection(sec) },
                    label = { Text(sec.label) }
                )
            }
        }
        OutlinedTextField(
            value = query,
            onValueChange = { query = it },
            placeholder = { Text("Filter ${state.archiveSection.label.lowercase()}…") },
            singleLine = true,
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 14.dp),
            shape = RoundedCornerShape(14.dp)
        )

        LazyColumn(
            modifier = Modifier.weight(1f),
            contentPadding = PaddingValues(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            when (state.archiveSection) {
                ArchiveSection.NOTES -> {
                    item {
                        Card(shape = RoundedCornerShape(16.dp), colors = CardDefaults.cardColors(containerColor = palette.surface), border = BorderStroke(1.dp, palette.border)) {
                            Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                                OutlinedTextField(value = noteTitle, onValueChange = { noteTitle = it }, label = { Text("Title") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                                OutlinedTextField(value = noteContent, onValueChange = { noteContent = it }, label = { Text("Note content") }, modifier = Modifier.fillMaxWidth())
                                Button(onClick = { onAddNote(noteTitle, noteContent); noteTitle = ""; noteContent = "" }) { Text("Save Note") }
                            }
                        }
                    }
                    val filtered = state.notes.filter { query.isBlank() || it.title.contains(query, true) || it.content.contains(query, true) }
                    items(filtered, key = { it.id }) { note ->
                        Card(shape = RoundedCornerShape(14.dp), colors = CardDefaults.cardColors(containerColor = palette.surface), border = BorderStroke(1.dp, palette.border)) {
                            Row(modifier = Modifier.padding(12.dp), verticalAlignment = Alignment.Top) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(note.title, fontWeight = FontWeight.SemiBold, color = palette.textPrimary)
                                    Text(note.content, style = MaterialTheme.typography.bodySmall, color = palette.textMuted)
                                }
                                IconButton(onClick = { onDeleteNote(note.id) }, modifier = Modifier.size(30.dp)) {
                                    Icon(Icons.Rounded.DeleteOutline, null, tint = palette.danger, modifier = Modifier.size(18.dp))
                                }
                            }
                        }
                    }
                }
                ArchiveSection.MEMORY -> {
                    item {
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                            OutlinedTextField(value = memFact, onValueChange = { memFact = it }, label = { Text("Remember a fact…") }, singleLine = true, modifier = Modifier.weight(1f))
                            Button(onClick = { onAddMemory(memFact); memFact = "" }) { Text("Add") }
                        }
                    }
                    val filtered = state.memories.filter { query.isBlank() || it.fact.contains(query, true) }
                    items(filtered, key = { it.id }) { mem ->
                        Card(shape = RoundedCornerShape(14.dp), colors = CardDefaults.cardColors(containerColor = palette.surface), border = BorderStroke(1.dp, palette.border)) {
                            Row(modifier = Modifier.padding(12.dp), verticalAlignment = Alignment.CenterVertically) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Text(mem.fact, color = palette.textPrimary, style = MaterialTheme.typography.bodyMedium)
                                    Text(mem.category, style = MaterialTheme.typography.labelSmall, color = palette.accent)
                                }
                                IconButton(onClick = { onDeleteMemory(mem.id) }, modifier = Modifier.size(30.dp)) {
                                    Icon(Icons.Rounded.DeleteOutline, null, tint = palette.danger, modifier = Modifier.size(18.dp))
                                }
                            }
                        }
                    }
                }
                ArchiveSection.TASKS -> {
                    val filtered = state.tasks.filter { query.isBlank() || it.subject.contains(query, true) }
                    if (filtered.isEmpty()) {
                        item { Text("No active agent tasks.", color = palette.textMuted, modifier = Modifier.padding(12.dp)) }
                    } else {
                        items(filtered, key = { it.id }) { task ->
                            Card(shape = RoundedCornerShape(14.dp), colors = CardDefaults.cardColors(containerColor = palette.surface), border = BorderStroke(1.dp, palette.border)) {
                                Column(modifier = Modifier.padding(12.dp)) {
                                    Row(horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                                        Text(task.subject, fontWeight = FontWeight.SemiBold, color = palette.textPrimary, modifier = Modifier.weight(1f))
                                        Text(task.state.uppercase(), fontSize = 10.sp, fontWeight = FontWeight.Bold, color = palette.accent)
                                    }
                                    if (task.description.isNotBlank()) Text(task.description, style = MaterialTheme.typography.bodySmall, color = palette.textMuted)
                                }
                            }
                        }
                    }
                }
                ArchiveSection.LOG -> {
                    val filtered = state.activityLog.filter { query.isBlank() || it.text.contains(query, true) }
                    items(filtered, key = { it.id }) { entry ->
                        val toneColor = when (entry.tone) {
                            "ok" -> palette.ok
                            "warn" -> palette.warn
                            "err" -> palette.danger
                            else -> palette.textMuted
                        }
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(vertical = 2.dp),
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Text(entry.timeLabel, style = MaterialTheme.typography.labelSmall, color = palette.textMuted, modifier = Modifier.width(44.dp))
                            Text(entry.text, style = MaterialTheme.typography.bodySmall, color = toneColor, modifier = Modifier.weight(1f))
                        }
                    }
                }
            }
        }
    }
}
