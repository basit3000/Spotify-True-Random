package com.basit.truerandom

import android.content.Context
import android.net.Uri
import android.util.Base64
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import okhttp3.FormBody
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.MediaType.Companion.toMediaType
import org.json.JSONArray
import org.json.JSONObject
import java.security.MessageDigest
import java.security.SecureRandom

data class Playlist(
    val id: String,
    val name: String,
    val ownedByMe: Boolean,
    val total: Int,
)

class SpotifyAuthException(message: String) : Exception(message)

/**
 * Handles Spotify OAuth (Authorization Code + PKCE) and the Web API calls used
 * by the app. All network calls are suspend functions running on Dispatchers.IO.
 */
class SpotifyClient(context: Context) {

    private val prefs = context.applicationContext
        .getSharedPreferences("spotify_true_random", Context.MODE_PRIVATE)
    private val http = OkHttpClient()
    private val rng = SecureRandom()

    // ---------------------------------------------------------------- auth ---

    val isLoggedIn: Boolean
        get() = prefs.getString(KEY_REFRESH, null) != null

    /** Builds the authorize URL and stashes a fresh PKCE verifier. */
    fun buildAuthorizeUrl(): String {
        val verifier = randomString(64)
        prefs.edit().putString(KEY_VERIFIER, verifier).apply()
        val challenge = codeChallenge(verifier)
        return Uri.parse("https://accounts.spotify.com/authorize").buildUpon()
            .appendQueryParameter("client_id", Config.CLIENT_ID)
            .appendQueryParameter("response_type", "code")
            .appendQueryParameter("redirect_uri", Config.REDIRECT_URI)
            .appendQueryParameter("code_challenge_method", "S256")
            .appendQueryParameter("code_challenge", challenge)
            .appendQueryParameter("scope", Config.SCOPES.joinToString(" "))
            .build()
            .toString()
    }

    /** Exchanges the redirect's authorization code for tokens. */
    suspend fun exchangeCode(code: String) = withContext(Dispatchers.IO) {
        val verifier = prefs.getString(KEY_VERIFIER, null)
            ?: throw SpotifyAuthException("Missing PKCE verifier; please log in again.")
        val body = FormBody.Builder()
            .add("grant_type", "authorization_code")
            .add("code", code)
            .add("redirect_uri", Config.REDIRECT_URI)
            .add("client_id", Config.CLIENT_ID)
            .add("code_verifier", verifier)
            .build()
        val req = Request.Builder()
            .url("https://accounts.spotify.com/api/token")
            .post(body)
            .build()
        http.newCall(req).execute().use { resp ->
            val text = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw SpotifyAuthException("Token exchange failed: $text")
            storeTokens(JSONObject(text))
        }
    }

    fun logout() = prefs.edit().clear().apply()

    private fun storeTokens(json: JSONObject) {
        val editor = prefs.edit()
        editor.putString(KEY_ACCESS, json.getString("access_token"))
        if (json.has("refresh_token")) {
            editor.putString(KEY_REFRESH, json.getString("refresh_token"))
        }
        val expiresIn = json.optLong("expires_in", 3600)
        editor.putLong(KEY_EXPIRES_AT, System.currentTimeMillis() + (expiresIn - 60) * 1000)
        editor.apply()
    }

    private suspend fun validToken(): String = withContext(Dispatchers.IO) {
        val expiresAt = prefs.getLong(KEY_EXPIRES_AT, 0)
        val access = prefs.getString(KEY_ACCESS, null)
        if (access != null && System.currentTimeMillis() < expiresAt) return@withContext access

        val refresh = prefs.getString(KEY_REFRESH, null)
            ?: throw SpotifyAuthException("Not logged in.")
        val body = FormBody.Builder()
            .add("grant_type", "refresh_token")
            .add("refresh_token", refresh)
            .add("client_id", Config.CLIENT_ID)
            .build()
        val req = Request.Builder()
            .url("https://accounts.spotify.com/api/token")
            .post(body)
            .build()
        http.newCall(req).execute().use { resp ->
            val text = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) throw SpotifyAuthException("Token refresh failed: $text")
            storeTokens(JSONObject(text))
        }
        prefs.getString(KEY_ACCESS, null)!!
    }

    // ----------------------------------------------------------- api calls ---

    private suspend fun apiGet(path: String): JSONObject = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url(if (path.startsWith("http")) path else "$API$path")
            .header("Authorization", "Bearer ${validToken()}")
            .get()
            .build()
        http.newCall(req).execute().use { resp ->
            val text = resp.body?.string().orEmpty()
            if (!resp.isSuccessful) {
                throw SpotifyApiError(
                    resp.code,
                    text,
                    retryAfter = resp.header("Retry-After")?.toIntOrNull(),
                )
            }
            if (text.isBlank()) JSONObject() else JSONObject(text)
        }
    }

    private suspend fun apiPut(path: String, json: JSONObject?): Int = withContext(Dispatchers.IO) {
        val payload = (json?.toString() ?: "").toRequestBody(JSON_MEDIA)
        val req = Request.Builder()
            .url("$API$path")
            .header("Authorization", "Bearer ${validToken()}")
            .put(payload)
            .build()
        http.newCall(req).execute().use { resp ->
            if (!resp.isSuccessful && resp.code != 204) {
                throw SpotifyApiError(
                    resp.code,
                    resp.body?.string().orEmpty(),
                    retryAfter = resp.header("Retry-After")?.toIntOrNull(),
                )
            }
            resp.code
        }
    }

    private suspend fun apiPost(path: String, json: JSONObject? = null): Int =
        withContext(Dispatchers.IO) {
            val payload = if (json == null) {
                ByteArray(0).toRequestBody(null, 0, 0)
            } else {
                json.toString().toRequestBody(JSON_MEDIA)
            }
            val req = Request.Builder()
                .url("$API$path")
                .header("Authorization", "Bearer ${validToken()}")
                .post(payload)
                .build()
            http.newCall(req).execute().use { resp ->
                if (!resp.isSuccessful && resp.code != 204) {
                    throw SpotifyApiError(
                        resp.code,
                        resp.body?.string().orEmpty(),
                        retryAfter = resp.header("Retry-After")?.toIntOrNull(),
                    )
                }
                resp.code
            }
        }

    suspend fun currentUserId(): String = apiGet("/me").getString("id")

    suspend fun ownedPlaylists(): List<Playlist> {
        val me = currentUserId()
        val out = mutableListOf<Playlist>()
        var url: String? = "$API/me/playlists?limit=50"
        while (url != null) {
            val page = apiGet(url)
            val items = page.getJSONArray("items")
            for (i in 0 until items.length()) {
                val p = items.optJSONObject(i) ?: continue
                val owner = p.optJSONObject("owner")?.optString("id") ?: ""
                out.add(
                    Playlist(
                        id = p.getString("id"),
                        name = p.optString("name", "(untitled)"),
                        ownedByMe = owner == me,
                        total = p.optJSONObject("tracks")?.optInt("total", -1) ?: -1,
                    )
                )
            }
            url = if (page.isNull("next")) null else page.getString("next")
        }
        return out.filter { it.ownedByMe }
    }

    suspend fun playlistTrackUris(playlistId: String): List<String> {
        val uris = mutableListOf<String>()
        var url: String? =
            "$API/playlists/$playlistId/items?limit=100&additional_types=track" +
                "&fields=next,items(is_local,item(uri,is_playable),track(uri,is_playable))"
        while (url != null) {
            val page = apiGet(url)
            val items = page.getJSONArray("items")
            for (i in 0 until items.length()) {
                val row = items.optJSONObject(i) ?: continue
                val track = row.optJSONObject("item") ?: row.optJSONObject("track") ?: continue
                if (row.optBoolean("is_local", false)) continue
                if (track.has("is_playable") && !track.optBoolean("is_playable")) continue
                val uri = track.optString("uri", "")
                if (uri.startsWith("spotify:track:")) uris.add(uri)
            }
            url = if (page.isNull("next")) null else page.getString("next")
        }
        return uris
    }

    suspend fun listDevices(): List<Device> {
        val devices = apiGet("/me/player/devices").optJSONArray("devices") ?: JSONArray()
        val out = mutableListOf<Device>()
        for (i in 0 until devices.length()) {
            val d = devices.getJSONObject(i)
            out.add(
                Device(
                    id = d.getString("id"),
                    name = d.optString("name", "Unknown"),
                    type = d.optString("type", "Unknown"),
                    isActive = d.optBoolean("is_active", false),
                )
            )
        }
        return out
    }

    /** Returns the active device id, or the first available one, or null. */
    suspend fun pickDeviceId(): String? {
        val devices = listDevices()
        return devices.firstOrNull { it.isActive }?.id ?: devices.firstOrNull()?.id
    }

    private suspend fun findScratchPlaylistId(userId: String): String? {
        var url: String? = "$API/me/playlists?limit=50"
        while (url != null) {
            val page = apiGet(url)
            val items = page.getJSONArray("items")
            for (i in 0 until items.length()) {
                val p = items.optJSONObject(i) ?: continue
                val owner = p.optJSONObject("owner")?.optString("id") ?: ""
                if (p.optString("name") == Config.TEMP_PLAYLIST_NAME && owner == userId) {
                    return p.getString("id")
                }
            }
            url = if (page.isNull("next")) null else page.getString("next")
        }
        return null
    }

    private suspend fun writeOrderToPlaylist(playlistId: String, uris: List<String>) {
        val first = JSONArray(uris.take(100))
        apiPut("/playlists/$playlistId/tracks", JSONObject().put("uris", first))
        var i = 100
        while (i < uris.size) {
            val chunk = JSONArray(uris.subList(i, minOf(i + 100, uris.size)))
            apiPost(
                "/playlists/$playlistId/tracks",
                JSONObject().put("uris", chunk),
            )
            i += 100
        }
    }

    /**
     * Shuffle the URIs (SecureRandom) and start playback in that order.
     * Large lists use the scratch playlist as context (same as desktop).
     */
    suspend fun playTrueRandom(deviceId: String, allUris: List<String>): Int {
        val shuffled = allUris.toMutableList()
        secureShuffle(shuffled)

        runCatching { apiPut("/me/player/shuffle?state=false&device_id=$deviceId", null) }

        val me = currentUserId()
        val scratchId = findScratchPlaylistId(me)
        if (scratchId != null) {
            writeOrderToPlaylist(scratchId, shuffled)
        }

        if (shuffled.size <= Config.SINGLE_CALL_MAX) {
            try {
                val body = JSONObject().put("uris", JSONArray(shuffled))
                apiPut("/me/player/play?device_id=$deviceId", body)
                prefs.edit().putString(KEY_DEVICE, deviceId).apply()
                return shuffled.size
            } catch (e: SpotifyApiError) {
                if (e.code != 413) throw e
            }
        }

        if (scratchId == null) {
            throw IllegalStateException(
                "This playlist is large enough to need the scratch playlist " +
                    "\"${Config.TEMP_PLAYLIST_NAME}\". Create an empty playlist with " +
                    "that exact name in Spotify, then try again."
            )
        }

        // Force Spotify to reload playlist contents, then play as context.
        apiPut(
            "/me/player/play?device_id=$deviceId",
            JSONObject().put("uris", JSONArray(listOf(shuffled[0]))),
        )
        delay(1500)
        apiPut(
            "/me/player/play?device_id=$deviceId",
            JSONObject()
                .put("context_uri", "spotify:playlist:$scratchId")
                .put("offset", JSONObject().put("position", 0)),
        )
        prefs.edit().putString(KEY_DEVICE, deviceId).apply()
        return shuffled.size
    }

    fun savedDeviceId(): String? = prefs.getString(KEY_DEVICE, null)

    fun saveDeviceId(id: String) {
        prefs.edit().putString(KEY_DEVICE, id).apply()
    }

    var skipAfterSeconds: Int
        get() = prefs.getInt(KEY_SKIP_AFTER, 0)
        set(value) {
            prefs.edit().putInt(KEY_SKIP_AFTER, value.coerceIn(0, 600)).apply()
        }

    suspend fun currentPlayback(): PlaybackInfo? {
        val pb = runCatching { apiGet("/me/player") }.getOrNull() ?: return null
        val item = pb.optJSONObject("item") ?: return null
        val artists = item.optJSONArray("artists") ?: JSONArray()
        val names = buildList {
            for (i in 0 until artists.length()) {
                add(artists.getJSONObject(i).optString("name", ""))
            }
        }.joinToString(", ")
        val device = pb.optJSONObject("device")
        return PlaybackInfo(
            trackUri = item.optString("uri", ""),
            trackName = item.optString("name", ""),
            artistNames = names,
            progressMs = pb.optInt("progress_ms", 0),
            durationMs = item.optInt("duration_ms", 0),
            isPlaying = pb.optBoolean("is_playing", false),
            deviceId = device?.optString("id"),
            deviceName = device?.optString("name"),
        )
    }

    suspend fun skipNext(deviceId: String? = null) {
        val device = deviceId ?: savedDeviceId() ?: pickDeviceId()
            ?: throw IllegalStateException("No Spotify device found.")
        apiPost("/me/player/next?device_id=$device")
        prefs.edit().putString(KEY_DEVICE, device).apply()
    }

    private fun secureShuffle(list: MutableList<String>) {
        for (i in list.size - 1 downTo 1) {
            val j = rng.nextInt(i + 1)
            val tmp = list[i]; list[i] = list[j]; list[j] = tmp
        }
    }

    // ----------------------------------------------------------- pkce util ---

    private fun randomString(length: Int): String {
        val chars = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~"
        val sb = StringBuilder(length)
        repeat(length) { sb.append(chars[rng.nextInt(chars.length)]) }
        return sb.toString()
    }

    private fun codeChallenge(verifier: String): String {
        val digest = MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII))
        return Base64.encodeToString(digest, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)
    }

    class SpotifyApiError(
        val code: Int,
        val bodyText: String,
        val retryAfter: Int? = null,
    ) : Exception(
        buildString {
            append("Spotify API error $code")
            if (code == 429) {
                append(": rate limited")
                if (retryAfter != null) append(" (Retry-After: ${retryAfter}s)")
                append(". Stop retrying and wait before trying again.")
            } else if (bodyText.isNotBlank()) {
                append(": $bodyText")
            }
        }
    )

    companion object {
        private const val API = "https://api.spotify.com/v1"
        private val JSON_MEDIA = "application/json".toMediaType()

        private const val KEY_ACCESS = "access_token"
        private const val KEY_REFRESH = "refresh_token"
        private const val KEY_EXPIRES_AT = "expires_at"
        private const val KEY_VERIFIER = "pkce_verifier"
        private const val KEY_DEVICE = "last_device_id"
        private const val KEY_SKIP_AFTER = "skip_after_seconds"
    }
}
