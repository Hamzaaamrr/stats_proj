(() => {
  const id = name => document.getElementById(name);
  const report = JSON.parse(id("adminOverview").dataset.report);
  const {people, behaviors} = report;
  const colors = ["#8b93a7", "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac"];
  const sum = counts => Object.values(counts).reduce((a,b) => a + b, 0);
  const percent = (n, total) => total ? (100 * n / total).toFixed(1) + "%" : "—";
  const score = item => scoreNumber(item.safety?.score, "safety", item.safety ? item.safety.score + "/100" : "—");
  const time = seconds => {
    const n = Math.round(seconds);
    return Math.floor(n / 60) + "m " + String(n % 60).padStart(2,"0") + "s";
  };
  function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function route() {
    const pages = document.querySelectorAll("[data-admin-page]");
    const requested = location.hash.slice(1);
    const key = Array.from(pages).some(page => page.dataset.adminPage === requested) ? requested : "overview";
    for (const page of pages) page.hidden = page.dataset.adminPage !== key;
    for (const link of document.querySelectorAll("[data-admin-nav]")) {
      if (link.hash === "#" + key) link.setAttribute("aria-current","page");
      else link.removeAttribute("aria-current");
    }
    const title = document.querySelector("[data-admin-page]:not([hidden]) h1");
    id("dashboardTitle").textContent = ({overview:"Overview",participants:"Participants",compare:"Compare",accounts:"Accounts",exports:"Exports"})[key];
    document.title = title.textContent + " | Driver Monitor";
    if (id("participantDialog").open) id("participantDialog").close();
    window.scrollTo(0,0);
  }
  window.addEventListener("hashchange", route);
  id("refreshAdmin").onclick = () => location.reload();
  route();

  function renderTable(container, headers, rows, empty) {
    if (!rows.length) {
      container.replaceChildren(element("p", empty, "admin-empty"));
      return;
    }
    const table = element("table", null, "data-table");
    const head = table.createTHead().insertRow();
    for (const value of headers) {
      const th = element("th");
      th.scope = "col";
      th.append(value);
      head.append(th);
    }
    const body = table.createTBody();
    for (const values of rows) {
      const tr = body.insertRow();
      for (const value of values) tr.insertCell().append(value);
    }
    container.replaceChildren(table);
  }
  function profileLink(person) {
    const link = element("button", person.name, "text-link");
    link.type = "button";
    link.dataset.profile = person.driver;
    return link;
  }
  function sessionTable(container, entries, showName) {
    const headers = ["Session", "Date", "Duration", "Risky events", "Safety"];
    if (showName) headers.splice(1, 0, "Participant");
    renderTable(container, headers, entries.map(({session, person}) => {
      const row = [session.id, session.date, time(session.seconds), session.risky,
        session.test ? element("span","Test drive","test-tag") : score(session)];
      if (showName) row.splice(1, 0, profileLink(person));
      return row;
    }), "No saved sessions yet.");
  }
  const recent = people.flatMap(person => person.sessions.map(session => ({session,person})));
  recent.sort((a,b) => b.session.date.localeCompare(a.session.date) ||
    b.session.id.localeCompare(a.session.id, undefined, {numeric:true}));
  sessionTable(id("recentSessions"), recent.slice(0,5), true);

  function drawDistribution(measure) {
    const counts = report[measure];
    const behaviors = report.behaviors.filter(name => name !== "Normal");
    const total = behaviors.reduce((n, name) => n + (counts[name] || 0), 0);
    const timed = measure === "samples";
    const ring = id("behaviorRing");
    const legend = id("behaviorLegend");
    ring.replaceChildren();
    legend.replaceChildren();
    id("distributionNote").textContent = timed ? "Share of risky sampled time across regular drives. Normal driving is excluded." :
      "Share of risky events across regular drives. Normal driving is excluded.";
    const buttons = [];
    const arcs = [];
    function highlight(index) {
      const value = counts[behaviors[index]] || 0;
      const selected = index >= 0;
      id("donutValue").textContent = selected ? percent(value,total) : total.toLocaleString();
      id("donutLabel").textContent = selected ? behaviors[index] : timed ? "risky seconds" : "risky events";
      id("behaviorDetail").textContent = !total ? "No risky behaviors recorded for regular drives." :
        selected ? behaviors[index] + " · " + (timed ? time(value) : value + " events") :
        "Select a behavior to see its " + (timed ? "duration." : "event count.");
      buttons.forEach((button,i) => {
        button.setAttribute("aria-pressed", String(index === i));
        arcs[i].setAttribute("opacity", !selected || index === i ? 1 : 0.24);
      });
    }
    let offset = 0;
    let active = -1;
    behaviors.forEach((name,i) => {
      const n = counts[name] || 0;
      const fraction = total ? 100 * n / total : 0;
      const arc = document.createElementNS(ring.namespaceURI, "circle");
      const attrs = {cx:60,cy:60,r:49,fill:"none",stroke:colors[report.behaviors.indexOf(name)],"stroke-width":18,pathLength:100,
        "stroke-dasharray":fraction + " 100","stroke-dashoffset":-offset,transform:"rotate(-90 60 60)"};
      for (const [key,value] of Object.entries(attrs)) arc.setAttribute(key,value);
      offset += fraction;
      arcs.push(arc);
      ring.append(arc);
      const button = element("button");
      button.type = "button";
      button.dataset.color = report.behaviors.indexOf(name);
      button.append(element("i"), element("span", name), element("strong", percent(n,total)));
      button.onclick = () => { active = active === i ? -1 : i; highlight(active); };
      button.disabled = !total;
      buttons.push(button);
      legend.append(button);
      arc.onclick = () => button.click();
      for (const target of [button,arc]) {
        target.onmouseenter = () => highlight(i);
        target.onmouseleave = () => highlight(active);
      }
    });
    highlight(-1);
  }
  const modes = document.querySelectorAll("[data-measure]");
  for (const mode of modes) mode.onclick = () => {
    for (const button of modes) button.setAttribute("aria-pressed",String(mode === button));
    drawDistribution(mode.dataset.measure);
  };
  drawDistribution("samples");

  function directory() {
    const q = id("participantSearch").value.trim().toLowerCase();
    const matches = people.filter(p => [p.name, p.driver, p.account?.email].join(" ").toLowerCase().includes(q));
    renderTable(id("directory"), ["Participant","Driver ID","Account","Sessions","Driving time","Safety"],
      matches.map(p => [profileLink(p),p.driver,p.account?.email || "Not linked",p.sessions.length,p.time,score(p)]),
      q ? "No matching participants." : "No participants yet.");
  }
  id("participantSearch").oninput = directory;
  directory();

  function bar(name, counts, i) {
    const value = counts[name] || 0;
    const cell = element("div",null,"share-bar");
    const progress = element("progress");
    progress.max = sum(counts) || 1;
    progress.value = value;
    progress.dataset.color = i;
    progress.setAttribute("aria-label",name);
    cell.append(progress,percent(value,sum(counts)));
    return cell;
  }
  const profile = id("participantDialog");
  id("closeParticipant").onclick = () => profile.close();
  document.addEventListener("click", event => {
    const link = event.target.closest("[data-profile]");
    if (!link) return;
    const person = people.find(p => p.driver === link.dataset.profile);
    if (!person) return;
    const account = person.account;
    id("participantTitle").textContent = person.name;
    id("profileIdentity").textContent = "Driver " + person.driver + " · " + (account ?
      [account.email,account.role,account.enabled ? "Enabled" : "Disabled"].join(" · ") : "No linked account");
    const metrics = id("profileStats");
    metrics.replaceChildren();
    for (const [name,value] of [["Regular drives",person.drives],["Driving time",person.time],
      ["Risky events",person.risky],["Safety",score(person)]]) {
      const item = element("div");
      const result = element("dd");
      result.append(value);
      item.append(element("dt", name), result);
      metrics.append(item);
    }
    id("profileBreakdown").replaceChildren(...behaviors.map((name,i) => {
      const line = element("div");
      line.append(name,bar(name,person.counts,i));
      return line;
    }));
    sessionTable(id("profileSessions"),person.sessions.map(session => ({session})),false);
    profile.showModal();
    profile.scrollTop = 0;
  });

  function comparison() {
    const drivers = Array.from(document.querySelectorAll("#compareChoices input:checked"), input => people[input.value]);
    id("selectionCount").textContent = drivers.length + " selected";
    const data = [["Driver ID",p => p.driver],["Regular drives",p => p.drives],
      ["Driving time",p => p.time],["Risky events",p => p.risky],["Scored drives",p => p.scored],
      ["Safety score",score], ...behaviors.map((name,i) => [name,p => bar(name,p.counts,i)])];
    renderTable(id("comparison"), ["Metric", ...drivers.map(profileLink)],
      drivers.length < 2 ? [] : data.map(([label,get]) => [label,...drivers.map(get)]),
      people.length < 2 ? "Add a second participant to compare drives." : "Select at least two participants above.");
  }
  id("compareChoices").onchange = comparison;
  id("clearSelection").onclick = () => {
    document.querySelectorAll("#compareChoices input").forEach(box => box.checked = false);
    comparison();
  };
  comparison();

  function filterAccounts() {
    const query = id("accountSearch").value.trim().toLowerCase();
    const role = id("roleFilter").value;
    const status = id("statusFilter").value;
    let count = 0;
    for (const row of document.querySelectorAll(".account-row")) {
      const data = row.dataset;
      row.hidden = !data.search.toLowerCase().includes(query) || (role && role !== data.userRole) ||
        (status && status !== data.enabled);
      if (!row.hidden) count++;
    }
    id("accountCount").textContent = "Accounts (" + count + ")";
    id("accountEmpty").hidden = count !== 0;
  }
  for (const key of ["accountSearch","roleFilter","statusFilter"]) id(key).oninput = filterAccounts;
  id("clearFilters").onclick = () => {
    for (const key of ["accountSearch","roleFilter","statusFilter"]) id(key).value = "";
    filterAccounts();
  };
})();
