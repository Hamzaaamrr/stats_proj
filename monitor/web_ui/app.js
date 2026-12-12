(() => {
  const defaults = JSON.parse(document.body.dataset.defaults || "{}");
  const byId = (id) => document.getElementById(id);
  const ui = {
    status: byId("connectionStatus"),
    session: byId("sessionId"),
    stage: byId("videoStage"),
    video: byId("videoFeed"),
    empty: byId("videoEmpty"),
    liveMessage: byId("liveMessage"),
    fps: byId("fpsValue"),
    behaviorPanel: byId("behaviorPanel"),
    behavior: byId("behaviorValue"),
    detail: byId("assessmentDetail"),
    confidence: byId("confidenceValue"),
    confidenceBar: byId("confidenceBar"),
    ear: byId("earValue"),
    blink: byId("blinkValue"),
    perclos: byId("perclosValue"),
    headPose: byId("headPoseValue"),
    headAngles: byId("headAngles"),
    riskBanner: byId("riskBanner"),
    riskText: byId("riskText"),
    start: byId("startButton"),
    stop: byId("stopButton"),
    recalibrate: byId("recalibrateButton"),
    mute: byId("muteButton"),
    form: byId("settingsForm"),
    driver: byId("driverId"),
    camera: byId("cameraIndex"),
    lighting: byId("lighting"),
    position: byId("cameraPosition"),
    glasses: byId("glasses"),
    file: byId("videoFile"),
    uploadName: byId("uploadName"),
    testMode: byId("testMode"),
    objects: byId("objectDetection"),
    audio: byId("audioAlerts"),
    trueLabelField: byId("trueLabelField"),
    trueLabelButtons: byId("trueLabelButtons"),
    pageTitle: byId("pageTitle"),
    navLiveDot: byId("navLiveDot"),
    sessionChip: byId("sessionChip"),
    topStart: byId("topStart"),
    topStop: byId("topStop"),
    detailStats: byId("detailStats"),
    voiceAlerts: byId("voiceAlerts"),
    recognizeFace: byId("recognizeFace"),
    registerFace: byId("registerFace"),
    driverHint: byId("driverHint"),
    faceChips: byId("faceChips"),
    faceError: byId("faceError"),
    driverCard: byId("driverCard"),
    driverName: byId("driverName"),
    driverNote: byId("driverNote"),
    formError: byId("formError"),
    historyCount: byId("historyCount"),
    historyRows: byId("historyRows"),
    historySearch: byId("historySearch"),
    selectAllSessions: byId("selectAllSessions"),
    deleteSelected: byId("deleteSelected"),
    refreshHistory: byId("refreshHistory"),
    previousPage: byId("previousPage"),
    nextPage: byId("nextPage"),
    pageLabel: byId("pageLabel"),
    historyError: byId("historyError"),
    historyDetail: byId("historyDetail"),
    detailTitle: byId("detailTitle"),
    detailSummary: byId("detailSummary"),
    detailEvents: byId("detailEvents"),
    closeDetails: byId("closeDetails"),
  };

  let running = false;
  let pendingStart = false;
  let streamSession = "";
  let polling = false;
  let refreshedFinishedSession = "";
  let watchedSession = ""; // session that was running while this page was open
  let firstStatus = true;
  let trueLabel = "Normal";
  let detailSession = "";

  // ---------- pages ----------
  const PAGES = { start: "New session", live: "Live view", sessions: "Sessions", stats: "Statistics" };

  function currentRoute() {
    const route = (location.hash.match(/^#\/(\w+)/) || [])[1];
    return PAGES[route] ? route : "start";
  }

  let shownRoute = "";

  function showRoute() {
    const route = currentRoute();
    if (route !== shownRoute) window.scrollTo({ top: 0 });
    shownRoute = route;
    document.querySelectorAll("[data-page]").forEach((page) => {
      page.hidden = page.dataset.page !== route;
    });
    document.querySelectorAll(".nav-link").forEach((link) => {
      if (link.dataset.route === route) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    });
    ui.pageTitle.textContent = PAGES[route];
    ui.topStart.hidden = running || route === "start";
    document.title = `${PAGES[route]} | Driver Monitor`;
    document.dispatchEvent(new CustomEvent("page-shown", { detail: { route } }));
  }

  function goTo(route) {
    if (currentRoute() === route && location.hash) showRoute();
    else location.hash = `#/${route}`;
  }
  const historyLimit = 25;
  let historyOffset = 0;
  let historyTotal = 0;
  let historyLoading = false;
  const maxSelectedSessions = 100;
  const selectedSessions = new Set();

  ui.driver.value = defaults.driver || "D01";
  ui.camera.value = Number.isInteger(defaults.camera) ? defaults.camera : 0;
  ui.lighting.value = defaults.lighting || "";
  ui.position.value = defaults.camera_position || "";
  ui.glasses.value = defaults.glasses || "";
  ui.testMode.checked = Boolean(defaults.test_mode);
  ui.objects.checked = defaults.objects !== false;
  ui.audio.checked = defaults.audio !== false;
  if (defaults.video) {
    ui.uploadName.textContent = `Command-line video: ${defaults.video.split(/[\\/]/).pop()}`;
  }

  function setStatus(label, state = "ready") {
    ui.status.dataset.state = state;
    ui.status.lastElementChild.textContent = label;
  }

  function setError(message) {
    ui.formError.textContent = message;
    ui.formError.hidden = !message;
  }

  async function request(url, options = {}) {
    const response = await fetch(url, {
      cache: "no-store",
      ...options,
      headers: { ...(options.headers || {}) },
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) {
      throw new Error(payload.error || `Request failed (${response.status}).`);
    }
    return payload;
  }

  function setControls(active) {
    running = active;
    ui.start.disabled = active;
    ui.stop.disabled = !active;
    ui.recalibrate.disabled = !active;
    ui.mute.disabled = !active;
    ui.form.querySelectorAll("input, select, button").forEach((element) => {
      element.disabled = active;
    });
    if (!active) ui.voiceAlerts.disabled = !ui.audio.checked;
    byId("emptyTitle").textContent = active ? "Opening the camera..." : "No drive in progress";
    byId("emptyText").textContent = active
      ? "Loading the detection models. This can take a few seconds."
      : "Set up a session to turn the camera on.";
    byId("emptyAction").hidden = active;
    ui.topStart.hidden = active || currentRoute() === "start";
    ui.topStop.hidden = !active;
    ui.navLiveDot.hidden = !active;
    ui.sessionChip.hidden = !active;
    updateLabelButtons();
  }

  function updateLabelButtons() {
    ui.trueLabelField.hidden = !ui.testMode.checked;
    ui.trueLabelButtons.querySelectorAll("button").forEach((button) => {
      button.setAttribute("aria-pressed", String(button.dataset.label === trueLabel));
      button.disabled = !running;
    });
  }

  function setTrueLabel(label) {
    trueLabel = label;
    updateLabelButtons();
    if (running && ui.testMode.checked) postCommand("true_label", label);
  }

  function updateMetrics(metrics = {}) {
    const behavior = metrics.behavior || "Ready";
    const confidence = Number(metrics.confidence || 0);
    const risk = !["Ready", "Starting", "Calibrating", "Normal"].includes(behavior);

    ui.behavior.textContent = behavior;
    ui.behaviorPanel.dataset.state = risk
      ? "risk"
      : behavior === "Calibrating" ? "calibrating" : behavior === "Normal" ? "normal" : "idle";
    ui.confidence.textContent = behavior === "Calibrating"
      ? "CALIBRATING"
      : behavior === "Ready" || behavior === "Starting"
        ? "—"
        : `${Math.round(confidence * 100)}%`;
    ui.confidenceBar.value = Math.max(0, Math.min(100, confidence * 100));
    if (behavior === "Calibrating") {
      ui.detail.textContent = `Look ahead with eyes open · ${Math.round((metrics.calibration_progress || 0) * 100)}%`;
    } else if (behavior === "Ready" || behavior === "Starting") {
      ui.detail.textContent = "No active session";
    } else {
      ui.detail.textContent = metrics.face_detected ? "Driver detected" : "Face not detected";
    }

    ui.ear.textContent = Number.isFinite(metrics.ear) ? metrics.ear.toFixed(3) : "—";
    ui.blink.textContent = Number.isFinite(metrics.blink_rate) ? Math.round(metrics.blink_rate) : "—";
    ui.perclos.textContent = Number.isFinite(metrics.perclos) ? `${Math.round(metrics.perclos * 100)}%` : "—";
    ui.headPose.textContent = metrics.head_pose || "—";
    const yaw = Number.isFinite(metrics.yaw) ? `${metrics.yaw >= 0 ? "+" : ""}${Math.round(metrics.yaw)}°` : "—";
    const pitch = Number.isFinite(metrics.pitch) ? `${metrics.pitch >= 0 ? "+" : ""}${Math.round(metrics.pitch)}°` : "—";
    ui.headAngles.textContent = `Yaw ${yaw} · Pitch ${pitch}`;
    ui.fps.textContent = Number.isFinite(metrics.fps) ? `${Math.round(metrics.fps)} FPS` : "— FPS";
    ui.mute.textContent = metrics.audio_enabled === false ? "Turn alerts on" : "Mute alerts";
    if (metrics.true_label && metrics.true_label !== trueLabel) {
      trueLabel = metrics.true_label;
      updateLabelButtons();
    }

    updateDriverCard(metrics);
    speakWarning(risk ? behavior : "", metrics);
    ui.riskBanner.hidden = !risk;
    if (risk) {
      ui.riskText.textContent = `${behavior} detected · ${Math.round(confidence * 100)}% confidence`;
    }
  }

  // ---------- spoken warnings ----------
  const SPOKEN = {
    Drowsy: "You look tired. Stay alert.",
    Distracted: "Eyes on the road.",
    "Using Phone": "Put the phone down.",
    Eating: "Please focus on driving.",
    Drinking: "Please focus on driving.",
  };
  const REPEAT_MS = 8000; // say it again every 8 seconds while it continues
  let spokenBehavior = "";
  let spokenAt = 0;

  function speakWarning(behavior, metrics) {
    if (!("speechSynthesis" in window)) return;
    if (!behavior || !metrics.voice_alerts || metrics.audio_enabled === false) {
      spokenBehavior = "";
      return;
    }
    const now = Date.now();
    if (behavior === spokenBehavior && now - spokenAt < REPEAT_MS) return;
    spokenBehavior = behavior;
    spokenAt = now;
    window.speechSynthesis.cancel();
    const line = new SpeechSynthesisUtterance(SPOKEN[behavior] || "Please focus on driving.");
    line.rate = 1.05;
    window.speechSynthesis.speak(line);
  }

  // ---------- driver recognition ----------
  const DRIVER_NOTES = {
    checking: () => "Checking who is driving...",
    recognized: (score) => `Recognized by face (${Math.round(score * 100)}% match)`,
    registered: () => "Face saved. Next time this driver is recognized automatically.",
    unknown: () => "Face not recognized. Using the typed Driver ID.",
    no_face: () => "Face not seen clearly. Using the typed Driver ID.",
    typed: () => "Typed Driver ID",
  };
  let lastDriverStatus = "";

  function updateDriverCard(metrics) {
    if (!metrics.driver) {
      ui.driverCard.hidden = true;
      return;
    }
    const status = metrics.driver_status || "typed";
    ui.driverCard.hidden = false;
    ui.driverCard.dataset.status = status;
    ui.driverName.textContent = status === "checking" ? "Checking..." : metrics.driver;
    ui.driverNote.textContent = (DRIVER_NOTES[status] || DRIVER_NOTES.typed)(metrics.driver_score || 0);
    if (status === "registered" && lastDriverStatus !== "registered") loadFaces();
    lastDriverStatus = status;
  }

  function updateFaceHint() {
    ui.driverHint.textContent = ui.registerFace.checked
      ? "This driver's face will be saved under this ID."
      : ui.recognizeFace.checked ? "Used if the face isn't recognized." : "";
  }

  function renderFaces(drivers) {
    ui.faceChips.replaceChildren();
    if (!drivers.length) {
      const item = document.createElement("li");
      item.className = "face-empty";
      item.textContent = "None yet";
      ui.faceChips.appendChild(item);
      return;
    }
    for (const entry of drivers) {
      const item = document.createElement("li");
      item.textContent = entry.driver;
      const remove = document.createElement("button");
      remove.type = "button";
      remove.textContent = "×";
      remove.setAttribute("aria-label", `Remove the saved face for ${entry.driver}`);
      remove.title = `Remove the saved face for ${entry.driver}`;
      remove.addEventListener("click", () => deleteFace(entry.driver));
      item.appendChild(remove);
      ui.faceChips.appendChild(item);
    }
  }

  async function loadFaces() {
    try {
      renderFaces((await request("/api/drivers")).drivers);
      ui.faceError.hidden = true;
    } catch (error) {
      ui.faceError.textContent = error.message;
      ui.faceError.hidden = false;
    }
  }

  async function deleteFace(driver) {
    if (!window.confirm(`Remove the saved face for ${driver}? Their sessions stay; the app just won't recognize them anymore.`)) return;
    try {
      renderFaces((await request("/api/drivers", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ driver }),
      })).drivers);
      ui.faceError.hidden = true;
    } catch (error) {
      ui.faceError.textContent = error.message;
      ui.faceError.hidden = false;
    }
  }

  function updateStatus(data) {
    if (!pendingStart && data.running !== running) {
      setControls(data.running);
    }
    ui.deleteSelected.disabled = running || selectedSessions.size === 0;
    if (data.running && data.session_id) {
      ui.session.textContent = `Session ${data.session_id}`;
      watchedSession = data.session_id;
      if (firstStatus && currentRoute() === "start") goTo("live");
    }
    firstStatus = false;
    ui.liveMessage.textContent = data.message || "Ready when you are.";

    if (data.has_frame && data.session_id && streamSession !== data.session_id) {
      streamSession = data.session_id;
      ui.video.src = `/video-feed?session=${encodeURIComponent(streamSession)}`;
      ui.video.hidden = false;
      ui.empty.hidden = true;
    }
    ui.stage.dataset.live = String(Boolean(data.running && data.has_frame));
    if (data.finished) {
      ui.video.removeAttribute("src");
      ui.video.hidden = true;
      ui.empty.hidden = false;
      ui.stage.dataset.live = "false";
      streamSession = "";
      if (data.saved && data.session_id && data.session_id !== refreshedFinishedSession) {
        refreshedFinishedSession = data.session_id;
        loadHistory();
        // Only jump to the results for a drive that was watched on this page, not on a reload.
        if (data.session_id === watchedSession) {
          watchedSession = "";
          document.dispatchEvent(new CustomEvent("session-saved", { detail: { sessionId: data.session_id } }));
        }
      }
    }
    if (!data.has_frame && !streamSession) {
      ui.video.hidden = true;
      ui.empty.hidden = false;
    }

    if (data.error) {
      setControls(false);
      setStatus("Error", "error");
      setError(data.error);
    } else if (data.running) {
      const behavior = data.metrics && data.metrics.behavior;
      setStatus(behavior === "Calibrating" ? "Calibrating" : "Monitoring",
        behavior === "Calibrating" ? "calibrating" : "live");
      setError("");
    } else {
      setStatus(data.finished ? (data.saved ? "Saved" : "Not saved") : "Ready", "ready");
      if (data.finished) {
        setControls(false);
        updateMetrics({});
      }
    }
    updateMetrics(data.finished ? {} : data.metrics || {});
  }

  function formatDate(value) {
    if (!value) return "—";
    const date = new Date(value.replace(" ", "T"));
    return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
  }

  function formatDuration(value) {
    const total = Math.max(0, Math.round(Number(value) || 0));
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const seconds = total % 60;
    if (hours) return `${hours}h ${minutes}m`;
    if (minutes) return `${minutes}m ${seconds}s`;
    return `${seconds}s`;
  }

  function appendCell(row, value, className = "") {
    const cell = document.createElement("td");
    if (className) cell.className = className;
    cell.textContent = value == null || value === "" ? "—" : String(value);
    row.appendChild(cell);
    return cell;
  }

  function applyHistoryFilter() {
    const query = ui.historySearch.value.trim().toLowerCase();
    ui.historyRows.querySelectorAll("tr[data-search]").forEach((row) => {
      row.hidden = Boolean(query) && !row.dataset.search.includes(query);
    });
    updateSelectAll();
  }

  function updateDeleteButton() {
    const count = selectedSessions.size;
    ui.deleteSelected.textContent = count ? `Delete selected (${count})` : "Delete selected";
    ui.deleteSelected.disabled = running || count === 0;
  }

  function renderHistory(items) {
    ui.historyRows.replaceChildren();
    ui.selectAllSessions.checked = false;
    ui.selectAllSessions.indeterminate = false;
    if (!items.length) {
      updateSelectAll();
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.className = "table-empty";
      cell.colSpan = 9;
      cell.textContent = historyTotal ? "No sessions on this page." : "No saved sessions yet.";
      row.appendChild(cell);
      ui.historyRows.appendChild(row);
      updateDeleteButton();
      return;
    }

    for (const session of items) {
      const sessionId = session.Session_ID || "";
      const row = document.createElement("tr");
      row.dataset.session = sessionId;
      row.dataset.search = `${sessionId} ${session.Driver_ID || ""}`.toLowerCase();
      if (selectedSessions.has(sessionId)) row.classList.add("selected-row");

      const selectCell = document.createElement("td");
      selectCell.className = "select-column";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox";
      checkbox.checked = selectedSessions.has(sessionId);
      checkbox.setAttribute("aria-label", `Select session ${sessionId}`);
      checkbox.addEventListener("change", () => {
        if (checkbox.checked && !selectedSessions.has(sessionId)
            && selectedSessions.size >= maxSelectedSessions) {
          checkbox.checked = false;
          ui.historyError.textContent = `Select no more than ${maxSelectedSessions} sessions at a time.`;
          ui.historyError.hidden = false;
          return;
        }
        ui.historyError.hidden = true;
        if (checkbox.checked) selectedSessions.add(sessionId);
        else selectedSessions.delete(sessionId);
        row.classList.toggle("selected-row", checkbox.checked);
        updateDeleteButton();
        updateSelectAll();
      });
      selectCell.appendChild(checkbox);
      row.appendChild(selectCell);

      const idCell = appendCell(row, sessionId, "session-id");
      if (session.Test_Mode === "1") {
        const tag = document.createElement("span");
        tag.className = "test-tag";
        tag.textContent = "Test";
        tag.title = "Test-mode drive: used only for the accuracy statistics";
        idCell.appendChild(tag);
      }
      appendCell(row, session.Driver_ID);
      appendCell(row, formatDate(session.Start_Time));
      appendCell(row, formatDuration(session.Duration_s));
      appendCell(row, session.Events || "0");
      appendCell(row, session.Risky_Events || "0", "risk-count");
      appendCell(row, session.Calibrated === "1" ? "Calibrated" : "Fallback",
        session.Calibrated === "1" ? "calibration-ok" : "calibration-failed");

      const detailCell = document.createElement("td");
      const detailButton = document.createElement("button");
      detailButton.type = "button";
      detailButton.className = "table-detail-button";
      detailButton.textContent = "View";
      detailButton.setAttribute("aria-label", `View session ${sessionId}`);
      detailButton.addEventListener("click", () => showSessionDetails(sessionId));
      detailCell.appendChild(detailButton);
      row.appendChild(detailCell);
      ui.historyRows.appendChild(row);
    }
    applyHistoryFilter();
    updateDeleteButton();
  }

  function updateSelectAll() {
    const visible = ui.historyRows.querySelectorAll("tr[data-session]:not([hidden])");
    const ids = Array.from(visible, (row) => row.dataset.session);
    byId("noHistoryMatches").hidden = ids.length > 0 || !ui.historyRows.querySelector("[data-session]");
    ui.selectAllSessions.disabled = !ids.length;
    const selectedCount = ids.filter((id) => selectedSessions.has(id)).length;
    ui.selectAllSessions.checked = ids.length > 0 && selectedCount === ids.length;
    ui.selectAllSessions.indeterminate = selectedCount > 0 && selectedCount < ids.length;
  }

  async function loadHistory() {
    if (historyLoading) return;
    historyLoading = true;
    ui.historyError.hidden = true;
    try {
      const data = await request(`/api/history?offset=${historyOffset}&limit=${historyLimit}`);
      historyTotal = data.total;
      if (historyOffset >= historyTotal && historyTotal > 0) {
        historyOffset = Math.floor((historyTotal - 1) / historyLimit) * historyLimit;
        historyLoading = false;
        return loadHistory();
      }
      if (historyTotal === 0) historyOffset = 0;
      const first = historyTotal ? historyOffset + 1 : 0;
      const last = Math.min(historyOffset + historyLimit, historyTotal);
      ui.historyCount.textContent = historyTotal
        ? `Showing ${first}–${last} of ${historyTotal}`
        : "0 sessions";
      ui.pageLabel.textContent = historyTotal
        ? `Page ${Math.floor(historyOffset / historyLimit) + 1} of ${Math.ceil(historyTotal / historyLimit)}`
        : "Page 1";
      ui.previousPage.disabled = historyOffset === 0;
      ui.nextPage.disabled = historyOffset + historyLimit >= historyTotal;
      renderHistory(data.items);
    } catch (error) {
      ui.historyCount.textContent = "History unavailable";
      ui.historyRows.replaceChildren();
      const row = document.createElement("tr");
      const cell = document.createElement("td");
      cell.className = "table-empty";
      cell.colSpan = 9;
      cell.textContent = error.message;
      row.appendChild(cell);
      ui.historyRows.appendChild(row);
    } finally {
      historyLoading = false;
    }
  }

  function summaryItem(label, value) {
    const item = document.createElement("div");
    const title = document.createElement("dt");
    const text = document.createElement("dd");
    title.textContent = label;
    text.textContent = value || "—";
    item.append(title, text);
    ui.detailSummary.appendChild(item);
  }

  async function showSessionDetails(sessionId) {
    ui.historyError.hidden = true;
    try {
      const result = await request(`/api/history/${encodeURIComponent(sessionId)}`);
      const session = result.session;
      detailSession = session.Session_ID;
      ui.detailTitle.textContent = `Session ${session.Session_ID}`;
      ui.detailSummary.replaceChildren();
      summaryItem("Driver", session.Driver_ID);
      summaryItem("Started", formatDate(session.Start_Time));
      summaryItem("Duration", formatDuration(session.Duration_s));
      summaryItem("Source", session.Source);
      summaryItem("Lighting", session.Lighting);
      summaryItem("Camera position", session.Camera_Position);
      summaryItem("Glasses", session.Glasses);
      ui.detailEvents.replaceChildren();
      if (!result.events.length) {
        const row = document.createElement("tr");
        const cell = document.createElement("td");
        cell.colSpan = 5;
        cell.className = "table-empty";
        cell.textContent = "No event records for this session.";
        row.appendChild(cell);
        ui.detailEvents.appendChild(row);
      } else {
        for (const event of result.events) {
          const row = document.createElement("tr");
          appendCell(row, formatDate(event.Timestamp));
          appendCell(row, event.Behavior);
          appendCell(row, formatDuration(event.Duration_s));
          appendCell(row, event.Trigger);
          appendCell(row, event.Alert, event.Alert === "ON" ? "alert-on" : "");
          ui.detailEvents.appendChild(row);
        }
      }
      ui.historyDetail.hidden = false;
      ui.historyDetail.scrollIntoView({ behavior: "smooth", block: "nearest" });
    } catch (error) {
      ui.historyError.textContent = error.message;
      ui.historyError.hidden = false;
    }
  }

  async function deleteSelectedSessions() {
    const ids = Array.from(selectedSessions);
    if (!ids.length || running) return;
    const names = ids.slice(0, 5).join(", ");
    const suffix = ids.length > 5 ? ` and ${ids.length - 5} more` : "";
    if (!window.confirm(`Permanently delete ${ids.length} session(s) (${names}${suffix}) and their event/sample records?`)) {
      return;
    }
    ui.historyError.hidden = true;
    ui.deleteSelected.disabled = true;
    try {
      const result = await request("/api/history", {
        method: "DELETE",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ session_ids: ids }),
      });
      for (const id of result.deleted_sessions) selectedSessions.delete(id);
      document.dispatchEvent(new Event("sessions-deleted"));
      ui.historyDetail.hidden = true;
      await loadHistory();
    } catch (error) {
      ui.historyError.textContent = error.message;
      ui.historyError.hidden = false;
      updateDeleteButton();
    }
  }

  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const data = await request("/api/status");
      if (!pendingStart || data.running) updateStatus(data);
    } catch (error) {
      setStatus("Offline", "error");
      ui.liveMessage.textContent = error.message;
    } finally {
      polling = false;
      window.setTimeout(poll, 500);
    }
  }

  async function startSession(event) {
    event.preventDefault();
    setError("");
    if (!ui.form.reportValidity()) return;

    pendingStart = true;
    setControls(true);
    ui.stop.disabled = true;
    ui.liveMessage.textContent = "Preparing session...";
    let uploadId = "";
    const file = ui.file.files[0];
    try {
      if (file) {
        ui.liveMessage.textContent = "Uploading video...";
        const formData = new FormData();
        formData.append("video", file);
        const upload = await request("/api/upload-video", { method: "POST", body: formData });
        uploadId = upload.upload_id;
      }
      const settings = {
        driver: ui.driver.value.trim(),
        camera: Number(ui.camera.value),
        lighting: ui.lighting.value,
        camera_position: ui.position.value,
        glasses: ui.glasses.value,
        test_mode: ui.testMode.checked,
        objects: ui.objects.checked,
        audio: ui.audio.checked,
        voice: ui.voiceAlerts.checked,
        recognize_face: ui.recognizeFace.checked,
        register_face: ui.registerFace.checked,
        video_upload: uploadId,
      };
      streamSession = "";
      ui.video.hidden = true;
      ui.empty.hidden = false;
      setStatus("Starting", "calibrating");
      ui.behavior.textContent = "Starting";
      ui.detail.textContent = "Loading models and opening camera";
      trueLabel = "Normal";
      goTo("live");
      await request("/api/start", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(settings),
      });
      pendingStart = false;
      setControls(true);
      poll();
    } catch (error) {
      pendingStart = false;
      setControls(false);
      setStatus("Ready", "error");
      goTo("start");
      setError(error.message);
      ui.liveMessage.textContent = "Could not start this session.";
    }
  }

  async function postCommand(action, label) {
    try {
      await request("/api/command", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, label }),
      });
    } catch (error) {
      setError(error.message);
    }
  }

  async function stopSession() {
    try {
      ui.stop.disabled = true;
      ui.topStop.disabled = true;
      await request("/api/stop", { method: "POST" });
      ui.liveMessage.textContent = "Stopping and saving the session...";
    } catch (error) {
      ui.stop.disabled = !running;
      setError(error.message);
      ui.liveMessage.textContent = error.message;
    } finally {
      ui.topStop.disabled = false;
    }
  }

  ui.form.addEventListener("submit", startSession);
  ui.stop.addEventListener("click", stopSession);
  ui.topStop.addEventListener("click", stopSession);
  window.addEventListener("hashchange", showRoute);
  document.querySelector(".skip-link").addEventListener("click", (event) => {
    event.preventDefault();
    byId("content").focus();
  });
  ui.trueLabelButtons.addEventListener("click", (event) => {
    const button = event.target.closest("button[data-label]");
    if (button && !button.disabled) setTrueLabel(button.dataset.label);
  });
  ui.detailStats.addEventListener("click", () => {
    document.dispatchEvent(new CustomEvent("show-session-stats", { detail: { sessionId: detailSession } }));
  });
  ui.recalibrate.addEventListener("click", () => postCommand("recalibrate"));
  ui.mute.addEventListener("click", () => postCommand("toggle_audio"));
  ui.file.addEventListener("change", () => {
    byId("clearVideo").hidden = !ui.file.files.length;
    ui.uploadName.textContent = ui.file.files[0]
      ? ui.file.files[0].name
      : defaults.video
        ? `Command-line video: ${defaults.video.split(/[\\/]/).pop()}`
        : "Optional. MP4, MOV, AVI or MKV, up to 512 MB.";
  });
  byId("clearVideo").addEventListener("click", () => {
    ui.file.value = "";
    ui.file.dispatchEvent(new Event("change"));
    ui.file.focus();
  });
  ui.testMode.addEventListener("change", updateLabelButtons);
  ui.recognizeFace.addEventListener("change", updateFaceHint);
  // Spoken warnings are a kind of sound alert, so they follow that switch.
  const syncVoice = () => { ui.voiceAlerts.disabled = running || !ui.audio.checked; };
  ui.audio.addEventListener("change", syncVoice);
  ui.registerFace.addEventListener("change", updateFaceHint);

  document.addEventListener("keydown", (event) => {
    if (event.target.matches("input, select, textarea")) return;
    if (event.key === "Escape" || event.key.toLowerCase() === "q") {
      if (running) stopSession();
    } else if (event.key.toLowerCase() === "c" && running) {
      postCommand("recalibrate");
    } else if (event.key.toLowerCase() === "m" && running) {
      postCommand("toggle_audio");
    } else if (/^[0-5]$/.test(event.key) && running && ui.testMode.checked) {
      setTrueLabel(["Normal", "Drowsy", "Distracted", "Using Phone", "Eating", "Drinking"][Number(event.key)]);
    }
  });

  if (!location.hash) history.replaceState(null, "", "#/start");
  showRoute();
  updateLabelButtons();
  updateFaceHint();
  loadFaces();
  ui.refreshHistory.addEventListener("click", () => loadHistory());
  ui.deleteSelected.addEventListener("click", deleteSelectedSessions);
  ui.previousPage.addEventListener("click", () => {
    historyOffset = Math.max(0, historyOffset - historyLimit);
    loadHistory();
  });
  ui.nextPage.addEventListener("click", () => {
    historyOffset += historyLimit;
    loadHistory();
  });
  ui.selectAllSessions.addEventListener("change", () => {
    ui.selectAllSessions.indeterminate = false;
    let limitReached = false;
    ui.historyRows.querySelectorAll("tr[data-session]:not([hidden])").forEach((row) => {
      const checkbox = row.querySelector('input[type="checkbox"]');
      const shouldSelect = ui.selectAllSessions.checked;
      if (shouldSelect && !selectedSessions.has(row.dataset.session)
          && selectedSessions.size >= maxSelectedSessions) {
        checkbox.checked = false;
        limitReached = true;
      } else {
        checkbox.checked = shouldSelect;
      }
      if (checkbox.checked) selectedSessions.add(row.dataset.session);
      else selectedSessions.delete(row.dataset.session);
      row.classList.toggle("selected-row", checkbox.checked);
    });
    updateSelectAll();
    updateDeleteButton();
    if (limitReached) {
      ui.historyError.textContent = `Select no more than ${maxSelectedSessions} sessions at a time.`;
      ui.historyError.hidden = false;
    } else {
      ui.historyError.hidden = true;
    }
  });
  ui.historySearch.addEventListener("input", applyHistoryFilter);
  ui.closeDetails.addEventListener("click", () => {
    ui.historyDetail.hidden = true;
  });
  poll();
  loadHistory();
})();
