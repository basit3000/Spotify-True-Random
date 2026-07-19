"""Spotify True Random — CLI entry point.

See spotify_core.py for shared playback logic. For a browser UI, run webapp.py.
"""

from __future__ import annotations

import argparse
import select
import sys
import time

try:
    import msvcrt  # Windows: non-blocking key reads during playback monitor
except ImportError:
    msvcrt = None  # type: ignore

try:
    import termios
    import tty
except ImportError:
    termios = None  # type: ignore
    tty = None  # type: ignore

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except (AttributeError, ValueError):
    pass

import spotipy

from spotify_core import (
    TEMP_PLAYLIST_NAME,
    AuthError,
    ConfigError,
    ForbiddenError,
    NotFoundError,
    PlaybackError,
    RateLimitError,
    TrueRandomError,
    current_playback,
    ensure_premium,
    find_playlist,
    format_ms,
    get_client,
    list_devices,
    load_playlists,
    pick_device_id,
    play_playlist_true_random,
    playlist_infos,
    skip_track,
)


# --------------------------------------------------------------------------- #
# Keyboard (Windows + Unix)
# --------------------------------------------------------------------------- #
class _UnixKeyReader:
    """Non-blocking single-character reads via termios + select."""

    def __init__(self) -> None:
        self._fd: int | None = None
        self._old: list | None = None
        if (
            termios is None
            or tty is None
            or not sys.stdin.isatty()
        ):
            return
        try:
            self._fd = sys.stdin.fileno()
            self._old = termios.tcgetattr(self._fd)
            tty.setcbreak(self._fd)
        except (termios.error, ValueError, OSError):
            self._fd = None
            self._old = None

    def read(self) -> str | None:
        if self._fd is None:
            return None
        try:
            ready, _, _ = select.select([sys.stdin], [], [], 0)
        except (ValueError, OSError):
            return None
        if not ready:
            return None
        ch = sys.stdin.read(1)
        if ch in ("\r", "\n"):
            return "n"
        return ch.lower() if ch else None

    def close(self) -> None:
        if self._fd is not None and self._old is not None and termios is not None:
            try:
                termios.tcsetattr(self._fd, termios.TCSADRAIN, self._old)
            except (termios.error, OSError):
                pass
        self._fd = None
        self._old = None


_unix_keys: _UnixKeyReader | None = None


def _read_key() -> str | None:
    """Non-blocking single key. Returns None if nothing pressed."""
    if msvcrt is not None:
        if not msvcrt.kbhit():
            return None
        ch = msvcrt.getwch()
        if ch in ("\r", "\n"):
            return "n"
        return ch.lower()

    global _unix_keys
    if _unix_keys is None:
        _unix_keys = _UnixKeyReader()
    return _unix_keys.read()


def _close_key_reader() -> None:
    global _unix_keys
    if _unix_keys is not None:
        _unix_keys.close()
        _unix_keys = None


# --------------------------------------------------------------------------- #
# CLI helpers
# --------------------------------------------------------------------------- #
def _die(message: str, code: int = 1) -> None:
    sys.exit(message)


def _prompt_index(message: str, count: int) -> int:
    while True:
        raw = input(message).strip()
        if raw.isdigit() and 1 <= int(raw) <= count:
            return int(raw) - 1
        print(f"Please enter a number between 1 and {count}.")


def choose_device(sp: "spotipy.Spotify", preferred: str | None = None) -> str:
    try:
        devices = list_devices(sp)
    except TrueRandomError as exc:
        _die(str(exc))

    if not devices:
        _die(
            "No Spotify devices found.\n"
            "Open Spotify on your phone or desktop (and start/pause any song so it "
            "registers as a device), then run this again."
        )

    if preferred:
        match = pick_device_id(devices, preferred)
        if match and any(
            preferred.lower() in d.name.lower() or preferred == d.id for d in devices
        ):
            name = next(d.name for d in devices if d.id == match)
            print(f"Using device: {name}")
            return match
        print(f"Device matching '{preferred}' not found; choose below.")

    if len(devices) == 1:
        print(f"Using device: {devices[0].name}")
        return devices[0].id

    print("\nAvailable devices:")
    for i, d in enumerate(devices, 1):
        marker = " (active)" if d.is_active else ""
        print(f"  {i}. {d.name} [{d.type}]{marker}")
    idx = _prompt_index("Pick a device number: ", len(devices))
    return devices[idx].id


def choose_playlist(
    sp: "spotipy.Spotify",
    user_id: str,
    preferred: str | None = None,
    *,
    refresh: bool = False,
) -> tuple[str, str]:
    def on_progress(n: int) -> None:
        print(f"  ...{n} playlists loaded", flush=True)

    if refresh:
        print("Loading your playlists from Spotify...", flush=True)

    try:
        playlists, used_cache = load_playlists(
            sp, user_id, refresh=refresh, on_progress=on_progress
        )
    except RateLimitError as exc:
        _die(str(exc))
    except TrueRandomError as exc:
        _die(str(exc))

    if used_cache:
        print(
            f"Using cached playlist list ({len(playlists)} playlists, <1h old).",
            flush=True,
        )
    elif not refresh:
        print(f"Loaded {len(playlists)} playlists from Spotify.", flush=True)

    if not playlists:
        _die("No playlists found on your account.")

    if preferred:
        found = find_playlist(playlists, preferred, user_id)
        if found:
            pid, name, owned = found
            if not owned:
                print(
                    f"Note: '{name}' is a playlist you follow but don't own. "
                    "Spotify's dev-mode rules block reading other users' playlists, "
                    "so this will likely fail."
                )
            return pid, name
        print(f"Playlist matching '{preferred}' not found; choose below.")

    infos = playlist_infos(playlists, user_id)
    print("\nYour playlists  (own = readable, foll = followed, blocked in dev mode):")
    for i, p in enumerate(infos, 1):
        tag = "own " if p.owned else "foll"
        print(f"  {i:>2}. [{tag}] {p.name}  ({p.total} tracks)")
    idx = _prompt_index("Pick a playlist number: ", len(infos))
    return infos[idx].id, infos[idx].name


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
    auto_skipped_uri: str | None = None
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
                    auto_skipped_uri = None
                except TrueRandomError as exc:
                    print(f"  >> skip failed: {exc}")
                except spotipy.SpotifyException as exc:
                    print(f"  >> skip failed: {exc}")
                time.sleep(0.5)
                continue

            try:
                playback = current_playback(sp)
            except RateLimitError as exc:
                print(f"  >> {exc}")
                break
            except TrueRandomError as exc:
                print(f"  >> playback poll failed: {exc}")
                time.sleep(poll_sec)
                continue

            if playback:
                progress = playback.progress_ms
                if playback.track_uri != last_uri:
                    last_uri = playback.track_uri
                    auto_skipped_uri = None
                    print(
                        f"  ♪ {playback.track_name} — {playback.artist_names}  "
                        f"[{format_ms(progress)}/{format_ms(playback.duration_ms)}]"
                    )

                if (
                    skip_threshold_ms > 0
                    and playback.is_playing
                    and progress >= skip_threshold_ms
                    and playback.track_uri != auto_skipped_uri
                ):
                    try:
                        skip_track(sp, device_id)
                        print(f"  >> auto-skipped at {format_ms(progress)}")
                        auto_skipped_uri = playback.track_uri
                        last_uri = None
                    except TrueRandomError as exc:
                        print(f"  >> auto-skip failed: {exc}")
                    except spotipy.SpotifyException as exc:
                        print(f"  >> auto-skip failed: {exc}")
                    time.sleep(0.5)
                    continue

            time.sleep(poll_sec)
    except KeyboardInterrupt:
        pass
    finally:
        _close_key_reader()
    print("\nStopped monitoring. Enjoy your music!")


def now_playing_monitor(sp: "spotipy.Spotify", device_id: str) -> None:
    """Legacy wrapper — use playback_monitor instead."""
    playback_monitor(sp, device_id)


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

    try:
        sp = get_client()
        user = ensure_premium(sp)
    except (ConfigError, AuthError, RateLimitError) as exc:
        _die(str(exc))

    print(f"Logged in as: {user.display_name}")
    user_id = user.id

    try:
        device_id = choose_device(sp, args.device)
    except TrueRandomError as exc:
        _die(str(exc))

    if args.control_only:
        if args.no_monitor:
            _die("--control-only needs the playback monitor; remove --no-monitor.")
        playback_monitor(sp, device_id, skip_after_sec=args.skip_after)
        return

    playlist_id, playlist_name = choose_playlist(
        sp, user_id, args.playlist, refresh=args.refresh_playlists
    )

    print(f"\nFetching tracks from '{playlist_name}'...")
    print(f"Writing order into your '{TEMP_PLAYLIST_NAME}' playlist...")

    try:
        result = play_playlist_true_random(
            sp,
            user_id=user_id,
            playlist_id=playlist_id,
            playlist_name=playlist_name,
            device_id=device_id,
        )
    except (ForbiddenError, NotFoundError, PlaybackError, RateLimitError) as exc:
        _die(str(exc))
    except TrueRandomError as exc:
        _die(str(exc))

    print(f"Shuffled {result.track_count} tracks into a true-random order.")
    if result.used_playlist_mode:
        print(
            f"Large playlist ({result.track_count} tracks): using playlist mode "
            "(a brief ~1s pause at the very start is normal)."
        )

    if not args.no_monitor:
        playback_monitor(sp, device_id, skip_after_sec=args.skip_after)
    else:
        print("Playback started in true-random order.")


if __name__ == "__main__":
    main()
