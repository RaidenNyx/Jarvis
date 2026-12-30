package com.raidennyx.jarvis

import android.Manifest
import android.content.pm.PackageManager
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.viewModels
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.core.content.ContextCompat
import com.raidennyx.jarvis.ui.HudViewModel
import com.raidennyx.jarvis.ui.MainScreen
import com.raidennyx.jarvis.ui.theme.JarvisTheme

class MainActivity : ComponentActivity() {
    private val viewModel: HudViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()

        setContent {
            val state by viewModel.state.collectAsState()
            val micLauncher = rememberLauncherForActivityResult(
                contract = ActivityResultContracts.RequestPermission()
            ) { granted ->
                if (granted) viewModel.toggleMic() else viewModel.onMicPermissionDenied()
            }

            JarvisTheme(mode = state.uiMode) {
                MainScreen(
                    state = state,
                    onSelectTab = viewModel::selectTab,
                    onToggleMode = viewModel::toggleUiMode,
                    onOrbClick = {
                        val hasMic = ContextCompat.checkSelfPermission(
                            this,
                            Manifest.permission.RECORD_AUDIO
                        ) == PackageManager.PERMISSION_GRANTED
                        if (hasMic) {
                            viewModel.toggleMic()
                        } else {
                            micLauncher.launch(Manifest.permission.RECORD_AUDIO)
                        }
                    },
                    onInterrupt = viewModel::interrupt,
                    onSendMessage = { viewModel.sendMessage(it) },
                    onConfirmDecision = viewModel::respondConfirm,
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
                    onClearApiKey = viewModel::clearSavedApiKey,
                    onTestConnection = viewModel::testConnection,
                    onClearFeedback = viewModel::clearFeedback
                )
            }
        }
    }
}
