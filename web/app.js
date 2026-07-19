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
  };

  let playlists = [];
  let skipAfter = 0;
  let pollTimer = null;
  let toastTimer = null;

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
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
      throw err;
    }
    return data;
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
    }, isError ? 7000 : 3500);
  }

  function setLoading(on, text = "Working…") {
    els.loading.hidden = !on;
    els.loadingText.textContent = text;
  }

  function setSkipChips(sec) {
    skipAfter = sec;
    els.skipChips.querySelectorAll(".chip").forEach((btn) => {
      btn.classList.toggle("active", Number(btn.dataset.sec) === sec);
    });
  }

  async function loadMe() {
    const me = await api("/api/me");
    els.userLine.hidden = false;
    els.userLine.innerHTML = `Logged in as <span>${escapeHtml(me.display_name)}</span>`;
    setSkipChips(me.skip_after || 0);
    els.nowPlaying.hidden = false;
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
    const data = await api(`/api/playlists${refresh ? "?refresh=1" : ""}`);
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
      const data = await api("/api/playback");
      updateNowPlaying(data.playback);
      if (typeof data.skip_after === "number") setSkipChips(data.skip_after);
    } catch (err) {
      if (err.status === 429) {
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
    setLoading(true, "Connecting to Spotify…");
    try {
      await loadMe();
      await Promise.all([loadDevices(), loadPlaylists(false)]);
      startPolling();
    } catch (err) {
      showToast(err.message, true);
      els.userLine.hidden = false;
      els.userLine.textContent = "Could not sign in. Check .env and try again.";
    } finally {
      setLoading(false);
    }
  }

  boot();
})();
