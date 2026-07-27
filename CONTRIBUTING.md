# Contributing to Spotify True Random

Thanks for your interest in contributing! This project is a personal tool for
true-random Spotify playback (**Python CLI + local web UI + Android app**). All
contributions are welcome — bug fixes, docs, features, and tests.

## Before you start

1. Read the [README](README.md) and, for Android work, [android/README.md](android/README.md).
2. You need your **own** [Spotify Developer app](https://developer.spotify.com/dashboard)
   with **Premium** on the owner account (Feb 2026 dev-mode rule).
3. Do **not** commit `.env`, `.cache`, `.playlist_cache.json`, or any credentials.

## How to contribute

### Report a bug or suggest a feature

Open an [issue](https://github.com/basit3000/Spotify-True-Random/issues) with:

- What you expected vs what happened
- Steps to reproduce (CLI flags, web UI steps, playlist size, platform)
- Error messages or screenshots if relevant

### Submit a code change

1. **Fork** the repository and create a branch from `main`:
   ```bash
   git checkout -b fix/my-change
   ```
2. **Make your changes** — keep diffs focused; match existing style.
3. **Test locally:**
   - **CLI:** `python spotify_random.py --help` and a quick run against your account
     (avoid hammering the API — see README rate limits).
   - **Web UI:** `python webapp.py`, open `http://127.0.0.1:5050`, smoke-test
     login → device → play / skip / auto-skip.
   - **Android:** open `android/` in Android Studio, set `Config.kt` Client ID,
     build and run on a device.
4. **Commit** with a clear message (what/why, one line or short paragraph).
5. **Open a pull request** against `main` with:
   - Summary of the change
   - How you tested it
   - Any Spotify API / dev-mode caveats

### Code guidelines

- **Shared playback / cache / skip logic** belongs in `spotify_core.py` first;
  keep CLI (`spotify_random.py`) and web (`webapp.py`) thin.
- **Python:** minimal scope; no unrelated refactors. UTF-8-safe output on Windows.
- **Android:** Kotlin + Compose; no client secret in the app (PKCE only). Behavior
  should stay aligned with the Python core, but it is a separate implementation.
- **API usage:** batch where possible; respect 429 rate limits; don’t add per-track
  API spam. Keep Spotipy `retries=0` unless you have a strong reason.
- **Docs:** update README (and android/README when relevant) if behavior or flags change.

## Development setup (quick)

```bash
# Python CLI + web UI
pip install -r requirements.txt
cp env.example .env          # Windows: Copy-Item env.example .env
# fill in credentials, then:
python spotify_random.py     # CLI
python webapp.py             # local UI on http://127.0.0.1:5050
```

Android: see [android/README.md](android/README.md).

## License

By contributing, you agree that your contributions will be licensed under the
[MIT License](LICENSE) that covers this project.
