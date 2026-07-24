(function syncRoleNavigation() {
  const managerRoles = new Set(["consultant_manager", "principal", "admin"]);
  const navItems = [
    { label: "工作台", href: "/demo", match: ["/demo", "/"] },
    { label: "客户池", href: "/customer-pool", match: ["/customer-pool", "/customer-detail"] },
    { label: "跟进", href: "/followup-workbench", match: ["/followup-workbench"] },
    { label: "日历", href: "/followup-calendar", match: ["/followup-calendar"] },
    { label: "任务", href: "/task-center", match: ["/task-center"] },
    { label: "主管", href: "/manager-dashboard", match: ["/manager-dashboard"], className: "manager-only hidden" },
    { label: "知识库", href: "/knowledge-admin", match: ["/knowledge-admin"], className: "manager-only hidden" },
    { label: "账号", href: "/user-admin", match: ["/user-admin"], className: "manager-only hidden" },
    { label: "系统", href: "/system-admin", match: ["/system-admin"], className: "admin-only hidden" },
  ];

  function renderGlobalNavigation() {
    if (document.querySelector(".app-header") || document.querySelector(".global-app-nav")) return;
    const currentPath = window.location.pathname || "/demo";
    const currentParams = new URLSearchParams(window.location.search);
    const currentCustomerId = currentParams.get("customerId");
    const hrefFor = (item) => {
      if (item.href !== "/followup-workbench") return item.href;
      return currentCustomerId
        ? `/followup-workbench?customerId=${encodeURIComponent(currentCustomerId)}`
        : "/customer-pool";
    };
    const nav = document.createElement("nav");
    nav.className = "global-app-nav";
    nav.setAttribute("aria-label", "全站主导航");
    nav.innerHTML = `
      <a class="global-app-brand" href="/demo" aria-label="返回工作台">
        <span>AI</span><strong>转化助手</strong>
      </a>
      <div class="global-app-links">
        ${navItems
          .map((item) => {
            const active = item.match.includes(currentPath) ? " active" : "";
            const className = `${item.className || ""}${active}`.trim();
            return `<a class="${className}" href="${hrefFor(item)}">${item.label}</a>`;
          })
          .join("")}
      </div>
    `;
    document.body.insertBefore(nav, document.body.firstChild);
  }

  function setVisibility(user) {
    const allowed = managerRoles.has(user?.role);
    document.querySelectorAll(".manager-only").forEach((item) => {
      item.classList.toggle("hidden", !allowed);
    });
    document.querySelectorAll(".admin-only").forEach((item) => {
      item.classList.toggle("hidden", user?.role !== "admin");
    });
  }

  renderGlobalNavigation();
  setVisibility(null);
  const token = localStorage.getItem("eduAiToken") || "";
  if (!token) return;

  fetch("/api/v1/users/me", {
    headers: { Authorization: `Bearer ${token}` },
  })
    .then((response) => (response.ok ? response.json() : null))
    .then((user) => {
      if (localStorage.getItem("eduAiToken") !== token) {
        setVisibility(null);
        return;
      }
      if (user) localStorage.setItem("eduAiUser", JSON.stringify(user));
      setVisibility(user);
    })
    .catch(() => setVisibility(null));
})();
