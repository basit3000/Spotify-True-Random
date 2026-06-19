package com.basit.truerandom

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Logout
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

class MainActivity : ComponentActivity() {

    private val viewModel: MainViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme {
                AppScreen(viewModel)
            }
        }
        handleRedirect(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleRedirect(intent)
    }

    private fun handleRedirect(intent: Intent?) {
        val data: Uri = intent?.data ?: return
        if (data.scheme != Uri.parse(Config.REDIRECT_URI).scheme) return
        viewModel.onRedirect(
            code = data.getQueryParameter("code"),
            error = data.getQueryParameter("error"),
        )
    }
}

private fun formatMs(ms: Int): String {
    val s = (ms / 1000).coerceAtLeast(0)
    return "${s / 60}:${(s % 60).toString().padStart(2, '0')}"
}

private fun formatSkipLabel(seconds: Int): String = when (seconds) {
    0 -> "Off"
    60 -> "1:00"
    90 -> "1:30"
    120 -> "2:00"
    180 -> "3:00"
    else -> "${seconds}s"
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun AppScreen(viewModel: MainViewModel) {
    val context = LocalContext.current
    val state = viewModel.state

    LaunchedEffect(state.error) {
        state.error?.let {
            Toast.makeText(context, it, Toast.LENGTH_LONG).show()
            viewModel.clearError()
        }
    }

    Scaffold(
        topBar = {
            TopAppBar(
                title = { Text("Spotify True Random") },
                actions = {
                    if (state.loggedIn) {
                        IconButton(onClick = { viewModel.loadPlaylists() }) {
                            Icon(Icons.Filled.Refresh, contentDescription = "Refresh")
                        }
                        IconButton(onClick = { viewModel.logout() }) {
                            Icon(Icons.Filled.Logout, contentDescription = "Log out")
                        }
                    }
                },
            )
        },
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(16.dp),
        ) {
            if (Config.CLIENT_ID == "PUT_YOUR_CLIENT_ID_HERE") {
                Text(
                    "Set your Client ID in Config.kt before using the app.",
                    color = MaterialTheme.colorScheme.error,
                    fontWeight = FontWeight.Bold,
                )
                Spacer(Modifier.height(12.dp))
            }

            state.status?.let {
                Text(it, style = MaterialTheme.typography.bodyMedium)
                Spacer(Modifier.height(8.dp))
            }

            if (!state.loggedIn) {
                LoggedOut(onLogin = {
                    val url = viewModel.authorizeUrl()
                    CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse(url))
                })
            } else {
                PlaybackControls(
                    nowPlaying = state.nowPlaying,
                    skipAfterSeconds = state.skipAfterSeconds,
                    onSkip = viewModel::skipNext,
                    onSkipAfterChange = viewModel::setSkipAfterSeconds,
                )
                Spacer(Modifier.height(12.dp))
                PlaylistList(state, onPlay = viewModel::play)
            }

            if (state.loading) {
                Spacer(Modifier.height(16.dp))
                CircularProgressIndicator()
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun PlaybackControls(
    nowPlaying: PlaybackInfo?,
    skipAfterSeconds: Int,
    onSkip: () -> Unit,
    onSkipAfterChange: (Int) -> Unit,
) {
    Card(modifier = Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            Text("Now playing", style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
            Spacer(Modifier.height(8.dp))
            if (nowPlaying != null) {
                Text(nowPlaying.trackName, style = MaterialTheme.typography.titleMedium)
                Text(nowPlaying.artistNames, style = MaterialTheme.typography.bodySmall)
                Text(
                    "${formatMs(nowPlaying.progressMs)} / ${formatMs(nowPlaying.durationMs)}",
                    style = MaterialTheme.typography.bodySmall,
                )
            } else {
                Text(
                    "Nothing playing — open Spotify or start a playlist below.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
            Spacer(Modifier.height(12.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedButton(onClick = onSkip) {
                    Icon(Icons.Filled.SkipNext, contentDescription = null)
                    Spacer(Modifier.width(4.dp))
                    Text("Skip")
                }
            }
            Spacer(Modifier.height(12.dp))
            Text("Auto-skip after", style = MaterialTheme.typography.labelLarge)
            Spacer(Modifier.height(6.dp))
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf(0, 60, 90, 120, 180).forEach { sec ->
                    FilterChip(
                        selected = skipAfterSeconds == sec,
                        onClick = { onSkipAfterChange(sec) },
                        label = { Text(formatSkipLabel(sec)) },
                    )
                }
            }
            if (skipAfterSeconds > 0) {
                Spacer(Modifier.height(4.dp))
                Text(
                    "Each track skips automatically at ${formatSkipLabel(skipAfterSeconds)}.",
                    style = MaterialTheme.typography.bodySmall,
                )
            }
        }
    }
}

@Composable
private fun LoggedOut(onLogin: () -> Unit) {
    Column(
        modifier = Modifier.fillMaxSize(),
        horizontalAlignment = Alignment.CenterHorizontally,
        verticalArrangement = Arrangement.Center,
    ) {
        Text(
            "Play your playlists in truly random order.",
            style = MaterialTheme.typography.titleMedium,
        )
        Spacer(Modifier.height(8.dp))
        Text(
            "Pick a playlist and it shuffles with a cryptographically-strong " +
                "random order on whatever device your Spotify is playing on.",
            style = MaterialTheme.typography.bodyMedium,
        )
        Spacer(Modifier.height(24.dp))
        Button(onClick = onLogin) { Text("Log in with Spotify") }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun PlaylistList(state: UiState, onPlay: (Playlist) -> Unit) {
    if (state.playlists.isEmpty() && !state.loading) {
        Text("No playlists you own were found.")
        return
    }
    Text(
        "Tap a playlist to shuffle & play:",
        style = MaterialTheme.typography.titleSmall,
        fontWeight = FontWeight.Bold,
    )
    Spacer(Modifier.height(8.dp))
    LazyColumn(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        items(state.playlists) { p ->
            Card(
                modifier = Modifier.fillMaxWidth(),
                onClick = { onPlay(p) },
            ) {
                Column(Modifier.padding(16.dp)) {
                    Text(p.name, style = MaterialTheme.typography.titleMedium)
                    Text(
                        if (p.total >= 0) "${p.total} tracks" else "tap to play",
                        style = MaterialTheme.typography.bodySmall,
                    )
                }
            }
        }
    }
}
