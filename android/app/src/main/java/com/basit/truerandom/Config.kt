package com.basit.truerandom

/**
 * Fill in your Spotify app's Client ID below.
 *
 * 1. Open https://developer.spotify.com/dashboard and open your app (the SAME
 *    one whose owner has Premium).
 * 2. Copy the Client ID and paste it here.
 * 3. In the app's settings, add this exact Redirect URI:  truerandom://callback
 *    (Spotify allows custom schemes for mobile apps.)
 *
 * No client secret is needed: this app uses the Authorization Code + PKCE flow,
 * which is the secure flow for mobile apps where secrets can't be hidden.
 */
object Config {
    const val CLIENT_ID = "PUT_YOUR_CLIENT_ID_HERE"

    // Must match the manifestPlaceholders in app/build.gradle.kts AND the
    // Redirect URI registered in the Spotify dashboard.
    const val REDIRECT_URI = "truerandom://callback"

    val SCOPES = listOf(
        "user-read-playback-state",
        "user-modify-playback-state",
        "playlist-read-private",
        "playlist-read-collaborative",
        "playlist-modify-private",
        "playlist-modify-public",
    )

    // Spotify's /play endpoint rejects very large URI payloads (HTTP 413).
    // Above this size we write into the scratch playlist and play it as context.
    const val SINGLE_CALL_MAX = 650

    const val TEMP_PLAYLIST_NAME = "True Random (auto-generated)"
}
