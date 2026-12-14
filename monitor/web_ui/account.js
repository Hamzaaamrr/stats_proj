(() => {
  const root = document.documentElement;
  root.dataset.theme = localStorage.getItem("theme") ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");

  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });

  document.addEventListener("DOMContentLoaded", () => {
    const theme = document.querySelector("#theme");
    let themeTimer;
    function updateTheme() {
      const dark = root.dataset.theme === "dark";
      theme.setAttribute("aria-checked", String(dark));
      theme.title = dark ? "Switch to light mode" : "Switch to dark mode";
    }
    updateTheme();
    theme.onclick = () => {
      clearTimeout(themeTimer);
      root.classList.add("theme-changing");
      root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
      localStorage.setItem("theme", root.dataset.theme);
      updateTheme();
      themeTimer = setTimeout(() => root.classList.remove("theme-changing"), 360);
    };
    window.addEventListener("storage", event => {
      if (event.key !== "theme" || !["light","dark"].includes(event.newValue)) return;
      root.dataset.theme = event.newValue;
      updateTheme();
    });

    async function post(url, data, button, error) {
      const originalLabel = button.textContent;
      const authAction = ["/api/login", "/api/register", "/api/setup"].includes(url);
      button.disabled = true;
      if (authAction) {
        button.textContent = url === "/api/login" ? "Signing in…" : "Creating account…";
        button.setAttribute("aria-busy", "true");
      }
      if (error) error.hidden = true;
      try {
        const response = await fetch(url, {
          method: "POST", headers: {"Content-Type": "application/json"},
          body: JSON.stringify(data)
        });
        if (response.status === 401 && url !== "/api/login") return location.replace("/login");
        const result = await response.json();
        if (!response.ok) throw new Error(result.error || "Please try again.");
        if (url.startsWith("/api/accounts") && location.hash === "#accounts") {
          location.reload();
        } else {
          location.replace(result.next);
        }
      } catch (err) {
        if (!error) window.alert(err.message);
        else {
          error.textContent = err.message;
          error.hidden = false;
        }
        button.disabled = false;
        if (authAction) {
          button.textContent = originalLabel;
          button.removeAttribute("aria-busy");
        }
      }
    }

    for (const button of document.querySelectorAll("[data-action]")) {
      button.onclick = () => post(button.dataset.action, {}, button);
    }
    const dialog = document.querySelector("#roleDialog");
    if (dialog) {
      const editor = dialog.querySelector("form");
      const select = editor.elements.role;
      const save = editor.querySelector(".button-primary");
      const error = editor.querySelector(".form-error");
      let account;
      select.onchange = () => {
        save.disabled = select.value === account.role;
        error.hidden = true;
        const access = {
          admin: "Admins manage all accounts and can delete sessions and recordings.",
          employee: "Employees can monitor drivers and review all session reports.",
          user: account.driver ? "Personal drives stay linked to " + account.driver + "."
                               : "This account will receive a new personal driver ID."
        };
        dialog.querySelector("#roleHint").textContent = access[select.value] +
          (save.disabled ? "" : " Saving signs this account out.");
      };
      for (const button of document.querySelectorAll("[data-edit-role]")) {
        button.onclick = () => {
          account = button.dataset;
          dialog.querySelector("#roleEmail").textContent = account.email;
          select.value = account.role;
          select.onchange();
          dialog.showModal();
          select.focus();
        };
      }
      editor.querySelector(".button-quiet").onclick = () => dialog.close();
      editor.onsubmit = event => {
        event.preventDefault();
        if (!save.disabled) post("/api/accounts/" + account.editRole + "/role",
          {role: select.value}, save, error);
      };
    }
    const form = document.querySelector(".credentials form");
    if (!form) return;
    const { username, password, role, driver } = form.elements;
    if (username) {
      username.oninput = () => {
        username.setCustomValidity(username.value && !/\p{L}/u.test(username.value)
          ? "Enter a name containing at least one letter." : "");
      };
      const hint = document.querySelector("#passwordHint");
      password.oninput = () => {
        const remaining = 12 - password.value.length;
        hint.textContent = !password.value ? "Use 12 to 128 characters."
          : remaining > 0 ? `Add ${remaining} more character${remaining === 1 ? "" : "s"}.`
          : "Password length met.";
        hint.classList.toggle("length-met", remaining <= 0);
      };
    }
    const reveal = document.querySelector("#reveal");
    reveal.onclick = () => {
      const visible = password.type === "password";
      password.type = visible ? "text" : "password";
      const label = visible ? "Hide password" : "Show password";
      reveal.setAttribute("aria-pressed", String(visible));
      reveal.setAttribute("aria-label", label);
      reveal.title = label;
    };
    if (role) {
      role.onchange = () => {
        driver.disabled = role.value !== "user";
        document.querySelector("#driverField").hidden = driver.disabled;
      };
      role.onchange();
    }
    form.onsubmit = event => {
      event.preventDefault();
      post(form.action.slice(location.origin.length), Object.fromEntries(new FormData(form)),
           form.querySelector(".button-primary"), form.querySelector(".form-error"));
    };
  });
})();
