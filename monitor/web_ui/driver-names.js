// Labels may change. Option values and record keys always retain the driver ID.
(() => {
  const names = JSON.parse(document.body.dataset.driverNames || "{}");
  window.displayDriverName = driver => Object.hasOwn(names, driver) ? names[driver] : driver;
})();
