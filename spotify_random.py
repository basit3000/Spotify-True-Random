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
import logging
import os
import random
import sys
import time

# Spotipy logs HTTP errors at error level even when we catch and handle them
# (e.g. the expected 413 for very large playlists). Silence its logger so users
# don't see scary tracebacks for situations the app handles gracefully.
logging.getLogger("spotipy").setLevel(logging.CRITICAL)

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
    return spotipy.Spotify(auth_manager=auth_manager, requests_timeout=15, retries=3)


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
def choose_playlist(sp: "spotipy.Spotify", preferred: str | None = None) -> tuple[str, str]:
    my_id = sp.current_user()["id"]

    playlists = []
    results = sp.current_user_playlists(limit=50)
    while results:
        playlists.extend(results["items"])
        results = sp.next(results) if results.get("next") else None

    playlists = [p for p in playlists if p]  # guard against None entries
    if not playlists:
        sys.exit("No playlists found on your account.")

    def owned(p: dict) -> bool:
        return p.get("owner", {}).get("id") == my_id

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


def now_playing_monitor(sp: "spotipy.Spotify") -> None:
    """Poll playback and print each track as it starts. Ctrl+C to exit."""
    print("\nNow playing your true-random order. Press Ctrl+C to stop monitoring")
    print("(your music keeps playing).\n")
    time.sleep(1.5)  # let Spotify register the new track before the first read
    last_uri = None
    try:
        while True:
            playback = sp.current_playback()
            if playback and playback.get("item"):
                item = playback["item"]
                if item["uri"] != last_uri:
                    last_uri = item["uri"]
                    artists = ", ".join(a["name"] for a in item["artists"])
                    print(f"  ♪ {item['name']} — {artists}")
            time.sleep(3)
    except KeyboardInterrupt:
        print("\nStopped monitoring. Enjoy your music!")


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
        help="Don't show the live 'now playing' feed after starting playback.",
    )
    args = parser.parse_args()

    sp = get_client()
    ensure_premium(sp)
    user_id = sp.current_user()["id"]

    device_id = choose_device(sp, args.device)
    playlist_id, playlist_name = choose_playlist(sp, args.playlist)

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
        now_playing_monitor(sp)
    else:
        print("Playback started in true-random order.")


if __name__ == "__main__":
    main()
