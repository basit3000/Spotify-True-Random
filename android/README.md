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

### 3. Open in Android Studio and run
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
3. Tap any playlist → it shuffles and starts playing in true-random order.
4. Control playback (skip/pause) from Spotify as normal.

Each tap re-shuffles, so you get a fresh order every time.

## Notes & limitations

- **Premium only**, and **playlists you own only** (Spotify dev mode blocks
  reading other users' playlists).
- A Spotify device must be available (open Spotify on the phone first).
- **Large playlists (> 650 tracks):** Spotify's play endpoint caps how many
  tracks can be sent at once, so the app plays a fresh random subset of 650 each
  time. Because it re-randomizes on every tap, you'll still hear different songs
  across launches. (The desktop version handles huge playlists fully via a
  scratch playlist.)
- Keep Spotify's own shuffle button **off** for true randomness.

## How login works (PKCE)

1. The app generates a random `code_verifier` and its SHA-256 `code_challenge`.
2. It opens Spotify's authorize page in a Custom Tab with the challenge.
3. Spotify redirects to `truerandom://callback?code=...`, which reopens the app.
4. The app exchanges the code + verifier for access/refresh tokens (no secret).
5. Tokens are stored in private `SharedPreferences` and auto-refreshed.
