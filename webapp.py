"""Local web UI for Spotify True Random.

    python webapp.py

Opens http://127.0.0.1:5050 — uses the same .env / .cache as the CLI.
"""

from __future__ import annotations

import threading
import webbrowser
from pathlib import Path

from flask import Flask, jsonify, request, send_from_directory

from spotify_core import (
    AuthError,
    ConfigError,
    ForbiddenError,
    NotFoundError,
    PlaybackError,
    RateLimitError,
    TrueRandomError,
    current_playback,
    device_to_public_dict,
    ensure_premium,
    get_client,
    list_devices,
    load_playlists,
    play_playlist_true_random,
    playback_to_public_dict,
    playlist_infos,
    playlist_to_public_dict,
    skip_track,
)

WEB_DIR = Path(__file__).resolve().parent / "web"
HOST = "127.0.0.1"
PORT = 5050

app = Flask(__name__, static_folder=None)

_lock = threading.Lock()
_sp = None
_user = None
_skip_after = 0
_last_device_id: str | None = None
_auto_skipped_uri: str | None = None


def _client():
    global _sp, _user
    with _lock:
        if _sp is None:
            _sp = get_client(open_browser=True)
            _user = ensure_premium(_sp)
        return _sp, _user


def _err(exc: Exception, status: int = 400):
    body = {"error": str(exc)}
    if isinstance(exc, RateLimitError) and exc.retry_after is not None:
        body["retry_after"] = exc.retry_after
    return jsonify(body), status


@app.get("/")
def index():
    return send_from_directory(WEB_DIR, "index.html")


@app.get("/static/<path:filename>")
def static_files(filename: str):
    return send_from_directory(WEB_DIR, filename)


@app.get("/api/me")
def api_me():
    try:
        _, user = _client()
        return jsonify(
            {
                "ok": True,
                "display_name": user.display_name,
                "id": user.id,
                "product": user.product,
                "skip_after": _skip_after,
                "last_device_id": _last_device_id,
            }
        )
    except (ConfigError, AuthError) as exc:
        return _err(exc, 401)
    except RateLimitError as exc:
        return _err(exc, 429)
    except TrueRandomError as exc:
        return _err(exc, 400)


@app.get("/api/devices")
def api_devices():
    try:
        sp, _ = _client()
        devices = list_devices(sp)
        return jsonify({"devices": [device_to_public_dict(d) for d in devices]})
    except RateLimitError as exc:
        return _err(exc, 429)
    except TrueRandomError as exc:
        return _err(exc, 400)


@app.get("/api/playlists")
def api_playlists():
    try:
        sp, user = _client()
        refresh = request.args.get("refresh") in ("1", "true", "yes")
        playlists, used_cache = load_playlists(sp, user.id, refresh=refresh)
        infos = playlist_infos(playlists, user.id)
        return jsonify(
            {
                "playlists": [playlist_to_public_dict(p) for p in infos],
                "cached": used_cache,
            }
        )
    except RateLimitError as exc:
        return _err(exc, 429)
    except TrueRandomError as exc:
        return _err(exc, 400)


@app.post("/api/play")
def api_play():
    global _last_device_id, _skip_after, _auto_skipped_uri
    data = request.get_json(silent=True) or {}
    playlist_id = data.get("playlist_id")
    device_id = data.get("device_id")
    playlist_name = data.get("playlist_name") or "playlist"
    if data.get("skip_after") is not None:
        try:
            _skip_after = max(0, int(data["skip_after"]))
        except (TypeError, ValueError):
            pass
    if not playlist_id or not device_id:
        return _err(ValueError("playlist_id and device_id are required"), 400)
    try:
        sp, user = _client()
        result = play_playlist_true_random(
            sp,
            user_id=user.id,
            playlist_id=playlist_id,
            playlist_name=playlist_name,
            device_id=device_id,
        )
        _last_device_id = device_id
        _auto_skipped_uri = None
        return jsonify(
            {
                "ok": True,
                "track_count": result.track_count,
                "message": result.message,
                "used_playlist_mode": result.used_playlist_mode,
            }
        )
    except RateLimitError as exc:
        return _err(exc, 429)
    except ForbiddenError as exc:
        return _err(exc, 403)
    except NotFoundError as exc:
        return _err(exc, 404)
    except PlaybackError as exc:
        return _err(exc, 400)
    except TrueRandomError as exc:
        return _err(exc, 400)


@app.post("/api/skip")
def api_skip():
    global _last_device_id, _auto_skipped_uri
    data = request.get_json(silent=True) or {}
    device_id = data.get("device_id") or _last_device_id
    if not device_id:
        return _err(ValueError("device_id is required (or play once first)"), 400)
    try:
        sp, _ = _client()
        skip_track(sp, device_id)
        _last_device_id = device_id
        _auto_skipped_uri = None
        return jsonify({"ok": True})
    except RateLimitError as exc:
        return _err(exc, 429)
    except TrueRandomError as exc:
        return _err(exc, 400)


@app.get("/api/playback")
def api_playback():
    global _auto_skipped_uri, _last_device_id
    try:
        sp, _ = _client()
        pb = current_playback(sp)
        # Server-side auto-skip (debounced per track URI)
        if (
            pb
            and _skip_after > 0
            and pb.is_playing
            and pb.progress_ms >= _skip_after * 1000
            and pb.track_uri
            and pb.track_uri != _auto_skipped_uri
        ):
            device_id = pb.device_id or _last_device_id
            if device_id:
                try:
                    skip_track(sp, device_id)
                    _auto_skipped_uri = pb.track_uri
                    _last_device_id = device_id
                    pb = current_playback(sp)
                except TrueRandomError:
                    pass
        return jsonify({"playback": playback_to_public_dict(pb), "skip_after": _skip_after})
    except RateLimitError as exc:
        return _err(exc, 429)
    except TrueRandomError as exc:
        return _err(exc, 400)


@app.post("/api/control")
def api_control():
    global _skip_after, _last_device_id
    data = request.get_json(silent=True) or {}
    if "skip_after" in data:
        try:
            _skip_after = max(0, min(600, int(data["skip_after"])))
        except (TypeError, ValueError):
            return _err(ValueError("skip_after must be an integer"), 400)
    if data.get("device_id"):
        _last_device_id = data["device_id"]
    return jsonify({"ok": True, "skip_after": _skip_after, "last_device_id": _last_device_id})


def main() -> None:
    url = f"http://{HOST}:{PORT}/"
    print(f"True Random web UI → {url}")
    print("Press Ctrl+C to stop.\n")
    threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    app.run(host=HOST, port=PORT, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
