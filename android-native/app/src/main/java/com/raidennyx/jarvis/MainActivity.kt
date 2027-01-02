package com.raidennyx.jarvis

import android.Manifest
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Color
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.widget.Button
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.core.content.ContextCompat
import androidx.lifecycle.ViewModelProvider
import com.raidennyx.jarvis.ui.HudViewModel
import com.raidennyx.jarvis.ui.MainScreen
import com.raidennyx.jarvis.ui.theme.JarvisTheme
import com.raidennyx.jarvis.util.TextFormatters
import com.raidennyx.jarvis.voice.JarvisWakeService
import com.raidennyx.jarvis.widget.JarvisVoiceWidget

class MainActivity : ComponentActivity() {
    private var viewModel: HudViewModel? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        activeActivityRef = java.lang.ref.WeakReference(this)

        // Surface any crash persisted from a previous launch (e.g. background thread)
        val previousCrash = JarvisApplication.readSavedCrash(this)
        if (!previousCrash.isNullOrBlank()) {
            showInlineCrashScreen(previousCrash, allowRetry = true)
            return
        }

        installMainLoopCrashTrap()
        launchNormalUi()
    }

    private fun installMainLoopCrashTrap() {
        if (mainLoopTrapInstalled) return
        mainLoopTrapInstalled = true
        android.os.Handler(android.os.Looper.getMainLooper()).post {
            while (true) {
                try {
                    android.os.Looper.loop()
                } catch (t: Throwable) {
                    val act = activeActivityRef?.get()
                    val report = JarvisApplication.formatThrowable("main-looper", t)
                    runCatching { android.util.Log.e("JARVIS_CRASH", report) }
                    if (act != null) {
                        runCatching {
                            java.io.File(act.filesDir, JarvisApplication.CRASH_FILE_NAME).writeText(report, Charsets.UTF_8)
                        }
                        runCatching {
                            act.showInlineCrashScreen(report, allowRetry = true)
                        }
                    }
                }
            }
        }
    }

    companion object {
        @Volatile
        private var mainLoopTrapInstalled = false

        @Volatile
        private var activeActivityRef: java.lang.ref.WeakReference<MainActivity>? = null
    }

    private fun launchNormalUi() {
        try {
            runCatching { enableEdgeToEdge() }
            val vm = ViewModelProvider(this)[HudViewModel::class.java]
            viewModel = vm
            handleIncomingIntent(intent)

            setContent {
                val state by vm.state.collectAsState()
                val kokoroAuthResult by vm.kokoroAuthResult.collectAsState()
                var pendingMicAction by remember { mutableStateOf("ptt") } // ptt | live | bg_wake

                val micLauncher = rememberLauncherForActivityResult(
                    contract = ActivityResultContracts.RequestPermission()
                ) { granted ->
                    if (granted) {
                        when (pendingMicAction) {
                            "live" -> vm.toggleLiveVoice()
                            "bg_wake" -> vm.setBgWakeServiceEnabled(true)
                            else -> vm.toggleMic()
                        }
                    } else {
                        vm.onMicPermissionDenied()
                    }
                }

                val notifLauncher = rememberLauncherForActivityResult(
                    contract = ActivityResultContracts.RequestPermission()
                ) { /* optional permission */ }

                val googleSignInLauncher = rememberLauncherForActivityResult(
                    contract = ActivityResultContracts.StartActivityForResult()
                ) { result ->
                    vm.handleFirebaseSignInResult(result.data)
                }

                val filePickerLauncher = rememberLauncherForActivityResult(
                    contract = ActivityResultContracts.GetMultipleContents()
                ) { uris ->
                    if (uris.isNotEmpty()) vm.attachUris(contentResolver, uris)
                }

                val exportSettingsLauncher = rememberLauncherForActivityResult(
                    contract = ActivityResultContracts.CreateDocument("application/json")
                ) { uri ->
                    if (uri != null) {
                        runCatching {
                            contentResolver.openOutputStream(uri)?.use { out ->
                                out.write(vm.exportSettingsJson().toByteArray(Charsets.UTF_8))
                            }
                            vm.showFeedback("Exported settings JSON.")
                        }.onFailure { err ->
                            vm.showFeedback("Export failed: ${err.message}")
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
                            vm.importSettingsJson(txt)
                        }.onFailure { err ->
                            vm.showFeedback("Import failed: ${err.message}")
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
                        pendingMicAction = action
                        micLauncher.launch(Manifest.permission.RECORD_AUDIO)
                    }
                }

                JarvisTheme(mode = state.uiMode) {
                    MainScreen(
                        state = state,
                        onSelectTab = vm::selectTab,
                        onSelectArchiveSection = vm::selectArchiveSection,
                        onToggleMode = { vm.toggleUiMode() },
                        onNewSession = vm::newSession,
                        onOrbClick = { ensureMicThen("ptt") { vm.toggleMic() } },
                        onToggleLiveVoice = { ensureMicThen("live") { vm.toggleLiveVoice() } },
                        onInterrupt = vm::interrupt,
                        onSendMessage = { vm.sendMessage(it) },
                        onPickAttachments = { filePickerLauncher.launch("*/*") },
                        onRemoveAttachment = vm::removeAttachment,
                        onConfirmDecision = vm::respondConfirm,
                        onGenerateOrEditTrack = vm::generateOrEditTrack,
                        onCancelEditTrack = vm::cancelEditMode,
                        onRefreshStudio = vm::refreshStudioLibrary,
                        onPlayTrack = vm::playTrack,
                        onToggleTrackPlayPause = vm::toggleTrackPlayPause,
                        onSeekTrack = vm::seekTrack,
                        onPrevTrack = vm::prevTrack,
                        onNextTrack = vm::nextTrack,
                        onCloseTrackPlayer = vm::closeTrackPlayer,
                        onToggleLyrics = vm::toggleLyrics,
                        onDownloadTrack = vm::downloadTrack,
                        onRemixTrack = vm::enterEditMode,
                        onDeleteTrack = vm::deleteTrack,
                        onSetVideoMode = vm::setVideoMode,
                        onPrevVideo = vm::prevVideo,
                        onNextVideo = vm::nextVideo,
                        onConnectSpotify = { cid ->
                            val url = vm.connectSpotify(cid)
                            if (!url.isNullOrBlank()) openExternalSafely(url)
                        },
                        onDisconnectSpotify = vm::disconnectSpotify,
                        onYoutubeFallback = vm::playYoutubeFallback,
                        onOpenKokoro = vm::openKokoro,
                        onCloseKokoro = vm::closeKokoro,
                        kokoroAuthResult = kokoroAuthResult,
                        onKokoroRequestGoogleSignIn = {
                            vm.beginKokoroGoogleSignIn()?.let { googleSignInLauncher.launch(it) }
                        },
                        onConsumeKokoroAuthResult = vm::consumeKokoroAuthResult,
                        onAddTimer = vm::addTimer,
                        onCancelTimer = vm::cancelTimer,
                        onAddReminder = vm::addReminder,
                        onCompleteReminder = vm::completeReminder,
                        onDeleteReminder = vm::deleteReminder,
                        onAddNote = vm::addNote,
                        onDeleteNote = vm::deleteNote,
                        onAddMemory = vm::addMemory,
                        onDeleteMemory = vm::deleteMemory,
                        onSaveSettings = vm::saveSettings,
                        onClearAllKeys = vm::clearSavedApiKeys,
                        onTestConnection = vm::testConnection,
                        onTestVoice = vm::testVoice,
                        onPairCompanion = vm::pairCompanion,
                        onRevokeCompanion = vm::revokeCompanion,
                        onTestPush = vm::testPushNotification,
                        onToggleBgWakeService = { enable ->
                            if (enable) {
                                ensureMicThen("bg_wake") { vm.setBgWakeServiceEnabled(true) }
                            } else {
                                vm.setBgWakeServiceEnabled(false)
                            }
                        },
                        onFirebaseSignIn = {
                            vm.firebaseSignInIntent()?.let { googleSignInLauncher.launch(it) }
                        },
                        onFirebaseSignOut = vm::signOutFirebase,
                        onExportSettings = { exportSettingsLauncher.launch("jarvis-settings.json") },
                        onImportSettings = { importSettingsLauncher.launch(arrayOf("application/json", "*/*")) },
                        onOpenUrl = ::openExternalSafely,
                        onFeedback = vm::showFeedback,
                        onClearFeedback = vm::clearFeedback
                    )
                }
            }
        } catch (t: Throwable) {
            val report = JarvisApplication.formatThrowable(Thread.currentThread().name, t)
            showInlineCrashScreen(report, allowRetry = false)
        }
    }

    private fun showInlineCrashScreen(report: String, allowRetry: Boolean) {
        val pad = (16 * resources.displayMetrics.density).toInt()
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#070B12"))
            setPadding(pad, pad * 2, pad, pad)
        }
        val title = TextView(this).apply {
            text = "J.A.R.V.I.S. Startup Diagnostic"
            setTextColor(Color.parseColor("#F87171"))
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
        }
        val subtitle = TextView(this).apply {
            text = "Tap Copy Error Report below and send it so we can fix this exact line."
            setTextColor(Color.parseColor("#93A7BE"))
            textSize = 13f
            setPadding(0, pad / 2, 0, pad)
        }
        val copyBtn = Button(this).apply {
            text = "Copy Error Report"
            setOnClickListener {
                val cm = getSystemService(Context.CLIPBOARD_SERVICE) as? ClipboardManager
                cm?.setPrimaryClip(ClipData.newPlainText("Jarvis Error", report))
                Toast.makeText(this@MainActivity, "Copied error report", Toast.LENGTH_SHORT).show()
            }
        }
        root.addView(title)
        root.addView(subtitle)
        root.addView(copyBtn)
        if (allowRetry) {
            val retryBtn = Button(this).apply {
                text = "Clear & Open App"
                setOnClickListener {
                    JarvisApplication.clearSavedCrash(this@MainActivity)
                    launchNormalUi()
                }
            }
            root.addView(retryBtn)
        }
        val scroll = ScrollView(this).apply {
            layoutParams = LinearLayout.LayoutParams(LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f)
            setPadding(0, pad, 0, 0)
        }
        val tv = TextView(this).apply {
            text = report
            setTextColor(Color.parseColor("#EEF6FC"))
            textSize = 11f
            typeface = Typeface.MONOSPACE
            setTextIsSelectable(true)
        }
        scroll.addView(tv)
        root.addView(scroll)
        setContentView(root)
    }

    override fun onStart() {
        super.onStart()
        runCatching { JarvisWakeService.notifyForegroundChanged(this, inForeground = true) }
    }

    override fun onStop() {
        runCatching { JarvisWakeService.notifyForegroundChanged(this, inForeground = false) }
        super.onStop()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleIncomingIntent(intent)
    }

    private fun handleIncomingIntent(intent: Intent?) {
        val vm = viewModel ?: return
        if (intent == null) return
        when (intent.action) {
            Intent.ACTION_SEND -> {
                val type = intent.type.orEmpty()
                if (type.startsWith("text/")) {
                    val sharedText = intent.getStringExtra(Intent.EXTRA_TEXT).orEmpty()
                    if (sharedText.isNotBlank()) vm.handleSharedText(sharedText)
                } else if (type.startsWith("image/")) {
                    val streamUri = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
                        intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                    } else {
                        @Suppress("DEPRECATION")
                        intent.getParcelableExtra(Intent.EXTRA_STREAM)
                    }
                    if (streamUri != null) {
                        vm.attachUris(contentResolver, listOf(streamUri))
                    }
                }
            }
            Intent.ACTION_VIEW -> {
                val uri = intent.data
                if (uri != null &&
                    uri.scheme.equals("jarvis-native", ignoreCase = true) &&
                    uri.host.equals("spotify-callback", ignoreCase = true)
                ) {
                    vm.handleSpotifyCallback(uri)
                }
            }
            JarvisWakeService.ACTION_WAKE_COMMAND -> {
                val cmd = intent.getStringExtra(JarvisWakeService.EXTRA_WAKE_COMMAND).orEmpty()
                vm.handleWakeCommand(cmd)
            }
            JarvisVoiceWidget.ACTION_LISTEN,
            JarvisVoiceWidget.ACTION_BRIEFING,
            JarvisVoiceWidget.ACTION_STUDIO -> {
                vm.handleShortcutAction(intent.action)
            }
        }
    }

    private fun openExternalSafely(rawUrl: String) {
        val vm = viewModel ?: return
        if (!TextFormatters.isSafeLaunchUrl(rawUrl)) {
            vm.showFeedback("Blocked unsafe URL scheme.")
            return
        }
        runCatching {
            val viewIntent = Intent(Intent.ACTION_VIEW, Uri.parse(rawUrl)).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(viewIntent)
        }.onFailure {
            vm.showFeedback("No app available to open this link.")
        }
    }
}
