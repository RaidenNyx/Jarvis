package com.raidennyx.jarvis.ui.components

import android.annotation.SuppressLint
import android.view.ViewGroup
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.compose.animation.AnimatedVisibility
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
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.rounded.AutoAwesome
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.ContentCopy
import androidx.compose.material.icons.rounded.Download
import androidx.compose.material.icons.rounded.GraphicEq
import androidx.compose.material.icons.rounded.Lyrics
import androidx.compose.material.icons.rounded.MusicNote
import androidx.compose.material.icons.rounded.OpenInFull
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Pause
import androidx.compose.material.icons.rounded.PlayArrow
import androidx.compose.material.icons.rounded.Remove
import androidx.compose.material.icons.rounded.SkipNext
import androidx.compose.material.icons.rounded.SkipPrevious
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import coil.compose.AsyncImage
import com.raidennyx.jarvis.data.ChatMessage
import com.raidennyx.jarvis.data.HudPhase
import com.raidennyx.jarvis.data.MediaItem
import com.raidennyx.jarvis.data.MessageRole
import com.raidennyx.jarvis.data.PendingConfirmation
import com.raidennyx.jarvis.data.StudioTrack
import com.raidennyx.jarvis.data.VideoMode
import com.raidennyx.jarvis.ui.theme.LocalJarvisPalette
import com.raidennyx.jarvis.util.TextFormatters

@Composable
fun VoiceOrb(
    phase: HudPhase,
    size: Dp,
    onClick: () -> Unit,
    modifier: Modifier = Modifier
) {
    val palette = LocalJarvisPalette.current
    val transition = rememberInfiniteTransition(label = "orb")
    val pulse by transition.animateFloat(
        initialValue = 0.88f,
        targetValue = 1.08f,
        animationSpec = infiniteRepeatable(
            animation = tween(
                durationMillis = when (phase) {
                    HudPhase.LISTENING, HudPhase.LIVE -> 900
                    HudPhase.THINKING -> 650
                    HudPhase.SPEAKING -> 760
                    else -> 2100
                },
                easing = FastOutSlowInEasing
            ),
            repeatMode = RepeatMode.Reverse
        ),
        label = "pulse"
    )
    val ringSpin by transition.animateFloat(
        initialValue = 0f,
        targetValue = 360f,
        animationSpec = infiniteRepeatable(
            animation = tween(durationMillis = 7000, easing = LinearEasing),
            repeatMode = RepeatMode.Restart
        ),
        label = "spin"
    )
    val coreColor = when (phase) {
        HudPhase.ERROR -> palette.danger
        HudPhase.LIVE -> Color(0xFF10B981)
        HudPhase.LISTENING -> palette.accent
        HudPhase.SPEAKING -> palette.accentSecondary
        else -> palette.accent
    }

    Box(
        contentAlignment = Alignment.Center,
        modifier = modifier
            .size(size)
            .clip(CircleShape)
            .clickable(onClick = onClick)
    ) {
        Canvas(modifier = Modifier.size(size)) {
            val r = this.size.minDimension / 2f
            if (r <= 1f) return@Canvas
            val center = Offset(this.size.width / 2f, this.size.height / 2f)

            drawCircle(
                brush = Brush.radialGradient(
                    colors = listOf(coreColor.copy(alpha = 0.30f), Color.Transparent),
                    center = center,
                    radius = r * pulse
                ),
                radius = r * pulse,
                center = center
            )
            drawArc(
                color = coreColor.copy(alpha = if (phase == HudPhase.IDLE) 0.38f else 0.78f),
                startAngle = ringSpin,
                sweepAngle = 220f,
                useCenter = false,
                topLeft = Offset(center.x - r * 0.78f, center.y - r * 0.78f),
                size = androidx.compose.ui.geometry.Size(r * 1.56f, r * 1.56f),
                style = Stroke(width = 2.4.dp.toPx())
            )
            drawCircle(
                brush = Brush.linearGradient(
                    colors = listOf(coreColor.copy(alpha = 0.92f), palette.accentSecondary.copy(alpha = 0.76f))
                ),
                radius = r * 0.50f * (if (phase == HudPhase.IDLE) 1f else 0.94f + (pulse - 0.88f) * 0.32f),
                center = center
            )
        }
        Icon(
            imageVector = if (phase == HudPhase.LIVE) Icons.Rounded.GraphicEq else Icons.Rounded.AutoAwesome,
            contentDescription = "Voice orb",
            tint = Color.White,
            modifier = Modifier.size(size * 0.25f)
        )
    }
}

@Composable
fun FloatingMiniPlayer(
    activeTrack: StudioTrack?,
    trackPlaying: Boolean,
    activeVideo: MediaItem?,
    videoMode: VideoMode,
    onToggleTrack: () -> Unit,
    onOpenStudio: () -> Unit,
    onCloseTrack: () -> Unit,
    onExpandVideo: () -> Unit,
    onCloseVideo: () -> Unit,
    modifier: Modifier = Modifier
) {
    val palette = LocalJarvisPalette.current
    val showVideo = activeVideo != null && videoMode == VideoMode.MINIMIZED
    val showTrack = activeTrack != null && !showVideo
    if (!showVideo && !showTrack) return

    Surface(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 4.dp)
            .clickable {
                if (showVideo) onExpandVideo() else onOpenStudio()
            },
        shape = RoundedCornerShape(16.dp),
        color = palette.surfaceStrong,
        border = BorderStroke(1.dp, palette.accent.copy(alpha = 0.35f)),
        shadowElevation = 6.dp
    ) {
        Row(
            modifier = Modifier.padding(horizontal = 12.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            Box(
                modifier = Modifier
                    .size(34.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(palette.accentSoft),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    imageVector = if (showVideo) Icons.Rounded.PlayArrow else Icons.Rounded.MusicNote,
                    contentDescription = null,
                    tint = palette.accent,
                    modifier = Modifier.size(19.dp)
                )
            }
            Spacer(Modifier.width(10.dp))
            Column(modifier = Modifier.weight(1f)) {
                Text(
                    text = if (showVideo) activeVideo?.title.orEmpty() else activeTrack?.title.orEmpty(),
                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                    color = palette.textPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    text = if (showVideo) "YouTube · Tap to expand" else "${activeTrack?.model.orEmpty()} · ${if (trackPlaying) "Playing" else "Paused"}",
                    style = MaterialTheme.typography.labelSmall,
                    color = palette.textMuted,
                    maxLines = 1
                )
            }
            if (showVideo) {
                IconButton(onClick = onExpandVideo, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.OpenInFull, contentDescription = "Expand", tint = palette.textPrimary)
                }
                IconButton(onClick = onCloseVideo, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.Close, contentDescription = "Close", tint = palette.textMuted)
                }
            } else {
                IconButton(onClick = onToggleTrack, modifier = Modifier.size(36.dp)) {
                    Icon(
                        if (trackPlaying) Icons.Rounded.Pause else Icons.Rounded.PlayArrow,
                        contentDescription = "Play/Pause",
                        tint = palette.accent
                    )
                }
                IconButton(onClick = onCloseTrack, modifier = Modifier.size(36.dp)) {
                    Icon(Icons.Rounded.Close, contentDescription = "Close", tint = palette.textMuted)
                }
            }
        }
    }
}

@SuppressLint("SetJavaScriptEnabled")
@Composable
fun InAppVideoSheet(
    video: MediaItem,
    mode: VideoMode,
    hasQueue: Boolean,
    onSetMode: (VideoMode) -> Unit,
    onPrev: () -> Unit,
    onNext: () -> Unit,
    onOpenExternal: (String) -> Unit,
    modifier: Modifier = Modifier
) {
    val palette = LocalJarvisPalette.current
    if (mode == VideoMode.CLOSED || mode == VideoMode.MINIMIZED) return
    val embedUrl = remember(video.id) {
        val safeId = video.id.replace(Regex("[^A-Za-z0-9_-]"), "")
        "https://www.youtube-nocookie.com/embed/$safeId?autoplay=1&rel=0&playsinline=1"
    }

    Card(
        modifier = modifier
            .fillMaxWidth()
            .padding(horizontal = if (mode == VideoMode.MAXIMIZED) 6.dp else 12.dp, vertical = 6.dp),
        shape = RoundedCornerShape(18.dp),
        colors = CardDefaults.cardColors(containerColor = palette.surface),
        border = BorderStroke(1.dp, palette.border),
        elevation = CardDefaults.cardElevation(defaultElevation = 10.dp)
    ) {
        Column {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(horizontal = 10.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = video.title,
                    style = MaterialTheme.typography.labelLarge,
                    color = palette.textPrimary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.weight(1f)
                )
                IconButton(onClick = { onOpenExternal(video.url.ifBlank { "https://www.youtube.com/watch?v=${video.id}" }) }, modifier = Modifier.size(32.dp)) {
                    Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = "Open in YouTube", tint = palette.textMuted, modifier = Modifier.size(18.dp))
                }
                IconButton(onClick = { onSetMode(VideoMode.MINIMIZED) }, modifier = Modifier.size(32.dp)) {
                    Icon(Icons.Rounded.Remove, contentDescription = "Minimize", tint = palette.textMuted, modifier = Modifier.size(18.dp))
                }
                IconButton(
                    onClick = { onSetMode(if (mode == VideoMode.MAXIMIZED) VideoMode.NORMAL else VideoMode.MAXIMIZED) },
                    modifier = Modifier.size(32.dp)
                ) {
                    Icon(Icons.Rounded.OpenInFull, contentDescription = "Toggle size", tint = palette.accent, modifier = Modifier.size(18.dp))
                }
                IconButton(onClick = { onSetMode(VideoMode.CLOSED) }, modifier = Modifier.size(32.dp)) {
                    Icon(Icons.Rounded.Close, contentDescription = "Close", tint = palette.danger, modifier = Modifier.size(18.dp))
                }
            }
            AndroidView(
                modifier = Modifier
                    .fillMaxWidth()
                    .aspectRatio(if (mode == VideoMode.MAXIMIZED) 16f / 11f else 16f / 9f)
                    .background(Color.Black),
                factory = { ctx ->
                    WebView(ctx).apply {
                        layoutParams = ViewGroup.LayoutParams(
                            ViewGroup.LayoutParams.MATCH_PARENT,
                            ViewGroup.LayoutParams.MATCH_PARENT
                        )
                        settings.javaScriptEnabled = true
                        settings.domStorageEnabled = true
                        settings.mediaPlaybackRequiresUserGesture = false
                        webChromeClient = WebChromeClient()
                        webViewClient = object : WebViewClient() {
                            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                                val host = request?.url?.host.orEmpty().lowercase()
                                val allow = host.endsWith("youtube-nocookie.com") || host.endsWith("youtube.com") || host.endsWith("googlevideo.com")
                                return !allow
                            }
                        }
                        loadUrl(embedUrl)
                    }
                },
                update = { webView ->
                    if (webView.url != embedUrl) webView.loadUrl(embedUrl)
                }
            )
            if (hasQueue) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 10.dp, vertical = 4.dp),
                    horizontalArrangement = Arrangement.Center,
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    TextButton(onClick = onPrev) {
                        Icon(Icons.Rounded.SkipPrevious, contentDescription = null, modifier = Modifier.size(18.dp))
                        Spacer(Modifier.width(4.dp))
                        Text("Prev")
                    }
                    Spacer(Modifier.width(12.dp))
                    TextButton(onClick = onNext) {
                        Text("Next")
                        Spacer(Modifier.width(4.dp))
                        Icon(Icons.Rounded.SkipNext, contentDescription = null, modifier = Modifier.size(18.dp))
                    }
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun ChatBubble(
    msg: ChatMessage,
    onOpenUrl: (String) -> Unit,
    onPlayTrack: (StudioTrack) -> Unit,
    onDownloadTrack: (StudioTrack) -> Unit,
    onRemixTrack: (StudioTrack) -> Unit,
    onFeedback: (String) -> Unit
) {
    val palette = LocalJarvisPalette.current
    val clipboard = LocalClipboardManager.current
    val isUser = msg.role == MessageRole.USER
    var showTraces by remember { mutableStateOf(false) }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(vertical = 3.dp),
        horizontalAlignment = if (isUser) Alignment.End else Alignment.Start
    ) {
        Surface(
            modifier = Modifier.widthIn(max = 320.dp),
            shape = RoundedCornerShape(
                topStart = 18.dp,
                topEnd = 18.dp,
                bottomStart = if (isUser) 18.dp else 5.dp,
                bottomEnd = if (isUser) 5.dp else 18.dp
            ),
            color = if (isUser) palette.accentSoft else palette.surface,
            border = BorderStroke(1.dp, if (isUser) palette.accent.copy(alpha = 0.4f) else palette.border)
        ) {
            Column(modifier = Modifier.padding(horizontal = 13.dp, vertical = 9.dp)) {
                if (msg.attachmentNames.isNotEmpty()) {
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(4.dp),
                        modifier = Modifier.padding(bottom = 6.dp)
                    ) {
                        msg.attachmentNames.forEach { name ->
                            Surface(
                                shape = RoundedCornerShape(8.dp),
                                color = palette.surfaceStrong,
                                border = BorderStroke(1.dp, palette.border)
                            ) {
                                Text(
                                    "📎 $name",
                                    style = MaterialTheme.typography.labelSmall,
                                    color = palette.textMuted,
                                    modifier = Modifier.padding(horizontal = 7.dp, vertical = 3.dp),
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                    }
                }

                if (msg.text.isNotBlank()) {
                    Text(
                        text = msg.text,
                        style = MaterialTheme.typography.bodyMedium.copy(lineHeight = 20.sp),
                        color = palette.textPrimary
                    )
                } else if (msg.isStreaming) {
                    Text("Thinking…", style = MaterialTheme.typography.bodySmall, color = palette.textMuted)
                }

                if (msg.images.isNotEmpty()) {
                    Spacer(Modifier.height(8.dp))
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        msg.images.forEach { img ->
                            AsyncImage(
                                model = img.thumbnail.ifBlank { img.url },
                                contentDescription = img.title,
                                contentScale = ContentScale.Crop,
                                modifier = Modifier
                                    .size(width = 136.dp, height = 96.dp)
                                    .clip(RoundedCornerShape(10.dp))
                                    .border(1.dp, palette.border, RoundedCornerShape(10.dp))
                                    .clickable { onOpenUrl(img.url) }
                            )
                        }
                    }
                }

                msg.track?.let { track ->
                    Spacer(Modifier.height(8.dp))
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = palette.surfaceStrong,
                        border = BorderStroke(1.dp, palette.accent.copy(alpha = 0.35f))
                    ) {
                        Column(modifier = Modifier.padding(10.dp)) {
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Icon(Icons.Rounded.MusicNote, contentDescription = null, tint = palette.accent, modifier = Modifier.size(18.dp))
                                Spacer(Modifier.width(6.dp))
                                Text(
                                    text = track.title,
                                    style = MaterialTheme.typography.bodyMedium.copy(fontWeight = FontWeight.SemiBold),
                                    color = palette.textPrimary,
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis,
                                    modifier = Modifier.weight(1f)
                                )
                            }
                            Text(
                                text = "${track.model} · ${track.ext.uppercase()} · ${TextFormatters.formatBytes(track.size)}",
                                style = MaterialTheme.typography.labelSmall,
                                color = palette.textMuted
                            )
                            Spacer(Modifier.height(6.dp))
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                OutlinedButton(onClick = { onPlayTrack(track) }, modifier = Modifier.height(32.dp), contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 10.dp)) {
                                    Icon(Icons.Rounded.PlayArrow, null, modifier = Modifier.size(15.dp))
                                    Spacer(Modifier.width(3.dp))
                                    Text("Play", fontSize = 11.sp)
                                }
                                OutlinedButton(onClick = { onDownloadTrack(track) }, modifier = Modifier.height(32.dp), contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 10.dp)) {
                                    Icon(Icons.Rounded.Download, null, modifier = Modifier.size(15.dp))
                                    Spacer(Modifier.width(3.dp))
                                    Text("Save", fontSize = 11.sp)
                                }
                                if (track.canEdit) {
                                    OutlinedButton(onClick = { onRemixTrack(track) }, modifier = Modifier.height(32.dp), contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 10.dp)) {
                                        Icon(Icons.Rounded.Lyrics, null, modifier = Modifier.size(15.dp))
                                        Spacer(Modifier.width(3.dp))
                                        Text("Remix", fontSize = 11.sp)
                                    }
                                }
                            }
                        }
                    }
                }

                msg.launchAction?.let { launch ->
                    Spacer(Modifier.height(8.dp))
                    Surface(
                        shape = RoundedCornerShape(12.dp),
                        color = palette.surfaceStrong,
                        border = BorderStroke(1.dp, palette.border)
                    ) {
                        Column(modifier = Modifier.padding(10.dp)) {
                            if (launch.note.isNotBlank()) {
                                Text(launch.note, style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                                Spacer(Modifier.height(4.dp))
                            }
                            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                if (launch.prompt.isNotBlank()) {
                                    OutlinedButton(
                                        onClick = {
                                            clipboard.setText(AnnotatedString(launch.prompt))
                                            onFeedback("Prompt copied to clipboard.")
                                        },
                                        modifier = Modifier.height(34.dp),
                                        contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 10.dp)
                                    ) {
                                        Icon(Icons.Rounded.ContentCopy, null, modifier = Modifier.size(14.dp))
                                        Spacer(Modifier.width(4.dp))
                                        Text("Copy Prompt", fontSize = 11.sp)
                                    }
                                }
                                Button(
                                    onClick = { onOpenUrl(launch.url) },
                                    modifier = Modifier.height(34.dp),
                                    contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 12.dp)
                                ) {
                                    Text(launch.label, fontSize = 11.sp, maxLines = 1)
                                    Spacer(Modifier.width(4.dp))
                                    Icon(Icons.AutoMirrored.Rounded.OpenInNew, null, modifier = Modifier.size(14.dp))
                                }
                            }
                        }
                    }
                }

                if (msg.sources.isNotEmpty()) {
                    Spacer(Modifier.height(8.dp))
                    FlowRow(
                        horizontalArrangement = Arrangement.spacedBy(6.dp),
                        verticalArrangement = Arrangement.spacedBy(5.dp)
                    ) {
                        msg.sources.forEach { src ->
                            Surface(
                                shape = RoundedCornerShape(999.dp),
                                color = palette.surfaceStrong,
                                border = BorderStroke(1.dp, palette.border),
                                modifier = Modifier.clickable { onOpenUrl(src.url) }
                            ) {
                                Text(
                                    text = src.source.ifBlank { src.title.take(22) },
                                    style = MaterialTheme.typography.labelSmall,
                                    color = palette.accent,
                                    modifier = Modifier.padding(horizontal = 9.dp, vertical = 4.dp),
                                    maxLines = 1
                                )
                            }
                        }
                    }
                }

                if (msg.toolTraces.isNotEmpty()) {
                    Spacer(Modifier.height(4.dp))
                    Text(
                        text = if (showTraces) "Hide tools (${msg.toolTraces.size})" else "Tools used (${msg.toolTraces.size})",
                        style = MaterialTheme.typography.labelSmall,
                        color = palette.textMuted,
                        modifier = Modifier.clickable { showTraces = !showTraces }
                    )
                    AnimatedVisibility(visible = showTraces) {
                        Column(modifier = Modifier.padding(top = 4.dp)) {
                            msg.toolTraces.forEach { trace ->
                                Text("• $trace", style = MaterialTheme.typography.labelSmall, color = palette.textMuted)
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun ConfirmationCard(
    pending: PendingConfirmation,
    onDecision: (approved: Boolean, allowAlways: Boolean) -> Unit
) {
    val palette = LocalJarvisPalette.current
    Card(
        modifier = Modifier
            .fillMaxWidth()
            .padding(horizontal = 12.dp, vertical = 6.dp),
        shape = RoundedCornerShape(16.dp),
        colors = CardDefaults.cardColors(containerColor = palette.surfaceStrong),
        border = BorderStroke(1.dp, palette.warn.copy(alpha = 0.65f))
    ) {
        Column(modifier = Modifier.padding(12.dp)) {
            Text(
                text = "Permission required: ${pending.toolCalls.joinToString { it.name }}",
                style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.SemiBold),
                color = palette.warn
            )
            Spacer(Modifier.height(4.dp))
            pending.toolCalls.forEach { tc ->
                Text(
                    text = "${tc.name}(${tc.inputSummary})",
                    style = MaterialTheme.typography.bodySmall,
                    color = palette.textMuted,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis
                )
            }
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(
                    onClick = { onDecision(true, false) },
                    colors = ButtonDefaults.buttonColors(containerColor = palette.ok)
                ) {
                    Text("Approve", fontSize = 12.sp)
                }
                OutlinedButton(onClick = { onDecision(true, true) }) {
                    Text("Always Allow", fontSize = 12.sp)
                }
                OutlinedButton(onClick = { onDecision(false, false) }) {
                    Text("Deny", fontSize = 12.sp, color = palette.danger)
                }
            }
        }
    }
}
