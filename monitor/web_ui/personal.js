(() => {
  const toggle = document.querySelector("#driveToggle");
  const preview = document.querySelector(".personal-preview");
  const feed = document.querySelector("#driveFeed");
  const hint = document.querySelector("#previewHint");
  feed.onload = () => {
    hint.hidden = true;
  };
  feed.onerror = () => {
    if (!running || !feed.hasAttribute("src")) return;
    feed.removeAttribute("src");
    feed.hidden = true;
    hint.hidden = false;
    hint.textContent = "Reconnecting to camera…";
  };
  const state = document.querySelector("#driveState");
  const message = document.querySelector("#driveMessage");
  const error = document.querySelector("#driveError");
  for (const label of document.querySelectorAll("[data-verification]")) {
    label.textContent = verificationLabel(label.dataset.verification);
  }
  let running = toggle.dataset.running === "yes";
  const camera = document.querySelector("#personalCamera");
  let selected = "";
  let timer;
  let revision = 0;

  async function request(path, data) {
    const query = selected && path !== "start" ? "?session=" + encodeURIComponent(selected) : "";
    const response = await fetch("/api/" + path + query, data ? {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data)
    } : {cache: "no-store"});
    if (response.status === 401) location.replace("/login");
    if (response.status === 403) location.replace("/user");
    const result = await response.json();
    if (!response.ok) throw new Error(result.error || "Please try again.");
    return result;
  }

  function showError(err) {
    error.textContent = err.message;
    error.hidden = false;
  }

  function controls(active) {
    running = active;
    document.querySelector("#personalCameraField").hidden = active;
    toggle.textContent = active ? "Stop monitoring" : "Start monitoring";
    toggle.classList.toggle("button-primary", !active);
    toggle.classList.toggle("button-stop", active);
    preview.hidden = !active;
    if (!active) {
      driveSpeech.stop();
      feed.removeAttribute("src");
      feed.hidden = true;
      hint.hidden = false;
      hint.textContent = "Opening camera…";
    }
  }

  function updateGuide(metrics) {
    const checks = metrics.checks;
    const face = document.querySelector("#faceVerification");
    const status = metrics.driver_status || "checking";
    face.textContent = verificationLabel(status);
    face.dataset.verification = status;
    document.querySelector("#soundMode").textContent = metrics.audio_enabled === false
      ? "Muted" : metrics.voice_alerts == null ? "Starting…" : metrics.voice_alerts ? "Voice" : "Beeps";
    driveSpeech.warn(metrics.behavior, metrics, () => {
      request("command", {action: "speech_failed"}).catch(showError);
    });
    document.querySelector("#driverFps").textContent = metrics.fps > 0 ? Math.round(metrics.fps) + " FPS" : "";
    document.querySelector("#readiness").hidden = !checks;
    document.querySelector("#liveDrive").hidden = metrics.samples == null;
    document.querySelector("#toggleAudio").textContent = metrics.audio_enabled === false ? "Enable sound" : "Mute sound";
    if (checks) {
      for (const field of document.querySelectorAll("[data-check]")) {
        field.textContent = checks[field.dataset.check];
        field.dataset.ready = String(field.textContent === "Ready");
      }
      const progress = metrics.calibration_progress;
      document.querySelector("#setupProgress").value = progress;
      document.querySelector("#setupTime").textContent =
        (progress * metrics.setup_seconds).toFixed(1) + " / " + metrics.setup_seconds + " s";
      if (Object.values(checks).some(value => value !== "Ready")) {
        state.textContent = "Camera check";
        message.textContent = "Calibration pauses until all three checks are ready.";
      } else {
        message.textContent = "Look forward with eyes open while we measure your eye opening and head position.";
      }
    }
    if (metrics.samples != null) {
      const {samples, required, elapsed, normal, live_safety: score} = metrics;
      document.querySelector("#liveScore").dataset.safetyScore = score?.score ?? "";
      document.querySelector("#liveScore").textContent = score ? score.score + " / 100" : "—";
      document.querySelector("#scoreNote").textContent = samples < required
        ? "Provisional · " + samples + "/" + required + " samples" : "Experimental";
      document.querySelector("#liveTime").textContent = Math.floor(elapsed / 60) + ":" + String(Math.floor(elapsed % 60)).padStart(2, "0");
      document.querySelector("#liveNormal").textContent = samples ? Math.round(100 * normal / samples) + "%" : "—";
    }
  }

  async function poll(version) {
    try {
      const data = await request("status");
      if (version !== revision) return;
      selected = data.session_id;
      document.querySelector("#recordingStatus").hidden = !data.recording;
      if (data.video_error) showError(new Error(data.video_error));
      if (data.finished && data.saved) {
        if (data.video_error) window.alert("Drive data saved. " + data.video_error);
        const id = encodeURIComponent(selected);
        return location.replace("/user?report=" + id + "#drive-" + id);
      }
      controls(data.running);
      const behavior = data.metrics?.behavior || "Starting";
      state.textContent = data.running ? behavior : "Monitoring stopped";
      state.dataset.risk = String(data.running && !["Normal", "Starting", "Calibrating"].includes(behavior));
      message.textContent = behavior === "Calibrating" && data.running
        ? "Look straight ahead with your eyes open." : data.message;
      if (data.running) updateGuide(data.metrics || {});
      if (data.error) showError(new Error(data.error));
      if (data.running && data.has_frame && feed.hidden) {
        feed.src = "/video-feed?session=" + encodeURIComponent(selected);
        feed.hidden = false;
      }
    } catch (err) {
      if (version === revision) showError(err);
    }
    if (version === revision && running) timer = setTimeout(() => poll(version), 500);
  }

  toggle.onclick = async () => {
    clearTimeout(timer);
    const version = ++revision;
    toggle.disabled = true;
    error.hidden = true;
    try {
      if (running) {
        driveSpeech.stop();
        await request("stop", {});
        message.textContent = "Saving your drive…";
      } else {
        if (!camera.reportValidity()) return;
        location.hash = "#monitoring";
        selected = (await request("start", {camera: camera.valueAsNumber, guided: true, voice: driveSpeech.supported})).session_id;
        controls(true);
      }
    } catch (err) {
      showError(err);
    } finally {
      toggle.disabled = false;
      if (running) poll(version);
    }
  };
  for (const [id, action] of [["recalibrate", "recalibrate"], ["toggleAudio", "toggle_audio"]]) {
    document.getElementById(id).onclick = () => request("command", {action}).catch(showError);
  }
  if (running) {
    controls(true);
    poll(revision);
  }
})();
