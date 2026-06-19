package com.basit.truerandom

import android.app.Application
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.coroutines.launch

data class UiState(
    val loggedIn: Boolean = false,
    val loading: Boolean = false,
    val playlists: List<Playlist> = emptyList(),
    val status: String? = null,
    val error: String? = null,
)

class MainViewModel(app: Application) : AndroidViewModel(app) {

    private val client = SpotifyClient(app)

    var state by mutableStateOf(UiState(loggedIn = client.isLoggedIn))
        private set

    init {
        if (client.isLoggedIn) loadPlaylists()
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

    fun play(playlist: Playlist) {
        state = state.copy(loading = true, error = null, status = "Loading '${playlist.name}'...")
        viewModelScope.launch {
            runCatching {
                val uris = client.playlistTrackUris(playlist.id)
                if (uris.isEmpty()) throw IllegalStateException("No playable tracks in this playlist.")
                val device = client.pickDeviceId()
                    ?: throw IllegalStateException(
                        "No Spotify device found. Open Spotify on this phone (play/pause a song), then try again."
                    )
                client.playTrueRandom(device, uris)
            }.onSuccess { count ->
                state = state.copy(
                    loading = false,
                    status = "Playing '${playlist.name}' in true-random order ($count tracks).",
                )
            }.onFailure { e ->
                state = state.copy(loading = false, status = null, error = friendly(e))
            }
        }
    }

    fun logout() {
        client.logout()
        state = UiState(loggedIn = false)
    }

    fun clearError() {
        state = state.copy(error = null)
    }

    private fun friendly(e: Throwable): String {
        val api = e as? SpotifyClient.SpotifyApiError
        return when (api?.code) {
            401 -> "Session expired. Please log out and back in."
            403 -> "Forbidden (403). Make sure your account is Premium and the app owner has Premium."
            404 -> "No active device. Open Spotify on this phone and play/pause a song."
            else -> e.message ?: "Something went wrong."
        }
    }
}
