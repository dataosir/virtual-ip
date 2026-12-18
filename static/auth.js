(function () {
  let overlay = null;
  let statusPromise = null;

  async function check() {
    const res = await fetch("/api/auth/status");
    if (!res.ok) return { auth_required: false, authenticated: true };
    const data = await res.json();
    if (data.auth_required && !data.authenticated) {
      showOverlay();
    } else {
      hideOverlay();
    }
    return data;
  }

  function hideOverlay() {
    if (overlay) overlay.remove();
    overlay = null;
  }

  function showOverlay() {
    if (overlay) return;
    overlay = document.createElement("div");
    overlay.id = "vipAuthOverlay";
    overlay.setAttribute("role", "dialog");
    overlay.setAttribute("aria-modal", "true");
    overlay.style.cssText =
      "position:fixed;inset:0;z-index:9999;display:flex;align-items:center;justify-content:center;" +
      "padding:24px;background:rgba(248,246,242,.92);backdrop-filter:blur(18px);" +
      "font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif;color:#1d1d1f;";

    const card = document.createElement("form");
    card.style.cssText =
      "width:min(360px,100%);background:#fff;border:1px solid rgba(0,0,0,.08);border-radius:20px;" +
      "padding:28px;box-shadow:0 24px 70px rgba(0,0,0,.14);display:grid;gap:14px;";

    const title = document.createElement("h2");
    title.textContent = "输入访问令牌";
    title.style.cssText = "margin:0;font-size:20px;font-weight:650;letter-spacing:-.02em;";

    const hint = document.createElement("p");
    hint.textContent = "当前服务已启用访问鉴权，请输入管理员提供的 API_AUTH_TOKEN。";
    hint.style.cssText = "margin:0;font-size:13px;line-height:1.6;color:#6e6e73;";

    const input = document.createElement("input");
    input.type = "password";
    input.name = "token";
    input.autocomplete = "current-password";
    input.placeholder = "访问令牌";
    input.required = true;
    input.style.cssText =
      "width:100%;box-sizing:border-box;padding:11px 13px;border:1px solid rgba(0,0,0,.15);" +
      "border-radius:11px;font-size:15px;outline:none;";

    const err = document.createElement("p");
    err.style.cssText = "margin:0;font-size:12px;color:#c62828;min-height:16px;";

    const btn = document.createElement("button");
    btn.type = "submit";
    btn.textContent = "登录";
    btn.style.cssText =
      "padding:11px 14px;border:0;border-radius:11px;background:#1d1d1f;color:#fff;" +
      "font-size:15px;font-weight:600;cursor:pointer;";

    card.append(title, hint, input, err, btn);
    overlay.appendChild(card);
    document.body.appendChild(overlay);
    setTimeout(() => input.focus(), 30);

    card.addEventListener("submit", async (event) => {
      event.preventDefault();
      err.textContent = "";
      const token = input.value.trim();
      if (!token) return;
      btn.disabled = true;
      try {
        const res = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ token }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          err.textContent = data.detail || "登录失败";
          return;
        }
        window.location.reload();
      } catch (e) {
        err.textContent = "网络异常，请稍后重试";
      } finally {
        btn.disabled = false;
      }
    });
  }

  async function ensure() {
    if (!statusPromise) {
      statusPromise = check().catch(() => ({ auth_required: false, authenticated: true }));
    }
    const data = await statusPromise;
    return !(data.auth_required && !data.authenticated);
  }

  window.VipAuth = { ensure, login: null };
})();
