(() => {
  const $ = (id) => document.getElementById(id);

  const els = {
    userLine: $("user-line"),
    nowPlaying: $("now-playing"),
    npTrack: $("np-track"),
    npArtists: $("np-artists"),
    npProgress: $("np-progress"),
    npDuration: $("np-duration"),
    npBar: $("np-bar"),
    btnSkip: $("btn-skip"),
    skipChips: $("skip-chips"),
    deviceSelect: $("device-select"),
    btnRefreshDevices: $("btn-refresh-devices"),
    btnRefreshPlaylists: $("btn-refresh-playlists"),
    playlistSearch: $("playlist-search"),
    playlistHint: $("playlist-hint"),
    playlistList: $("playlist-list"),
    toast: $("toast"),
    loading: $("loading"),
    loadingText: $("loading-text"),
    mainPanels: $("main-panels"),
  };

  let playlists = [];
  let skipAfter = 0;
  let pollTimer = null;
  let toastTimer = null;
  let busyCount = 0;

  async function api(path, options = {}) {
    const ctrl = new AbortController();
    const timeoutMs = options.timeoutMs ?? 45000;
    const timer = setTimeout(() => ctrl.abort(), timeoutMs);
    try {
      const res = await fetch(path, {
        headers: { "Content-Type": "application/json", ...(options.headers || {}) },
        signal: ctrl.signal,
        ...options,
      });
      let data = null;
      try {
        data = await res.json();
      } catch {
        data = null;
      }
      if (!res.ok) {
        const msg = (data && data.error) || `Request failed (${res.status})`;
        const err = new Error(msg);
        err.status = res.status;
        err.retryAfter = data && data.retry_after;
        err.needsLogin = Boolean(data && data.needs_login);
        throw err;
      }
      return data;
    } catch (err) {
      if (err.name === "AbortError") {
        throw new Error("Request timed out. Is python webapp.py still running?");
      }
      throw err;
    } finally {
      clearTimeout(timer);
    }
  }

  function showToast(message, isError = false) {
    els.toast.hidden = false;
    els.toast.textContent = message;
    els.toast.classList.toggle("error", isError);
    requestAnimationFrame(() => els.toast.classList.add("show"));
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      els.toast.classList.remove("show");
      setTimeout(() => {
        els.toast.hidden = true;
      }, 350);
    }, isError ? 8000 : 3500);
  }

  /** Full-screen overlay only for user-triggered actions (play / refresh). */
  function setLoading(on, text = "Working…") {
    if (on) {
      busyCount += 1;
      els.loadingText.textContent = text;
      els.loading.hidden = false;
      els.loading.classList.add("is-on");
    } else {
      busyCount = Math.max(0, busyCount - 1);
      if (busyCount === 0) {
        els.loading.hidden = true;
        els.loading.classList.remove("is-on");
      }
    }
  }

  function hideBootLoader() {
    busyCount = 0;
    if (!els.loading) return;
    els.loading.hidden = true;
    els.loading.classList.remove("is-on");
  }

  function setSkipChips(sec) {
    skipAfter = sec;
    els.skipChips.querySelectorAll(".chip").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.sec) === sec);
    });
  }

  function showLoggedOut(message) {
    els.userLine.hidden = false;
    els.userLine.innerHTML = "";
    const p = document.createElement("p");
    p.className = "login-msg";
    p.textContent = message;
    els.userLine.appendChild(p);
    els.nowPlaying.hidden = true;
    if (els.mainPanels) els.mainPanels.hidden = true;
  }

  function showLoggedIn() {
    els.nowPlaying.hidden = false;
    if (els.mainPanels) els.mainPanels.hidden = false;
  }

  async function loadMe() {
    const me = await api("/api/me", { timeoutMs: 20000 });
    els.userLine.hidden = false;
    els.userLine.innerHTML = `Logged in as <span>${escapeHtml(me.display_name)}</span>`;
    setSkipChips(me.skip_after || 0);
    showLoggedIn();
    return me;
  }

  async function loadDevices() {
    const data = await api("/api/devices");
    const devices = data.devices || [];
    els.deviceSelect.innerHTML = "";
    if (!devices.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "No devices — open Spotify and play/pause a song";
      els.deviceSelect.appendChild(opt);
      return;
    }
    const active = devices.find((d) => d.is_active);
    devices.forEach((d) => {
      const opt = document.createElement("option");
      opt.value = d.id;
      opt.textContent = `${d.name} · ${d.type}${d.is_active ? " (active)" : ""}`;
      els.deviceSelect.appendChild(opt);
    });
    if (active) els.deviceSelect.value = active.id;
  }

  function renderPlaylists(filter = "") {
    const q = filter.trim().toLowerCase();
    const filtered = playlists.filter((p) => !q || p.name.toLowerCase().includes(q));
    els.playlistList.innerHTML = "";
    if (!filtered.length) {
      const li = document.createElement("li");
      li.className = "hint";
      li.textContent = playlists.length
        ? "No playlists match your search."
        : "No playlists found.";
      els.playlistList.appendChild(li);
      return;
    }
    filtered.forEach((p) => {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "playlist-item";
      btn.disabled = !p.owned;
      btn.innerHTML = `
        <span class="playlist-name">${escapeHtml(p.name)}
          <span class="tag ${p.owned ? "own" : ""}">${p.owned ? "own" : "foll"}</span>
        </span>
        <span class="playlist-meta">${escapeHtml(String(p.total))} tracks</span>
      `;
      if (p.owned) {
        btn.addEventListener("click", () => playPlaylist(p));
      } else {
        btn.title = "Followed playlists can't be read in Spotify dev mode";
      }
      li.appendChild(btn);
      els.playlistList.appendChild(li);
    });
  }

  async function loadPlaylists(refresh = false) {
    els.playlistHint.textContent = refresh ? "Refreshing…" : "Loading playlists…";
    const data = await api(`/api/playlists${refresh ? "?refresh=1" : ""}`, {
      timeoutMs: 120000,
    });
    playlists = data.playlists || [];
    els.playlistHint.textContent = data.cached
      ? `${playlists.length} playlists (cached)`
      : `${playlists.length} playlists`;
    renderPlaylists(els.playlistSearch.value);
  }

  async function playPlaylist(p) {
    const deviceId = els.deviceSelect.value;
    if (!deviceId) {
      showToast("Pick a device first (open Spotify if none show up).", true);
      return;
    }
    setLoading(true, `Shuffling “${p.name}”…`);
    try {
      const data = await api("/api/play", {
        method: "POST",
        timeoutMs: 180000,
        body: JSON.stringify({
          playlist_id: p.id,
          playlist_name: p.name,
          device_id: deviceId,
          skip_after: skipAfter,
        }),
      });
      showToast(data.message || "Playback started.");
      await pollPlayback();
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setLoading(false);
    }
  }

  async function skip() {
    const deviceId = els.deviceSelect.value;
    try {
      await api("/api/skip", {
        method: "POST",
        body: JSON.stringify({ device_id: deviceId || undefined }),
      });
      await pollPlayback();
    } catch (err) {
      showToast(err.message, true);
    }
  }

  function updateNowPlaying(pb) {
    if (!pb) {
      els.npTrack.textContent = "Nothing playing";
      els.npArtists.textContent = "Open Spotify or start a playlist below.";
      els.npProgress.textContent = "0:00";
      els.npDuration.textContent = "0:00";
      els.npBar.style.width = "0%";
      return;
    }
    els.npTrack.textContent = pb.track_name || "—";
    els.npArtists.textContent = pb.artist_names || "—";
    els.npProgress.textContent = pb.progress_label || "0:00";
    els.npDuration.textContent = pb.duration_label || "0:00";
    const pct =
      pb.duration_ms > 0 ? Math.min(100, (pb.progress_ms / pb.duration_ms) * 100) : 0;
    els.npBar.style.width = `${pct}%`;
    if (pb.device_id && els.deviceSelect.querySelector(`option[value="${pb.device_id}"]`)) {
      els.deviceSelect.value = pb.device_id;
    }
  }

  async function pollPlayback() {
    try {
      const data = await api("/api/playback", { timeoutMs: 15000 });
      updateNowPlaying(data.playback);
      if (typeof data.skip_after === "number") setSkipChips(data.skip_after);
    } catch (err) {
      if (err.status === 429 || err.needsLogin) {
        showToast(err.message, true);
        stopPolling();
      }
    }
  }

  function startPolling() {
    stopPolling();
    const tick = () => {
      pollPlayback().finally(() => {
        pollTimer = setTimeout(tick, skipAfter > 0 ? 1500 : 3000);
      });
    };
    tick();
  }

  function stopPolling() {
    if (pollTimer) clearTimeout(pollTimer);
    pollTimer = null;
  }

  function escapeHtml(s) {
    return String(s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  els.btnSkip.addEventListener("click", skip);
  els.btnRefreshDevices.addEventListener("click", async () => {
    try {
      await loadDevices();
      showToast("Devices refreshed.");
    } catch (err) {
      showToast(err.message, true);
    }
  });
  els.btnRefreshPlaylists.addEventListener("click", async () => {
    setLoading(true, "Refreshing playlists…");
    try {
      await loadPlaylists(true);
      showToast("Playlists refreshed.");
    } catch (err) {
      showToast(err.message, true);
    } finally {
      setLoading(false);
    }
  });
  els.playlistSearch.addEventListener("input", () => {
    renderPlaylists(els.playlistSearch.value);
  });
  els.skipChips.addEventListener("click", async (e) => {
    const btn = e.target.closest(".chip");
    if (!btn) return;
    const sec = Number(btn.dataset.sec);
    setSkipChips(sec);
    try {
      await api("/api/control", {
        method: "POST",
        body: JSON.stringify({
          skip_after: sec,
          device_id: els.deviceSelect.value || undefined,
        }),
      });
      startPolling();
    } catch (err) {
      showToast(err.message, true);
    }
  });
  els.deviceSelect.addEventListener("change", async () => {
    try {
      await api("/api/control", {
        method: "POST",
        body: JSON.stringify({ device_id: els.deviceSelect.value }),
      });
    } catch {
      /* ignore */
    }
  });

  async function boot() {
    // Never block the whole page on a spinner during boot — show the hero immediately.
    hideBootLoader();
    els.playlistHint.textContent = "Connecting…";
    els.userLine.hidden = false;
    els.userLine.textContent = "Connecting to Spotify…";

    try {
      await loadMe();
      els.playlistHint.textContent = "Loading playlists…";
      await Promise.all([loadDevices(), loadPlaylists(false)]);
      startPolling();
    } catch (err) {
      showToast(err.message, true);
      showLoggedOut(
        err.needsLogin || err.status === 401
          ? "Not logged in. In the terminal, stop the server (Ctrl+C), run python webapp.py again, and approve Spotify in the browser that opens."
          : `Could not connect: ${err.message}`
      );
      els.playlistHint.textContent = "";
      els.playlistList.innerHTML = "";
      els.deviceSelect.innerHTML = "";
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "Sign in first";
      els.deviceSelect.appendChild(opt);
    } finally {
      hideBootLoader();
    }
  }

  hideBootLoader();
  boot();
})();
