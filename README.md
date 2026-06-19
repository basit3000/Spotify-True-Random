# Spotify True Random

> **Want it on your phone?** There's a native Android app in [`android/`](android/README.md)
> (Kotlin + Jetpack Compose) — tap a playlist and it shuffles & plays in true
> random order.

Spotify's built-in shuffle isn't uniformly random — it clusters and weights
tracks, so in a long session some songs get repeated while others rarely (or
never) play. This little CLI fixes that:

1. Reads **every** track in a playlist you choose.
2. Performs a **cryptographically-strong Fisher-Yates shuffle** (every ordering
   equally likely, seeded from your OS entropy pool).
3. Turns Spotify's own shuffle **OFF** and plays the tracks in *our* order, so
   you hear **all songs once before any repeat**.

> Requires **Spotify Premium** — the Spotify Web API only lets you control
> playback on Premium accounts.
>
> ⚠️ **Important (Feb 2026 policy change):** The account that *owns the app* in
> the Spotify Developer Dashboard must itself have an active Premium
> subscription. Create your app (step 2 below) while logged into your **Premium**
> account — not a different/free one — or every API call returns
> `403: Active premium subscription required for the owner of the app`.

---

## 1. Install

```bash
pip install -r requirements.txt
```

(Python 3.10+ recommended.)

## 2. Create a Spotify app (one-time)

1. Go to the [Spotify Developer Dashboard](https://developer.spotify.com/dashboard).
2. Click **Create app**. Name/description can be anything.
3. In the app settings, add this exact **Redirect URI**:

   ```
   http://127.0.0.1:8888/callback
   ```

   > Spotify requires the loopback IP `127.0.0.1`, **not** `localhost`.
4. Save. Copy the **Client ID** and **Client Secret**.

## 3. Configure credentials

Copy `env.example` to `.env` and fill in your values:

```bash
# Windows (PowerShell)
Copy-Item env.example .env

# macOS / Linux
cp env.example .env
```

Then edit `.env`:

```
SPOTIPY_CLIENT_ID=your_client_id_here
SPOTIPY_CLIENT_SECRET=your_client_secret_here
SPOTIPY_REDIRECT_URI=http://127.0.0.1:8888/callback
```

## 4. One-time: create the scratch playlist (recommended)

Spotify's Feb 2026 dev-mode rules don't allow the app to create a playlist for
you, so make one yourself (once):

1. In the Spotify app, create a new **empty** playlist.
2. Name it **exactly**: `True Random (auto-generated)`

On every run the app overwrites this playlist with your current true-random
order, so you can see and replay the exact order inside Spotify. You never have
to touch it again.

- For normal playlists, this is optional but recommended (it's how you view the
  order).
- For **very large playlists (> 650 tracks)** it is **required** — that's the
  only way the app can play them (see below).

## 5. Run

Make sure Spotify is open on a device (phone or desktop) and has played/paused
at least one song so it shows up as an available device.

```bash
python spotify_random.py
```

The first run opens your browser to authorize the app. After that, a `.cache`
file stores the token so you won't have to log in again.

You'll be prompted to pick a **device** and a **playlist**, then it starts
playing in true-random order and shows a live "now playing" feed.

### Options

```bash
# Skip the prompts by naming the playlist and/or device (partial match works)
python spotify_random.py --playlist "Liked Road Trip" --device "Phone"

# Start playback without the live now-playing feed
python spotify_random.py --no-monitor
```

---

## How it guarantees no early repeats

- We fetch the full track list ourselves (with pagination), so nothing is missed.
- `random.SystemRandom().shuffle()` produces a uniform permutation — unlike
  Spotify's biased shuffle.
- We **disable Spotify shuffle** and hand the player our explicit order, so it
  follows our list top-to-bottom. Every track plays once before the list loops.

### Two playback modes (automatic)

- **≤ 650 tracks** — the order is sent to Spotify in a single call. Clean,
  instant start with no pause, and a fresh order every run. (The scratch
  playlist is still updated so you can see the order.)
- **> 650 tracks** — too many for one call, so the app plays the scratch
  playlist as a context instead. This works for any size but has a brief (~1s)
  pause at the very start while Spotify reloads the playlist.

> **Keep Spotify's own shuffle button OFF.** If you turn it on, Spotify
> re-shuffles our order with its biased algorithm and you lose true randomness.
> The app turns it off when it starts; don't flip it back on.

## Notes & limitations

- **Premium only** for playback control.
- **Own playlists only.** Spotify's Feb 2026 dev-mode rules block reading other
  users' playlists, so only playlists you created work (shown as `own` in the
  list). For a followed playlist, copy its songs into one of your own playlists.
- **Local files** in a playlist are skipped (the Web API can't play them).
- The app mirrors the shuffled order into the **"True Random (auto-generated)"**
  playlist (when it exists) on every run — leave it in place and don't rename it.
- **Playlist creation is blocked** in dev mode (Feb 2026), which is why you make
  the scratch playlist manually once.
- **Playback survives closing the app.** The app just tells Spotify what to play;
  Spotify (not this script) plays it. Closing the terminal / the live feed does
  not stop the music. Control it (skip, pause, queue) from Spotify as usual.
- Your credentials live in `.env` and the token in `.cache` — both are
  git-ignored. Never commit them.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `Missing config` | Create `.env` from `env.example` with valid credentials. |
| `No Spotify devices found` | Open Spotify and play/pause a song to register the device. |
| `403` on playback | The account isn't Premium. |
| `403 ... owner of the app` | The account that created the app in the dashboard must have Premium. Recreate the app while logged in as your Premium account, update `.env`, delete `.cache`. (Or wait a few hours if you just upgraded.) |
| `404` no active device | Start playback on the device once, then rerun. |
| "no playable tracks" / `403` on a playlist | You picked a playlist you follow but don't own. Choose one marked `own`. |
| Browser redirect fails | Confirm the Redirect URI in the dashboard is exactly `http://127.0.0.1:8888/callback`. |
