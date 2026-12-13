// Statistics panel: draws the tables that the R files save in R_Stats/output.
(() => {
  const byId = (id) => document.getElementById(id);
  const ui = {
    panel: byId("statsPanel"),
    grid: byId("statsGrid"),
    overview: byId("statsOverview"),
    filters: byId("chartFilters"),
    progress: byId("statsProgress"),
    stale: byId("statsStale"),
    run: byId("runAnalysis"),
    updated: byId("statsUpdated"),
    driver: byId("statsDriver"),
    session: byId("statsSession"),
    error: byId("statsError"),
    tip: byId("chartTooltip"),
    report: byId("tripReport"),
    banner: byId("statsBanner"),
    bannerText: byId("statsBannerText"),
    showAll: byId("statsShowAll"),
  };
  if (!ui.panel) return;

  const SVG_NS = "http://www.w3.org/2000/svg";
  const BEHAVIORS = ["Normal", "Drowsy", "Using Phone", "Distracted", "Drinking", "Eating"];
  // Colors follow the behavior everywhere (validated for color-blind separation on a white card).
  const COLORS = {
    Normal: "#8b93a7", Drowsy: "#257de0", "Using Phone": "#f47230",
    Distracted: "#00b894", Drinking: "#f2a600", Eating: "#ee7fac",
  };
  const BANDS = { Low: "#0aac23", Medium: "#fbb315", High: "#dc3c3d" };
  const SERIES_A = "#257de0";
  const SERIES_B = "#f47230";

  let data = { tables: {} };
  let allResults;
  let requestId = 0;
  const state = {
    freq: { measure: "time", unit: "percent" },
    unsafe: { hidden: new Set() },
    timeShare: { hidden: new Set(), sort: "session" },
    durations: { metric: "events", hidden: new Set() },
    comparison: { hidden: new Set(), sort: "session" },
    risk: { sort: "session" },
    accuracy: { hidden: new Set() },
  };

  // ---------- small helpers ----------
  const num = (value) => {
    if (value === "" || value == null || value === "NA") return null;
    const n = Number(value);
    return Number.isFinite(n) ? n : null;
  };
  const fmt = (value, digits = 1) => (value == null ? "—" : Number(value.toFixed(digits)).toString());
  const table = (name) => data.tables[name] || [];
  const selectedSession = () => ui.session.value;
  const bySession = (rows, key = "Session") => (selectedSession()
    ? rows.filter((row) => row[key] === selectedSession())
    : rows);

  function el(tag, attrs = {}, children = []) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs)) {
      if (key === "text") node.textContent = value;
      else if (key === "class") node.className = value;
      else node.setAttribute(key, value);
    }
    for (const child of [].concat(children)) if (child) node.append(child);
    return node;
  }

  function svgEl(tag, attrs = {}) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    return node;
  }

  function svgText(x, y, text, cls, anchor = "middle") {
    const node = svgEl("text", { x, y, class: cls, "text-anchor": anchor });
    node.textContent = text;
    return node;
  }

  // Bar with rounded top (data end) and flat bottom (baseline).
  function barPath(x, y, w, h, r = 3) {
    if (h <= 0) return `M${x},${y}h${w}`;
    const rr = Math.min(r, w / 2, h);
    return `M${x},${y + h}V${y + rr}Q${x},${y} ${x + rr},${y}H${x + w - rr}Q${x + w},${y} ${x + w},${y + rr}V${y + h}Z`;
  }

  function niceScale(max) {
    if (!(max > 0)) max = 1;
    const raw = max / 4;
    const mag = 10 ** Math.floor(Math.log10(raw));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw);
    return { max: Math.ceil(max / step - 1e-9) * step, step };
  }

  // ---------- tooltip ----------
  function showTip(event, lines, anchor) {
    ui.tip.replaceChildren();
    lines.forEach((line, index) => {
      ui.tip.append(index === 1 && anchor?.hasAttribute("data-risk-score") ?
        scoreNumber(anchor.getAttribute("data-risk-score"), "risk", line) :
        el(index === 0 ? "strong" : "span", { text: line }));
    });
    ui.tip.hidden = false;
    const panelBox = (viewer.open ? viewer : ui.panel).getBoundingClientRect();
    let x;
    let y;
    if (event && event.clientX) {
      x = event.clientX - panelBox.left;
      y = event.clientY - panelBox.top;
    } else {
      const box = anchor.getBoundingClientRect();
      x = box.left + box.width / 2 - panelBox.left;
      y = box.top - panelBox.top;
    }
    const tipBox = ui.tip.getBoundingClientRect();
    const left = Math.min(Math.max(8, x + 14), panelBox.width - tipBox.width - 8);
    const top = Math.max(8, y - tipBox.height - 12);
    ui.tip.style.left = `${left}px`;
    ui.tip.style.top = `${top + (viewer.open ? viewer.scrollTop : 0)}px`;
  }

  function hideTip() {
    ui.tip.hidden = true;
  }

  // Hover / keyboard focus on a hit area shows the tooltip and highlights its mark.
  function bindHover(hit, mark, lines) {
    hit.setAttribute("tabindex", "0");
    hit.setAttribute("aria-label", lines.join(", "));
    const on = (event) => {
      if (mark) mark.classList.add("is-active");
      showTip(event, lines, hit);
    };
    const off = () => {
      if (mark) mark.classList.remove("is-active");
      hideTip();
    };
    hit.addEventListener("mouseenter", on);
    hit.addEventListener("mousemove", on);
    hit.addEventListener("mouseleave", off);
    hit.addEventListener("focus", on);
    hit.addEventListener("blur", off);
  }

  // ---------- charts ----------
  const W = 560;
  const H = 250;
  const M = { t: 18, r: 14, b: 38, l: 48 };

  function axes(svg, scale, yTitle, format, right = M.r, width = W, height = H, ticks = svg) {
    const ph = height - M.t - M.b;
    const y = (v) => M.t + ph - (v / scale.max) * ph;
    for (let v = 0; v <= scale.max + 1e-9; v += scale.step) {
      svg.append(svgEl("line", { x1: M.l, x2: width - right, y1: y(v), y2: y(v), class: v === 0 ? "chart-base" : "chart-grid" }));
      ticks.append(svgText(M.l - 8, y(v) + 3.5, format ? format(v) : fmt(v, 2), "chart-tick", "end"));
    }
    if (yTitle) {
      const title = svgText(0, 0, yTitle, "chart-axis-title");
      title.setAttribute("transform", `translate(12 ${M.t + ph / 2}) rotate(-90)`);
      ticks.append(title);
    }
    return y;
  }

  /*
   * Bar chart: categories on x, one or more series.
   * series: [{ name, color, values, colors? (per category) }]
   */
  function barChart(o, width = W, height = H, fixed = null) {
    const svg = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, class: "chart", role: "img", "aria-label": o.label });
    const visible = o.series.filter((s) => !(o.hidden && o.hidden.has(s.name)));
    let max = 0;
    o.categories.forEach((_, i) => {
      if (o.stacked) max = Math.max(max, visible.reduce((sum, s) => sum + (s.values[i] || 0), 0));
      else visible.forEach((s) => { max = Math.max(max, s.values[i] || 0); });
    });
    (o.refLines || []).forEach((ref) => { max = Math.max(max, ref.y); });
    const scale = o.yMax ? { max: o.yMax, step: o.yStep || o.yMax / 4 } : niceScale(max);
    const right = o.refLines ? 84 : M.r; // room for the reference-line labels
    const y = axes(svg, scale, o.yTitle, o.tickFormat, right, width, height, fixed?.left);
    const pw = width - M.l - right;
    const band = pw / Math.max(1, o.categories.length);
    const marks = svgEl("g", { class: "chart-marks" });
    const hits = svgEl("g");
    const labels = svgEl("g");

    o.categories.forEach((category, i) => {
      const x0 = M.l + i * band;
      svg.append(svgText(x0 + band / 2, height - M.b + 16, category, "chart-tick"));
      if (o.stacked) {
        const w = Math.min(band * 0.56, 70);
        const x = x0 + (band - w) / 2;
        let acc = 0;
        const parts = visible.map((s) => ({ s, v: s.values[i] || 0 })).filter((p) => p.v > 0);
        parts.forEach((part, k) => {
          const top = y(acc + part.v);
          const bottom = y(acc);
          acc += part.v;
          const last = k === parts.length - 1;
          const mark = svgEl("path", {
            d: last ? barPath(x, top, w, bottom - top) : `M${x},${top}h${w}V${bottom}H${x}Z`,
            fill: part.s.color, class: "chart-mark chart-segment",
          });
          marks.append(mark);
          const hit = svgEl("rect", { x, y: top, width: w, height: Math.max(bottom - top, 1), class: "chart-hit" });
          bindHover(hit, mark, o.tooltip(category, part.s, part.v, i));
          hits.append(hit);
        });
        if (o.totalLabels && parts.length) {
          labels.append(svgText(x + w / 2, y(acc) - 6, o.totalLabels(acc, i), "chart-value"));
        }
      } else {
        const n = Math.max(1, visible.length);
        const w = Math.min((band * 0.74 - 3 * (n - 1)) / n, n === 1 ? 54 : 34);
        let x = x0 + (band - (w * n + 3 * (n - 1))) / 2;
        visible.forEach((s) => {
          const v = s.values[i];
          if (v != null) {
            const color = s.colors ? s.colors[i] : s.color;
            const mark = svgEl("path", { d: barPath(x, y(v), w, y(0) - y(v)), fill: color, class: "chart-mark" });
            marks.append(mark);
            if (o.valueLabels) {
              const label = svgText(x + w / 2, y(v) - 6, o.valueLabels(v, i), "chart-value");
              if (o.riskScores) label.setAttribute("data-risk-score", v);
              labels.append(label);
            }
            const hit = svgEl("rect", { x: x - 1.5, y: M.t, width: w + 3, height: height - M.t - M.b, class: "chart-hit" });
            if (o.riskScores) hit.setAttribute("data-risk-score",v);
            bindHover(hit, mark, o.tooltip(category, s, v, i));
            hits.append(hit);
          }
          x += w + 3;
        });
      }
    });

    svg.append(marks);
    (o.refLines || []).forEach((ref) => {
      svg.append(svgEl("line", { x1: M.l, x2: width - right, y1: y(ref.y), y2: y(ref.y), class: "chart-ref" }));
      (fixed?.right || svg).append(svgText(width - right + 6, y(ref.y) + 3, ref.label, "chart-ref-label", "start"));
    });
    svg.append(labels, hits);
    return svg;
  }

  function boxChart(rows) {
    const svg = svgEl("svg", { viewBox: `0 0 ${W} ${H}`, class: "chart", role: "img", "aria-label": "Confidence boxplot per behavior" });
    const y = axes(svg, { max: 1, step: 0.25 }, "Confidence (0–1)", (v) => v.toFixed(2));
    const band = (W - M.l - M.r) / Math.max(1, rows.length);
    const hits = svgEl("g");
    rows.forEach((row, i) => {
      const cx = M.l + band * i + band / 2;
      const w = Math.min(band * 0.42, 46);
      const color = COLORS[row.Behavior] || SERIES_A;
      const g = svgEl("g", { class: "chart-mark" });
      g.append(svgEl("line", { x1: cx, x2: cx, y1: y(num(row.Max)), y2: y(num(row.Min)), stroke: color, class: "box-whisker" }));
      g.append(svgEl("line", { x1: cx - w / 4, x2: cx + w / 4, y1: y(num(row.Max)), y2: y(num(row.Max)), stroke: color, class: "box-whisker" }));
      g.append(svgEl("line", { x1: cx - w / 4, x2: cx + w / 4, y1: y(num(row.Min)), y2: y(num(row.Min)), stroke: color, class: "box-whisker" }));
      const top = y(num(row.Q3));
      g.append(svgEl("rect", { x: cx - w / 2, y: top, width: w, height: Math.max(y(num(row.Q1)) - top, 2), rx: 3, fill: color, class: "box-body" }));
      g.append(svgEl("line", { x1: cx - w / 2, x2: cx + w / 2, y1: y(num(row.Median)), y2: y(num(row.Median)), class: "box-median" }));
      g.append(svgEl("circle", { cx, cy: y(num(row.Mean)), r: 3.5, class: "box-mean" }));
      svg.append(g);
      svg.append(svgText(cx, H - M.b + 16, row.Behavior, "chart-tick"));
      const hit = svgEl("rect", { x: cx - band / 2 + 4, y: M.t, width: band - 8, height: H - M.t - M.b, class: "chart-hit" });
      bindHover(hit, g, [
        `${row.Behavior} · ${row.Events} events`,
        `Mean ${row.Mean} · Median ${row.Median}`,
        `Middle 50%: ${row.Q1} – ${row.Q3}`,
        `Range: ${row.Min} – ${row.Max} · SD ${row.SD}`,
      ]);
      hits.append(hit);
    });
    svg.append(hits);
    return svg;
  }

  function heatmap(matrixRows) {
    const size = 300;
    const left = 88;
    const top = 28;
    const cell = (size - 10) / BEHAVIORS.length;
    const svg = svgEl("svg", { viewBox: `0 0 ${left + size} ${top + size + 10}`, class: "chart chart-square", role: "img", "aria-label": "Confusion matrix" });
    svg.append(svgText(left + (size - 10) / 2, 12, "App said →", "chart-axis-title"));
    const hits = svgEl("g");
    BEHAVIORS.forEach((real, r) => {
      const row = matrixRows.find((item) => item.Real === real) || {};
      const total = BEHAVIORS.reduce((sum, b) => sum + (num(row[b]) || 0), 0);
      svg.append(svgText(left - 8, top + r * cell + cell / 2 + 3.5, real, "chart-tick", "end"));
      BEHAVIORS.forEach((said, c) => {
        if (r === 0) svg.append(svgText(left + c * cell + cell / 2, top - 5, said.replace("Using ", ""), "chart-tick chart-tick-small"));
        const count = num(row[said]) || 0;
        const share = total ? count / total : null;
        const rect = svgEl("rect", {
          x: left + c * cell + 1, y: top + r * cell + 1, width: cell - 2, height: cell - 2, rx: 4,
          fill: share == null ? "var(--surface-sunk)" : SERIES_A,
          "fill-opacity": share == null ? 1 : 0.1 + 0.9 * share,
          class: `chart-mark${r === c ? " heat-diagonal" : ""}`,
        });
        svg.append(rect);
        svg.append(svgText(left + c * cell + cell / 2, top + r * cell + cell / 2 + 4,
          share == null ? "–" : `${Math.round(share * 100)}`, share != null && share > 0.55 ? "heat-label heat-label-dark" : "heat-label"));
        bindHover(rect, rect, [
          `Really ${real} → app said ${said}`,
          share == null ? "This behavior was never acted out" : `${count} s · ${fmt(share * 100)}% of real ${real}`,
        ]);
      });
    });
    svg.append(hits);
    return svg;
  }

  // ---------- card pieces ----------
  function segmented(options, current, onChange, label) {
    const group = el("div", { class: "seg", role: "group", "aria-label": label });
    options.forEach(([value, text]) => {
      const button = el("button", { type: "button", text, "aria-pressed": String(value === current) });
      button.addEventListener("click", () => onChange(value));
      group.append(button);
    });
    return group;
  }

  function legend(series, hidden, onToggle) {
    const box = el("div", { class: "legend" });
    series.forEach((s) => {
      const button = el("button", { type: "button", "aria-pressed": String(!hidden.has(s.name)), title: "Click to hide or show" }, [
        el("span", { class: "swatch" }), document.createTextNode(s.name),
      ]);
      button.firstChild.style.background = s.color;
      button.addEventListener("click", () => {
        if (hidden.has(s.name)) hidden.delete(s.name);
        else if (hidden.size < series.length - 1) hidden.add(s.name);
        onToggle();
      });
      box.append(button);
    });
    return box;
  }

  function rTable(rows, caption) {
    if (!rows.length) return null;
    const columns = Object.keys(rows[0]);
    const tableNode = el("table", { class: "data-table" });
    tableNode.append(el("thead", {}, el("tr", {}, columns.map((c) => el("th", { text: c.replace(/_/g, " ") })))));
    const body = el("tbody");
    rows.forEach((row) => body.append(el("tr", {}, columns.map((c) => c === "Risk_Score" ? el("td", {}, scoreNumber(num(row[c]),"risk")) :
      el("td", { text: row[c] === "NA" ? "—" : ["Driver", "Driver_ID"].includes(c) ? displayDriverName(row[c]) : row[c] })))));
    tableNode.append(body);
    return el("details", { class: "stat-details" }, [
      el("summary", { text: caption || "Show R table" }),
      el("div", { class: "table-card" }, tableNode),
    ]);
  }

  function card(def) {
    const head = el("div", { class: "stat-card-head" }, [
      el("div", {}, [
        el("h3", { text: def.title }),
        el("p", { class: "stat-source", text: `From ${def.source}${def.filtered && selectedSession() ? `, showing ${selectedSession()} only` : ""}` }),
      ]),
      def.controls ? el("div", { class: "stat-controls" }, def.controls) : null,
    ]);
    return el("article", { class: `stat-card${def.wide ? " stat-card-wide" : ""}` }, [
      head, def.tiles || null, def.legend || null, def.body, def.note ? el("p", { class: "stat-note", text: def.note }) : null, def.table || null,
    ]);
  }

  function empty(text) {
    return el("div", { class: "stat-empty" }, [el("strong", { text: "Nothing to show yet" }), el("span", { text })]);
  }

  function tiles(items) {
    return el("div", { class: "stat-tiles" }, items.map(([label, value, extra]) => el("div", { class: "stat-tile" }, [
      el("span", { text: label }), el("strong", { text: value, ...(label === "Average risk" ? {"data-risk-score":value === "—" ? "" : value} : {}) }), extra ? el("small", { text: extra }) : null,
    ])));
  }

  // Session plots share the same navigation in a card and in the large viewer.
  const viewer = el("dialog", { class: "chart-viewer" });
  const closeViewer = el("button", { type: "button", class: "button button-quiet", text: "Close ×" });
  const stage = el("div", { class: "chart-stage" });
  viewer.append(closeViewer, stage);
  ui.panel.append(viewer);
  let expanded = null;

  function drawExpanded() {
    const index = Array.from(stage.querySelectorAll("button")).indexOf(document.activeElement);
    const chart = expanded.build();
    viewer.setAttribute("aria-label", chart.querySelector("h3").textContent);
    stage.replaceChildren(chart);
    observePlots();
    if (index >= 0) stage.querySelectorAll("button")[index]?.focus({ preventScroll: true });
  }
  closeViewer.onclick = () => viewer.close();
  viewer.addEventListener("scroll", hideTip, true);
  viewer.addEventListener("close", () => {
    hideTip();
    ui.panel.append(ui.tip);
    stage.replaceChildren();
    const { build, original } = expanded;
    expanded = null;
    if (!original.isConnected) return;
    const updated = build();
    updated.dataset.group = original.dataset.group;
    original.replaceWith(updated);
    observePlots();
    updated.querySelector(".expand-plot")?.focus({ preventScroll: true });
  });
  window.addEventListener("hashchange", () => { if (viewer.open) viewer.close(); });

  const sessionOrder = (a, b) => a.Session.localeCompare(b.Session, undefined, { numeric: true });
  function sessionChart(key, build, options) {
    const settings = state[key];
    const n = options.categories.length;
    const plot = el("div", { class: "session-plot" });
    const canvas = el("div", { class: "session-canvas" });
    const range = el("span", { class: "session-range" });
    const expand = el("button", { type: "button", class: "expand-plot", text: "Expand ↗",
      "aria-label": "Expand " + options.label });
    const scroll = el("div", { class: "session-scroll", role: "region",
      "aria-label": options.label + " · Scroll horizontally to browse sessions" });
    const left = svgEl("svg", { width: M.l, "aria-hidden": "true" });
    const right = svgEl("svg", { width: 84, "aria-hidden": "true" });
    canvas.append(left, scroll);
    if (options.refLines) canvas.append(right);
    plot.append(canvas, el("div", { class: "plot-tools" }, [range, expand]));
    expand.onclick = () => {
      hideTip();
      expanded = { build, original: plot.closest("article") };
      viewer.append(ui.tip);
      viewer.showModal();
      drawExpanded();
    };

    // Only the bars scroll. Keep the axes fixed and the same SVG nodes alive
    // during a drag so highlights and focus stay with their original sessions.
    let band = 0, lastWidth = 0, lastHeight = 0;
    function updateRange() {
      const start = Math.round(scroll.scrollLeft / band);
      const end = Math.min(n, start + Math.round(scroll.clientWidth / band));
      const text = n === 1 ? "1 session" : `${start + 1}–${end} of ${n}`;
      if (range.textContent !== text) range.textContent = text;
    }
    scroll.addEventListener("keydown", event => {
      if (event.target !== scroll || !["Home", "End"].includes(event.key)) return;
      event.preventDefault();
      scroll.scrollLeft = event.key === "Home" ? 0 : scroll.scrollWidth;
    });
    scroll.addEventListener("scroll", () => {
      if (!band || !scroll.clientWidth || !plot.isConnected) return;
      hideTip();
      const limit = scroll.scrollWidth - scroll.clientWidth;
      if (limit > 0) settings.first = scroll.scrollLeft >= limit - 1 ? n : scroll.scrollLeft / band;
      updateRange();
    });
    function draw() {
      const available = scroll.clientWidth;
      const height = viewer.contains(plot) ? Math.max(285, Math.min(460, innerHeight - 300)) : H;
      if (!available || (available === lastWidth && height === lastHeight)) return;
      lastWidth = available;
      lastHeight = height;
      const minBand = options.refLines ? 100 : 90;
      const count = Math.min(n, Math.max(1, Math.floor(available / minBand)));
      const span = Math.round(available * n / count);
      band = span / n;
      const width = M.l + span + (options.refLines ? 84 : M.r);
      left.replaceChildren();
      right.replaceChildren();
      left.setAttribute("height", height);
      right.setAttribute("height", height);
      right.setAttribute("viewBox", `${M.l + span} 0 84 ${height}`);
      const bars = barChart(options, width, height, { left, right });
      bars.setAttribute("class", "session-bars");
      bars.setAttribute("viewBox", `${M.l} 0 ${span} ${height}`);
      bars.setAttribute("width", span);
      bars.setAttribute("height", height);
      scroll.replaceChildren(bars);
      scroll.tabIndex = count < n ? 0 : -1;
      scroll.scrollLeft = (settings.first ?? (settings.sort === "risk" ? 0 : n)) * band;
      updateRange();
    }
    plot.redraw = draw;
    return plot;
  }

  // Observe only mounted charts. Hidden chart groups get sized when opened.
  const chartResize = new ResizeObserver(entries => {
    for (const { target } of entries) target.redraw();
  });
  function observePlots() {
    chartResize.disconnect();
    for (const plot of ui.panel.querySelectorAll(".session-plot")) chartResize.observe(plot);
  }

  function sortControl(key, rerender) {
    return segmented([["risk", "Riskiest first"], ["session", "Session order"]], state[key].sort,
      (value) => { state[key].sort = value; delete state[key].first; rerender(); }, "Sort");
  }

  // ---------- the cards ----------
  function frequencyCard() {
    const rows = table("stat1_frequency");
    const s = state.freq;
    const controls = [
      segmented([["events", "Events"], ["time", "Time"]], s.measure, (v) => { s.measure = v; render(); }, "Measure"),
      segmented([["percent", "%"], ["count", s.measure === "time" ? "Seconds" : "Count"]], s.unit, (v) => { s.unit = v; render(); }, "Unit"),
    ];
    if (!rows.length) return card({ title: "Behavior frequency", source: "Stat1_frequency.R", controls, body: empty("Run the analysis.") });
    const key = s.measure === "events"
      ? (s.unit === "percent" ? "Events_Percent" : "Events")
      : (s.unit === "percent" ? "Time_Percent" : "Seconds");
    const unitText = s.unit === "percent" ? "%" : (s.measure === "time" ? " s" : "");
    const yTitle = s.measure === "events"
      ? (s.unit === "percent" ? "% of all events" : "Number of events")
      : (s.unit === "percent" ? "% of driving time" : "Seconds");
    const risky = rows.filter((r) => r.Behavior !== "Normal");
    const topEvents = risky.reduce((a, b) => (num(b.Events) > num(a.Events) ? b : a));
    const topTime = risky.reduce((a, b) => (num(b.Seconds) > num(a.Seconds) ? b : a));
    return card({
      title: "Behavior frequency", source: "Stat1_frequency.R", controls,
      body: barChart({
        label: "Behavior frequency",
        categories: rows.map((r) => r.Behavior),
        series: [{ name: yTitle, values: rows.map((r) => num(r[key])), colors: rows.map((r) => COLORS[r.Behavior]) }],
        yTitle,
        valueLabels: (v) => `${fmt(v)}${unitText}`,
        tooltip: (cat, _s, v, i) => [cat, `${rows[i].Events} events (${rows[i].Events_Percent}%)`, `${rows[i].Seconds} s of driving (${rows[i].Time_Percent}%)`],
      }),
      note: `Most frequent risky behavior: ${topEvents.Behavior} (${topEvents.Events} events). Most time: ${topTime.Behavior} (${topTime.Time_Percent}% of driving).`,
      table: rTable(rows),
    });
  }

  function unsafeCard() {
    const rows = [...bySession(table("stat1_unsafe_activities"))].sort(sessionOrder);
    const names = ["Using Phone", "Eating", "Drinking"];
    if (!rows.length) return card({ title: "Phone, eating & drinking", source: "Stat1_frequency.R (part C)", filtered: true, body: empty("Run the analysis.") });
    const series = names.map((name) => ({ name, color: COLORS[name], values: rows.map((r) => num(r[name])) }));
    const totals = names.map((name) => `${name.replace("Using ", "")} ${rows.reduce((sum, r) => sum + (num(r[name]) || 0), 0)}`);
    return card({
      title: "Phone, eating & drinking", source: "Stat1_frequency.R (part C)", filtered: true,
      legend: legend(series, state.unsafe.hidden, render),
      body: sessionChart("unsafe", unsafeCard, {
        label: "Phone, eating and drinking events per session",
        categories: rows.map((r) => r.Session), series, hidden: state.unsafe.hidden, yTitle: "Events",
        tooltip: (cat, s, v) => [`${cat} · ${s.name}`, `${v} event${v === 1 ? "" : "s"}`],
      }),
      note: `Totals: ${totals.join(" · ")}.`,
      table: rTable(rows),
    });
  }

  function timeShareCard() {
    let rows = bySession(table("stat2_time_per_session"));
    if (!rows.length) return card({ title: "Time per session", source: "Stat2_time_per_session.R", filtered: true, body: empty("Run the analysis.") });
    if (state.timeShare.sort === "risk") rows = [...rows].sort((a, b) => num(b.Risky) - num(a.Risky));
    else rows = [...rows].sort(sessionOrder);
    const series = BEHAVIORS.map((name) => ({ name, color: COLORS[name], values: rows.map((r) => num(r[name])) }));
    const worst = rows.reduce((a, b) => (num(b.Risky) > num(a.Risky) ? b : a));
    return card({
      title: "Time per session", source: "Stat2_time_per_session.R", filtered: true,
      controls: [sortControl("timeShare", render)],
      legend: legend(series, state.timeShare.hidden, render),
      body: sessionChart("timeShare", timeShareCard, {
        label: "Percent of time in each behavior per session",
        categories: rows.map((r) => r.Session), series, hidden: state.timeShare.hidden, stacked: true,
        yTitle: "% of session time", tickFormat: (v) => `${v}%`,
        totalLabels: (_total, i) => `${rows[i].Risky}% risky`,
        tooltip: (cat, s, v) => [`${cat} · ${s.name}`, `${fmt(v)}% of the session`],
      }),
      note: `Riskiest session: ${worst.Session} (${worst.Risky}% of the time was not Normal). Click Normal in the legend to hide it.`,
      table: rTable(rows),
    });
  }

  function durationsCard() {
    const rows = [...bySession(table("stat3_durations"))].sort(sessionOrder);
    const s = state.durations;
    const metrics = { events: ["Events", "Events"], total: ["Total_s", "Total seconds"], mean: ["Mean_s", "Mean seconds"], longest: ["Longest_s", "Longest (s)"] };
    const controls = [segmented([["events", "Count"], ["total", "Total"], ["mean", "Mean"], ["longest", "Longest"]], s.metric,
      (v) => { s.metric = v; render(); }, "Metric")];
    if (!rows.length) return card({ title: "Drowsy & distracted events", source: "Stat3_durations.R", filtered: true, controls, body: empty("No drowsy or distracted events for this selection.") });
    const [suffix, yTitle] = metrics[s.metric];
    const series = ["Drowsy", "Distracted"].map((name) => ({ name, color: COLORS[name], values: rows.map((r) => num(r[`${name}_${suffix}`])) }));
    let longest = { v: -1 };
    rows.forEach((r) => ["Drowsy", "Distracted"].forEach((b) => {
      const v = num(r[`${b}_Longest_s`]);
      if (v != null && v > longest.v) longest = { v, b, session: r.Session };
    }));
    return card({
      title: "Drowsy & distracted events", source: "Stat3_durations.R", filtered: true, controls,
      legend: legend(series, s.hidden, render),
      body: sessionChart("durations", durationsCard, {
        label: "Drowsy and distracted events per session",
        categories: rows.map((r) => r.Session), series, hidden: s.hidden, yTitle,
        tooltip: (cat, ser, _v, i) => {
          const r = rows[i];
          const b = ser.name;
          return [`${cat} · ${b}`, `${r[`${b}_Events`]} events · ${r[`${b}_Total_s`]} s in total`,
            `Mean ${fmt(num(r[`${b}_Mean_s`]))} s · Median ${fmt(num(r[`${b}_Median_s`]))} s`, `Longest ${fmt(num(r[`${b}_Longest_s`]))} s`];
        },
      }),
      note: longest.v >= 0
        ? `Longest episode: ${longest.b} for ${fmt(longest.v)} s in ${longest.session}. When the mean is much bigger than the median, a few long episodes pull the average up.`
        : "",
      table: rTable(rows),
    });
  }

  function patternsCard() {
    const rows = table("stat4_time_patterns");
    const halves = table("stat4_halves");
    if (!rows.length) return card({ title: "Time patterns", source: "Stat4_time_patterns.R, all sessions", body: empty("Run the analysis.") });
    return card({
      title: "Time patterns", source: "Stat4_time_patterns.R, all sessions",
      tiles: halves.length ? tiles(halves.map((h) => [h.Half, `${h.Risky_Percent}%`, "risky time"])) : null,
      body: barChart({
        label: "Percent of risky time in each minute of the trip",
        categories: rows.map((r) => `Min ${Number(r.Minute) + 1}`),
        series: [{ name: "% risky", color: SERIES_A, values: rows.map((r) => num(r.Risky_Percent)) }],
        yTitle: "% risky time", tickFormat: (v) => `${v}%`, valueLabels: (v) => `${fmt(v)}%`,
        tooltip: (cat, _s, v, i) => [`${cat} of the trip`, `${fmt(v)}% risky`, `based on ${rows[i].Seconds} s of data`],
      }),
      note: "Later minutes have less data, because only longer sessions reach them. Hover a bar to see how many seconds it is based on.",
      table: rTable(rows),
    });
  }

  function confidenceCard() {
    const rows = table("stat5_confidence");
    if (!rows.length) return card({ title: "Confidence per behavior", source: "Stat5_confidence.R", body: empty("No confidence scores available.") });
    const lowest = rows.reduce((a, b) => (num(b.Mean) < num(a.Mean) ? b : a));
    return card({
      title: "Confidence per behavior", source: "Stat5_confidence.R",
      body: boxChart(rows),
      note: `Box = middle 50% of scores, line = median, dot = mean, whiskers = min to max. The app is least sure about ${lowest.Behavior} (mean ${lowest.Mean}).`,
      table: rTable(rows),
    });
  }

  function comparisonCard() {
    let rows = bySession(table("stat6_session_comparison"));
    if (!rows.length) return card({ title: "Session comparison", source: "Stat6_session_comparison.R", filtered: true, body: empty("Run the analysis.") });
    if (state.comparison.sort === "session") rows = [...rows].sort(sessionOrder);
    else rows = [...rows].sort((a, b) => num(b.Per_Minute) - num(a.Per_Minute));
    const names = BEHAVIORS.filter((b) => b !== "Normal" && rows[0][b] !== undefined);
    const series = names.map((name) => ({
      name, color: COLORS[name],
      values: rows.map((r) => (num(r.Minutes) ? (num(r[name]) || 0) / num(r.Minutes) : 0)),
    }));
    return card({
      title: "Session comparison", source: "Stat6_session_comparison.R", filtered: true,
      controls: [sortControl("comparison", render)],
      legend: legend(series, state.comparison.hidden, render),
      body: sessionChart("comparison", comparisonCard, {
        label: "Risky events per minute per session",
        categories: rows.map((r) => r.Session), series, hidden: state.comparison.hidden, stacked: true,
        yTitle: "Risky events per minute",
        totalLabels: (total) => fmt(total, 2),
        tooltip: (cat, s, v, i) => [`${cat} · ${s.name}`, `${rows[i][s.name]} events in ${rows[i].Minutes} min`, `${fmt(v, 2)} per minute`],
      }),
      note: `Per minute is fair because sessions have different lengths. ${rows.length > 1 ? `Riskiest: ${[...rows].sort((a, b) => num(b.Per_Minute) - num(a.Per_Minute))[0].Session}.` : ""}`,
      table: rTable(rows),
    });
  }

  function riskCard() {
    let rows = bySession(table("stat8_session_scores"));
    const drivers = table("stat8_driver_scores");
    if (state.risk.sort === "risk") rows = [...rows].sort((a, b) => num(b.Risk_Score) - num(a.Risk_Score));
    else rows = [...rows].sort(sessionOrder);
    const driverTiles = drivers.length ? el("div", { class: "stat-tiles" }, drivers.map((d) => el("div", { class: "stat-tile" }, [
      el("span", { text: displayDriverName(d.Driver) }),
      el("strong", { text: d.Risk_Score, "data-risk-score": d.Risk_Score }),
      el("small", { class: "band-badge", "data-band": d.Band, text: `${d.Band} risk` }),
    ]))) : null;
    return card({
      title: "Risk score (0–100)", source: "Stat8_risk_score.R", filtered: true,
      controls: [sortControl("risk", render)],
      tiles: driverTiles,
      body: rows.length ? sessionChart("risk", riskCard, {
        label: "Risk score per session", riskScores:true,
        categories: rows.map((r) => r.Session),
        series: [{ name: "Risk score", values: rows.map((r) => num(r.Risk_Score)), colors: rows.map((r) => BANDS[r.Band]) }],
        yMax: 100, yStep: 25, yTitle: "Risk score",
        refLines: [{ y: 10, label: "Medium ≥ 10" }, { y: 25, label: "High ≥ 25" }],
        valueLabels: (v, i) => `${fmt(v)} · ${rows[i].Band}`,
        tooltip: (cat, _s, v, i) => [`${cat} · driver ${displayDriverName(rows[i].Driver)}`, `Score ${fmt(v)} → ${rows[i].Band} risk`],
      }) : empty("Sessions shorter than 60 s are left out of the risk score."),
      note: "Weights: Drowsy 3, Phone 3, Distracted 2, Drinking 1, Eating 1. Sessions under 60 s are left out.",
      table: rTable(table("stat8_session_scores")),
    });
  }

  function accuracyCard() {
    const matrix = table("stat7_confusion_matrix");
    const scores = table("stat7_accuracy");
    if (!matrix.length) {
      return card({
        title: "Detection accuracy", source: "Stat7_accuracy.R",
        body: empty("Record a session with Test mode on and set the True label while you act out each behavior. Then press Run analysis."),
      });
    }
    let right = 0;
    let all = 0;
    matrix.forEach((row) => BEHAVIORS.forEach((b) => {
      const v = num(row[b]) || 0;
      all += v;
      if (row.Real === b) right += v;
    }));
    const acted = scores.filter((r) => num(r.Real_Seconds) > 0);
    const series = [
      { name: "Precision", color: SERIES_A, values: acted.map((r) => num(r.Precision)) },
      { name: "Recall", color: SERIES_B, values: acted.map((r) => num(r.Recall)) },
    ];
    return card({
      title: "Detection accuracy", source: "Stat7_accuracy.R", wide: true,
      tiles: tiles([["Accuracy", `${fmt(all ? (right / all) * 100 : 0)}%`, `${right} of ${all} labeled seconds correct`]]),
      body: el("div", { class: "stat-split" }, [
        heatmap(matrix),
        el("div", {}, [legend(series, state.accuracy.hidden, render), barChart({
          label: "Precision and recall per behavior",
          categories: acted.map((r) => r.Behavior.replace("Using ", "")), series, hidden: state.accuracy.hidden, yMax: 100, yStep: 25,
          yTitle: "%", tickFormat: (v) => `${v}%`,
          tooltip: (cat, s, v) => [`${cat} · ${s.name}`, `${fmt(v)}%`],
        })]),
      ]),
      note: "Rows = what the driver was really doing, columns = what the app said (row %). Precision: when the app says it, how often it is right. Recall: how much of the real behavior it caught.",
      table: rTable(scores),
    });
  }

  // ---------- trip report (one session) ----------
  const ADVICE = {
    Drowsy: "Most of the risk came from drowsiness. Rest before long drives and stop for a break when you feel tired.",
    Distracted: "Most of the risk came from looking away from the road. Keep your eyes forward, and set up music or maps before you drive.",
    "Using Phone": "Most of the risk came from phone use. Put the phone away or turn on do-not-disturb while driving.",
    Eating: "Most of the risk came from eating. Eat before or after the drive, not during it.",
    Drinking: "Most of the risk came from drinking. Have your drink while stopped.",
  };
  const reportCache = new Map();
  let reportFor = "";

  const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(Math.round(seconds % 60)).padStart(2, "0")}`;

  // Joins the one-second samples into stretches of the same behavior.
  function segments(timeline) {
    const out = [];
    timeline.forEach((point, i) => {
      const start = num(point.t) || 0;
      const end = i + 1 < timeline.length ? num(timeline[i + 1].t) : start + 1;
      const last = out[out.length - 1];
      if (last && last.behavior === point.behavior) last.end = end;
      else out.push({ behavior: point.behavior, start, end });
    });
    return out;
  }

  function timelineChart(parts, total) {
    const width = 900;
    const svg = svgEl("svg", { viewBox: `0 0 ${width} 62`, class: "timeline", role: "img", "aria-label": "Trip timeline" });
    const x = (t) => (t / total) * width;
    const marks = svgEl("g", { class: "chart-marks" });
    parts.forEach((part) => {
      const rect = svgEl("rect", {
        x: x(part.start), y: 0, width: Math.max(x(part.end) - x(part.start), 1), height: 34,
        fill: COLORS[part.behavior] || COLORS.Normal, class: "chart-mark",
      });
      marks.append(rect);
      bindHover(rect, rect, [part.behavior, `${clock(part.start)} to ${clock(part.end)} (${Math.round(part.end - part.start)} s)`]);
    });
    svg.append(marks);
    const step = total > 600 ? 120 : total > 180 ? 60 : total > 60 ? 15 : 10;
    for (let t = 0; t <= total; t += step) {
      svg.append(svgEl("line", { x1: x(t), x2: x(t), y1: 36, y2: 42, class: "chart-base" }));
      svg.append(svgText(Math.min(Math.max(x(t), 12), width - 14), 56, clock(t), "chart-tick"));
    }
    return svg;
  }

  function reportView(sessionId, detail) {
    const session = detail.session;
    const parts = segments(detail.timeline);
    const total = parts.length ? parts[parts.length - 1].end : num(session.Duration_s) || 0;
    const seconds = {};
    parts.forEach((p) => { seconds[p.behavior] = (seconds[p.behavior] || 0) + (p.end - p.start); });
    const safe = total ? Math.round(((seconds.Normal || 0) / total) * 100) : 0;
    const risky = detail.events.filter((e) => e.Behavior !== "Normal");
    const longest = risky.reduce((a, b) => (num(b.Duration_s) > num(a ? a.Duration_s : -1) ? b : a), null);
    const score = table("stat8_session_scores").find((r) => r.Session === sessionId);
    const worst = Object.keys(ADVICE).filter((b) => seconds[b]).sort((a, b) => seconds[b] - seconds[a])[0];
    const started = session.Start_Time ? new Date(session.Start_Time.replace(" ", "T")).toLocaleString() : "";

    const print = el("button", { type: "button", class: "button button-quiet no-print", text: "Print report" });
    print.addEventListener("click", () => window.print());

    const scoreTile = el("div", { class: "stat-tile" }, [
      el("span", { text: "Risk score" }),
      el("strong", { text: score ? score.Risk_Score : "—", "data-risk-score": score?.Risk_Score ?? "" }),
      score
        ? el("small", { class: "band-badge", "data-band": score.Band, text: `${score.Band} risk` })
        : el("small", { text: "Drives under 60 s get no score" }),
    ]);
    const present = BEHAVIORS.filter((b) => seconds[b]);

    return [
      el("div", { class: "report-head" }, [
        el("div", {}, [
          el("h3", { id: "reportTitle", text: `Trip report for session ${sessionId}` }),
          el("p", { text: `Driver ${displayDriverName(session.Driver_ID)}, ${started}, ${Math.round(total)} seconds long` }),
        ]),
        print,
      ]),
      el("div", { class: "report-tiles" }, [
        scoreTile,
        el("div", { class: "stat-tile" }, [el("span", { text: "Driving safely" }), el("strong", { text: `${safe}%` }), el("small", { text: "of the trip" })]),
        el("div", { class: "stat-tile" }, [el("span", { text: "Risky moments" }), el("strong", { text: String(risky.length) }), el("small", { text: risky.length === 1 ? "warning" : "warnings" })]),
        el("div", { class: "stat-tile" }, [
          el("span", { text: "Longest risky moment" }),
          el("strong", { text: longest ? `${fmt(num(longest.Duration_s))} s` : "None" }),
          el("small", { text: longest ? longest.Behavior : "No risky behavior" }),
        ]),
      ]),
      el("div", { class: "timeline-wrap" }, [
        el("span", { class: "timeline-title", text: "What happened during the trip (hover to see times)" }),
        parts.length ? timelineChart(parts, total) : el("p", { class: "report-loading", text: "No timeline was recorded for this session." }),
        el("div", { class: "timeline-legend" }, present.map((b) => {
          const sw = el("i", { class: "swatch" });
          sw.style.background = COLORS[b];
          return el("span", {}, [sw, document.createTextNode(`${b} ${Math.round(seconds[b])} s`)]);
        })),
      ]),
      el("p", { class: "advice" }, [
        el("strong", { text: "Advice" }),
        document.createTextNode(worst ? ADVICE[worst] : "No risky behavior was detected. Great drive!"),
      ]),
    ];
  }

  async function renderReport() {
    const sessionId = selectedSession();
    reportFor = sessionId;
    if (!sessionId) {
      ui.report.hidden = true;
      return;
    }
    ui.report.hidden = false;
    if (!reportCache.has(sessionId)) {
      ui.report.replaceChildren(el("p", { class: "report-loading", text: `Loading the trip report for ${sessionId}...` }));
      try {
        reportCache.set(sessionId, await call(`/api/history/${encodeURIComponent(sessionId)}`));
      } catch (error) {
        if (reportFor === sessionId) ui.report.replaceChildren(el("p", { class: "form-error", text: error.message }));
        return;
      }
    }
    if (reportFor === sessionId) ui.report.replaceChildren(...reportView(sessionId, reportCache.get(sessionId)));
  }

  // The overview and the comparison use the same calculations.
  function summarize(rows) {
    const total = (key) => rows.reduce((sum, row) => sum + (num(row[key]) || 0), 0);
    const seconds = total("Duration_s");
    const events = total("Risky_Events");
    const rate = seconds ? fmt(events * 60 / seconds, 2) : null;
    const scored = rows.filter((row) => num(row.Score) != null);
    const average = scored.length ? total("Score") / scored.length : null;
    const minutes = Math.floor(Math.round(seconds) / 60);
    const time = minutes >= 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m`
      : `${minutes}m ${Math.round(seconds) % 60}s`;
    const metrics = [
      ["Sessions", rows.length],
      ["Driving time", time],
      ["Risky events", events],
      ["Average risk", fmt(average), scored.length ? `${scored.length} of ${rows.length} sessions scored` : "No scored sessions"],
      ["Risky events per minute", rate ?? "—"],
    ];
    return { metrics, events, scored, total, rate };
  }

  function insights(rows, summary) {
    const notes = [];
    const risky = BEHAVIORS.filter((name) => name !== "Normal");
    const highest = Math.max(...risky.map(summary.total));
    if (!summary.events) notes.push("No risky events were recorded.");
    if (highest) {
      const top = risky.filter((name) => summary.total(name) === highest);
      notes.push(top.length === 1
        ? `${top[0]} accounted for ${highest} of ${summary.events} risky events.`
        : `${top.join(" and ")} tied for first with ${highest} events each.`);
    }
    if (summary.events && summary.rate) notes.push(`The average was ${summary.rate} risky events per minute.`);

    // Compare consecutive scored drives only when they belong to one driver.
    if (summary.scored.length >= 2 && rows.every((row) => row.Driver === rows[0].Driver)) {
      const [before, after] = summary.scored.slice(-2);
      const change = Number((after.Score - before.Score).toFixed(1));
      const trend = change ? `${change > 0 ? "rose" : "fell"} by ${Math.abs(change)} points` : "stayed the same";
      notes.push([document.createTextNode(`Risk ${trend} between the last two scored drives, ${before.Session} (`),
        scoreNumber(before.Score,"risk"),document.createTextNode(`) and ${after.Session} (`),
        scoreNumber(after.Score,"risk"),document.createTextNode(").")]);
    }
    return el("div", { class: "stat-card insights" }, [
      el("h3", { text: "Driving insights" }),
      el("ul", {}, notes.map((text) => typeof text === "string" ? el("li", { text }) : el("li",{},text))),
    ]);
  }

  function driverComparison() {
    // Comparison covers all sessions for each driver, regardless of the session filter.
    const rows = ui.driver.value
      ? [...data.overview, ...allResults.overview.filter((row) => row.Driver !== ui.driver.value)]
      : allResults.overview;
    const names = [...new Set(rows.map((row) => row.Driver))].sort();
    const panel = el("div", { class: "stat-card" }, [el("h3", { text: "Compare drivers" })]);
    if (names.length < 2) {
      return el("p", { class: "comparison-hint", text: "To compare drivers, record a regular trip for a second driver and run analysis with All drivers selected." });
    }
    const picker = (label) => el("select", { "aria-label": label },
      names.map((name) => el("option", { value: name, text: displayDriverName(name) })));
    const left = picker("First driver");
    const right = picker("Second driver");
    left.value = names.includes(ui.driver.value) ? ui.driver.value : names[0];
    right.value = names.find((name) => name !== left.value);
    const body = el("tbody");
    function update() {
      const metrics = (name) => summarize(rows.filter((row) => row.Driver === name)).metrics;
      const a = metrics(left.value);
      const b = metrics(right.value);
      body.replaceChildren(...a.map(([label, value], i) => el("tr", {}, [
        el("th", { scope: "row", text: label }),
        label === "Average risk" ? el("td", {}, scoreNumber(num(value),"risk",value)) : el("td", { text: value }),
        label === "Average risk" ? el("td", {}, scoreNumber(num(b[i][1]),"risk",b[i][1])) : el("td", { text: b[i][1] }),
      ])));
    }
    // Selecting the opposite driver swaps the columns.
    let previousLeft = left.value;
    let previousRight = right.value;
    function changeDriver(event) {
      if (left.value === right.value) {
        if (event.target === left) right.value = previousLeft;
        else left.value = previousRight;
      }
      previousLeft = left.value;
      previousRight = right.value;
      update();
    }
    left.addEventListener("change", changeDriver);
    right.addEventListener("change", changeDriver);
    update();
    panel.append(el("table", { class: "driver-comparison" }, [
      el("thead", {}, el("tr", {}, [el("th", { text: "All sessions" }), el("th", {}, left), el("th", {}, right)])),
      body,
    ]), el("p", { class: "stat-source", text: "Average risk uses scored sessions only, on a scale of 0–100." }));
    return panel;
  }

  function renderOverview() {
    const rows = bySession(data.overview);
    ui.overview.hidden = false;
    if (!rows.length) {
      ui.overview.replaceChildren(el("p", { class: "stat-note", text: "No analyzed trips for this selection. Run analysis to refresh the results." }));
      return;
    }
    const summary = summarize(rows);
    ui.overview.replaceChildren(tiles(summary.metrics.slice(0, 4)), insights(rows, summary), driverComparison());
  }

  // ---------- page ----------
  const chartGroups = {
    behavior: [frequencyCard, unsafeCard, durationsCard, patternsCard],
    risk: [timeShareCard, comparisonCard, riskCard],
    detection: [confidenceCard, accuracyCard],
  };
  function showChartGroup(group) {
    hideTip();
    for (const button of ui.filters.children) {
      button.setAttribute("aria-pressed", String(button.dataset.group === group));
    }
    for (const chart of ui.grid.children) {
      chart.hidden = group !== "all" && chart.dataset.group !== group;
    }
  }
  ui.filters.addEventListener("click", (event) => {
    if (event.target.dataset.group) showChartGroup(event.target.dataset.group);
  });

  function render() {
    hideTip();
    if (viewer.open) return drawExpanded();
    // Chart controls are rebuilt with their chart. Keep keyboard focus in place.
    const focusIndex = Array.from(ui.grid.querySelectorAll("button")).indexOf(document.activeElement);
    renderReport();
    ui.filters.hidden = !table("stat6_session_comparison").length;
    if (ui.filters.hidden) {
      ui.grid.replaceChildren(accuracyCard());
      return;
    }
    const charts = [];
    for (const [group, builders] of Object.entries(chartGroups)) {
      for (const build of builders) {
        const chart = build();
        chart.dataset.group = group;
        charts.push(chart);
      }
    }
    ui.grid.replaceChildren(...charts);
    observePlots();
    showChartGroup(ui.filters.querySelector('[aria-pressed="true"]').dataset.group);
    if (focusIndex >= 0) ui.grid.querySelectorAll("button")[focusIndex]?.focus({ preventScroll: true });
  }

  function fillSessions() {
    const current = ui.session.value;
    const ids = data.overview.map((r) => r.Session).sort();
    ui.session.replaceChildren(el("option", { value: "", text: "All sessions" }), ...ids.map((id) => el("option", { value: id, text: id })));
    ui.session.value = ids.includes(current) ? current : "";
  }

  function showResults(result, driver = "") {
    if (!driver) allResults = result;
    if (viewer.open) viewer.close();
    for (const settings of Object.values(state)) delete settings.first;
    data = result;
    ui.driver.replaceChildren(el("option", { value: "", text: "All drivers" }),
      ...result.drivers.map((name) => el("option", { value: name, text: displayDriverName(name) })));
    ui.driver.value = driver;
    ui.driver.disabled = !result.r_available;
    ui.session.disabled = false;
    ui.grid.hidden = false;
    ui.progress.hidden = true;
    ui.stale.hidden = result.overview.length === table("stat6_session_comparison").length;
    ui.run.textContent = "Run analysis";
    reportCache.clear(); // sessions may have been deleted or recorded since
    ui.updated.textContent = result.updated ? `Last analyzed ${new Date(result.updated.replace(" ", "T")).toLocaleString(undefined, {dateStyle: "medium", timeStyle: "short"})}` : "No analysis yet";
    ui.run.disabled = !result.r_available;
    if (!result.r_available) {
      ui.error.textContent = "R was not found on this computer, so the analysis can't run from here.";
      ui.error.hidden = false;
    }
    fillSessions();
    renderOverview();
    render();
  }

  async function call(url, options = {}) {
    const response = await fetch(url, { cache: "no-store", ...options });
    if (response.status === 401) location.replace("/login");
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `Request failed (${response.status}).`);
    return payload;
  }

  async function load() {
    const id = ++requestId;
    try {
      const result = await call("/api/stats");
      if (id === requestId) showResults(result);
    } catch (error) {
      if (id !== requestId) return;
      ui.run.disabled = false;
      ui.run.textContent = "Run analysis";
      ui.grid.hidden = false;
      ui.progress.hidden = true;
      ui.updated.textContent = "Results unavailable";
      ui.error.textContent = error.message;
      ui.error.hidden = false;
    }
  }

  async function runAnalysis() {
    const id = ++requestId;
    const driver = ui.driver.value;
    ui.driver.disabled = true;
    ui.session.disabled = true;
    ui.grid.hidden = true;
    ui.progress.hidden = false;
    ui.filters.hidden = true;
    ui.stale.hidden = true;
    ui.overview.hidden = true;
    ui.report.hidden = true;
    hideTip();
    ui.run.disabled = true;
    ui.run.textContent = "Running R...";
    ui.error.hidden = true;
    try {
      const query = driver ? `?driver=${encodeURIComponent(driver)}` : "";
      const result = await call("/api/stats/run" + query, { method: "POST" });
      if (id !== requestId) return false;
      showResults(result, driver);
      return true;
    } catch (error) {
      if (id !== requestId) return false;
      if (allResults) showResults(allResults);
      else await load();
      ui.error.textContent = error.message;
      ui.error.hidden = false;
      return false;
    }
  }

  function setBanner(text) {
    ui.bannerText.textContent = text;
    ui.banner.hidden = !text;
  }

  function focusSession(sessionId) {
    if (ui.driver.value && allResults) {
      ++requestId;
      showResults(allResults);
    }
    const known = [...ui.session.options].some((option) => option.value === sessionId);
    ui.session.value = known ? sessionId : "";
    if (allResults) renderOverview();
    render();
    return known;
  }

  // A drive was just stopped and saved: go to the results and show that session.
  document.addEventListener("session-saved", async (event) => {
    const { sessionId } = event.detail;
    location.hash = "#/stats";
    ui.driver.value = "";
    showChartGroup("all");
    setBanner(`Session ${sessionId} is saved. Calculating its statistics...`);
    const ok = await runAnalysis();
    if (!ok) {
      setBanner(`Session ${sessionId} is saved, but the statistics could not be calculated.`);
    } else if (focusSession(sessionId)) {
      setBanner(`Session ${sessionId} is saved. Charts marked "showing ${sessionId} only" are about this drive.`);
    } else {
      // Test drives are left out of the driving stats; they feed Detection accuracy.
      setBanner(`Test session ${sessionId} is saved. Its results are in the Detection accuracy card below.`);
    }
  });

  // "See statistics" on the Sessions page.
  document.addEventListener("show-session-stats", (event) => {
    const { sessionId } = event.detail;
    location.hash = "#/stats";
    setBanner(focusSession(sessionId) ? `Showing session ${sessionId}.` : `Run the analysis to include session ${sessionId}.`);
  });

  document.addEventListener("sessions-deleted", () => {
    setBanner("");
    ui.session.value = "";
    load();
  });
  ui.showAll.addEventListener("click", () => {
    ui.session.value = "";
    setBanner("");
    renderOverview();
    render();
  });
  ui.run.addEventListener("click", runAnalysis);
  ui.driver.addEventListener("change", () => {
    setBanner("");
    ui.error.hidden = true;
    ui.session.value = "";
    if (ui.driver.value) runAnalysis();
    else showResults(allResults);
  });
  ui.session.addEventListener("change", () => {
    setBanner("");
    renderOverview();
    render();
  });
  ui.grid.addEventListener("scroll", hideTip, true);
  load();
})();
