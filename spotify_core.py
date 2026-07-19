"""Shared Spotify True Random logic used by the CLI and web UI.

Raises typed errors instead of calling sys.exit / print so callers can
present messages in a terminal or browser.
"""

from __future__ import annotations

import json
import logging
import os
import random
import time
from dataclasses import dataclass
from typing import Any, Callable

try:
    import spotipy
    from spotipy.oauth2 import SpotifyOAuth
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "Missing dependency 'spotipy'. Run:  pip install -r requirements.txt"
    ) from exc

try:
    from dotenv import load_dotenv
except ImportError as exc:  # pragma: no cover
    raise ImportError(
        "Missing dependency 'python-dotenv'. Run:  pip install -r requirements.txt"
    ) from exc

logging.getLogger("spotipy").setLevel(logging.WARNING)

SCOPES = (
    "user-read-playback-state "
    "user-modify-playback-state "
    "playlist-read-private "
    "playlist-read-collaborative "
    "playlist-modify-private "
    "playlist-modify-public"
)

TEMP_PLAYLIST_NAME = "True Random (auto-generated)"
PLAYLIST_CACHE_PATH = ".playlist_cache.json"
PLAYLIST_CACHE_TTL_SEC = 3600
SINGLE_CALL_MAX = 650

_RNG = random.SystemRandom()

RATE_LIMIT_HELP = (
    "Spotify rate limit hit (429). Too many API requests in a short time.\n\n"
    "What to do:\n"
    "  1. Stop for a while (wait 30–60 minutes, or until tomorrow).\n"
    "  2. Do NOT keep re-running — each attempt can extend the limit.\n"
    "  3. Next time, use a cached playlist list (automatic after first success)\n"
    "     or pass --playlist \"Name\" to skip fetching the full list.\n"
    "  4. Use --control-only if you only need skip/timer controls on what's playing."
)

OWNER_PREMIUM_HELP = (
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
    "     recognize it. Wait and try again."
)

SCRATCH_PLAYLIST_HELP = (
    "This playlist is large enough to need the scratch playlist, which "
    "doesn't exist yet.\n\n"
    "  Spotify's dev-mode rules (Feb 2026) don't let this app create a "
    "playlist for you, so please create one manually:\n\n"
    "    1. In the Spotify app, create a new EMPTY playlist.\n"
    f"    2. Name it EXACTLY:  {TEMP_PLAYLIST_NAME}\n"
    "    3. Run this app again."
)


class TrueRandomError(Exception):
    """Base error with a user-facing message."""


class ConfigError(TrueRandomError):
    pass


class AuthError(TrueRandomError):
    pass


class RateLimitError(TrueRandomError):
    def __init__(self, message: str, *, retry_after: int | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class NotFoundError(TrueRandomError):
    pass


class ForbiddenError(TrueRandomError):
    pass


class PlaybackError(TrueRandomError):
    pass


@dataclass
class UserInfo:
    id: str
    display_name: str
    product: str | None


@dataclass
class DeviceInfo:
    id: str
    name: str
    type: str
    is_active: bool


@dataclass
class PlaylistInfo:
    id: str
    name: str
    total: int | str
    owned: bool


@dataclass
class PlaybackInfo:
    track_uri: str
    track_name: str
    artist_names: str
    progress_ms: int
    duration_ms: int
    is_playing: bool
    device_id: str | None = None
    device_name: str | None = None


@dataclass
class PlayResult:
    track_count: int
    playlist_name: str
    used_playlist_mode: bool
    message: str


def _retry_after_from_exc(exc: "spotipy.SpotifyException") -> int | None:
    headers = getattr(exc, "headers", None) or {}
    raw = headers.get("Retry-After") or headers.get("retry-after")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def raise_for_spotify(exc: "spotipy.SpotifyException") -> None:
    """Convert a SpotifyException into a typed TrueRandomError, or re-raise."""
    if exc.http_status == 429:
        retry = _retry_after_from_exc(exc)
        detail = f"\n\nSpotify said: {exc.msg or exc}"
        if retry is not None:
            detail = f"\n\nRetry-After: {retry}s.{detail}"
        raise RateLimitError(RATE_LIMIT_HELP + detail, retry_after=retry) from exc
    raise exc


def _require_env() -> None:
    load_dotenv()
    missing = [
        var
        for var in ("SPOTIPY_CLIENT_ID", "SPOTIPY_CLIENT_SECRET", "SPOTIPY_REDIRECT_URI")
        if not os.getenv(var)
    ]
    if missing:
        raise ConfigError(
            "Missing config: "
            + ", ".join(missing)
            + "\nCopy 'env.example' to '.env' and fill in your Spotify app credentials.\n"
            "See the README for step-by-step setup."
        )


def make_oauth(*, open_browser: bool = True) -> "SpotifyOAuth":
    _require_env()
    return SpotifyOAuth(
        scope=SCOPES,
        cache_path=".cache",
        open_browser=open_browser,
    )


def has_cached_token() -> bool:
    """True if .cache already has a usable (or refreshable) token."""
    try:
        oauth = make_oauth(open_browser=False)
    except ConfigError:
        return False
    return oauth.get_cached_token() is not None


def get_client(*, open_browser: bool = True) -> "spotipy.Spotify":
    auth_manager = make_oauth(open_browser=open_browser)
    return spotipy.Spotify(auth_manager=auth_manager, requests_timeout=15, retries=0)


def ensure_token(sp: "spotipy.Spotify", *, open_browser: bool = True) -> None:
    """Acquire / refresh an access token. May open the browser if open_browser=True."""
    auth = sp.auth_manager
    if auth is None:
        raise AuthError("No auth manager configured.")
    token = auth.get_cached_token()
    if token:
        return
    if not open_browser:
        raise AuthError(
            "Not logged in to Spotify. Approve access in the browser when prompted, "
            "or run the CLI once (`python spotify_random.py`) to create a .cache file."
        )
    # Interactive local-server OAuth (blocks until the user finishes in the browser).
    auth.get_access_token(as_dict=False, check_cache=False)


def ensure_premium(sp: "spotipy.Spotify") -> UserInfo:
    try:
        me = sp.current_user()
    except spotipy.SpotifyException as exc:
        if exc.http_status == 403 and "owner of the app" in (exc.msg or "").lower():
            raise AuthError(OWNER_PREMIUM_HELP) from exc
        raise_for_spotify(exc)
        raise

    product = me.get("product")
    if product and product != "premium":
        raise AuthError(
            f"Your Spotify account type is '{product}'. Live playback control "
            "requires Spotify Premium."
        )
    return UserInfo(
        id=me["id"],
        display_name=me.get("display_name") or me.get("id") or "",
        product=product,
    )


def list_devices(sp: "spotipy.Spotify") -> list[DeviceInfo]:
    try:
        raw = sp.devices().get("devices", [])
    except spotipy.SpotifyException as exc:
        raise_for_spotify(exc)
        raise
    return [
        DeviceInfo(
            id=d["id"],
            name=d.get("name", "Unknown"),
            type=d.get("type", "Unknown"),
            is_active=bool(d.get("is_active")),
        )
        for d in raw
    ]


def pick_device_id(
    devices: list[DeviceInfo], preferred: str | None = None
) -> str | None:
    if not devices:
        return None
    if preferred:
        for d in devices:
            if preferred.lower() in d.name.lower() or preferred == d.id:
                return d.id
    active = next((d for d in devices if d.is_active), None)
    if active:
        return active.id
    return devices[0].id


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


def _fetch_all_playlists(
    sp: "spotipy.Spotify",
    on_progress: Callable[[int], None] | None = None,
) -> list[dict]:
    playlists: list[dict] = []
    try:
        results = sp.current_user_playlists(limit=50)
    except spotipy.SpotifyException as exc:
        raise_for_spotify(exc)
        raise
    while results:
        playlists.extend(results["items"])
        if on_progress:
            on_progress(len(playlists))
        try:
            results = sp.next(results) if results.get("next") else None
        except spotipy.SpotifyException as exc:
            raise_for_spotify(exc)
            raise
    return [p for p in playlists if p]


def load_playlists(
    sp: "spotipy.Spotify",
    user_id: str,
    *,
    refresh: bool = False,
    on_progress: Callable[[int], None] | None = None,
) -> tuple[list[dict], bool]:
    """Return (raw playlists, used_cache)."""
    playlists: list[dict] | None = None
    used_cache = False
    if not refresh:
        playlists = _load_playlist_cache(user_id)
        if playlists:
            used_cache = True
            return playlists, used_cache

    try:
        playlists = _fetch_all_playlists(sp, on_progress=on_progress)
    except RateLimitError:
        stale = _load_stale_playlist_cache(user_id)
        if stale:
            return stale, True
        raise
    _save_playlist_cache(user_id, playlists)
    return playlists, False


def playlist_infos(playlists: list[dict], user_id: str) -> list[PlaylistInfo]:
    out: list[PlaylistInfo] = []
    for p in playlists:
        owner_id = (p.get("owner") or {}).get("id")
        total = (p.get("tracks") or {}).get("total", "?")
        out.append(
            PlaylistInfo(
                id=p["id"],
                name=p.get("name", "(untitled)"),
                total=total if total is not None else "?",
                owned=owner_id == user_id,
            )
        )
    return out


def find_playlist(
    playlists: list[dict], preferred: str, user_id: str
) -> tuple[str, str, bool] | None:
    """Return (id, name, owned) or None."""
    for p in playlists:
        if preferred.lower() in p["name"].lower() or preferred == p["id"]:
            owned = (p.get("owner") or {}).get("id") == user_id
            return p["id"], p["name"], owned
    return None


def fetch_track_uris(sp: "spotipy.Spotify", playlist_id: str) -> list[str]:
    uris: list[str] = []
    try:
        results = sp.playlist_items(
            playlist_id,
            fields="next,items(is_local,item(uri,is_playable),track(uri,is_playable))",
            additional_types=("track",),
            limit=100,
        )
    except spotipy.SpotifyException as exc:
        if exc.http_status == 403:
            raise ForbiddenError(
                "Can't read this playlist (403). Spotify's Feb 2026 dev-mode "
                "rules block reading other users' playlists. Pick one you own."
            ) from exc
        raise_for_spotify(exc)
        raise

    while results:
        for row in results["items"]:
            track = row.get("item") or row.get("track")
            if not track:
                continue
            if row.get("is_local") or track.get("is_playable") is False:
                continue
            uri = track.get("uri")
            if uri and uri.startswith("spotify:track:"):
                uris.append(uri)
        try:
            results = sp.next(results) if results.get("next") else None
        except spotipy.SpotifyException as exc:
            raise_for_spotify(exc)
            raise
    return uris


def _find_temp_playlist(sp: "spotipy.Spotify", user_id: str) -> str | None:
    try:
        results = sp.current_user_playlists(limit=50)
    except spotipy.SpotifyException as exc:
        raise_for_spotify(exc)
        raise
    while results:
        for p in results["items"]:
            if (
                p
                and p["name"] == TEMP_PLAYLIST_NAME
                and p.get("owner", {}).get("id") == user_id
            ):
                return p["id"]
        try:
            results = sp.next(results) if results.get("next") else None
        except spotipy.SpotifyException as exc:
            raise_for_spotify(exc)
            raise
    return None


def _write_order_to_playlist(
    sp: "spotipy.Spotify", playlist_id: str, uris: list[str]
) -> None:
    try:
        sp.playlist_replace_items(playlist_id, uris[:100])
        for i in range(100, len(uris), 100):
            sp.playlist_add_items(playlist_id, uris[i : i + 100])
    except spotipy.SpotifyException as exc:
        raise_for_spotify(exc)
        raise


def shuffle_uris(uris: list[str]) -> list[str]:
    shuffled = list(uris)
    _RNG.shuffle(shuffled)
    return shuffled


def start_true_random(
    sp: "spotipy.Spotify",
    device_id: str,
    user_id: str,
    uris: list[str],
) -> bool:
    """Start playback of already-shuffled URIs. Returns True if playlist-mode was used."""
    try:
        sp.shuffle(False, device_id=device_id)
    except spotipy.SpotifyException:
        pass

    try:
        playlist_id = _find_temp_playlist(sp, user_id)
        if playlist_id:
            _write_order_to_playlist(sp, playlist_id, uris)

        if len(uris) <= SINGLE_CALL_MAX:
            try:
                sp.start_playback(device_id=device_id, uris=uris)
                return False
            except spotipy.SpotifyException as exc:
                if exc.http_status == 429:
                    raise_for_spotify(exc)
                if exc.http_status != 413:
                    if exc.http_status == 404:
                        raise NotFoundError(
                            "Playback failed (404): no active device. Open Spotify "
                            "on the chosen device and play/pause a song, then try again."
                        ) from exc
                    if exc.http_status == 403:
                        raise ForbiddenError(
                            "Failed with 403 Forbidden. Likely causes: the account "
                            "isn't Premium, or Spotify dev-mode is blocking this write. "
                            f"Make sure you've created the '{TEMP_PLAYLIST_NAME}' "
                            "playlist yourself and that it's owned by you."
                        ) from exc
                    raise

        if not playlist_id:
            raise PlaybackError(SCRATCH_PLAYLIST_HELP)

        context_uri = f"spotify:playlist:{playlist_id}"
        sp.start_playback(device_id=device_id, uris=[uris[0]])
        time.sleep(1.5)
        sp.start_playback(
            device_id=device_id,
            context_uri=context_uri,
            offset={"position": 0},
        )
        return True
    except spotipy.SpotifyException as exc:
        if exc.http_status == 404:
            raise NotFoundError(
                "Playback failed (404): no active device. Open Spotify on the chosen "
                "device and play/pause a song, then try again."
            ) from exc
        if exc.http_status == 403:
            raise ForbiddenError(
                "Failed with 403 Forbidden. Likely causes: the account isn't Premium, "
                "or Spotify dev-mode is blocking this write. Make sure you've created "
                f"the '{TEMP_PLAYLIST_NAME}' playlist yourself and that it's owned by you."
            ) from exc
        raise_for_spotify(exc)
        raise


def play_playlist_true_random(
    sp: "spotipy.Spotify",
    *,
    user_id: str,
    playlist_id: str,
    playlist_name: str,
    device_id: str,
) -> PlayResult:
    try:
        uris = fetch_track_uris(sp, playlist_id)
    except ForbiddenError as exc:
        raise ForbiddenError(
            f"Can't read '{playlist_name}' (403). This is a playlist you follow but "
            "don't own, and Spotify's Feb 2026 dev-mode rules block reading other "
            "users' playlists. Pick one of your OWN playlists (marked 'own').\n"
            "Tip: to use a followed playlist, open it in Spotify, add the songs to "
            "one of your own playlists, and play that instead."
        ) from exc

    if not uris:
        raise PlaybackError(
            "That playlist has no playable Spotify tracks (local files are skipped)."
        )

    shuffled = shuffle_uris(uris)
    used_mode = start_true_random(sp, device_id, user_id, shuffled)
    msg = (
        f"Playing '{playlist_name}' in true-random order ({len(shuffled)} tracks)."
        + (
            " Large playlist: brief pause at start is normal."
            if used_mode
            else ""
        )
    )
    return PlayResult(
        track_count=len(shuffled),
        playlist_name=playlist_name,
        used_playlist_mode=used_mode,
        message=msg,
    )


def skip_track(sp: "spotipy.Spotify", device_id: str) -> None:
    try:
        sp.next_track(device_id=device_id)
    except spotipy.SpotifyException as exc:
        raise_for_spotify(exc)
        raise


def current_playback(sp: "spotipy.Spotify") -> PlaybackInfo | None:
    try:
        pb = sp.current_playback()
    except spotipy.SpotifyException as exc:
        raise_for_spotify(exc)
        raise
    if not pb or not pb.get("item"):
        return None
    item = pb["item"]
    artists = ", ".join(a["name"] for a in item.get("artists") or [])
    device = pb.get("device") or {}
    return PlaybackInfo(
        track_uri=item.get("uri") or "",
        track_name=item.get("name") or "",
        artist_names=artists,
        progress_ms=int(pb.get("progress_ms") or 0),
        duration_ms=int(item.get("duration_ms") or 0),
        is_playing=bool(pb.get("is_playing")),
        device_id=device.get("id"),
        device_name=device.get("name"),
    )


def format_ms(ms: int) -> str:
    s = max(0, ms // 1000)
    return f"{s // 60}:{s % 60:02d}"


def playlist_to_public_dict(p: PlaylistInfo) -> dict[str, Any]:
    return {
        "id": p.id,
        "name": p.name,
        "total": p.total,
        "owned": p.owned,
    }


def device_to_public_dict(d: DeviceInfo) -> dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "type": d.type,
        "is_active": d.is_active,
    }


def playback_to_public_dict(pb: PlaybackInfo | None) -> dict[str, Any] | None:
    if pb is None:
        return None
    return {
        "track_uri": pb.track_uri,
        "track_name": pb.track_name,
        "artist_names": pb.artist_names,
        "progress_ms": pb.progress_ms,
        "duration_ms": pb.duration_ms,
        "is_playing": pb.is_playing,
        "device_id": pb.device_id,
        "device_name": pb.device_name,
        "progress_label": format_ms(pb.progress_ms),
        "duration_label": format_ms(pb.duration_ms),
    }
