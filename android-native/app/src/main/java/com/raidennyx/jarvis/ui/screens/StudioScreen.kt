package com.raidennyx.jarvis.ui.screens

import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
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
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.DeleteOutline
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.Lyrics
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material.icons.rounded.Tune
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Slider
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.raidennyx.jarvis.data.JarvisCatalogs
import com.raidennyx.jarvis.data.JarvisUiState
import com.raidennyx.jarvis.data.StudioTrack
import com.raidennyx.jarvis.ui.theme.LocalJarvisPalette
import com.raidennyx.jarvis.util.TextFormatters

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun StudioScreen(
    state: JarvisUiState,
    onGenerateOrEdit: (prompt: String, model: String, format: String) -> Unit,
    onCancelEdit: () -> Unit,
    onRefreshLibrary: () -> Unit,
    onPlayTrack: (StudioTrack) -> Unit,
    onTogglePlayPause: () -> Unit,
    onSeek: (Long) -> Unit,
    onPrevTrack: () -> Unit,
    onNextTrack: () -> Unit,
    onClosePlayer: () -> Unit,
    onToggleLyrics: () -> Unit,
    onDownloadTrack: (StudioTrack) -> Unit,
    onRemixTrack: (StudioTrack) -> Unit,
    onDeleteTrack: (StudioTrack) -> Unit,
    onOpenSettings: () -> Unit = {}
) {
    val palette = LocalJarvisPalette.current
    var prompt by remember { mutableStateOf("") }
    var selectedModel by remember(state.lyriaModel) { mutableStateOf(state.lyriaModel) }
    var selectedFormat by remember { mutableStateOf("mp3") }

    val editTrack = state.studioEditTrack
    val effectiveModel = if (editTrack != null) "lyria-4" else selectedModel
    val wavAllowed = effectiveModel == "lyria-4"
    val effectiveFormat = if (wavAllowed) selectedFormat else "mp3"
    val hasGeminiKey = "gemini" in state.serverConfig.configuredProviders || "gemini" in state.savedProviders

    LazyColumn(
        modifier = Modifier.fillMaxSize(),
        contentPadding = PaddingValues(14.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp)
    ) {
        if (!hasGeminiKey) {
            item {
                Card(
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = palette.warn.copy(alpha = 0.12f)),
                    border = BorderStroke(1.dp, palette.warn.copy(alpha = 0.4f))
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Text(
                            text = "Add a Gemini API key in Settings to generate tracks with Lyria 4.",
                            style = MaterialTheme.typography.bodySmall,
                            color = palette.textPrimary,
                            modifier = Modifier.weight(1f)
                        )
                        Spacer(Modifier.width(8.dp))
                        Surface(
                            shape = RoundedCornerShape(10.dp),
                            color = palette.warn,
                            modifier = Modifier.clickable(onClick = onOpenSettings)
                        ) {
                            Text(
                                "Settings",
                                style = MaterialTheme.typography.labelSmall.copy(fontWeight = FontWeight.Bold),
                                color = androidx.compose.ui.graphics.Color.Black,
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp)
                            )
                        }
                    }
                }
            }
        }
        item {
            Card(
                shape = RoundedCornerShape(20.dp),
                colors = CardDefaults.cardColors(containerColor = palette.surface),
                border = BorderStroke(1.dp, palette.border)
            ) {
                Column(modifier = Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Icon(Icons.Rounded.AutoAwesome, contentDescription = null, tint = palette.accent, modifier = Modifier.size(20.dp))
                        Spacer(Modifier.width(8.dp))
                        Text(
                            text = if (editTrack != null) "Lyria 4 Remix Studio" else "Music Studio · Lyria 4",
                            style = MaterialTheme.typography.titleMedium.copy(fontWeight = FontWeight.SemiBold),
                            color = palette.textPrimary
                        )
                    }

                    AnimatedVisibility(visible = editTrack != null) {
                        Surface(
                            shape = RoundedCornerShape(10.dp),
                            color = palette.accentSoft,
                            border = BorderStroke(1.dp, palette.accent.copy(alpha = 0.4f))
                        ) {
                            Row(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(horizontal = 10.dp, vertical = 6.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Text(
                                    "Remixing: ${editTrack?.title.orEmpty()}",
                                    style = MaterialTheme.typography.labelMedium,
                                    color = palette.accent,
                                    modifier = Modifier.weight(1f),
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                                IconButton(onClick = onCancelEdit, modifier = Modifier.size(26.dp)) {
                                    Icon(Icons.Rounded.Close, contentDescription = "Cancel remix", tint = palette.accent, modifier = Modifier.size(16.dp))
                                }
                            }
                        }
                    }

                    OutlinedTextField(
                        value = prompt,
                        onValueChange = { prompt = it },
                        modifier = Modifier.fillMaxWidth(),
                        minLines = 2,
                        maxLines = 4,
                        placeholder = {
                            Text(
                                if (editTrack != null) "e.g. Make the chorus louder with electric guitar…"
                                else "e.g. Dreamy anime night-drive synthwave, warm piano intro, 118 BPM"
                            )
                        },
                        shape = RoundedCornerShape(14.dp)
                    )

                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(8.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        JarvisCatalogs.LYRIA_MODELS.forEach { (id, label) ->
                            FilterChip(
                                selected = effectiveModel == id,
                                enabled = editTrack == null || id == "lyria-4",
                                onClick = { selectedModel = id },
                                label = { Text(label.substringBefore(" ·"), fontSize = 12.sp) }
                            )
                        }
                        Spacer(Modifier.width(4.dp))
                        FilterChip(
                            selected = effectiveFormat == "mp3",
                            onClick = { selectedFormat = "mp3" },
                            label = { Text("MP3", fontSize = 12.sp) }
                        )
                        FilterChip(
                            selected = effectiveFormat == "wav",
                            enabled = wavAllowed,
                            onClick = { selectedFormat = "wav" },
                            label = { Text("WAV", fontSize = 12.sp) }
                        )
                    }

                    Button(
                        onClick = {
                            onGenerateOrEdit(prompt, effectiveModel, effectiveFormat)
                            if (prompt.isNotBlank()) prompt = ""
                        },
                        enabled = !state.studioGenerating && prompt.isNotBlank(),
                        modifier = Modifier.fillMaxWidth(),
                        shape = RoundedCornerShape(14.dp)
                    ) {
                        if (state.studioGenerating) {
                            CircularProgressIndicator(
                                modifier = Modifier.size(16.dp),
                                strokeWidth = 2.dp,
                                color = MaterialTheme.colorScheme.onPrimary
                            )
                            Spacer(Modifier.width(8.dp))
                            Text("Composing…")
                        } else {
                            Icon(Icons.Rounded.MusicNote, contentDescription = null, modifier = Modifier.size(18.dp))
                            Spacer(Modifier.width(6.dp))
                            Text(if (editTrack != null) "Apply Remix" else "Generate Track")
                        }
                    }

                    if (state.studioStatus.isNotBlank()) {
                        Text(
                            text = state.studioStatus,
                            style = MaterialTheme.typography.bodySmall,
                            color = if (state.studioStatusIsError) palette.danger else palette.textMuted
                        )
                    }
                }
            }
        }

        state.activeTrack?.let { active ->
            item {
                Card(
                    shape = RoundedCornerShape(20.dp),
                    colors = CardDefaults.cardColors(containerColor = palette.surfaceStrong),
                    border = BorderStroke(1.dp, palette.accent.copy(alpha = 0.45f))
                ) {
                    Column(modifier = Modifier.padding(14.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Column(modifier = Modifier.weight(1f)) {
                                Text(
                                    text = active.title,
                                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold),
                                    color = palette.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                                Text(
                                    text = "${active.model} · ${active.ext.uppercase()} · ${TextFormatters.formatBytes(active.size)}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = palette.textMuted
                                )
                            }
                            if (active.lyrics.isNotBlank()) {
                                IconButton(onClick = onToggleLyrics) {
                                    Icon(Icons.Rounded.Lyrics, contentDescription = "Lyrics", tint = if (state.lyricsVisible) palette.accent else palette.textMuted)
                                }
                            }
                            IconButton(onClick = { onDownloadTrack(active) }) {
                                Icon(Icons.Rounded.Download, contentDescription = "Save to Downloads", tint = palette.textPrimary)
                            }
                            IconButton(onClick = onClosePlayer) {
                                Icon(Icons.Rounded.Close, contentDescription = "Close player", tint = palette.textMuted)
                            }
                        }
                        val dur = state.trackDurMs.coerceAtLeast(1L)
                        Slider(
                            value = (state.trackPosMs.toFloat() / dur.toFloat()).coerceIn(0f, 1f),
                            onValueChange = { frac -> onSeek((frac * dur).toLong()) }
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.SpaceBetween
                        ) {
                            Text(TextFormatters.formatDuration(state.trackPosMs), style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                            Text(TextFormatters.formatDuration(state.trackDurMs), style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                        }
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.Center,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            IconButton(onClick = onPrevTrack) {
                                Icon(Icons.Rounded.SkipPrevious, contentDescription = "Previous", tint = palette.textPrimary)
                            }
                            Surface(
                                shape = RoundedCornerShape(999.dp),
                                color = palette.accent,
                                modifier = Modifier
                                    .size(48.dp)
                                    .clickable(onClick = onTogglePlayPause)
                            ) {
                                Box(contentAlignment = Alignment.Center) {
                                    Icon(
                                        if (state.trackPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                                        contentDescription = "Play/Pause",
                                        tint = MaterialTheme.colorScheme.onPrimary
                                    )
                                }
                            }
                            IconButton(onClick = onNextTrack) {
                                Icon(Icons.Rounded.SkipNext, contentDescription = "Next", tint = palette.textPrimary)
                            }
                        }
                        AnimatedVisibility(visible = state.lyricsVisible && active.lyrics.isNotBlank()) {
                            Surface(
                                modifier = Modifier
                                    .fillMaxWidth()
                                    .padding(top = 8.dp),
                                shape = RoundedCornerShape(12.dp),
                                color = palette.surface,
                                border = BorderStroke(1.dp, palette.border)
                            ) {
                                Text(
                                    text = active.lyrics,
                                    style = MaterialTheme.typography.bodySmall.copy(lineHeight = 19.sp),
                                    color = palette.textPrimary,
                                    modifier = Modifier.padding(12.dp)
                                )
                            }
                        }
                    }
                }
            }
        }

        item {
            Row(
                modifier = Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    "Studio Library (${state.studioTracks.size})",
                    style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                    color = palette.textPrimary
                )
                IconButton(onClick = onRefreshLibrary) {
                    Icon(Icons.Rounded.Refresh, contentDescription = "Refresh library", tint = palette.accent)
                }
            }
        }

        if (state.studioTracks.isEmpty()) {
            item {
                Card(
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = palette.surface),
                    border = BorderStroke(1.dp, palette.border)
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(24.dp),
                        horizontalAlignment = Alignment.CenterHorizontally
                    ) {
                        Icon(Icons.Rounded.MusicNote, contentDescription = null, tint = palette.textMuted, modifier = Modifier.size(32.dp))
                        Spacer(Modifier.height(8.dp))
                        Text("No tracks created yet", color = palette.textPrimary, fontWeight = FontWeight.Medium)
                        Text(
                            "Generate a song above or ask Jarvis in chat. Tracks cache locally on this device.",
                            style = MaterialTheme.typography.bodySmall,
                            color = palette.textMuted
                        )
                    }
                }
            }
        } else {
            items(state.studioTracks, key = { it.id }) { track ->
                val isCurrent = state.activeTrack?.id == track.id
                Card(
                    shape = RoundedCornerShape(16.dp),
                    colors = CardDefaults.cardColors(containerColor = if (isCurrent) palette.surfaceStrong else palette.surface),
                    border = BorderStroke(1.dp, if (isCurrent) palette.accent.copy(alpha = 0.5f) else palette.border),
                    modifier = Modifier.clickable { onPlayTrack(track) }
                ) {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(horizontal = 12.dp, vertical = 10.dp),
                        verticalAlignment = Alignment.CenterVertically
                    ) {
                        Box(
                            modifier = Modifier
                                .size(40.dp)
                                .clip(RoundedCornerShape(12.dp))
                                .background(palette.accentSoft),
                            contentAlignment = Alignment.Center
                        ) {
                            Icon(
                                if (isCurrent && state.trackPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                                contentDescription = "Play",
                                tint = palette.accent
                            )
                        }
                        Spacer(Modifier.width(10.dp))
                        Column(modifier = Modifier.weight(1f)) {
                            Text(
                                text = track.title,
                                style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                                color = palette.textPrimary,
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis
                            )
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                Text(
                                    text = "${track.model} · ${track.ext.uppercase()} · ${TextFormatters.formatBytes(track.size)}",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = palette.textMuted
                                )
                                if (track.localOnly || track.localPath.isNotBlank()) {
                                    Surface(shape = RoundedCornerShape(6.dp), color = palette.ok.copy(alpha = 0.16f)) {
                                        Text(
                                            if (track.localOnly) "LOCAL" else "CACHED",
                                            fontSize = 9.sp,
                                            fontWeight = FontWeight.Bold,
                                            color = palette.ok,
                                            modifier = Modifier.padding(horizontal = 5.dp, vertical = 1.dp)
                                        )
                                    }
                                }
                            }
                        }
                        if (track.canEdit) {
                            IconButton(onClick = { onRemixTrack(track) }, modifier = Modifier.size(34.dp)) {
                                Icon(Icons.Rounded.Tune, contentDescription = "Remix", tint = palette.accent, modifier = Modifier.size(18.dp))
                            }
                        }
                        IconButton(onClick = { onDownloadTrack(track) }, modifier = Modifier.size(34.dp)) {
                            Icon(Icons.Rounded.Download, contentDescription = "Save", tint = palette.textMuted, modifier = Modifier.size(18.dp))
                        }
                        IconButton(onClick = { onDeleteTrack(track) }, modifier = Modifier.size(34.dp)) {
                            Icon(Icons.Rounded.DeleteOutline, contentDescription = "Delete", tint = palette.danger, modifier = Modifier.size(18.dp))
                        }
                    }
                }
            }
        }
    }
}
