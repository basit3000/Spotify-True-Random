package com.basit.truerandom

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.viewModels
import androidx.browser.customtabs.CustomTabsIntent
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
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
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Logout
import androidx.compose.material.icons.filled.Refresh
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.SkipNext
import androidx.compose.material.icons.filled.Devices
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.TopAppBarDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.basit.truerandom.ui.theme.BgDeep
import com.basit.truerandom.ui.theme.Green
import com.basit.truerandom.ui.theme.Muted
import com.basit.truerandom.ui.theme.Surface
import com.basit.truerandom.ui.theme.SurfaceHigh
import com.basit.truerandom.ui.theme.TrueRandomTheme

class MainActivity : ComponentActivity() {

    private val viewModel: MainViewModel by viewModels()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            TrueRandomTheme {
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

    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(
                Brush.verticalGradient(
                    listOf(Color(0xFF122018), BgDeep, Color(0xFF0A100C))
                )
            )
    ) {
        Scaffold(
            containerColor = Color.Transparent,
            topBar = {
                if (state.loggedIn) {
                    TopAppBar(
                        title = {
                            Text(
                                "True Random",
                                style = MaterialTheme.typography.titleLarge,
                                fontWeight = FontWeight.Bold,
                            )
                        },
                        actions = {
                            IconButton(onClick = {
                                viewModel.loadDevices()
                                viewModel.loadPlaylists()
                            }) {
                                Icon(Icons.Filled.Refresh, contentDescription = "Refresh")
                            }
                            IconButton(onClick = { viewModel.logout() }) {
                                Icon(Icons.Filled.Logout, contentDescription = "Log out")
                            }
                        },
                        colors = TopAppBarDefaults.topAppBarColors(
                            containerColor = Color.Transparent,
                            titleContentColor = MaterialTheme.colorScheme.onBackground,
                            actionIconContentColor = MaterialTheme.colorScheme.onBackground,
                        ),
                    )
                }
            },
        ) { padding ->
            if (!state.loggedIn) {
                LoggedOut(
                    modifier = Modifier
                        .fillMaxSize()
                        .padding(padding)
                        .padding(24.dp),
                    configMissing = Config.CLIENT_ID == "PUT_YOUR_CLIENT_ID_HERE",
                    onLogin = {
                        val url = viewModel.authorizeUrl()
                        CustomTabsIntent.Builder().build().launchUrl(context, Uri.parse(url))
                    },
                )
            } else {
                LoggedIn(
                    state = state,
                    padding = padding,
                    onSkip = viewModel::skipNext,
                    onSkipAfterChange = viewModel::setSkipAfterSeconds,
                    onDeviceSelected = viewModel::selectDevice,
                    onSearch = viewModel::setSearchQuery,
                    onPlay = viewModel::play,
                )
            }
        }
    }
}

@Composable
private fun LoggedOut(
    modifier: Modifier = Modifier,
    configMissing: Boolean,
    onLogin: () -> Unit,
) {
    Column(
        modifier = modifier,
        verticalArrangement = Arrangement.Center,
        horizontalAlignment = Alignment.Start,
    ) {
        Text(
            "SPOTIFY · PREMIUM",
            style = MaterialTheme.typography.labelLarge,
            color = Green,
            fontWeight = FontWeight.Bold,
        )
        Spacer(Modifier.height(10.dp))
        Text(
            "True Random",
            style = MaterialTheme.typography.displayLarge,
            color = MaterialTheme.colorScheme.onBackground,
        )
        Spacer(Modifier.height(12.dp))
        Text(
            "Every track once. Cryptographically shuffled. No Spotify bias.",
            style = MaterialTheme.typography.bodyLarge,
            color = Muted,
        )
        if (configMissing) {
            Spacer(Modifier.height(16.dp))
            Text(
                "Set your Client ID in Config.kt before using the app.",
                color = MaterialTheme.colorScheme.error,
                fontWeight = FontWeight.Bold,
            )
        }
        Spacer(Modifier.height(32.dp))
        Button(
            onClick = onLogin,
            enabled = !configMissing,
            colors = ButtonDefaults.buttonColors(
                containerColor = Green,
                contentColor = Color(0xFF041208),
            ),
            shape = RoundedCornerShape(999.dp),
            modifier = Modifier
                .fillMaxWidth()
                .height(52.dp),
        ) {
            Text("Log in with Spotify", fontWeight = FontWeight.Bold)
        }
    }
}

@Composable
private fun LoggedIn(
    state: UiState,
    padding: PaddingValues,
    onSkip: () -> Unit,
    onSkipAfterChange: (Int) -> Unit,
    onDeviceSelected: (String) -> Unit,
    onSearch: (String) -> Unit,
    onPlay: (Playlist) -> Unit,
) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(padding)
            .padding(horizontal = 16.dp),
    ) {
        state.status?.let {
            Text(
                it,
                style = MaterialTheme.typography.bodySmall,
                color = Green,
                modifier = Modifier.padding(bottom = 8.dp),
            )
        }

        PlaybackControls(
            nowPlaying = state.nowPlaying,
            skipAfterSeconds = state.skipAfterSeconds,
            onSkip = onSkip,
            onSkipAfterChange = onSkipAfterChange,
        )
        Spacer(Modifier.height(12.dp))

        DevicePicker(
            devices = state.devices,
            selectedDeviceId = state.selectedDeviceId,
            onSelected = onDeviceSelected,
        )
        Spacer(Modifier.height(12.dp))

        OutlinedTextField(
            value = state.searchQuery,
            onValueChange = onSearch,
            modifier = Modifier.fillMaxWidth(),
            singleLine = true,
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null, tint = Muted) },
            placeholder = { Text("Search playlists…", color = Muted) },
            shape = RoundedCornerShape(14.dp),
            colors = OutlinedTextFieldDefaults.colors(
                focusedBorderColor = Green.copy(alpha = 0.55f),
                unfocusedBorderColor = MaterialTheme.colorScheme.outline,
                focusedContainerColor = Surface.copy(alpha = 0.7f),
                unfocusedContainerColor = Surface.copy(alpha = 0.5f),
                cursorColor = Green,
                focusedTextColor = MaterialTheme.colorScheme.onSurface,
                unfocusedTextColor = MaterialTheme.colorScheme.onSurface,
            ),
        )
        Spacer(Modifier.height(10.dp))

        Text(
            "Tap a playlist to shuffle & play",
            style = MaterialTheme.typography.labelLarge,
            color = Muted,
        )
        Spacer(Modifier.height(8.dp))

        val filtered = remember(state.playlists, state.searchQuery) {
            val q = state.searchQuery.trim().lowercase()
            if (q.isEmpty()) state.playlists
            else state.playlists.filter { it.name.lowercase().contains(q) }
        }

        Box(modifier = Modifier.weight(1f)) {
            when {
                state.loading && state.playlists.isEmpty() -> {
                    CircularProgressIndicator(
                        modifier = Modifier.align(Alignment.Center),
                        color = Green,
                    )
                }
                filtered.isEmpty() -> {
                    Text(
                        if (state.playlists.isEmpty()) "No playlists you own were found."
                        else "No playlists match your search.",
                        color = Muted,
                        modifier = Modifier.align(Alignment.Center),
                    )
                }
                else -> {
                    LazyColumn(
                        modifier = Modifier.fillMaxSize(),
                        verticalArrangement = Arrangement.spacedBy(8.dp),
                        contentPadding = PaddingValues(bottom = 24.dp),
                    ) {
                        items(filtered, key = { it.id }) { p ->
                            PlaylistRow(playlist = p, enabled = !state.loading, onPlay = onPlay)
                        }
                    }
                }
            }
            if (state.loading && state.playlists.isNotEmpty()) {
                LinearProgressIndicator(
                    modifier = Modifier
                        .fillMaxWidth()
                        .align(Alignment.TopCenter),
                    color = Green,
                    trackColor = SurfaceHigh,
                )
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
    Surface(
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(18.dp),
        color = Surface.copy(alpha = 0.85f),
        tonalElevation = 0.dp,
    ) {
        Column(Modifier.padding(16.dp)) {
            Text(
                "NOW PLAYING",
                style = MaterialTheme.typography.labelLarge,
                color = Muted,
                fontWeight = FontWeight.Bold,
            )
            Spacer(Modifier.height(8.dp))
            if (nowPlaying != null) {
                Text(
                    nowPlaying.trackName,
                    style = MaterialTheme.typography.titleLarge,
                    maxLines = 2,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    nowPlaying.artistNames,
                    style = MaterialTheme.typography.bodyMedium,
                    color = Muted,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Spacer(Modifier.height(12.dp))
                val progress = if (nowPlaying.durationMs > 0) {
                    nowPlaying.progressMs.toFloat() / nowPlaying.durationMs.toFloat()
                } else {
                    0f
                }
                val animated by animateFloatAsState(
                    targetValue = progress.coerceIn(0f, 1f),
                    label = "progress",
                )
                LinearProgressIndicator(
                    progress = { animated },
                    modifier = Modifier
                        .fillMaxWidth()
                        .height(4.dp)
                        .clip(RoundedCornerShape(999.dp)),
                    color = Green,
                    trackColor = SurfaceHigh,
                )
                Spacer(Modifier.height(6.dp))
                Row(
                    modifier = Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                ) {
                    Text(formatMs(nowPlaying.progressMs), style = MaterialTheme.typography.bodySmall)
                    Text(formatMs(nowPlaying.durationMs), style = MaterialTheme.typography.bodySmall)
                }
            } else {
                Text(
                    "Nothing playing — open Spotify or start a playlist below.",
                    style = MaterialTheme.typography.bodyMedium,
                    color = Muted,
                )
            }
            Spacer(Modifier.height(14.dp))
            Button(
                onClick = onSkip,
                colors = ButtonDefaults.buttonColors(
                    containerColor = Green,
                    contentColor = Color(0xFF041208),
                ),
                shape = RoundedCornerShape(999.dp),
            ) {
                Icon(Icons.Filled.SkipNext, contentDescription = null)
                Spacer(Modifier.width(6.dp))
                Text("Skip", fontWeight = FontWeight.Bold)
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
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Green.copy(alpha = 0.22f),
                            selectedLabelColor = Green,
                            containerColor = SurfaceHigh,
                            labelColor = Muted,
                        ),
                    )
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DevicePicker(
    devices: List<Device>,
    selectedDeviceId: String?,
    onSelected: (String) -> Unit,
) {
    Column {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Filled.Devices,
                contentDescription = null,
                tint = Green,
                modifier = Modifier.size(18.dp),
            )
            Spacer(Modifier.width(6.dp))
            Text(
                "Play on",
                style = MaterialTheme.typography.labelLarge,
                color = Muted,
            )
        }
        Spacer(Modifier.height(8.dp))
        if (devices.isEmpty()) {
            Text(
                "No devices — open Spotify and play/pause a song.",
                style = MaterialTheme.typography.bodySmall,
                color = Muted,
            )
        } else {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                devices.forEach { d ->
                    FilterChip(
                        selected = d.id == selectedDeviceId,
                        onClick = { onSelected(d.id) },
                        label = {
                            Text(
                                buildString {
                                    append(d.name)
                                    if (d.isActive) append(" · active")
                                },
                                maxLines = 1,
                                overflow = TextOverflow.Ellipsis,
                            )
                        },
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = Green.copy(alpha = 0.22f),
                            selectedLabelColor = Green,
                            containerColor = SurfaceHigh,
                            labelColor = Muted,
                        ),
                    )
                }
            }
        }
    }
}

@Composable
private fun PlaylistRow(
    playlist: Playlist,
    enabled: Boolean,
    onPlay: (Playlist) -> Unit,
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(Surface.copy(alpha = 0.75f))
            .border(1.dp, MaterialTheme.colorScheme.outline, RoundedCornerShape(14.dp))
            .clickable(enabled = enabled) { onPlay(playlist) }
            .padding(horizontal = 16.dp, vertical = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(40.dp)
                .clip(CircleShape)
                .background(Green.copy(alpha = 0.18f)),
            contentAlignment = Alignment.Center,
        ) {
            Text(
                playlist.name.take(1).uppercase(),
                color = Green,
                fontWeight = FontWeight.Bold,
            )
        }
        Spacer(Modifier.width(12.dp))
        Column(modifier = Modifier.weight(1f)) {
            Text(
                playlist.name,
                style = MaterialTheme.typography.titleMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                if (playlist.total >= 0) "${playlist.total} tracks" else "tap to play",
                style = MaterialTheme.typography.bodySmall,
                color = Muted,
            )
        }
    }
}
