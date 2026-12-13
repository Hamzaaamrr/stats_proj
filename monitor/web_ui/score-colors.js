// One mapping for both score scales, including numbers rendered after page load.
(() => {
  const selector = "[data-safety-score],[data-risk-score]";
  function paint(node) {
    const safety = node.hasAttribute("data-safety-score");
    const raw = node.getAttribute(safety ? "data-safety-score" : "data-risk-score");
    const value = raw === "" || raw == null ? NaN : Number(raw);
    node.classList.add("risk-number");
    if (!Number.isFinite(value) || value < 0 || value > 100) {
      delete node.dataset.riskBand;
      return;
    }
    const risk = safety ? Math.round((100 - value) * 10) / 10 : value;
    node.dataset.riskBand = risk < 10 ? "Low" : risk < 25 ? "Medium" : "High";
    node.title = node.dataset.riskBand + " risk";
  }
  window.scoreNumber = (value, kind = "safety", text = value) => {
    const node = document.createElement("span");
    node.textContent = text == null ? "—" : text;
    node.setAttribute(kind === "risk" ? "data-risk-score" : "data-safety-score", value ?? "");
    paint(node);
    return node;
  };
  function inspect(node) {
    if (node.nodeType !== 1) return;
    if (node.matches(selector)) paint(node);
    node.querySelectorAll(selector).forEach(paint);
  }
  inspect(document.body);
  new MutationObserver(changes => {
    for (const change of changes) {
      if (change.type === "attributes") paint(change.target);
      else change.addedNodes.forEach(inspect);
    }
  }).observe(document.body, {subtree:true,childList:true,attributes:true,
    attributeFilter:["data-safety-score","data-risk-score"]});
})();
