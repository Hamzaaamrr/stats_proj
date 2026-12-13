function createEmployee({request, formatDuration, openLive, openSaved, filterChanged, refresh}) {
  const $ = id => document.getElementById(id);
  const node = (tag, text, cls) => {
    const el = document.createElement(tag);
    if (text != null) el.textContent = text;
    if (cls) el.className = cls;
    return el;
  };
  const behaviors = ["Normal", "Drowsy", "Using Phone", "Distracted", "Eating", "Drinking"];
  const total = counts => Object.values(counts).reduce((n, value) => n + value, 0);
  const share = (counts, key) => total(counts) ? +(100 * (counts[key] || 0) / total(counts)).toFixed(1) + "%" : "—";
  const clock = value => Math.floor(value / 60) + ":" + String(Math.floor(value % 60)).padStart(2, "0");
  let sessions = [], saved = [], live = [], names = new Map();
  let activityKey = "", reportKey = "";
  const began = new Map(), dismissed = new Set(), prolonged = new Map();
  const LONG_EVENT_SECONDS = 20;
  const driver = row => row.name || displayDriverName(row.Driver_ID);
  const name = d => names.get(d.driver) || displayDriverName(d.driver);
  const isHigh = d => !d.test && d.samples >= d.required && d.safety?.band === "High";
  const score = d => d.test ? "Test drive" : d.safety ?
    d.safety.score + "/100" + (d.samples < d.required ? " · provisional" : "") : "Waiting for samples";

  function filtered() {
    const query = $("historySearch").value.trim().toLowerCase();
    const date = $("filterDate").value, review = $("filterReview").value;
    const band = $("filterScore").value;
    return sessions.filter(s =>
      (s.Session_ID + " " + driver(s)).toLowerCase().includes(query) &&
      (!date || s.Start_Time.startsWith(date)) &&
      (!band || band === (s.safety?.band || "Unscored")) &&
      (!review || (review === "Flagged" ? s.safety?.band === "High" : review === (s.reviewed ? "Reviewed" : "Pending"))));
  }
  function reset(review = "") {
    for (const input of document.querySelectorAll("#staffFilters input,#staffFilters select,#historySearch")) input.value = "";
    $("filterReview").value = review;
    filterChanged();
  }
  $("staffFilters").oninput = filterChanged;
  $("resetFilters").onclick = () => reset();
  $("staffRefresh").onclick = refresh;
  for (const tile of document.querySelectorAll("[data-total]")) {
    tile.onclick = () => {
      const key = tile.dataset.total;
      if (key === "active") return openLive();
      reset(({pending:"Pending", flagged:"Flagged"})[key]);
      location.hash = "#/sessions";
    };
  }
  function totals() {
    const values = {active:live.length, completed:sessions.length, pending:sessions.filter(s => !s.reviewed).length,
      flagged:sessions.filter(s => s.safety?.band === "High").length,
      incidents:sessions.reduce((n,s) => n + Number(s.Risky_Events || 0), 0)};
    for (const tile of document.querySelectorAll("[data-total]")) tile.lastElementChild.textContent = values[tile.dataset.total];
  }
  async function load() {
    const data = await request("/api/employee/sessions");
    names = new Map(Object.entries(data.names));
    sessions = data.sessions;
    saved = [];
    const completedIds = new Set(sessions.map(s => s.Session_ID));
    for (const [key, event] of prolonged) if (completedIds.has(event.id)) prolonged.delete(key);
    for (const e of data.incidents) {
      const start = Date.parse(e.time.replace(" ", "T"));
      prolonged.set(e.id + ":" + e.name + ":" + start, {
        id:e.id, driver:e.driver, text:e.name + " lasted over 20 seconds",
        time:start + LONG_EVENT_SECONDS * 1000
      });
    }
    for (const s of sessions) {
      const start = Date.parse(s.Start_Time.replace(" ", "T"));
      const end = s.End_Time ? Date.parse(s.End_Time.replace(" ", "T")) : start + Number(s.Duration_s) * 1000;
      for (const [text,time] of [["Session started",start],["Session ended",end]]) {
        if (Number.isFinite(time)) saved.push({id:s.Session_ID, driver:s.Driver_ID, text, time});
      }
    }
    totals();
    activityKey = "";
    activity();
    const drivers = [...new Set(sessions.map(s => s.Driver_ID))];
    const previous = $("compareDriver").value;
    $("compareDriver").replaceChildren(...drivers.map(id => new Option(driver(sessions.find(s=>s.Driver_ID===id)),id)));
    $("compareDriver").value = drivers.includes(previous) ? previous :
      drivers.find(id => sessions.filter(s => s.Driver_ID === id).length > 1) || drivers[0] || "";
    choosePair();
  }
  function activity() {
    const events = [];
    for (const d of live) {
      const id = d.session_id;
      const start = d.started || began.get(id);
      if (!start) continue;
      events.push({id, driver:d.driver, text:"Session started", time:start});
      const incidents = [...(d.recent || [])];
      if (d.incident != null && behaviors.includes(d.behavior) && d.behavior !== "Normal") {
        incidents.push({name:d.behavior, start:d.incident, length:d.elapsed-d.incident});
      }
      for (const e of incidents) {
        if (e.length <= LONG_EVENT_SECONDS) continue;
        const timestamp = Math.floor(start + e.start * 1000);
        prolonged.set(id + ":" + e.name + ":" + timestamp, {
          id, driver:d.driver, text:e.name + " lasted over 20 seconds",
          time:timestamp + LONG_EVENT_SECONDS * 1000
        });
      }
    }
    // Retain crossed thresholds after an incident finishes. One entry per event.
    const savedIds = new Set(sessions.map(s => s.Session_ID));
    const liveIds = new Set(live.map(d => d.session_id));
    for (const [key, event] of prolonged) {
      if (!savedIds.has(event.id) && !liveIds.has(event.id)) prolonged.delete(key);
    }
    while (prolonged.size > 100) prolonged.delete(prolonged.keys().next().value);
    const rows = [...events, ...saved, ...prolonged.values()]
      .sort((a,b)=>b.time-a.time)
      .filter((event,index,all)=>all.findIndex(other=>
        other.id===event.id && other.text===event.text && other.time===event.time)===index)
      .slice(0,25);
    const key = JSON.stringify(rows);
    if (activityKey === key) return;
    activityKey = key;
    const list = $("staffActivity");
    list.replaceChildren();
    for (const e of rows) {
      const active = liveIds.has(e.id);
      const who = names.get(e.driver) || displayDriverName(e.driver);
      const button = node("button",null,"activity-item");
      button.append(node("strong",e.text), node("time",new Date(e.time).toLocaleString([], {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit"})),
        node("span",who + " · " + e.id));
      button.onclick = () => active ? openLive(e.id) : openSaved(e.id);
      list.append(button);
    }
    if (!rows.length) list.append(node("p","Session starts, endings and behaviors lasting over 20 seconds will appear here.","staff-empty"));
  }

  function update(data) {
    live = data.live_sessions || [];
    const ids = new Set(live.map(d=>d.session_id));
    for (const id of began.keys()) if (!ids.has(id)) began.delete(id);
    for (const box of document.querySelectorAll("#staffDrivers > *,#riskAlerts > *")) {
      if (!ids.has(box.dataset.sid)) box.remove();
    }
    $("noDrivers").hidden = !!live.length;
    for (const d of live) {
      const id = d.session_id;
      if (!began.has(id)) began.set(id, Date.now() - d.elapsed * 1000);
      let card = Array.from($("staffDrivers").children).find(el=>el.dataset.sid===id);
      if (!card) {
        card = node("button",null,"staff-driver");
        card.dataset.sid = id;
        card.append(node("strong"),node("b"),node("span"),node("span"),node("small"));
        card.onclick = () => openLive(id);
        $("staffDrivers").append(card);
      }
      const source = d.camera == null ? "Video" : "Camera " + d.camera;
      const status = d.face == null ? "Connecting" : d.face ? "Face visible" : "Face missing";
      const values = [name(d) + " · " + id, d.behavior, "Safety · " + score(d),clock(d.elapsed),source + " · " + status + "   →"];
      values.forEach((v,i)=>{ if (card.children[i].textContent !== v) card.children[i].textContent=v; });
      card.children[2].replaceChildren("Safety · ", scoreNumber(d.safety?.score, "safety", score(d)));
      card.dataset.high = isHigh(d);
      let alert = Array.from($("riskAlerts").children).find(el=>el.dataset.sid===id);
      if (!isHigh(d)) {
        dismissed.delete(id);
        alert?.remove();
      } else if (!alert && !dismissed.has(id)) {
        alert = node("div",null,"risk-alert");
        alert.dataset.sid = id;
        const jump = node("button","Open live monitoring","button button-quiet");
        jump.onclick = () => openLive(id);
        const close = node("button","Dismiss","text-link");
        close.onclick = () => { dismissed.add(id); alert.remove(); };
        const message = node("strong","High risk · " + name(d) + " · " + id + " entered the high-risk band at ");
        message.append(scoreNumber(d.safety.score, "safety", d.safety.score + "/100"), " safety");
        alert.append(message, jump, close);
        $("riskAlerts").append(alert);
      }
    }
    document.querySelector('[data-total="active"] strong').textContent = live.length;
    activity();
    const d = live.find(item=>item.session_id===data.session_id);
    $("liveReport").hidden = !d;
    if (!d || location.hash !== "#/live") return;
    const m = data.metrics || {}, counts = m.counts || {};
    const key = JSON.stringify([d.session_id,d.samples,m.risky,d.incident,Math.floor(d.elapsed),d.behavior]);
    if (reportKey === key) return;
    reportKey = key;
    $("liveTotals").replaceChildren(clock(d.elapsed) + " · " + (m.risky || 0) + " incidents · Safety ",
      scoreNumber(d.safety?.score, "safety", score(d)));
    $("liveDistribution").replaceChildren(...behaviors.map(b=>{
      const row = node("div",null,"live-share");
      row.dataset.behavior = b;
      const progress = node("progress");
      progress.max = total(counts) || 1;
      progress.value = counts[b] || 0;
      row.append(node("span",b),progress,node("b",share(counts,b)));
      return row;
    }));
    const incidents = [...(m.incidents || [])];
    if (d.incident != null) incidents.unshift({name:d.behavior,start:d.incident,length:d.elapsed-d.incident,confidence:Math.round(100*m.confidence),active:true});
    $("incidentLog").replaceChildren(...incidents.map(e=>node("div",
      clock(e.start) + " · " + e.name + " · " + e.length.toFixed(1) + "s · " + e.confidence + "%" + (e.active ? " · In progress" : ""),"log-item")));
    if (!incidents.length) $("incidentLog").append(node("p","No incidents detected.","staff-empty"));
  }

  function evidence(result) {
    const s = result.session;
    const container = $("staffEvidence");
    // Autoescaped Flask partial shared with the driver's timeline.
    container.innerHTML = result.evidence;
    $("evidenceHeading").textContent = s.has_video ? "Video evidence" : "Incident times · No recording saved";
    document.dispatchEvent(new CustomEvent("evidence-ready",{detail:container.querySelector(".review-layout")}));
    const toggle = $("reviewToggle");
    let reviewed = !!sessions.find(item=>item.Session_ID===s.Session_ID)?.reviewed;
    const label = () => toggle.textContent = reviewed ? "Return to pending" : "Mark reviewed";
    label();
    toggle.onclick = async () => {
      toggle.disabled = true;
      try {
        await request("/api/employee/review/" + encodeURIComponent(s.Session_ID),{
          method:"POST", headers:{"Content-Type":"application/json"},
          body:JSON.stringify({reviewed:!reviewed,start:s.Start_Time})
        });
        reviewed = !reviewed;
        label();
        await refresh();
      } catch (err) {
        $("historyError").textContent = err.message;
        $("historyError").hidden = false;
      } finally { toggle.disabled = false; }
    };
  }

  function choosePair() {
    const list = sessions.filter(s=>s.Driver_ID===$("compareDriver").value).reverse();
    const options = () => list.map(s=>new Option(s.Session_ID + " · " + s.Start_Time.slice(0,16) + (s.Test_Mode==="1" ? " · Test" : ""),s.Session_ID));
    for (const [i,id] of ["compareA","compareB"].entries()) {
      const select = $(id), old = select.value;
      select.replaceChildren(...options());
      select.value = list.some(s=>s.Session_ID===old) ? old : list[list.length - 2 + i]?.Session_ID || "";
      select.disabled = list.length < 2;
    }
    compare();
  }
  function compare() {
    const result = $("compareResult");
    const a = sessions.find(s=>s.Session_ID===$("compareA").value);
    const b = sessions.find(s=>s.Session_ID===$("compareB").value);
    if (!a || !b || a===b || a.Driver_ID!==b.Driver_ID) {
      result.replaceChildren(node("p",a===b && a ? "Select two different sessions." : "This driver needs two saved sessions to compare.","staff-empty"));
      return;
    }
    const table = node("table",null,"data-table");
    const header = table.createTHead().insertRow();
    for (const text of ["Measure",a.Session_ID,b.Session_ID,"Change"]) header.append(node("th",text));
    const body = table.createTBody();
    const measures = [
      ["Safety score",s=>s.safety?.score],
      ["Duration",s=>Math.round(+s.Duration_s),formatDuration,"s"],
      ["Risky events",s=>+s.Risky_Events],
      ["Events per minute",s=>+s.Duration_s ? 60*s.Risky_Events/s.Duration_s : null],
      ["Samples",s=>total(s.counts)],
      ...behaviors.map(key=>[key,s=>total(s.counts) ? 100*(s.counts[key]||0)/total(s.counts) : null,v=>v+"%"," pp"])
    ];
    for (const [title,get,fmt=String,unit=""] of measures) {
      const row = body.insertRow();
      row.append(node("td",title));
      const values = [a,b].map(get);
      for (const v of values) {
        const cell = node("td");
        cell.append(title === "Safety score" ? scoreNumber(v) : v==null ? "—" : fmt(+v.toFixed(1)));
        row.append(cell);
      }
      const delta = +(values[1]-values[0]).toFixed(1);
      row.append(node("td",values.some(v=>v==null) ? "—" : (delta>0?"+":"")+delta+unit));
    }
    const links = node("div",null,"table-foot");
    for (const s of [a,b]) {
      const button = node("button","Review "+s.Session_ID,"text-link");
      button.onclick = () => openSaved(s.Session_ID);
      links.append(button);
    }
    result.replaceChildren(table,links,node("p","Change is second minus first. pp = percentage points. Tests and drives under 60 samples are unscored.","staff-note"));
  }
  $("compareDriver").onchange = choosePair;
  $("compareA").onchange = $("compareB").onchange = compare;
  return {load,update,filtered,evidence,driver};
}
