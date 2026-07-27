# Spotify True Random — Android app

A native Android (Kotlin + Jetpack Compose) version of the desktop tool. Tap a
playlist on your phone and it plays in a genuinely random order (every ordering
equally likely, via `SecureRandom`) on whatever device your Spotify is on —
working around Spotify's biased built-in shuffle.

It uses the **Authorization Code + PKCE** OAuth flow, so **no client secret is
stored in the app** (the secure approach for mobile).

> Requires **Spotify Premium** (Web API playback control is Premium-only), and
> the account that owns your Spotify dashboard app must also have Premium
> (Feb 2026 rule).

---

## Build & install (one-time)

You need [Android Studio](https://developer.android.com/studio) (latest stable).

### 1. Add the mobile redirect URI to your Spotify app
1. Open [developer.spotify.com/dashboard](https://developer.spotify.com/dashboard) → your app → **Settings**.
2. Under **Redirect URIs**, add exactly:

   ```
   truerandom://callback
   ```
3. Save. (You can keep your existing `http://127.0.0.1:8888/callback` too.)

### 2. Put your Client ID in the app
Open `app/src/main/java/com/basit/truerandom/Config.kt` and set:

```kotlin
const val CLIENT_ID = "your_client_id_here"
```

(No secret needed.)

If you previously logged in before playlist-modify scopes were added, **log out
and log in again** so Spotify grants the new scopes (needed for large playlists).

### 3. Create the scratch playlist (for large lists)
Same as desktop: create an empty playlist named exactly
`True Random (auto-generated)`. Required for playlists over ~650 tracks; also
used to mirror the shuffled order so you can see it in Spotify.

### 4. Open in Android Studio and run
1. **File → Open** and select this `android/` folder.
2. Let Gradle sync (Android Studio downloads Gradle and creates the wrapper
   automatically on first sync).
3. Plug in your phone (with USB debugging on) or use an emulator that has the
   Spotify app installed and logged in.
4. Press **Run** ▶. The app installs as **True Random**.

> Building a shareable APK: **Build → Build Bundle(s) / APK(s) → Build APK(s)**,
> then copy the generated `app/build/outputs/apk/debug/app-debug.apk` to your
> phone and install it.

---

## Using it

1. Open Spotify on your phone and start (then pause) any song, so the phone
   registers as an available device.
2. Open **True Random** → **Log in with Spotify** (a browser tab opens; approve).
3. Pick a **device** (chips under Now playing), search/filter playlists if needed,
   then tap a playlist → it shuffles and starts in true-random order.
4. Use the **Now playing** panel:
   - Progress bar + track info
   - **Skip** — jump to the next track immediately
   - **Auto-skip after** — Off, 1:00, 1:30, 2:00, or 3:00

Each playlist tap re-shuffles, so you get a fresh order every time.

## Notes & limitations

- **Premium only**, and **playlists you own only** (Spotify dev mode blocks
  reading other users' playlists).
- A Spotify device must be available (open Spotify on the phone first).
- **Large playlists (> 650 tracks):** uses the scratch playlist as playback
  context (same approach as the desktop/web tools). Create
  `True Random (auto-generated)` once if you use big lists.
- Keep Spotify's own shuffle button **off** for true randomness.

## API rate limits

Same Spotify app / Client ID as the desktop tool → **shared rate limit**.

Spotify does **not** publish an exact request count. Limits use a rolling
**30-second window**; exceeding it returns **429** with a **`Retry-After`**
header (seconds to wait). Development-mode apps have a **low, undocumented**
cap. See the main [README rate limits section](../README.md#api-rate-limits-important)
and [Spotify's official docs](https://developer.spotify.com/documentation/web-api/concepts/rate-limits).

The Android app polls playback every 1.5–3s while the Now Playing panel is
active (~20–40 calls/minute). Avoid hammering “play” on huge playlists back-to-back.

Unlike the desktop CLI/web UI, Android does **not** keep a playlist-list disk
cache — each full playlist load costs API calls. Auto-skip preference is
persisted locally and clamped to **0–600** seconds.

## How login works (PKCE)

1. The app generates a random `code_verifier` and its SHA-256 `code_challenge`.
2. It opens Spotify's authorize page in a Custom Tab with the challenge.
3. Spotify redirects to `truerandom://callback?code=...`, which reopens the app.
4. The app exchanges the code + verifier for access/refresh tokens (no secret).
5. Tokens are stored in private `SharedPreferences` and auto-refreshed.
