"""Spotify True Random — play a playlist in genuinely random order.

Spotify's built-in shuffle is not uniformly random: it weights/clusters tracks
and can leave some songs rarely (or never) played in a long listening session.
This tool fetches every track in a playlist, performs a cryptographically-strong
Fisher-Yates shuffle (every permutation equally likely), turns Spotify's own
shuffle OFF, and plays the tracks in our order so you hear *all* songs once
before any repeat.

Requires a Spotify Premium account (the Web API only allows controlling
playback for Premium users).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import time

try:
    import msvcrt  # Windows: non-blocking key reads during playback monitor
except ImportError:
    msvcrt = None  # type: ignore

# Spotipy logs HTTP errors at error level even when we catch and handle them
# (e.g. the expected 413 for very large playlists). Keep warnings visible so
# rate-limit retries don't look like a freeze; errors stay hidden.
logging.getLogger("spotipy").setLevel(logging.WARNING)

# Spotify track/playlist names contain emoji and non-Latin characters. On
# Windows the default console codec (cp1252) crashes on those, so force UTF-8.
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

try:
    import spotipy
    from spotipy.oauth2 import SpotifyOAuth
except ImportError:
    sys.exit("Missing dependency 'spotipy'. Run:  pip install -r requirements.txt")

try:
    from dotenv import load_dotenv
except ImportError:
    sys.exit("Missing dependency 'python-dotenv'. Run:  pip install -r requirements.txt")


SCOPES = (
    "user-read-playback-state "
    "user-modify-playback-state "
    "playlist-read-private "
    "playlist-read-collaborative "
    "playlist-modify-private "
    "playlist-modify-public"
)

# We write the shuffled order into one reusable playlist and play it as context.
# This needs only a handful of API calls regardless of size (no per-track queue
# spamming that triggers rate limits).
TEMP_PLAYLIST_NAME = "True Random (auto-generated)"
PLAYLIST_CACHE_PATH = ".playlist_cache.json"
PLAYLIST_CACHE_TTL_SEC = 3600  # reuse list for 1 hour to avoid API spam

# Max tracks we'll send in a single /play call before falling back to playlist
# mode. Spotify rejects larger payloads with HTTP 413 (verified: ~620 works,
# 2000+ fails); kept conservative so the common case stays blip-free.
SINGLE_CALL_MAX = 650

# Cryptographically-strong RNG (seeded from the OS entropy pool) so the
# ordering is genuinely unpredictable, not the default Mersenne Twister.
_RNG = random.SystemRandom()


# --------------------------------------------------------------------------- #
# Auth
# --------------------------------------------------------------------------- #
def get_client() -> "spotipy.Spotify":
    load_dotenv()

    missing = [
        var
        for var in ("SPOTIPY_CLIENT_ID", "SPOTIPY_CLIENT_SECRET", "SPOTIPY_REDIRECT_URI")
        if not os.getenv(var)
    ]
    if missing:
        sys.exit(
            "Missing config: "
            + ", ".join(missing)
            + "\nCopy 'env.example' to '.env' and fill in your Spotify app credentials.\n"
            "See the README for step-by-step setup."
        )

    auth_manager = SpotifyOAuth(
        scope=SCOPES,
        cache_path=".cache",
        open_browser=True,
    )
    return spotipy.Spotify(auth_manager=auth_manager, requests_timeout=15, retries=0)


def _rate_limit_exit(exc: "spotipy.SpotifyException") -> None:
    """Stop immediately on 429 instead of waiting hours for a retry."""
    if exc.http_status != 429:
        raise exc
    sys.exit(
        "Spotify rate limit hit (429). Too many API requests in a short time.\n\n"
        "What to do:\n"
        "  1. Stop running the script for a while (wait 30–60 minutes, or until tomorrow).\n"
        "  2. Do NOT keep re-running — each attempt can extend the limit.\n"
        "  3. Next time, use a cached playlist list (automatic after first success)\n"
        "     or pass --playlist \"Name\" to skip fetching the full list.\n"
        "  4. Use --control-only if you only need skip/timer controls on what's playing.\n\n"
        f"Spotify said: {exc.msg or exc}"
    )


def ensure_premium(sp: "spotipy.Spotify") -> None:
    try:
        me = sp.current_user()
    except spotipy.SpotifyException as exc:
        if exc.http_status == 403 and "owner of the app" in (exc.msg or "").lower():
            sys.exit(
                "Spotify returned 403: 'Active premium subscription required for the "
                "owner of the app.'\n\n"
                "As of Feb 2026, the account that OWNS your app in the Spotify Developer\n"
                "Dashboard must have an active Premium subscription. Things to check:\n\n"
                "  1. Open https://developer.spotify.com/dashboard and confirm WHICH\n"
                "     account is logged in (top-right). That exact account must be your\n"
                "     Premium one. A common mistake is creating the app on a different\n"
                "     (or free) account than the one you stream with.\n"
                "       -> If so: log into the dashboard with your Premium account,\n"
                "          create a new app, and put its Client ID/Secret in .env,\n"
                "          then delete the .cache file and re-run.\n\n"
                "  2. If you JUST upgraded to Premium, Spotify can take a few hours to\n"
                "     recognize it. Wait and try again.\n"
            )
        raise

    product = me.get("product")
    if product and product != "premium":
        sys.exit(
            f"Your Spotify account type is '{product}'. Live playback control "
            "requires Spotify Premium."
        )
    print(f"Logged in as: {me.get('display_name') or me.get('id')}")


# --------------------------------------------------------------------------- #
# Devices
# --------------------------------------------------------------------------- #
def choose_device(sp: "spotipy.Spotify", preferred: str | None = None) -> str:
    devices = sp.devices().get("devices", [])
    if not devices:
        sys.exit(
            "No Spotify devices found.\n"
            "Open Spotify on your phone or desktop (and start/pause any song so it "
            "registers as a device), then run this again."
        )

    if preferred:
        for d in devices:
            if preferred.lower() in d["name"].lower() or preferred == d["id"]:
                print(f"Using device: {d['name']}")
                return d["id"]
        print(f"Device matching '{preferred}' not found; choose below.")

    active = next((d for d in devices if d.get("is_active")), None)
    if active and len(devices) == 1:
        print(f"Using device: {active['name']}")
        return active["id"]

    print("\nAvailable devices:")
    for i, d in enumerate(devices, 1):
        marker = " (active)" if d.get("is_active") else ""
        print(f"  {i}. {d['name']} [{d['type']}]{marker}")
    idx = _prompt_index("Pick a device number: ", len(devices))
    return devices[idx]["id"]


# --------------------------------------------------------------------------- #
# Playlists
# --------------------------------------------------------------------------- #
def _load_playlist_cache(user_id: str) -> list[dict] | None:
    if not os.path.isfile(PLAYLIST_CACHE_PATH):
        return None
    try:
        with open(PLAYLIST_CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("user_id") != user_id:
            return None
        age = time.time() - data.get("saved_at", 0)
        if age > PLAYLIST_CACHE_TTL_SEC:
            return None
        return data.get("playlists") or None
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def _load_stale_playlist_cache(user_id: str) -> list[dict] | None:
    """Use when rate-limited — better than nothing."""
    if not os.path.isfile(PLAYLIST_CACHE_PATH):
        return None
    try:
        with open(PLAYLIST_CACHE_PATH, encoding="utf-8") as f:
            data = json.load(f)
        if data.get("user_id") != user_id:
            return None
        return data.get("playlists") or None
    except (OSError, json.JSONDecodeError, TypeError):
        return None


def _save_playlist_cache(user_id: str, playlists: list[dict]) -> None:
    slim = []
    for p in playlists:
        if not p:
            continue
        slim.append(
            {
                "id": p["id"],
                "name": p.get("name", ""),
                "owner": p.get("owner", {}),
                "tracks": p.get("tracks", {}),
            }
        )
    with open(PLAYLIST_CACHE_PATH, "w", encoding="utf-8") as f:
        json.dump({"user_id": user_id, "saved_at": time.time(), "playlists": slim}, f)


def _fetch_all_playlists(sp: "spotipy.Spotify") -> list[dict]:
    playlists: list[dict] = []
    try:
        results = sp.current_user_playlists(limit=50)
    except spotipy.SpotifyException as exc:
        _rate_limit_exit(exc)
        raise
    while results:
        playlists.extend(results["items"])
        print(f"  ...{len(playlists)} playlists loaded", flush=True)
        try:
            results = sp.next(results) if results.get("next") else None
        except spotipy.SpotifyException as exc:
            _rate_limit_exit(exc)
            raise
    return [p for p in playlists if p]


def choose_playlist(
    sp: "spotipy.Spotify",
    user_id: str,
    preferred: str | None = None,
    *,
    refresh: bool = False,
) -> tuple[str, str]:
    playlists: list[dict] | None = None
    if not refresh:
        playlists = _load_playlist_cache(user_id)
        if playlists:
            print(f"Using cached playlist list ({len(playlists)} playlists, <1h old).", flush=True)

    if playlists is None:
        print("Loading your playlists from Spotify...", flush=True)
        try:
            playlists = _fetch_all_playlists(sp)
        except spotipy.SpotifyException as exc:
            if exc.http_status == 429:
                stale = _load_stale_playlist_cache(user_id)
                if stale:
                    print(
                        "Rate limited — using older cached playlist list. "
                        "Wait before refreshing.",
                        flush=True,
                    )
                    playlists = stale
                else:
                    _rate_limit_exit(exc)
            else:
                raise
        else:
            _save_playlist_cache(user_id, playlists)

    if not playlists:
        sys.exit("No playlists found on your account.")

    def owned(p: dict) -> bool:
        return p.get("owner", {}).get("id") == user_id

    if preferred:
        for p in playlists:
            if preferred.lower() in p["name"].lower() or preferred == p["id"]:
                if not owned(p):
                    print(
                        f"Note: '{p['name']}' is a playlist you follow but don't own. "
                        "Spotify's dev-mode rules block reading other users' playlists, "
                        "so this will likely fail."
                    )
                return p["id"], p["name"]
        print(f"Playlist matching '{preferred}' not found; choose below.")

    print("\nYour playlists  (own = readable, foll = followed, blocked in dev mode):")
    for i, p in enumerate(playlists, 1):
        total = p.get("tracks", {}).get("total", "?")
        tag = "own " if owned(p) else "foll"
        print(f"  {i:>2}. [{tag}] {p['name']}  ({total} tracks)")
    idx = _prompt_index("Pick a playlist number: ", len(playlists))
    return playlists[idx]["id"], playlists[idx]["name"]


def fetch_track_uris(sp: "spotipy.Spotify", playlist_id: str) -> list[str]:
    uris: list[str] = []
    # Note: as of the Feb 2026 API changes each playlist row's track object is
    # under the "item" key (previously "track"). We request both so the parser
    # works on old and new responses.
    results = sp.playlist_items(
        playlist_id,
        fields="next,items(is_local,item(uri,is_playable),track(uri,is_playable))",
        additional_types=("track",),
        limit=100,
    )
    while results:
        for row in results["items"]:
            track = row.get("item") or row.get("track")
            if not track:
                continue
            # Skip local files (not playable via Web API) and unplayable tracks.
            if row.get("is_local") or track.get("is_playable") is False:
                continue
            uri = track.get("uri")
            if uri and uri.startswith("spotify:track:"):
                uris.append(uri)
        results = sp.next(results) if results.get("next") else None
    return uris


# --------------------------------------------------------------------------- #
# Playback
# --------------------------------------------------------------------------- #
def _find_temp_playlist(sp: "spotipy.Spotify", user_id: str) -> str | None:
    """Find our reusable scratch playlist by name (we can't create it ourselves
    because Spotify dev mode blocks playlist creation as of Feb 2026)."""
    results = sp.current_user_playlists(limit=50)
    while results:
        for p in results["items"]:
            if (
                p
                and p["name"] == TEMP_PLAYLIST_NAME
                and p.get("owner", {}).get("id") == user_id
            ):
                return p["id"]
        results = sp.next(results) if results.get("next") else None
    return None


def _write_order_to_playlist(
    sp: "spotipy.Spotify", playlist_id: str, uris: list[str]
) -> None:
    """Overwrite the scratch playlist's contents with `uris`, 100 at a time."""
    sp.playlist_replace_items(playlist_id, uris[:100])
    for i in range(100, len(uris), 100):
        sp.playlist_add_items(playlist_id, uris[i : i + 100])


def start_true_random(
    sp: "spotipy.Spotify", device_id: str, user_id: str, uris: list[str]
) -> None:
    """Write `uris` (already shuffled) into our scratch playlist and play it in order.

    Using a playlist as the playback context needs only a few API calls no matter
    how many tracks there are, avoiding the rate limits that per-track queueing
    hits. With shuffle OFF, Spotify plays the context top-to-bottom, so every
    song plays once before any repeat.
    """
    try:
        sp.shuffle(False, device_id=device_id)
    except spotipy.SpotifyException:
        pass  # Some devices reject this; our explicit order still wins.

    # Always mirror the shuffled order into the scratch playlist (when it exists)
    # so you can see/replay the exact order inside Spotify, regardless of which
    # playback path we use below.
    playlist_id = _find_temp_playlist(sp, user_id)
    if playlist_id:
        _write_order_to_playlist(sp, playlist_id, uris)

    # Preferred path: hand Spotify the explicit URI list in a single call. This
    # sets the exact queue with no playlist-context caching and no double-start,
    # so playback is clean (no blip) and always reflects the fresh order. It only
    # works up to roughly SINGLE_CALL_MAX tracks before the /play payload limit
    # (HTTP 413), so we skip the attempt entirely for clearly-too-large lists.
    if len(uris) <= SINGLE_CALL_MAX:
        try:
            sp.start_playback(device_id=device_id, uris=uris)
            return
        except spotipy.SpotifyException as exc:
            if exc.http_status != 413:
                raise

    # Fallback for very large playlists: play the scratch playlist as a context.
    # Spotify caches a playlist's track list, so to force a reload of the new
    # contents we briefly play track 0 as an ad-hoc URI (dropping the context),
    # then re-enter the playlist at position 0.
    print(
        f"Large playlist ({len(uris)} tracks): using playlist mode "
        "(a brief ~1s pause at the very start is normal)."
    )
    if not playlist_id:
        sys.exit(
            "This playlist is large enough to need the scratch playlist, which "
            "doesn't exist yet.\n\n"
            "  Spotify's dev-mode rules (Feb 2026) don't let this app create a "
            "playlist for you, so please create one manually:\n\n"
            "    1. In the Spotify app, create a new EMPTY playlist.\n"
            f"    2. Name it EXACTLY:  {TEMP_PLAYLIST_NAME}\n"
            "    3. Run this app again.\n"
        )

    context_uri = f"spotify:playlist:{playlist_id}"
    sp.start_playback(device_id=device_id, uris=[uris[0]])
    time.sleep(1.5)
    sp.start_playback(
        device_id=device_id,
        context_uri=context_uri,
        offset={"position": 0},
    )


def skip_track(sp: "spotipy.Spotify", device_id: str) -> None:
    sp.next_track(device_id=device_id)


def _format_ms(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def _read_key() -> str | None:
    """Non-blocking single key (Windows). Returns None if nothing pressed."""
    if msvcrt is None or not msvcrt.kbhit():
        return None
    ch = msvcrt.getwch()
    if ch in ("\r", "\n"):
        return "n"
    return ch.lower()


def playback_monitor(
    sp: "spotipy.Spotify",
    device_id: str,
    *,
    skip_after_sec: int = 0,
) -> None:
    """Poll playback, print track changes, optional auto-skip, manual skip keys."""
    print("\nPlayback controls (music keeps playing if you quit monitoring):")
    print("  n or Enter = skip to next track")
    if skip_after_sec > 0:
        print(f"  auto-skip  = after {skip_after_sec}s of each track")
    print("  q          = stop monitoring\n")
    time.sleep(1.5)
    last_uri: str | None = None
    skip_threshold_ms = skip_after_sec * 1000
    poll_sec = 1.5 if skip_after_sec > 0 else 3.0
    try:
        while True:
            key = _read_key()
            if key == "q":
                break
            if key == "n":
                try:
                    skip_track(sp, device_id)
                    print("  >> skipped")
                    last_uri = None
                except spotipy.SpotifyException as exc:
                    print(f"  >> skip failed: {exc}")
                time.sleep(0.5)
                continue

            playback = sp.current_playback()
            if playback and playback.get("item"):
                item = playback["item"]
                progress = playback.get("progress_ms") or 0
                if item["uri"] != last_uri:
                    last_uri = item["uri"]
                    artists = ", ".join(a["name"] for a in item["artists"])
                    dur = item.get("duration_ms") or 0
                    print(f"  ♪ {item['name']} — {artists}  [{_format_ms(progress)}/{_format_ms(dur)}]")

                if (
                    skip_threshold_ms > 0
                    and playback.get("is_playing")
                    and progress >= skip_threshold_ms
                ):
                    try:
                        skip_track(sp, device_id)
                        print(f"  >> auto-skipped at {_format_ms(progress)}")
                        last_uri = None
                    except spotipy.SpotifyException as exc:
                        print(f"  >> auto-skip failed: {exc}")
                    time.sleep(0.5)
                    continue

            time.sleep(poll_sec)
    except KeyboardInterrupt:
        pass
    print("\nStopped monitoring. Enjoy your music!")


def now_playing_monitor(sp: "spotipy.Spotify", device_id: str) -> None:
    """Legacy wrapper — use playback_monitor instead."""
    playback_monitor(sp, device_id)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _prompt_index(message: str, count: int) -> int:
    while True:
        raw = input(message).strip()
        if raw.isdigit() and 1 <= int(raw) <= count:
            return int(raw) - 1
        print(f"Please enter a number between 1 and {count}.")


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def main() -> None:
    parser = argparse.ArgumentParser(
        description="Play a Spotify playlist in genuinely random order (Premium required)."
    )
    parser.add_argument("--playlist", help="Playlist name (or part of it) to play.")
    parser.add_argument("--device", help="Device name (or part of it) to play on.")
    parser.add_argument(
        "--no-monitor",
        action="store_true",
        help="Don't show the live playback monitor after starting.",
    )
    parser.add_argument(
        "--skip-after",
        type=int,
        default=0,
        metavar="SECONDS",
        help="Auto-skip each track after this many seconds (0 = off). Example: 90 for 1:30.",
    )
    parser.add_argument(
        "--control-only",
        action="store_true",
        help="Skip shuffle/play; only attach playback controls to whatever is already playing.",
    )
    parser.add_argument(
        "--refresh-playlists",
        action="store_true",
        help="Ignore cached playlist list and fetch fresh from Spotify.",
    )
    args = parser.parse_args()

    sp = get_client()
    ensure_premium(sp)
    user_id = sp.current_user()["id"]

    device_id = choose_device(sp, args.device)

    if args.control_only:
        if args.no_monitor:
            sys.exit("--control-only needs the playback monitor; remove --no-monitor.")
        playback_monitor(sp, device_id, skip_after_sec=args.skip_after)
        return

    playlist_id, playlist_name = choose_playlist(
        sp, user_id, args.playlist, refresh=args.refresh_playlists
    )

    print(f"\nFetching tracks from '{playlist_name}'...")
    try:
        uris = fetch_track_uris(sp, playlist_id)
    except spotipy.SpotifyException as exc:
        if exc.http_status == 403:
            sys.exit(
                f"Can't read '{playlist_name}' (403). This is a playlist you follow but "
                "don't own, and Spotify's Feb 2026 dev-mode rules block reading other "
                "users' playlists. Pick one of your OWN playlists (marked 'own').\n"
                "Tip: to use a followed playlist, open it in Spotify, add the songs to "
                "one of your own playlists, and play that instead."
            )
        raise
    if not uris:
        sys.exit("That playlist has no playable Spotify tracks (local files are skipped).")

    _RNG.shuffle(uris)  # cryptographically-strong Fisher-Yates shuffle
    print(f"Shuffled {len(uris)} tracks into a true-random order.")
    print(f"Writing order into your '{TEMP_PLAYLIST_NAME}' playlist...")

    try:
        start_true_random(sp, device_id, user_id, uris)
    except spotipy.SpotifyException as exc:
        if exc.http_status == 403:
            sys.exit(
                "Failed with 403 Forbidden. Likely causes: the account isn't Premium, "
                "or Spotify dev-mode is blocking this write. Make sure you've created the "
                f"'{TEMP_PLAYLIST_NAME}' playlist yourself and that it's owned by you."
            )
        if exc.http_status == 404:
            sys.exit(
                "Playback failed (404): no active device. Open Spotify on the chosen "
                "device and play/pause a song, then try again."
            )
        raise

    if not args.no_monitor:
        playback_monitor(sp, device_id, skip_after_sec=args.skip_after)
    else:
        print("Playback started in true-random order.")


if __name__ == "__main__":
    main()
