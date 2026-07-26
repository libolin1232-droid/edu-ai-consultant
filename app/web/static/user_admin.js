const token = localStorage.getItem("eduAiToken") || "";
const managerRoles = new Set(["principal", "consultant_manager", "admin"]);
const roleLabels = { consultant: "咨询师", consultant_manager: "主管", principal: "校长", admin: "管理员" };
let currentUser = null;
let users = [];
let passwordTargetId = null;

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[char]);
}

async function api(path, options = {}) {
  const response = await fetch(path, { ...options, headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}`, ...(options.headers || {}) } });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `请求失败（${response.status}）`);
  }
  return response.json();
}

function allowedRoles() {
  if (currentUser.role === "admin") return ["consultant", "consultant_manager", "principal", "admin"];
  if (currentUser.role === "principal") return ["consultant", "consultant_manager"];
  return ["consultant"];
}

function canManage(user) {
  return user.user_id === currentUser.user_id || allowedRoles().includes(user.role);
}

function bindingType(user) {
  if (!user.feishu_open_id) return "missing";
  return user.feishu_open_id.startsWith("ou_demo_") ? "demo" : "real";
}

function setStatus(message, isError = false) {
  const element = document.getElementById("statusMessage");
  element.textContent = message;
  element.classList.toggle("error", isError);
}

function renderSummary() {
  document.getElementById("totalMetric").textContent = String(users.length);
  document.getElementById("activeMetric").textContent = String(users.filter((user) => user.status === "active").length);
  document.getElementById("boundMetric").textContent = String(users.filter((user) => bindingType(user) === "real").length);
  document.getElementById("unboundMetric").textContent = String(users.filter((user) => bindingType(user) !== "real").length);
}

function filteredUsers() {
  const search = document.getElementById("searchInput").value.trim().toLowerCase();
  const role = document.getElementById("roleFilter").value;
  const status = document.getElementById("statusFilter").value;
  const binding = document.getElementById("bindingFilter").value;
  return users.filter((user) => {
    const haystack = `${user.name} ${user.mobile || ""} ${user.email || ""}`.toLowerCase();
    return (!search || haystack.includes(search)) && (!role || user.role === role) && (!status || user.status === status) && (!binding || bindingType(user) === binding);
  });
}

function bindingCell(user) {
  const type = bindingType(user);
  if (type === "real") return `<span class="tag tag-real">真实绑定</span><small class="binding-detail">${escapeHtml(user.feishu_open_id)}</small>`;
  if (type === "demo") return `<span class="tag tag-demo">演示绑定</span><small class="binding-detail">${escapeHtml(user.feishu_open_id)}</small>`;
  return '<span class="tag">待绑定</span>';
}

function userName(userId) {
  const user = users.find((item) => item.user_id === userId);
  return user?.name || "直属主管";
}

function handoffCell(user) {
  if (user.role !== "consultant" || user.status !== "inactive") return "";
  if (!user.supervisor_user_id) {
    return `<small class="handoff-note warning">已停用；接口未返回直属主管，无法展示资源池接收人。</small>`;
  }
  return `<small class="handoff-note">已停用；客户、未完成任务和未来有效邀约会进入 ${escapeHtml(userName(user.supervisor_user_id))} 的主管资源池。<a href="/customer-pool?ownership=resource_pool">去核对</a></small>`;
}

function statusCell(user) {
  return `<span class="tag ${user.status === "active" ? "tag-active" : "tag-inactive"}">${user.status === "active" ? "启用" : "停用"}</span>${handoffCell(user)}`;
}

function renderTable() {
  const tbody = document.getElementById("userTableBody");
  const items = filteredUsers();
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-state">当前筛选条件下没有员工账号</td></tr>';
    return;
  }
  tbody.innerHTML = items.map((user) => {
    const manageable = canManage(user);
    const isSelf = user.user_id === currentUser.user_id;
    return `<tr>
      <td><strong class="employee-name">${escapeHtml(user.name)}${isSelf ? "（当前账号）" : ""}</strong><small class="employee-contact">${escapeHtml(user.mobile || "未设置手机号")}${user.email ? ` · ${escapeHtml(user.email)}` : ""}</small></td>
      <td>${escapeHtml(roleLabels[user.role] || user.role)}</td>
      <td>${statusCell(user)}</td>
      <td>${bindingCell(user)}</td>
      <td>${new Date(user.updated_at).toLocaleString("zh-CN")}</td>
      <td><div class="row-actions">
        <button type="button" data-edit="${user.user_id}" ${manageable ? "" : "disabled"}>编辑</button>
        <button type="button" data-password="${user.user_id}" ${manageable ? "" : "disabled"}>重置密码</button>
        <button type="button" class="${user.status === "active" ? "danger" : ""}" data-toggle-status="${user.user_id}" ${manageable && !isSelf ? "" : "disabled"}>${user.status === "active" ? "停用" : "启用"}</button>
      </div></td>
    </tr>`;
  }).join("");
}

async function loadUsers() {
  users = await api("/api/v1/users");
  renderSummary();
  renderTable();
}

function fillRoleOptions(selectedRole = "consultant", selfEdit = false) {
  const roles = selfEdit ? [selectedRole] : allowedRoles();
  const select = document.getElementById("userRole");
  select.innerHTML = roles.map((role) => `<option value="${role}">${roleLabels[role]}</option>`).join("");
  select.value = selectedRole;
  select.disabled = selfEdit;
}

function openUserDialog(user = null) {
  const editing = Boolean(user);
  const selfEdit = editing && user.user_id === currentUser.user_id;
  document.getElementById("userForm").reset();
  document.getElementById("formError").textContent = "";
  document.getElementById("editingUserId").value = user?.user_id || "";
  document.getElementById("userDialogTitle").textContent = editing ? "编辑员工账号" : "新增员工";
  document.getElementById("saveUserBtn").textContent = editing ? "保存修改" : "创建账号";
  document.getElementById("userName").value = user?.name || "";
  document.getElementById("userMobile").value = user?.mobile || "";
  document.getElementById("userEmail").value = user?.email || "";
  document.getElementById("userOpenId").value = user?.feishu_open_id || "";
  document.getElementById("userUnionId").value = user?.feishu_union_id || "";
  document.getElementById("userStatus").value = user?.status || "active";
  fillRoleOptions(user?.role || "consultant", selfEdit);
  document.getElementById("statusField").classList.toggle("hidden", !editing);
  document.getElementById("userStatus").disabled = selfEdit;
  document.getElementById("passwordField").classList.toggle("hidden", editing);
  document.getElementById("showPasswordField").classList.toggle("hidden", editing);
  document.getElementById("userPassword").required = !editing;
  document.getElementById("userPassword").type = "password";
  document.getElementById("userDialog").showModal();
}

async function saveUser(event) {
  event.preventDefault();
  const id = document.getElementById("editingUserId").value;
  const button = document.getElementById("saveUserBtn");
  const payload = {
    name: document.getElementById("userName").value,
    mobile: document.getElementById("userMobile").value,
    email: document.getElementById("userEmail").value || null,
    role: document.getElementById("userRole").value,
    feishu_open_id: document.getElementById("userOpenId").value || null,
    feishu_union_id: document.getElementById("userUnionId").value || null,
  };
  if (id) payload.status = document.getElementById("userStatus").value;
  else payload.password = document.getElementById("userPassword").value;
  button.disabled = true;
  document.getElementById("formError").textContent = "";
  try {
    await api(id ? `/api/v1/users/${id}` : "/api/v1/users", { method: id ? "PATCH" : "POST", body: JSON.stringify(payload) });
    document.getElementById("userDialog").close();
    setStatus(id ? "员工账号已更新，新的角色、状态和飞书绑定已生效。" : "员工账号已创建，可以使用手机号和初始密码登录。", false);
    await loadUsers();
  } catch (error) { document.getElementById("formError").textContent = error.message; }
  finally { button.disabled = false; }
}

function openPasswordDialog(user) {
  passwordTargetId = user.user_id;
  document.getElementById("passwordForm").reset();
  document.getElementById("newPassword").type = "password";
  document.getElementById("passwordError").textContent = "";
  document.getElementById("passwordUserLabel").textContent = `${user.name} · ${user.mobile || "无手机号"}`;
  document.getElementById("passwordDialog").showModal();
}

async function resetPassword(event) {
  event.preventDefault();
  const button = document.getElementById("resetPasswordBtn");
  button.disabled = true;
  try {
    await api(`/api/v1/users/${passwordTargetId}/reset-password`, { method: "POST", body: JSON.stringify({ new_password: document.getElementById("newPassword").value }) });
    document.getElementById("passwordDialog").close();
    setStatus("登录密码已重置，新密码立即生效。", false);
  } catch (error) { document.getElementById("passwordError").textContent = error.message; }
  finally { button.disabled = false; }
}

async function toggleStatus(user) {
  const nextStatus = user.status === "active" ? "inactive" : "active";
  const action = nextStatus === "inactive" ? "停用" : "启用";
  if (!window.confirm(`确认${action}“${user.name}”的账号？`)) return;
  try {
    await api(`/api/v1/users/${user.user_id}`, { method: "PATCH", body: JSON.stringify({ status: nextStatus }) });
    const handoffMessage = nextStatus === "inactive" && user.role === "consultant"
      ? "如该咨询师有直属主管，客户、未完成任务和未来有效邀约已按后端规则进入主管资源池；具体客户请到客户池筛选“主管资源池”核对。"
      : nextStatus === "inactive"
        ? "该员工现有登录凭证也已失效。"
        : "该员工可以重新登录。";
    setStatus(`账号已${action}。${handoffMessage}`, false);
    await loadUsers();
  } catch (error) { setStatus(error.message, true); }
}

document.getElementById("userTableBody").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  const id = button.dataset.edit || button.dataset.password || button.dataset.toggleStatus;
  const user = users.find((item) => item.user_id === id);
  if (!user) return;
  if (button.dataset.edit) openUserDialog(user);
  if (button.dataset.password) openPasswordDialog(user);
  if (button.dataset.toggleStatus) toggleStatus(user);
});

document.querySelectorAll("#searchInput, #roleFilter, #statusFilter, #bindingFilter").forEach((element) => element.addEventListener("input", renderTable));
document.getElementById("createBtn").addEventListener("click", () => openUserDialog());
document.getElementById("refreshBtn").addEventListener("click", () => loadUsers().catch((error) => setStatus(error.message, true)));
document.getElementById("userForm").addEventListener("submit", saveUser);
document.getElementById("passwordForm").addEventListener("submit", resetPassword);
document.getElementById("showPassword").addEventListener("change", (event) => { document.getElementById("userPassword").type = event.target.checked ? "text" : "password"; });
document.getElementById("showNewPassword").addEventListener("change", (event) => { document.getElementById("newPassword").type = event.target.checked ? "text" : "password"; });
document.querySelectorAll("[data-close-user]").forEach((button) => button.addEventListener("click", () => document.getElementById("userDialog").close()));
document.querySelectorAll("[data-close-password]").forEach((button) => button.addEventListener("click", () => document.getElementById("passwordDialog").close()));

async function initialize() {
  const page = document.querySelector(".user-admin-page");
  try {
    if (!token) throw new Error("未登录");
    currentUser = await api("/api/v1/users/me");
    if (!managerRoles.has(currentUser.role)) throw new Error("无管理权限");
    document.getElementById("systemAdminLink")?.classList.toggle("hidden", currentUser.role !== "admin");
    page.classList.remove("access-checking");
    await loadUsers();
  } catch (error) {
    page.classList.remove("access-checking");
    document.getElementById("adminContent").classList.add("hidden");
    document.getElementById("accessDenied").classList.remove("hidden");
  }
}

initialize();
