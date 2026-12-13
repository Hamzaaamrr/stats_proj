(() => {
  const units = document.querySelectorAll(".breakdown [data-unit]");
  for (const button of units) {
    button.onclick = () => {
      for (const item of units) item.setAttribute("aria-pressed", String(item === button));
      for (const value of document.querySelectorAll(".behavior-line b")) {
        value.textContent = value.dataset[button.dataset.unit];
      }
    };
  }

  function clock(seconds) {
    const t = Math.max(0, Math.floor(seconds));
    const hours = Math.floor(t / 3600);
    const minutes = Math.floor(t / 60) % 60;
    return (hours ? hours + ":" + String(minutes).padStart(2, "0") : minutes) +
      ":" + String(t % 60).padStart(2, "0");
  }

  function initReview(layout) {
    const video = layout.querySelector("video");
    const rows = Array.from(layout.querySelectorAll(".event-row"));
    const filter = layout.querySelector("select");
    const guide = layout.querySelector(".event-guide");
    const track = layout.querySelector(".time-track");
    const svg = track?.querySelector("svg");
    const markers = new Map();
    let cursor;
    let offset = 0;
    for (const row of rows) row.querySelector("time").textContent = clock(+row.dataset.start);

    if (filter) filter.onchange = () => {
      for (const row of rows) {
        row.hidden = !!filter.value && row.dataset.behavior !== filter.value;
        markers.get(row)?.setAttribute("visibility", row.hidden ? "hidden" : "visible");
      }
    };
    if (!video) return;

    function playAt(time) {
      video.currentTime = Math.max(0, Math.min(time, video.duration - 0.05));
      video.play().catch(err => {
        if (err.name !== "AbortError" && guide) guide.textContent = "Press play to resume at this event.";
      });
    }

    function addRect(x, width, name) {
      const rect = document.createElementNS("http://www.w3.org/2000/svg", "rect");
      rect.setAttribute("x", x + "%");
      rect.setAttribute("width", width);
      rect.setAttribute("height", "100%");
      rect.setAttribute("fill", "currentColor");
      if (name) rect.dataset.behavior = name;
      svg.append(rect);
      return rect;
    }

    function follow() {
      if (!cursor) return;
      cursor.setAttribute("x", Math.min(99.5, video.currentTime / video.duration * 100) + "%");
      for (const row of rows) {
        const elapsed = video.currentTime - offset - Number(row.dataset.start);
        row.classList.toggle("playing", elapsed >= 0 && elapsed < +row.dataset.length);
      }
    }

    function sync() {
      if (!Number.isFinite(video.duration) || video.duration <= 0 || !rows.length) return;
      const estimated = layout.dataset.offset === "";
      offset = estimated ? Math.max(0, video.duration - (Number(layout.dataset.duration) || 0)) :
        Number(layout.dataset.offset);
      svg.replaceChildren();
      track.hidden = false;
      track.querySelector(".sync-note").textContent = estimated ? "Estimated event times" : "Event timeline";
      track.querySelector(".end-time").textContent = clock(video.duration);
      for (const row of rows) {
        const start = offset + Number(row.dataset.start);
        row.querySelector("time").textContent = clock(start);
        row.disabled = start >= video.duration;
        if (row.disabled) continue;
        row.onclick = () => playAt(start);
        const marker = addRect(100 * start / video.duration,
          Math.max(0.65, 100 * Number(row.dataset.length) / video.duration) + "%", row.dataset.behavior);
        const title = document.createElementNS(svg.namespaceURI, "title");
        title.textContent = clock(start) + " · " + row.dataset.behavior;
        marker.append(title);
        markers.set(row, marker);
        marker.onclick = event => {
          event.stopPropagation();
          playAt(start);
        };
      }
      cursor = addRect(0, 3);
      cursor.setAttribute("pointer-events", "none");
      filter.onchange();
      follow();
    }

    svg.onclick = event => {
      const bounds = svg.getBoundingClientRect();
      playAt((event.clientX - bounds.left) / bounds.width * video.duration);
    };
    video.addEventListener("timeupdate", follow);
    video.addEventListener("seeked", follow);
    video.addEventListener("durationchange", sync);
    video.addEventListener("loadedmetadata", sync);
    video.addEventListener("error", () => {
      if (guide) guide.textContent = "Recording unavailable. Times below are relative to monitoring.";
    });
    video.addEventListener("play", () => {
      for (const other of document.querySelectorAll(".clip video")) if (other !== video) other.pause();
    });
    video.preload = "metadata";
    if (video.readyState) sync();
    else video.load();
  }

  document.addEventListener("evidence-ready", event => initReview(event.detail));
  for (const drive of document.querySelectorAll(".drive-review")) {
    let ready = false;
    drive.addEventListener("toggle", () => {
      if (!drive.open) {
        drive.querySelector("video")?.pause();
      } else if (!ready) {
        ready = true;
        initReview(drive.querySelector(".review-layout"));
      }
    });
  }

  function openDrive() {
    const drive = document.getElementById(location.hash.slice(1));
    if (!drive?.classList.contains("drive-review")) return;
    drive.open = true;
    drive.scrollIntoView({block: "start"});
  }
  window.addEventListener("hashchange", openDrive);
  for (const link of document.querySelectorAll(".trend-chart a")) {
    link.onclick = event => {
      if (event.ctrlKey || event.metaKey || !document.getElementById(link.hash.slice(1))) return;
      event.preventDefault();
      history.replaceState(null, "", link.hash);
      openDrive();
    };
  }
  openDrive();
})();
