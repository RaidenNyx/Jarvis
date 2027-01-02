package com.raidennyx.jarvis.ui.screens

import android.annotation.SuppressLint
import android.os.Handler
import android.os.Looper
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import org.json.JSONObject
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.rounded.ArrowBack
import androidx.compose.material.icons.automirrored.rounded.OpenInNew
import androidx.compose.material.icons.rounded.Close
import androidx.compose.material.icons.rounded.Refresh
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import com.raidennyx.jarvis.ui.theme.LocalJarvisPalette

private const val KOKORO_ORIGIN = "https://raidennyx.github.io/kokoro"
private val KokoroCrimson = Color(0xFFC84646)

private data class KokoroSectionLink(val id: String, val label: String, val path: String)

private val KOKORO_LINKS = listOf(
    KokoroSectionLink("home", "Home", "/"),
    KokoroSectionLink("discover", "Discover", "/discover"),
    KokoroSectionLink("anime", "Anime", "/anime"),
    KokoroSectionLink("music", "Music 心", "/music"),
    KokoroSectionLink("library", "Library", "/library"),
    KokoroSectionLink("dashboard", "Dashboard", "/library?view=dashboard&tab=watching"),
    KokoroSectionLink("community", "Community", "/community"),
    KokoroSectionLink("search", "Search", "/search"),
    KokoroSectionLink("account", "Account", "/login")
)

private fun sanitizeKokoroUrl(raw: String): String {
    val clean = raw.trim()
    return if (clean.startsWith(KOKORO_ORIGIN, ignoreCase = true)) clean else "$KOKORO_ORIGIN/"
}

private class KokoroAuthBridge(private val onRequestSignIn: () -> Unit) {
    private val mainHandler = Handler(Looper.getMainLooper())

    @JavascriptInterface
    fun requestGoogleSignIn() {
        mainHandler.post { onRequestSignIn() }
    }

    @JavascriptInterface
    fun isNativeAuthAvailable(): Boolean = true
}

@SuppressLint("SetJavaScriptEnabled", "JavascriptInterface")
@Composable
fun KokoroHubScreen(
    targetUrl: String,
    kokoroAuthResult: Pair<String?, String?>? = null,
    onRequestGoogleSignIn: () -> Unit = {},
    onConsumeAuthResult: () -> Unit = {},
    onNavigateSection: (String) -> Unit,
    onOpenExternal: (String) -> Unit,
    onClose: () -> Unit
) {
    val palette = LocalJarvisPalette.current
    val safeUrl = remember(targetUrl) { sanitizeKokoroUrl(targetUrl) }
    var currentUrl by remember(safeUrl) { mutableStateOf(safeUrl) }
    var loadProgress by remember { mutableIntStateOf(0) }
    val webViewRef = remember { mutableStateOf<WebView?>(null) }

    LaunchedEffect(kokoroAuthResult) {
        val result = kokoroAuthResult ?: return@LaunchedEffect
        val wv = webViewRef.value
        val (token, err) = result
        if (wv != null) {
            val js = if (!token.isNullOrBlank()) {
                "window.__kokoroNativeGoogleToken && window.__kokoroNativeGoogleToken(${JSONObject.quote(token)});"
            } else {
                "window.__kokoroNativeGoogleError && window.__kokoroNativeGoogleError(${JSONObject.quote(err ?: "Google Sign-In failed.")});"
            }
            wv.evaluateJavascript(js, null)
        }
        onConsumeAuthResult()
    }

    DisposableEffect(Unit) {
        onDispose {
            webViewRef.value?.let { wv ->
                runCatching {
                    wv.removeJavascriptInterface("JarvisKokoroBridge")
                    wv.stopLoading()
                    wv.destroy()
                }
            }
            webViewRef.value = null
        }
    }

    val activeSection = remember(currentUrl) {
        when {
            currentUrl.contains("/discover") -> "discover"
            currentUrl.contains("/anime") -> "anime"
            currentUrl.contains("/music") -> "music"
            currentUrl.contains("view=dashboard") -> "dashboard"
            currentUrl.contains("/library") -> "library"
            currentUrl.contains("/community") -> "community"
            currentUrl.contains("/search") -> "search"
            currentUrl.contains("/login") || currentUrl.contains("/settings") -> "account"
            else -> "home"
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .background(palette.background)
            .navigationBarsPadding()
    ) {
        Surface(
            color = palette.surface,
            border = BorderStroke(0.5.dp, palette.border)
        ) {
            Column(modifier = Modifier.statusBarsPadding()) {
                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 8.dp, vertical = 6.dp),
                    verticalAlignment = Alignment.CenterVertically
                ) {
                    IconButton(
                        onClick = {
                            val wv = webViewRef.value
                            if (wv != null && wv.canGoBack()) wv.goBack() else onClose()
                        },
                        modifier = Modifier.size(34.dp)
                    ) {
                        Icon(Icons.AutoMirrored.Rounded.ArrowBack, contentDescription = "Back", tint = palette.textPrimary)
                    }
                    Surface(
                        shape = RoundedCornerShape(6.dp),
                        color = KokoroCrimson,
                        modifier = Modifier.size(22.dp)
                    ) {
                        Box(contentAlignment = Alignment.Center) {
                            Text("心", color = Color.White, fontSize = 12.sp, fontWeight = FontWeight.Bold)
                        }
                    }
                    Spacer(Modifier.width(7.dp))
                    Text(
                        text = "KOKORO",
                        style = MaterialTheme.typography.titleSmall.copy(fontWeight = FontWeight.Bold, letterSpacing = 1.2.sp),
                        color = palette.textPrimary,
                        modifier = Modifier.weight(1f)
                    )
                    IconButton(onClick = { webViewRef.value?.reload() }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Rounded.Refresh, contentDescription = "Reload", tint = palette.textMuted, modifier = Modifier.size(19.dp))
                    }
                    IconButton(onClick = { onOpenExternal(currentUrl) }, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.AutoMirrored.Rounded.OpenInNew, contentDescription = "Open in browser", tint = palette.textMuted, modifier = Modifier.size(18.dp))
                    }
                    IconButton(onClick = onClose, modifier = Modifier.size(34.dp)) {
                        Icon(Icons.Rounded.Close, contentDescription = "Close Kokoro", tint = palette.danger, modifier = Modifier.size(20.dp))
                    }
                }

                Row(
                    modifier = Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .padding(start = 10.dp, end = 10.dp, bottom = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(6.dp)
                ) {
                    KOKORO_LINKS.forEach { sec ->
                        val selected = activeSection == sec.id
                        Surface(
                            shape = RoundedCornerShape(999.dp),
                            color = if (selected) KokoroCrimson.copy(alpha = 0.16f) else palette.surfaceStrong,
                            border = BorderStroke(1.dp, if (selected) KokoroCrimson.copy(alpha = 0.65f) else palette.border),
                            modifier = Modifier.clickable {
                                val nextUrl = "$KOKORO_ORIGIN${sec.path}"
                                currentUrl = nextUrl
                                onNavigateSection(nextUrl)
                            }
                        ) {
                            Text(
                                text = sec.label,
                                fontSize = 11.sp,
                                fontWeight = FontWeight.SemiBold,
                                color = if (selected) KokoroCrimson else palette.textMuted,
                                modifier = Modifier.padding(horizontal = 11.dp, vertical = 5.dp)
                            )
                        }
                    }
                }
            }
        }

        if (loadProgress in 1..99) {
            LinearProgressIndicator(
                progress = { loadProgress / 100f },
                color = KokoroCrimson,
                trackColor = palette.surfaceStrong,
                modifier = Modifier.fillMaxWidth()
            )
        }

        AndroidView(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth(),
            factory = { ctx ->
                WebView(ctx).apply {
                    layoutParams = ViewGroup.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT
                    )
                    settings.javaScriptEnabled = true
                    settings.domStorageEnabled = true
                    settings.mediaPlaybackRequiresUserGesture = false
                    settings.loadWithOverviewMode = true
                    settings.useWideViewPort = true
                    settings.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
                    CookieManager.getInstance().setAcceptThirdPartyCookies(this, true)
                    addJavascriptInterface(KokoroAuthBridge(onRequestGoogleSignIn), "JarvisKokoroBridge")
                    webChromeClient = object : WebChromeClient() {
                        override fun onProgressChanged(view: WebView?, newProgress: Int) {
                            loadProgress = newProgress
                        }
                    }
                    webViewClient = object : WebViewClient() {
                        override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                            val uri = request?.url ?: return true
                            val host = uri.host.orEmpty().lowercase()
                            val path = uri.path.orEmpty()
                            if (host == "raidennyx.github.io" && path.startsWith("/kokoro")) {
                                return false
                            }
                            if (host.endsWith("firebaseapp.com") && path.startsWith("/__/auth")) {
                                onRequestGoogleSignIn()
                                return true
                            }
                            onOpenExternal(uri.toString())
                            return true
                        }

                        override fun onPageFinished(view: WebView?, url: String?) {
                            if (!url.isNullOrBlank()) currentUrl = url
                            loadProgress = 100
                        }
                    }
                    tag = safeUrl
                    loadUrl(safeUrl)
                    webViewRef.value = this
                }
            },
            update = { webView ->
                webViewRef.value = webView
                if (webView.tag != safeUrl) {
                    webView.tag = safeUrl
                    webView.loadUrl(safeUrl)
                }
            }
        )
    }
}
