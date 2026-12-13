// Shared shell behavior. Role-specific actions stay in their existing controllers.
(() => {
  const main = document.getElementById("content");
  document.querySelector(".skip-link")?.addEventListener("click", event => {
    event.preventDefault();
    main.focus();
  });
  function revealNavigation() {
    const current = document.querySelector(".nav-link[aria-current=page]");
    if (!current) return;
    const nav = current.parentElement;
    const item = current.getBoundingClientRect(), bounds = nav.getBoundingClientRect();
    if (item.right > bounds.right) nav.scrollLeft += item.right - bounds.right;
    if (item.left < bounds.left) nav.scrollLeft -= bounds.left - item.left;
  }
  window.addEventListener("hashchange", () => requestAnimationFrame(revealNavigation));
  requestAnimationFrame(revealNavigation);
  if (document.body.dataset.role !== "user") return;
  const titles = {overview:"Overview", monitoring:"Monitoring", sessions:"My sessions"};
  function route() {
    const key = location.hash.slice(1);
    const page = key.startsWith("drive-") ? "sessions" : titles[key] ? key :
      document.querySelector("#driveToggle").dataset.running === "yes" ? "monitoring" : "overview";
    for (const section of document.querySelectorAll("[data-driver-page]")) {
      section.hidden = section.dataset.driverPage !== page;
    }
    for (const link of document.querySelectorAll(".nav-link")) {
      if (link.hash === "#" + page) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    document.getElementById("dashboardTitle").textContent = titles[page];
    document.title = titles[page] + " | Driver Monitor";
    if (page !== "sessions") {
      for (const video of document.querySelectorAll(".drive-list video")) video.pause();
    }
    if (key.startsWith("drive-")) {
      requestAnimationFrame(() => document.getElementById(key)?.scrollIntoView({block:"start"}));
    } else window.scrollTo(0, 0);
  }
  window.addEventListener("hashchange", route);
  route();
})();
