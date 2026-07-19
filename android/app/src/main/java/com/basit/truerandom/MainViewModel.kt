package com.basit.truerandom

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch

data class UiState(
    val loggedIn: Boolean = false,
    val loading: Boolean = false,
    val playlists: List<Playlist> = emptyList(),
    val devices: List<Device> = emptyList(),
    val selectedDeviceId: String? = null,
    val searchQuery: String = "",
    val status: String? = null,
    val error: String? = null,
    val nowPlaying: PlaybackInfo? = null,
    val skipAfterSeconds: Int = 0,
    val monitoring: Boolean = false,
)

class MainViewModel(app: Application) : AndroidViewModel(app) {

    private val client = SpotifyClient(app)
    private var monitorJob: Job? = null
    private var autoSkippedUri: String? = null

    var state by mutableStateOf(
        UiState(
            loggedIn = client.isLoggedIn,
            skipAfterSeconds = client.skipAfterSeconds,
            selectedDeviceId = client.savedDeviceId(),
        )
    )
        private set

    init {
        if (client.isLoggedIn) {
            loadPlaylists()
            loadDevices()
            startPlaybackMonitor()
        }
    }

    fun authorizeUrl(): String = client.buildAuthorizeUrl()

    fun onRedirect(code: String?, error: String?) {
        if (error != null) {
            state = state.copy(error = "Login cancelled or failed: $error")
            return
        }
        if (code == null) return
        state = state.copy(loading = true, error = null, status = "Finishing sign-in...")
        viewModelScope.launch {
            runCatching { client.exchangeCode(code) }
                .onSuccess {
                    state = state.copy(loggedIn = true, status = null)
                    loadPlaylists()
                    loadDevices()
                    startPlaybackMonitor()
                }
                .onFailure { e ->
                    state = state.copy(loading = false, error = e.message ?: "Sign-in failed")
                }
        }
    }

    fun loadPlaylists() {
        state = state.copy(loading = true, error = null)
        viewModelScope.launch {
            runCatching { client.ownedPlaylists() }
                .onSuccess { state = state.copy(loading = false, playlists = it) }
                .onFailure { e ->
                    state = state.copy(loading = false, error = friendly(e))
                }
        }
    }

    fun loadDevices() {
        viewModelScope.launch {
            runCatching { client.listDevices() }
                .onSuccess { devices ->
                    val preferred = state.selectedDeviceId
                        ?: client.savedDeviceId()
                        ?: devices.firstOrNull { it.isActive }?.id
                        ?: devices.firstOrNull()?.id
                    state = state.copy(devices = devices, selectedDeviceId = preferred)
                    preferred?.let { client.saveDeviceId(it) }
                }
                .onFailure { e ->
                    state = state.copy(error = friendly(e))
                }
        }
    }

    fun selectDevice(deviceId: String) {
        client.saveDeviceId(deviceId)
        state = state.copy(selectedDeviceId = deviceId)
    }

    fun setSearchQuery(query: String) {
        state = state.copy(searchQuery = query)
    }

    fun play(playlist: Playlist) {
        state = state.copy(loading = true, error = null, status = "Loading '${playlist.name}'...")
        viewModelScope.launch {
            runCatching {
                val uris = client.playlistTrackUris(playlist.id)
                if (uris.isEmpty()) throw IllegalStateException("No playable tracks in this playlist.")
                val device = state.selectedDeviceId
                    ?: client.pickDeviceId()
                    ?: throw IllegalStateException(
                        "No Spotify device found. Open Spotify on this phone (play/pause a song), then try again."
                    )
                client.saveDeviceId(device)
                state = state.copy(selectedDeviceId = device)
                client.playTrueRandom(device, uris)
            }.onSuccess { count ->
                autoSkippedUri = null
                state = state.copy(
                    loading = false,
                    status = "Playing '${playlist.name}' in true-random order ($count tracks).",
                )
                startPlaybackMonitor()
            }.onFailure { e ->
                state = state.copy(loading = false, status = null, error = friendly(e))
            }
        }
    }

    fun skipNext() {
        viewModelScope.launch {
            runCatching { client.skipNext(state.selectedDeviceId) }
                .onSuccess { autoSkippedUri = null }
                .onFailure { e -> state = state.copy(error = friendly(e)) }
        }
    }

    fun setSkipAfterSeconds(seconds: Int) {
        val clamped = seconds.coerceIn(0, 600)
        client.skipAfterSeconds = clamped
        autoSkippedUri = null
        state = state.copy(skipAfterSeconds = clamped)
    }

    private fun startPlaybackMonitor() {
        monitorJob?.cancel()
        monitorJob = viewModelScope.launch {
            state = state.copy(monitoring = true)
            while (isActive) {
                val skipAfter = state.skipAfterSeconds
                val thresholdMs = skipAfter * 1000
                runCatching { client.currentPlayback() }
                    .onSuccess { pb ->
                        state = state.copy(nowPlaying = pb)
                        if (pb?.deviceId != null && state.selectedDeviceId == null) {
                            state = state.copy(selectedDeviceId = pb.deviceId)
                        }
                        if (
                            pb != null &&
                            skipAfter > 0 &&
                            pb.isPlaying &&
                            pb.progressMs >= thresholdMs &&
                            pb.trackUri.isNotEmpty() &&
                            pb.trackUri != autoSkippedUri
                        ) {
                            runCatching { client.skipNext(state.selectedDeviceId ?: pb.deviceId) }
                                .onSuccess { autoSkippedUri = pb.trackUri }
                        }
                    }
                delay(if (skipAfter > 0) 1500L else 3000L)
            }
        }
    }

    fun logout() {
        monitorJob?.cancel()
        client.logout()
        autoSkippedUri = null
        state = UiState(loggedIn = false, skipAfterSeconds = 0)
    }

    fun clearError() {
        state = state.copy(error = null)
    }

    fun clearStatus() {
        state = state.copy(status = null)
    }

    private fun friendly(e: Throwable): String {
        val api = e as? SpotifyClient.SpotifyApiError
        return when (api?.code) {
            401 -> "Session expired. Please log out and back in."
            403 -> "Forbidden (403). Make sure your account is Premium and the app owner has Premium."
            404 -> "No active device. Open Spotify on this phone and play/pause a song."
            429 -> e.message ?: "Rate limited. Wait before trying again."
            else -> e.message ?: "Something went wrong."
        }
    }
}
