(function syncRoleNavigation() {
  const managerRoles = new Set(["consultant_manager", "principal", "admin"]);
  const roleLabels = {
    consultant: "咨询师",
    consultant_manager: "主管",
    principal: "校长",
    admin: "管理员",
  };
  const workspaceTypeLabels = {
    personal: "个人空间",
    team: "团队空间",
  };
  const navItems = [
    { label: "工作台", href: "/demo", match: ["/demo", "/"] },
    { label: "客户池", href: "/customer-pool", match: ["/customer-pool", "/customer-detail"] },
    { label: "跟进", href: "/followup-workbench", match: ["/followup-workbench"] },
    { label: "日历", href: "/followup-calendar", match: ["/followup-calendar"] },
    { label: "任务", href: "/task-center", match: ["/task-center"] },
    { label: "经营", href: "/manager-dashboard", match: ["/manager-dashboard"], className: "manager-only manager-dashboard-link hidden" },
    { label: "知识库", href: "/knowledge-admin", match: ["/knowledge-admin"], className: "manager-only hidden" },
    { label: "组织", href: "/user-admin", match: ["/user-admin"], className: "manager-only hidden" },
    { label: "系统", href: "/system-admin", match: ["/system-admin"], className: "admin-only hidden" },
  ];

  function escapeHtml(value) {
    return String(value ?? "").replace(/[&<>'"]/g, (character) => ({
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      "'": "&#39;",
      '"': "&quot;",
    })[character]);
  }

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

  function ensureWorkspaceSwitcher() {
    const existing = document.querySelector(".global-workspace-switcher");
    if (existing) return existing;
    const node = document.createElement("section");
    node.className = "global-workspace-switcher hidden";
    node.setAttribute("aria-label", "当前工作空间");
    node.innerHTML = `
      <div class="workspace-current">
        <span id="globalWorkspaceType">工作空间</span>
        <strong id="globalWorkspaceName">未登录</strong>
        <small id="globalWorkspaceRole">登录后确认当前空间</small>
      </div>
      <select id="globalWorkspaceSelect" aria-label="切换工作空间"></select>
      <p id="globalWorkspaceStatus" role="status"></p>
    `;

    const globalNav = document.querySelector(".global-app-nav");
    if (globalNav) {
      globalNav.appendChild(node);
      return node;
    }
    const headerNavs = document.querySelector(".app-header .header-navs");
    if (headerNavs) {
      headerNavs.appendChild(node);
      return node;
    }
    const header = document.querySelector(".app-header");
    if (header) header.appendChild(node);
    return node;
  }

  function setVisibility(user) {
    const allowed = Boolean(user?.is_workspace_owner) || managerRoles.has(user?.role);
    document.querySelectorAll(".manager-only").forEach((item) => {
      item.classList.toggle("hidden", !allowed);
    });
    document.querySelectorAll(".admin-only").forEach((item) => {
      item.classList.toggle("hidden", user?.role !== "admin");
    });
    const dashboardLabel = ["principal", "admin"].includes(user?.role) || user?.is_workspace_owner
      ? "全局经营"
      : "团队经营";
    document.querySelectorAll(".manager-dashboard-link, #managerDashboardLink").forEach((item) => {
      item.textContent = dashboardLabel;
    });
  }

  function setWorkspaceStatus(message, isError = false) {
    const status = document.getElementById("globalWorkspaceStatus");
    if (!status) return;
    status.textContent = message || "";
    status.classList.toggle("error", Boolean(isError));
  }

  function renderWorkspaceSwitcher(user, workspaces = []) {
    const node = ensureWorkspaceSwitcher();
    const token = localStorage.getItem("eduAiToken") || "";
    node.classList.toggle("hidden", !token || !user);
    if (!token || !user) return;

    const currentWorkspace = workspaces.find((item) => item.is_current) || {
      workspace_id: user.workspace_id,
      workspace_name: user.workspace_name,
      workspace_type: user.workspace_type,
      role: user.role,
      is_owner: user.is_workspace_owner,
      is_current: true,
    };
    document.getElementById("globalWorkspaceType").textContent =
      workspaceTypeLabels[currentWorkspace.workspace_type] || "工作空间";
    document.getElementById("globalWorkspaceName").textContent = currentWorkspace.workspace_name || "未命名空间";
    document.getElementById("globalWorkspaceRole").textContent =
      `${roleLabels[currentWorkspace.role] || currentWorkspace.role}${currentWorkspace.is_owner ? " · 所有者" : ""}`;

    const select = document.getElementById("globalWorkspaceSelect");
    select.innerHTML = workspaces
      .map((item) => {
        const type = workspaceTypeLabels[item.workspace_type] || "工作空间";
        const role = roleLabels[item.role] || item.role;
        return `<option value="${escapeHtml(item.workspace_id)}" ${item.is_current ? "selected" : ""}>${escapeHtml(type)} · ${escapeHtml(item.workspace_name)} · ${escapeHtml(role)}</option>`;
      })
      .join("");
    select.disabled = workspaces.length <= 1;
    select.title = workspaces.length <= 1 ? "当前账号只有一个可用工作空间" : "切换后会刷新当前页面";
    setWorkspaceStatus(workspaces.length <= 1 ? "单空间" : "");
  }

  async function refreshWorkspaceSwitcher() {
    const token = localStorage.getItem("eduAiToken") || "";
    if (!token) {
      setVisibility(null);
      renderWorkspaceSwitcher(null, []);
      return null;
    }
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [userResponse, workspaceResponse] = await Promise.all([
        fetch("/api/v1/users/me", { headers }),
        fetch("/api/v1/auth/workspaces", { headers }),
      ]);
      const user = userResponse.ok ? await userResponse.json() : null;
      const workspaces = workspaceResponse.ok ? await workspaceResponse.json() : [];
      if (localStorage.getItem("eduAiToken") !== token) {
        setVisibility(null);
        renderWorkspaceSwitcher(null, []);
        return null;
      }
      if (user) localStorage.setItem("eduAiUser", JSON.stringify(user));
      setVisibility(user);
      renderWorkspaceSwitcher(user, workspaces);
      return user;
    } catch {
      setVisibility(null);
      renderWorkspaceSwitcher(null, []);
      return null;
    }
  }

  async function switchWorkspace(workspaceId) {
    const token = localStorage.getItem("eduAiToken") || "";
    if (!token || !workspaceId) return;
    const select = document.getElementById("globalWorkspaceSelect");
    if (select) select.disabled = true;
    setWorkspaceStatus("正在切换...");
    try {
      const response = await fetch("/api/v1/auth/switch-workspace", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${token}`,
        },
        body: JSON.stringify({ workspace_id: workspaceId }),
      });
      const text = await response.text();
      const data = text ? JSON.parse(text) : null;
      if (!response.ok) throw new Error(data?.detail || `切换失败：${response.status}`);
      localStorage.setItem("eduAiToken", data.access_token);
      localStorage.setItem("eduAiUser", JSON.stringify(data.user));
      setWorkspaceStatus("已切换，正在刷新页面...");
      window.location.reload();
    } catch (error) {
      setWorkspaceStatus(error.message, true);
      refreshWorkspaceSwitcher();
    }
  }

  renderGlobalNavigation();
  ensureWorkspaceSwitcher();

  document.addEventListener("change", (event) => {
    if (event.target?.id === "globalWorkspaceSelect") switchWorkspace(event.target.value);
  });

  globalThis.AppWorkspaceNav = Object.freeze({ refresh: refreshWorkspaceSwitcher });
  refreshWorkspaceSwitcher();
})();
