package com.raidennyx.jarvis.ui

import androidx.compose.animation.animateColorAsState
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Check
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Delete
import androidx.compose.material.icons.rounded.Memory
import androidx.compose.material.icons.rounded.Mic
import androidx.compose.material.icons.rounded.NoteAlt
import androidx.compose.material.icons.rounded.Send
import androidx.compose.material.icons.rounded.Settings
import androidx.compose.material.icons.rounded.Stop
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Snackbar
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.raidennyx.jarvis.data.ChatMessage
import com.raidennyx.jarvis.data.HudPhase
import com.raidennyx.jarvis.data.JarvisUiState
import com.raidennyx.jarvis.data.MessageRole
import com.raidennyx.jarvis.data.NavTab
import com.raidennyx.jarvis.data.PendingConfirmation
import com.raidennyx.jarvis.data.UiMode
import com.raidennyx.jarvis.ui.theme.LocalJarvisPalette

@Composable
fun MainScreen(
    state: JarvisUiState,
    onSelectTab: (NavTab) -> Unit,
    onToggleMode: () -> Unit,
    onOrbClick: () -> Unit,
    onInterrupt: () -> Unit,
    onSendMessage: (String) -> Unit,
    onConfirmDecision: (Boolean) -> Unit,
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
        provider: String,
        model: String,
        apiKeyProvider: String,
        newApiKey: String,
        voiceLanguage: String,
        ttsEnabled: Boolean
    ) -> Unit,
    onClearApiKey: () -> Unit,
    onTestConnection: () -> Unit,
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

    Scaffold(
        modifier = Modifier
            .fillMaxSize()
            .background(palette.background)
            .imePadding(),
        containerColor = palette.background,
        snackbarHost = {
            SnackbarHost(snackbarHostState) { data ->
                Snackbar(
                    snackbarData = data,
                    containerColor = palette.surfaceStrong,
                    contentColor = palette.textPrimary
                )
            }
        },
        topBar = {
            JarvisTopBar(state = state, onToggleMode = onToggleMode)
        },
        bottomBar = {
            NavigationBar(
                containerColor = palette.surface,
                contentColor = palette.textPrimary
            ) {
                NavTab.entries.forEach { tab ->
                    val icon = when (tab) {
                        NavTab.HUD -> Icons.Rounded.AutoAwesome
                        NavTab.SYSTEMS -> Icons.Rounded.Memory
                        NavTab.ARCHIVE -> Icons.Rounded.NoteAlt
                        NavTab.SETTINGS -> Icons.Rounded.Settings
                    }
                    NavigationBarItem(
                        selected = state.activeTab == tab,
                        onClick = { onSelectTab(tab) },
                        icon = { Icon(icon, contentDescription = tab.label) },
                        label = { Text(tab.label, maxLines = 1) }
                    )
                }
            }
        }
    ) { innerPadding ->
        Box(
            modifier = Modifier
                .fillMaxSize()
                .padding(innerPadding)
        ) {
            when (state.activeTab) {
                NavTab.HUD -> HudTab(
                    state = state,
                    onOrbClick = onOrbClick,
                    onInterrupt = onInterrupt,
                    onSendMessage = onSendMessage,
                    onConfirmDecision = onConfirmDecision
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
                    onAddNote = onAddNote,
                    onDeleteNote = onDeleteNote,
                    onAddMemory = onAddMemory,
                    onDeleteMemory = onDeleteMemory
                )
                NavTab.SETTINGS -> SettingsTab(
                    state = state,
                    onSaveSettings = onSaveSettings,
                    onClearApiKey = onClearApiKey,
                    onTestConnection = onTestConnection
                )
            }
        }
    }
}

@Composable
private fun JarvisTopBar(state: JarvisUiState, onToggleMode: () -> Unit) {
    val palette = LocalJarvisPalette.current
    Surface(
        color = palette.background,
        modifier = Modifier.fillMaxWidth()
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 16.dp, vertical = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Box(
                    modifier = Modifier
                        .size(10.dp)
                        .clip(CircleShape)
                        .background(if (state.connected) palette.ok else palette.danger)
                )
                Spacer(Modifier.width(10.dp))
                Column {
                    Text(
                        text = if (state.uiMode == UiMode.ANIME) "S.A.K.U.R.A. OS" else "J.A.R.V.I.S.",
                        color = palette.textPrimary,
                        fontSize = 15.sp,
                        fontWeight = FontWeight.Bold,
                        letterSpacing = 2.sp
                    )
                    Text(
                        text = state.connectionLabel,
                        color = palette.textMuted,
                        fontSize = 11.sp,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                }
            }

            Surface(
                onClick = onToggleMode,
                shape = RoundedCornerShape(999.dp),
                color = palette.accentSoft,
                border = BorderStroke(1.dp, palette.border)
            ) {
                Text(
                    text = if (state.uiMode == UiMode.ANIME) "Classic" else "Anime",
                    color = palette.accent,
                    fontSize = 12.sp,
                    fontWeight = FontWeight.SemiBold,
                    modifier = Modifier.padding(horizontal = 14.dp, vertical = 6.dp)
                )
            }
        }
    }
}

@Composable
private fun HudTab(
    state: JarvisUiState,
    onOrbClick: () -> Unit,
    onInterrupt: () -> Unit,
    onSendMessage: (String) -> Unit,
    onConfirmDecision: (Boolean) -> Unit
) {
    val palette = LocalJarvisPalette.current
    var draft by remember { mutableStateOf("") }
    val listState = rememberLazyListState()

    LaunchedEffect(state.messages.size, state.messages.lastOrNull()?.text?.length) {
        if (state.messages.isNotEmpty()) {
            listState.animateScrollToItem(state.messages.lastIndex)
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        // Voice Core Orb Header
        Column(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 6.dp, bottom = 8.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            VoiceOrb(
                phase = state.hudPhase,
                onClick = onOrbClick
            )
            Spacer(Modifier.height(6.dp))
            Text(
                text = if (state.interimTranscript.isNotBlank()) state.interimTranscript else state.statusHint,
                color = if (state.hudPhase == HudPhase.ERROR) palette.danger else palette.textMuted,
                fontSize = 12.sp,
                maxLines = 2,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(horizontal = 24.dp)
            )
            if (state.hudPhase == HudPhase.THINKING || state.hudPhase == HudPhase.SPEAKING) {
                Spacer(Modifier.height(6.dp))
                OutlinedButton(
                    onClick = onInterrupt,
                    shape = RoundedCornerShape(999.dp),
                    border = BorderStroke(1.dp, palette.danger.copy(alpha = 0.6f)),
                    contentPadding = PaddingValues(horizontal = 14.dp, vertical = 4.dp)
                ) {
                    Icon(Icons.Rounded.Stop, contentDescription = "Stop", tint = palette.danger, modifier = Modifier.size(16.dp))
                    Spacer(Modifier.width(4.dp))
                    Text("STOP", color = palette.danger, fontSize = 11.sp, fontWeight = FontWeight.Bold)
                }
            }
        }

        // Pending Tool Confirmation Card
        state.pendingConfirm?.let { pending ->
            ConfirmationCard(
                pending = pending,
                onApprove = { onConfirmDecision(true) },
                onDeny = { onConfirmDecision(false) }
            )
        }

        // Transcript
        LazyColumn(
            state = listState,
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .padding(horizontal = 14.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
            contentPadding = PaddingValues(vertical = 8.dp)
        ) {
            if (state.messages.isEmpty()) {
                item {
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(top = 28.dp),
                        contentAlignment = Alignment.Center
                    ) {
                        Text(
                            text = if (state.uiMode == UiMode.ANIME) {
                                "こんにちは！何でも聞いてね。"
                            } else {
                                "All systems online. Ask anything or tap the orb."
                            },
                            color = palette.textMuted,
                            fontSize = 13.sp
                        )
                    }
                }
            }
            items(state.messages, key = { it.id }) { msg ->
                ChatBubble(msg)
            }
        }

        // Pill Composer Dock
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(horizontal = 12.dp, vertical = 10.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(8.dp)
        ) {
            OutlinedTextField(
                value = draft,
                onValueChange = { draft = it },
                modifier = Modifier.weight(1f),
                placeholder = { Text("Ask Jarvis…", color = palette.textMuted, fontSize = 14.sp) },
                singleLine = true,
                shape = RoundedCornerShape(999.dp),
                colors = OutlinedTextFieldDefaults.colors(
                    focusedBorderColor = palette.accent,
                    unfocusedBorderColor = palette.border,
                    focusedContainerColor = palette.surface,
                    unfocusedContainerColor = palette.surface,
                    focusedTextColor = palette.textPrimary,
                    unfocusedTextColor = palette.textPrimary
                ),
                keyboardOptions = KeyboardOptions(imeAction = ImeAction.Send),
                keyboardActions = KeyboardActions(onSend = {
                    if (draft.isNotBlank()) {
                        onSendMessage(draft)
                        draft = ""
                    }
                })
            )
            Surface(
                onClick = onOrbClick,
                shape = CircleShape,
                color = if (state.hudPhase == HudPhase.LISTENING) palette.danger else palette.accentSoft,
                border = BorderStroke(1.dp, palette.border),
                modifier = Modifier.size(46.dp)
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Rounded.Mic,
                        contentDescription = "Voice input",
                        tint = if (state.hudPhase == HudPhase.LISTENING) Color.White else palette.accent
                    )
                }
            }
            Surface(
                onClick = {
                    if (draft.isNotBlank()) {
                        onSendMessage(draft)
                        draft = ""
                    }
                },
                shape = CircleShape,
                color = palette.accent,
                modifier = Modifier.size(46.dp)
            ) {
                Box(contentAlignment = Alignment.Center) {
                    Icon(
                        imageVector = Icons.Rounded.Send,
                        contentDescription = "Send",
                        tint = if (palette.isDark) Color(0xFF04131D) else Color.White,
                        modifier = Modifier.size(20.dp)
                    )
                }
            }
        }
    }
}

@Composable
private fun VoiceOrb(phase: HudPhase, onClick: () -> Unit) {
    val palette = LocalJarvisPalette.current
    val transition = rememberInfiniteTransition(label = "orb")
    val pulse by transition.animateFloat(
        initialValue = 0.88f,
        targetValue = 1.06f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = if (phase == HudPhase.LISTENING) 700 else 1800, easing = FastOutSlowInEasing),
            repeatMode = RepeatMode.Reverse
        ),
        label = "pulse"
    )
    val spin by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = if (phase == HudPhase.THINKING) 1400 else 6500, easing = LinearEasing)
        ),
        label = "spin"
    )
    val orbColor by animateColorAsState(
        targetValue = when (phase) {
            HudPhase.LISTENING -> palette.ok
            HudPhase.ERROR -> palette.danger
            HudPhase.SPEAKING -> palette.accent
            else -> palette.accent
        },
        label = "orbColor"
    )

    Box(
        modifier = Modifier
            .size(124.dp)
            .clip(CircleShape)
            .clickable(onClick = onClick),
        contentAlignment = Alignment.Center
    ) {
        Canvas(modifier = Modifier.fillMaxSize()) {
            val radius = size.minDimension * 0.42f * pulse
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(orbColor.copy(alpha = 0.45f), orbColor.copy(alpha = 0.08f), Color.Transparent),
                    radius = radius * 1.45f
                ),
                radius = radius * 1.45f
            )
            drawArc(
                color = orbColor.copy(alpha = 0.85f),
                startAngle = spin,
                sweepAngle = 210f,
                useCenter = false,
                style = Stroke(width = 4.dp.toPx(), cap = StrokeCap.Round)
            )
            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(Color.White.copy(alpha = 0.85f), orbColor.copy(alpha = 0.72f), orbColor.copy(alpha = 0.25f)),
                    radius = radius * 0.78f
                ),
                radius = radius * 0.78f
            )
        }
    }
}

@Composable
private fun ChatBubble(msg: ChatMessage) {
    val palette = LocalJarvisPalette.current
    val isUser = msg.role == MessageRole.USER
    Row(
        modifier = Modifier.fillMaxWidth(),
        horizontalArrangement = if (isUser) Arrangement.End else Arrangement.Start
    ) {
        Surface(
            color = if (isUser) palette.accentSoft else palette.surface,
            border = BorderStroke(1.dp, if (isUser) palette.accent.copy(alpha = 0.45f) else palette.border),
            shape = RoundedCornerShape(
                topStart = 16.dp,
                topEnd = 16.dp,
                bottomStart = if (isUser) 16.dp else 4.dp,
                bottomEnd = if (isUser) 4.dp else 16.dp
            ),
            modifier = Modifier.fillMaxWidth(0.86f)
        ) {
            Text(
                text = msg.text.ifBlank { "…" },
                color = palette.textPrimary,
                fontSize = 14.sp,
                lineHeight = 20.sp,
                modifier = Modifier.padding(horizontal = 14.dp, vertical = 10.dp)
            )
        }
    }
}

@Composable
private fun ConfirmationCard(
    pending: PendingConfirmation,
    onApprove: () -> Unit,
    onDeny: () -> Unit
) {
    val palette = LocalJarvisPalette.current
    Surface(
        color = palette.surfaceStrong,
        border = BorderStroke(1.dp, palette.accent.copy(alpha = 0.55f)),
        shape = RoundedCornerShape(14.dp),
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 14.dp, vertical = 6.dp)
    ) {
        Column(modifier = Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(
                "Permission required",
                color = palette.accent,
                fontWeight = FontWeight.Bold,
                fontSize = 13.sp
            )
            pending.toolCalls.forEach { tc ->
                Text(
                    "${tc.name}: ${tc.inputSummary}",
                    color = palette.textPrimary,
                    fontSize = 12.sp,
                    fontFamily = FontFamily.Monospace,
                    maxLines = 3,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = onApprove,
                    colors = ButtonDefaults.buttonColors(containerColor = palette.ok),
                    modifier = Modifier.weight(1f)
                ) {
                    Text("Approve", color = Color(0xFF041A12))
                }
                OutlinedButton(
                    onClick = onDeny,
                    border = BorderStroke(1.dp, palette.danger),
                    modifier = Modifier.weight(1f)
                ) {
                    Text("Deny", color = palette.danger)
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
    var remText by remember { mutableStateOf("") }
    var remDue by remember { mutableStateOf("in 15m") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        SectionCard("SERVER VITALS") {
            TelemetryBar("CPU", state.telemetry.cpuPercent)
            TelemetryBar("RAM", state.telemetry.memoryPercent)
            TelemetryBar("DISK", state.telemetry.diskPercent)
            Text(
                "Host: ${state.telemetry.hostname} · ${state.telemetry.runtime.uppercase()}",
                color = palette.textMuted,
                fontSize = 11.sp
            )
        }

        SectionCard("TIMERS") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { onAddTimer(60, "1 min timer") }) { Text("+1m") }
                OutlinedButton(onClick = { onAddTimer(300, "5 min timer") }) { Text("+5m") }
                OutlinedButton(onClick = { onAddTimer(900, "15 min timer") }) { Text("+15m") }
            }
            if (state.timers.isEmpty()) {
                Text("No active timers.", color = palette.textMuted, fontSize = 12.sp)
            } else {
                state.timers.forEach { t ->
                    val remSec = ((t.endsAtMs - state.nowMs).coerceAtLeast(0L) / 1000L)
                    val mins = remSec / 60L
                    val secs = remSec % 60L
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text("${t.label} · %02d:%02d".format(mins, secs), color = palette.textPrimary, fontSize = 13.sp)
                        IconButton(onClick = { onCancelTimer(t.id) }) {
                            Icon(Icons.Rounded.Close, contentDescription = "Cancel timer", tint = palette.danger)
                        }
                    }
                }
            }
        }

        SectionCard("REMINDERS") {
            OutlinedTextField(
                value = remText,
                onValueChange = { remText = it },
                label = { Text("Reminder") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = remDue,
                    onValueChange = { remDue = it },
                    label = { Text("When") },
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                Button(onClick = {
                    if (remText.isNotBlank()) {
                        onAddReminder(remText, remDue)
                        remText = ""
                    }
                }) {
                    Text("Add")
                }
            }
            if (state.reminders.isEmpty()) {
                Text("All clear — no reminders.", color = palette.textMuted, fontSize = 12.sp)
            } else {
                state.reminders.forEach { r ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                r.text,
                                color = if (r.completed) palette.textMuted else palette.textPrimary,
                                fontSize = 13.sp
                            )
                            if (r.dueAt.isNotBlank()) {
                                Text(r.dueAt, color = palette.textMuted, fontSize = 11.sp)
                            }
                        }
                        if (!r.completed) {
                            IconButton(onClick = { onCompleteReminder(r.id) }) {
                                Icon(Icons.Rounded.Check, contentDescription = "Complete", tint = palette.ok)
                            }
                        }
                        IconButton(onClick = { onDeleteReminder(r.id) }) {
                            Icon(Icons.Rounded.Delete, contentDescription = "Delete", tint = palette.danger)
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun ArchiveTab(
    state: JarvisUiState,
    onAddNote: (String, String) -> Unit,
    onDeleteNote: (String) -> Unit,
    onAddMemory: (String) -> Unit,
    onDeleteMemory: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    var noteTitle by remember { mutableStateOf("") }
    var noteBody by remember { mutableStateOf("") }
    var memFact by remember { mutableStateOf("") }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        SectionCard("NOTES") {
            OutlinedTextField(
                value = noteTitle,
                onValueChange = { noteTitle = it },
                label = { Text("Title (optional)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = noteBody,
                onValueChange = { noteBody = it },
                label = { Text("Note content") },
                modifier = Modifier.fillMaxWidth(),
                minLines = 2
            )
            Button(onClick = {
                if (noteBody.isNotBlank()) {
                    onAddNote(noteTitle, noteBody)
                    noteTitle = ""
                    noteBody = ""
                }
            }) {
                Text("Save Note")
            }
            if (state.notes.isEmpty()) {
                Text("No notes saved yet.", color = palette.textMuted, fontSize = 12.sp)
            } else {
                state.notes.forEach { n ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column(modifier = Modifier.weight(1f)) {
                            Text(n.title, color = palette.textPrimary, fontWeight = FontWeight.SemiBold, fontSize = 13.sp)
                            Text(n.content, color = palette.textMuted, fontSize = 12.sp, maxLines = 3, overflow = TextOverflow.Ellipsis)
                        }
                        IconButton(onClick = { onDeleteNote(n.id) }) {
                            Icon(Icons.Rounded.Delete, contentDescription = "Delete note", tint = palette.danger)
                        }
                    }
                }
            }
        }

        SectionCard("MEMORY") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = memFact,
                    onValueChange = { memFact = it },
                    label = { Text("Remember a fact…") },
                    singleLine = true,
                    modifier = Modifier.weight(1f)
                )
                Button(onClick = {
                    if (memFact.isNotBlank()) {
                        onAddMemory(memFact)
                        memFact = ""
                    }
                }) {
                    Text("Save")
                }
            }
            if (state.memories.isEmpty()) {
                Text("No stored memories yet.", color = palette.textMuted, fontSize = 12.sp)
            } else {
                state.memories.forEach { m ->
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Text(m.fact, color = palette.textPrimary, fontSize = 13.sp, modifier = Modifier.weight(1f))
                        IconButton(onClick = { onDeleteMemory(m.id) }) {
                            Icon(Icons.Rounded.Delete, contentDescription = "Forget", tint = palette.danger)
                        }
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun SettingsTab(
    state: JarvisUiState,
    onSaveSettings: (
        serverUrl: String,
        userName: String,
        provider: String,
        model: String,
        apiKeyProvider: String,
        newApiKey: String,
        voiceLanguage: String,
        ttsEnabled: Boolean
    ) -> Unit,
    onClearApiKey: () -> Unit,
    onTestConnection: () -> Unit
) {
    val palette = LocalJarvisPalette.current
    var serverUrl by remember(state.serverUrl) { mutableStateOf(state.serverUrl) }
    var userName by remember(state.userNameInput) { mutableStateOf(state.userNameInput) }
    var provider by remember(state.providerChoice) { mutableStateOf(state.providerChoice) }
    var model by remember(state.modelChoice) { mutableStateOf(state.modelChoice) }
    var keyProvider by remember(state.savedKeyProvider) { mutableStateOf(state.savedKeyProvider) }
    var apiKey by remember { mutableStateOf("") }
    var voiceLang by remember(state.voiceLanguage) { mutableStateOf(state.voiceLanguage) }
    var ttsEnabled by remember(state.ttsEnabled) { mutableStateOf(state.ttsEnabled) }

    val providers = listOf("gemini", "openai", "anthropic", "deepseek", "dashscope")
    val langs = listOf("en-GB", "en-US", "en-IN", "ja-JP", "hi-IN")

    Column(
        modifier = Modifier
            .fillMaxSize()
            .verticalScroll(rememberScrollState())
            .padding(16.dp),
        verticalArrangement = Arrangement.spacedBy(14.dp)
    ) {
        SectionCard("CONNECTION") {
            OutlinedTextField(
                value = serverUrl,
                onValueChange = { serverUrl = it },
                label = { Text("Jarvis HTTPS Server URL") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = userName,
                onValueChange = { userName = it },
                label = { Text("Your Name") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            Text(
                "Active: ${if (state.serverConfig.mode == "llm") "${state.serverConfig.activeProvider} · ${state.serverConfig.activeModel}" else "Local Command Mode"}",
                color = palette.textMuted,
                fontSize = 12.sp
            )
            OutlinedButton(onClick = onTestConnection) {
                Text("Test Server Health")
            }
        }

        SectionCard("ENCRYPTED API KEY VAULT") {
            Text(
                "Stored with Android Keystore (AES-256-GCM) and synced over TLS.",
                color = palette.textMuted,
                fontSize = 11.sp
            )
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                providers.take(3).forEach { p ->
                    FilterChip(
                        selected = keyProvider == p,
                        onClick = { keyProvider = p; provider = p },
                        label = { Text(p, fontSize = 11.sp) }
                    )
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                providers.drop(3).forEach { p ->
                    FilterChip(
                        selected = keyProvider == p,
                        onClick = { keyProvider = p; provider = p },
                        label = { Text(p, fontSize = 11.sp) }
                    )
                }
            }
            OutlinedTextField(
                value = apiKey,
                onValueChange = { apiKey = it },
                label = { Text(if (state.hasSavedApiKey) "Replace saved key (${state.savedKeyProvider})" else "API Key") },
                visualTransformation = PasswordVisualTransformation(),
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            OutlinedTextField(
                value = model,
                onValueChange = { model = it },
                label = { Text("Model override (optional)") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )
            if (state.hasSavedApiKey) {
                TextButton(onClick = onClearApiKey) {
                    Text("Clear Saved Device Key", color = palette.danger)
                }
            }
        }

        SectionCard("VOICE & LANGUAGE") {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), modifier = Modifier.fillMaxWidth()) {
                langs.forEach { l ->
                    FilterChip(
                        selected = voiceLang == l,
                        onClick = { voiceLang = l },
                        label = { Text(l, fontSize = 10.sp) }
                    )
                }
            }
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text("Spoken replies (Android TTS)", color = palette.textPrimary, fontSize = 13.sp)
                Switch(checked = ttsEnabled, onCheckedChange = { ttsEnabled = it })
            }
            Button(
                onClick = {
                    onSaveSettings(serverUrl, userName, provider, model, keyProvider, apiKey, voiceLang, ttsEnabled)
                    apiKey = ""
                },
                modifier = Modifier.fillMaxWidth()
            ) {
                Text("Save & Sync")
            }
        }

        SectionCard("PHASE 1 PREVIEW") {
            Text(
                "Installed side-by-side with the web TWA (v1.5.1). Phase 2 adds native AudioRecord/AudioTrack Gemini Live voice and Lyria 4 Media3 ExoPlayer offline music.",
                color = palette.textMuted,
                fontSize = 12.sp
            )
        }
    }
}

@Composable
private fun SectionCard(title: String, content: @Composable () -> Unit) {
    val palette = LocalJarvisPalette.current
    Surface(
        color = palette.surface,
        border = BorderStroke(1.dp, palette.border),
        shape = RoundedCornerShape(16.dp),
        modifier = Modifier.fillMaxWidth()
    ) {
        Column(
            modifier = Modifier.padding(14.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            Text(
                text = title,
                color = palette.accent,
                fontSize = 11.sp,
                fontWeight = FontWeight.Bold,
                letterSpacing = 1.4.sp
            )
            content()
        }
    }
}

@Composable
private fun TelemetryBar(label: String, percent: Float) {
    val palette = LocalJarvisPalette.current
    val clamped = (percent / 100f).coerceIn(0f, 1f)
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text(label, color = palette.textPrimary, fontSize = 12.sp)
            Text("${percent.toInt()}%", color = palette.textMuted, fontSize = 12.sp)
        }
        LinearProgressIndicator(
            progress = { clamped },
            modifier = Modifier
                .fillMaxWidth()
                .height(6.dp)
                .clip(RoundedCornerShape(999.dp)),
            color = palette.accent,
            trackColor = palette.accentSoft
        )
    }
}
