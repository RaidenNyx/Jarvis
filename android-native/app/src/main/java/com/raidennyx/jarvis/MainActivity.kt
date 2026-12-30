package com.raidennyx.jarvis

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import com.raidennyx.jarvis.ui.HudViewModel
import com.raidennyx.jarvis.ui.MainScreen
import com.raidennyx.jarvis.ui.theme.JarvisTheme
import com.raidennyx.jarvis.util.TextFormatters

class MainActivity : ComponentActivity() {
    private val viewModel: HudViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        handleIncomingIntent(intent)

        setContent {
            val state by viewModel.state.collectAsState()
            var pendingVoiceAction by remember { mutableStateOf("ptt") } // ptt | live

            val micLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.RequestPermission()
            ) { granted ->
                if (granted) {
                    if (pendingVoiceAction == "live") viewModel.toggleLiveVoice() else viewModel.toggleMic()
                } else {
                    viewModel.onMicPermissionDenied()
                }
            }

            val notifLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.RequestPermission()
            ) { /* optional permission; UI continues smoothly either way */ }

            val filePickerLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.GetMultipleContents()
            ) { uris ->
                if (uris.isNotEmpty()) viewModel.attachUris(contentResolver, uris)
            }

            val exportSettingsLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.CreateDocument("application/json")
            ) { uri ->
                if (uri != null) {
                    runCatching {
                        contentResolver.openOutputStream(uri)?.use { out ->
                            out.write(viewModel.exportSettingsJson().toByteArray(Charsets.UTF_8))
                        }
                        viewModel.showFeedback("Exported settings JSON.")
                    }.onFailure { err ->
                        viewModel.showFeedback("Export failed: ${err.message}")
                    }
                }
            }

            val importSettingsLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.OpenDocument()
            ) { uri ->
                if (uri != null) {
                    runCatching {
                        val txt = contentResolver.openInputStream(uri)?.bufferedReader(Charsets.UTF_8)?.use { it.readText() }
                            .orEmpty()
                        viewModel.importSettingsJson(txt)
                    }.onFailure { err ->
                        viewModel.showFeedback("Import failed: ${err.message}")
                    }
                }
            }

            LaunchedEffect(Unit) {
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                    val granted = ContextCompat.checkSelfPermission(
                        this@MainActivity,
                        Manifest.permission.POST_NOTIFICATIONS
                    ) == PackageManager.PERMISSION_GRANTED
                    if (!granted) notifLauncher.launch(Manifest.permission.POST_NOTIFICATIONS)
                }
            }

            fun ensureMicThen(action: String, block: () -> Unit) {
                val hasMic = ContextCompat.checkSelfPermission(
                    this@MainActivity,
                    Manifest.permission.RECORD_AUDIO
                ) == PackageManager.PERMISSION_GRANTED
                if (hasMic) {
                    block()
                } else {
                    pendingVoiceAction = action
                    micLauncher.launch(Manifest.permission.RECORD_AUDIO)
                }
            }

            JarvisTheme(mode = state.uiMode) {
                MainScreen(
                    state = state,
                    onSelectTab = viewModel::selectTab,
                    onSelectArchiveSection = viewModel::selectArchiveSection,
                    onToggleMode = { viewModel.toggleUiMode() },
                    onNewSession = viewModel::newSession,
                    onOrbClick = { ensureMicThen("ptt") { viewModel.toggleMic() } },
                    onToggleLiveVoice = { ensureMicThen("live") { viewModel.toggleLiveVoice() } },
                    onInterrupt = viewModel::interrupt,
                    onSendMessage = { viewModel.sendMessage(it) },
                    onPickAttachments = { filePickerLauncher.launch("*/*") },
                    onRemoveAttachment = viewModel::removeAttachment,
                    onConfirmDecision = viewModel::respondConfirm,
                    onGenerateOrEditTrack = viewModel::generateOrEditTrack,
                    onCancelEditTrack = viewModel::cancelEditMode,
                    onRefreshStudio = viewModel::refreshStudioLibrary,
                    onPlayTrack = viewModel::playTrack,
                    onToggleTrackPlayPause = viewModel::toggleTrackPlayPause,
                    onSeekTrack = viewModel::seekTrack,
                    onPrevTrack = viewModel::prevTrack,
                    onNextTrack = viewModel::nextTrack,
                    onCloseTrackPlayer = viewModel::closeTrackPlayer,
                    onToggleLyrics = viewModel::toggleLyrics,
                    onDownloadTrack = viewModel::downloadTrack,
                    onRemixTrack = viewModel::enterEditMode,
                    onDeleteTrack = viewModel::deleteTrack,
                    onSetVideoMode = viewModel::setVideoMode,
                    onPrevVideo = viewModel::prevVideo,
                    onNextVideo = viewModel::nextVideo,
                    onAddTimer = viewModel::addTimer,
                    onCancelTimer = viewModel::cancelTimer,
                    onAddReminder = viewModel::addReminder,
                    onCompleteReminder = viewModel::completeReminder,
                    onDeleteReminder = viewModel::deleteReminder,
                    onAddNote = viewModel::addNote,
                    onDeleteNote = viewModel::deleteNote,
                    onAddMemory = viewModel::addMemory,
                    onDeleteMemory = viewModel::deleteMemory,
                    onSaveSettings = viewModel::saveSettings,
                    onClearAllKeys = viewModel::clearSavedApiKeys,
                    onTestConnection = viewModel::testConnection,
                    onTestVoice = viewModel::testVoice,
                    onPairCompanion = viewModel::pairCompanion,
                    onRevokeCompanion = viewModel::revokeCompanion,
                    onTestPush = viewModel::testPushNotification,
                    onExportSettings = { exportSettingsLauncher.launch("jarvis-settings.json") },
                    onImportSettings = { importSettingsLauncher.launch(arrayOf("application/json", "*/*")) },
                    onOpenUrl = ::openExternalSafely,
                    onFeedback = viewModel::showFeedback,
                    onClearFeedback = viewModel::clearFeedback
                )
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    private fun handleIncomingIntent(intent: Intent?) {
        if (intent == null) return
        when (intent.action) {
            Intent.ACTION_SEND -> {
                val type = intent.type.orEmpty()
                if (type.startsWith("text/")) {
                    val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
                    if (sharedText.isNotBlank()) viewModel.handleSharedText(sharedText)
                } else if (type.startsWith("image/")) {
                    val streamUri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                    } else {
                        @Suppress("DEPRECATION")
                        intent.getParcelableExtra(Intent.EXTRA_STREAM)
                    }
                    if (streamUri != null) {
                        viewModel.attachUris(contentResolver, listOf(streamUri))
                    }
                }
            }
            "com.raidennyx.jarvis.ACTION_LISTEN",
            "com.raidennyx.jarvis.ACTION_BRIEFING" -> {
                viewModel.handleShortcutAction(intent.action)
            }
        }
    }

    private fun openExternalSafely(rawUrl: String) {
        if (!TextFormatters.isSafeLaunchUrl(rawUrl)) {
            viewModel.showFeedback("Blocked unsafe URL scheme.")
            return
        }
        runCatching {
            val viewIntent = Intent(Intent.ACTION_VIEW, Uri.parse(rawUrl)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(viewIntent)
        }.onFailure {
            viewModel.showFeedback("No app available to open this link.")
        }
    }
}
