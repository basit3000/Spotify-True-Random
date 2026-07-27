# Spotify True Random

> **Want a UI?** Run the local web app (`python webapp.py`) for desktop, or use
> the native Android app in [`android/`](android/README.md). The CLI still works
> for scripting and terminals.

Spotify's built-in shuffle isn't uniformly random — it clusters and weights
tracks, so in a long session some songs get repeated while others rarely (or
never) play. This tool fixes that:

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

### Web UI (recommended on PC)

```bash
python webapp.py
```

Served by Flask (`webapp.py` + static files under `web/`) on
**`http://127.0.0.1:5050`** (host/port are hard-coded, not env-configurable).

1. In the **terminal**, login completes first (`_bootstrap_login`). If needed, a
   browser tab opens for Spotify approve — finish that **before** using the UI.
   Request handlers never open the browser (`open_browser=False`).
2. The UI then opens with: device picker + refresh, playlist search, **Refresh**
   (busts the playlist cache), now-playing, **Skip**, and auto-skip chips
   **Off / 1:00 / 1:30 / 2:00 / 3:00** (same presets as Android; web clamps
   `skip_after` to 0–600s).
3. Playback is polled every **3s**, or **1.5s** when auto-skip is on. Auto-skip
   runs **server-side** on `GET /api/playback` (once per track URI). Closing the
   tab stops polling; music keeps playing on Spotify.
4. Skip / auto-skip without starting a shuffle works like CLI `--control-only`.

Uses the same `.env` / `.cache` / `.playlist_cache.json` as the CLI. OAuth still
uses `http://127.0.0.1:8888/callback`. Requires `flask>=3.0.0` from
`requirements.txt`.

If the page says you’re not logged in, stop the server (`Ctrl+C`), run
`python webapp.py` again, and complete the Spotify approve step.

**Web API (local only):**

| Method | Path | Role |
| --- | --- | --- |
| GET | `/api/me` | User + current `skip_after` |
| GET | `/api/devices` | Available devices |
| GET | `/api/playlists?refresh=` | Playlist list (`refresh=1` forces refetch) |
| POST | `/api/play` | Start true-random play |
| POST | `/api/skip` | Next track |
| GET | `/api/playback` | Now playing; may auto-skip |
| POST | `/api/control` | Set `skip_after` and/or device |

### CLI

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

# Force-refresh the playlist list cache (ignore .playlist_cache.json TTL)
python spotify_random.py --refresh-playlists

# Start playback without the live monitor
python spotify_random.py --no-monitor

# Auto-skip each track after 90 seconds (1:30) while monitoring
python spotify_random.py --skip-after 90

# Control-only mode: skip/auto-skip while something is already playing
python spotify_random.py --control-only --skip-after 90
```

### Playback controls (during CLI monitor)

While the monitor is running (Windows and Unix terminals):

| Key | Action |
| --- | --- |
| `n` or Enter | Skip to next track |
| `q` | Stop monitoring (music keeps playing) |

With `--skip-after SECONDS`, each track auto-skips once playback reaches that
time (e.g. `--skip-after 90` for 1 minute 30 seconds).

---

## Architecture

| Component | Role |
| --- | --- |
| `spotify_core.py` | Shared auth, playlist cache, shuffle/playback, skip helpers (CLI + web) |
| `spotify_random.py` | Interactive CLI |
| `webapp.py` + `web/` | Local Flask UI on `127.0.0.1:5050` |
| `android/` | Kotlin/Compose reimplementation (PKCE; does **not** import Python) |

Key core constants: scratch playlist name `True Random (auto-generated)`,
playlist cache `.playlist_cache.json` (1h TTL), `SINGLE_CALL_MAX = 650`.
Spotipy client uses `requests_timeout=15` and **`retries=0`** so 429s fail fast
instead of retry-storming.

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

## API rate limits (important)

Spotify **does not publish an exact number** of allowed requests (no official
“X calls per minute” figure). Limits are enforced per app and depend on your
**quota mode**. Official docs:

- [Rate limits](https://developer.spotify.com/documentation/web-api/concepts/rate-limits)
- [Quota modes (development vs extended)](https://developer.spotify.com/documentation/web-api/concepts/quota-modes)

### What Spotify does publish

| Topic | Detail |
| --- | --- |
| **Window** | Rolling **30 seconds** — too many calls in that window → **429 Too Many Requests** |
| **Development mode** (default for personal apps) | **Lower** limit; meant for one account / small testing |
| **Extended quota mode** | **Higher** limit; requires Spotify approval (organizations, large apps) |
| **429 response** | Includes a **`Retry-After`** header (seconds to wait). Can be short (seconds) or very long (hours) if you keep hammering the API |
| **Per-endpoint limits** | Some endpoints (e.g. playlist image upload) have their own caps |

There is **no fixed public number** like “180 requests per 30 seconds” for dev
mode — treat the limit as **low** and **undocumented**.

### How many calls *this app* uses (rough guide)

| Step | Typical calls |
| --- | --- |
| Login check + pick device | ~2 |
| Load playlist list (first time) | ~1 (more if you have 50+ playlists) |
| Load playlist list (**cached**, &lt;1h) | **0** |
| Fetch tracks from a playlist | **1 per 100 songs** (620 songs ≈ 7 calls) |
| Write scratch playlist | **1 per 100 songs** (620 songs ≈ 7 calls) |
| Start playback | 1–2 |
| **Monitor / auto-skip** (while running) | **~20–40 per minute** (polls playback every 1.5–3s) |
| **Old per-track queueing** (removed) | Was **1 call per remaining track** — hit limits instantly on large playlists |

**Example — one full run, 620-track playlist, with monitor for 10 minutes:**  
~20 startup + ~14 fetch/write + ~200–400 monitor polls ≈ **250–450 calls** if
you leave the monitor running. Re-running the script repeatedly while testing
adds up fast.

### Built-in safeguards

- Spotipy is constructed with **`retries=0`** — a 429 fails immediately instead of
  multiplying requests.
- Playlist list is cached in `.playlist_cache.json` for **1 hour** (keyed by
  Spotify user id). CLI `--refresh-playlists` or Web **Refresh** / `?refresh=1`
  force a refetch.
- If a playlist-list fetch hits **429** and any cache file exists for that user,
  the app returns the **stale cache** (ignores TTL) rather than failing hard.
- Auto-skip raises poll rate to ~1.5s (more calls/minute) — turn it off when
  testing large playlists. On the web UI, a 429 on `/api/playback` stops client
  polling.

### How to stay under the limit

1. **Don’t re-run in a loop while testing** — wait between attempts if you see 429.
2. **Use cached playlists** — after one success, the list is stored in
   `.playlist_cache.json` for 1 hour (no refetch).
3. **Use `--playlist "Name"`** — skips loading/displaying the full list when cached.
4. **Use `--control-only`** — only skip/timer controls; no shuffle/fetch/write.
5. **Use `--no-monitor`** if you don’t need on-screen controls (monitor polls the API).
6. **Prefer smaller playlists** for testing before running 2000+ track lists.
7. Check your app’s **request graph** in the [Developer Dashboard](https://developer.spotify.com/dashboard) (open your app → stats).

### If you get `429` / “rate/request limit”

1. **Stop running the script** — do not retry in a loop.
2. Read the **`Retry-After`** value (seconds). Wait at least that long; if it’s
   huge (hours), wait **30–60 minutes** and try again, or try the next day.
3. After one successful run, rely on **cache** + **`--playlist`** to minimize calls.
   Web UI may keep serving a stale playlist list after a 429; use **Refresh**
   only after the limit clears.

```bash
# Fewest calls when rate-limited but music is already playing:
python spotify_random.py --control-only --skip-after 90

# Next run after limit clears (uses cache if available):
python spotify_random.py --playlist "Liked Songs" --skip-after 90
```

## Troubleshooting

| Problem | Fix |
| --- | --- |
| `Missing config` | Create `.env` from `env.example` with valid credentials. |
| Web UI won't open / blank | Run `pip install -r requirements.txt`, then `python webapp.py`. Check `http://127.0.0.1:5050`. |
| `No Spotify devices found` | Open Spotify and play/pause a song to register the device. |
| `403` on playback | The account isn't Premium. |
| `403 ... owner of the app` | The account that created the app in the dashboard must have Premium. Recreate the app while logged in as your Premium account, update `.env`, delete `.cache`. (Or wait a few hours if you just upgraded.) |
| `404` no active device | Start playback on the device once, then rerun. |
| "no playable tracks" / `403` on a playlist | You picked a playlist you follow but don't own. Choose one marked `own`. |
| Browser redirect fails | Confirm the Redirect URI in the dashboard is exactly `http://127.0.0.1:8888/callback`. |
| `429` / rate limit / long wait | Too many API calls. Stop retrying; wait (see **API rate limits** above). Use `--control-only` or cached `--playlist`. |

## License

This project is licensed under the [MIT License](LICENSE).

## Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for how to
report issues, submit pull requests, and set up a dev environment.
