const token = localStorage.getItem("eduAiToken") || "";
const managerRoles = new Set(["principal", "consultant_manager", "admin"]);
const roleLabels = { consultant: "咨询师", consultant_manager: "主管", principal: "校长", admin: "管理员" };
const invitationStatusLabels = { pending: "待接受", accepted: "已接受", revoked: "已撤销", expired: "已过期" };
let currentUser = null;
let users = [];
let invitations = [];
let passwordTargetId = null;
let supervisorTargetId = null;
let confirmResolver = null;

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

function isTeamWorkspace() {
  return currentUser?.workspace_type === "team";
}

function isWorkspaceOwner() {
  return Boolean(currentUser?.is_workspace_owner);
}

function canAccessOrganizationSettings() {
  return isWorkspaceOwner() || managerRoles.has(currentUser?.role);
}

function isOwnerOrPrincipalAdmin() {
  return isWorkspaceOwner() || ["principal", "admin"].includes(currentUser?.role);
}

function allowedRoles() {
  if (isWorkspaceOwner() || currentUser.role === "admin") return ["consultant", "consultant_manager", "principal", "admin"];
  if (currentUser.role === "principal") return ["consultant", "consultant_manager"];
  return ["consultant"];
}

function canManage(user) {
  if (user.user_id === currentUser.user_id) return true;
  if (currentUser.is_workspace_owner) return true;
  if (currentUser.role === "consultant_manager") {
    return user.role === "consultant" && user.supervisor_user_id === currentUser.user_id;
  }
  return allowedRoles().includes(user.role);
}

function canAdjustSupervisor(user) {
  return user.role === "consultant" && user.status === "active" && canManage(user);
}

function activeSupervisors() {
  return users.filter((user) => user.role === "consultant_manager" && user.status === "active");
}

function supervisorName(userId) {
  const user = users.find((item) => item.user_id === userId);
  return user?.name || "未返回姓名";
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

function setInviteStatus(message, isError = false) {
  const element = document.getElementById("inviteStatus");
  element.textContent = message;
  element.classList.toggle("error", isError);
}

function setOwnerTransferStatus(message, isError = false) {
  const element = document.getElementById("ownerTransferStatus");
  element.textContent = message;
  element.classList.toggle("error", isError);
}

function renderSummary() {
  document.getElementById("totalMetric").textContent = String(users.length);
  document.getElementById("activeMetric").textContent = String(users.filter((user) => user.status === "active").length);
  document.getElementById("boundMetric").textContent = String(users.filter((user) => bindingType(user) === "real").length);
  document.getElementById("unboundMetric").textContent = String(users.filter((user) => bindingType(user) !== "real").length);
  document.getElementById("pendingInviteMetric").textContent = String(invitations.filter((item) => item.status === "pending").length);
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

function roleCell(user) {
  const ownerTag = user.is_workspace_owner ? '<span class="tag tag-owner">机构所有者</span>' : "";
  return `<span>${escapeHtml(roleLabels[user.role] || user.role)}</span>${ownerTag}`;
}

function handoffCell(user) {
  if (user.role !== "consultant" || user.status !== "inactive") return "";
  if (!user.supervisor_user_id) {
    return `<small class="handoff-note warning">已停用；接口未返回直属主管，无法展示资源池接收人。</small>`;
  }
  return `<small class="handoff-note">已停用；客户、未完成任务和未来有效邀约会进入 ${escapeHtml(supervisorName(user.supervisor_user_id))} 的主管资源池。<a href="/customer-pool?ownership=resource_pool">去核对</a></small>`;
}

function statusCell(user) {
  return `<span class="tag ${user.status === "active" ? "tag-active" : "tag-inactive"}">${user.status === "active" ? "启用" : "停用"}</span>`;
}

function supervisorCell(user) {
  if (user.role !== "consultant") return '<span class="tag">无需设置</span>';
  if (!user.supervisor_user_id) return '<span class="tag tag-revoked">未设置</span><small class="supervisor-detail">后端要求在职咨询师必须设置直属主管</small>';
  return `<span class="tag tag-active">${escapeHtml(supervisorName(user.supervisor_user_id))}</span>`;
}

function renderTable() {
  const tbody = document.getElementById("userTableBody");
  const items = filteredUsers();
  if (!items.length) {
    tbody.innerHTML = '<tr><td colspan="7" class="empty-state">当前筛选条件下没有成员</td></tr>';
    return;
  }
  tbody.innerHTML = items.map((user) => {
    const manageable = canManage(user);
    const isSelf = user.user_id === currentUser.user_id;
    const handoff = handoffCell(user);
    return `<tr class="${user.status === "inactive" ? "inactive-member-row" : ""}">
      <td><strong class="employee-name">${escapeHtml(user.name)}${isSelf ? "（当前账号）" : ""}</strong><small class="employee-contact">${escapeHtml(user.mobile || "未设置手机号")}${user.email ? ` · ${escapeHtml(user.email)}` : ""}</small></td>
      <td>${roleCell(user)}</td>
      <td>${supervisorCell(user)}</td>
      <td>${statusCell(user)}</td>
      <td>${bindingCell(user)}</td>
      <td>${new Date(user.updated_at).toLocaleString("zh-CN")}</td>
      <td><div class="row-actions">
        <button type="button" data-edit="${user.user_id}" ${manageable ? "" : "disabled"}>编辑</button>
        <button type="button" data-supervisor="${user.user_id}" ${canAdjustSupervisor(user) ? "" : "disabled"}>直属主管</button>
        <button type="button" data-password="${user.user_id}" ${manageable ? "" : "disabled"}>重置密码</button>
        <button type="button" class="${user.status === "active" ? "danger" : ""}" data-toggle-status="${user.user_id}" ${manageable && !isSelf ? "" : "disabled"}>${user.status === "active" ? "停用" : "启用"}</button>
      </div></td>
    </tr>${handoff ? `<tr class="handoff-row"><td colspan="7">${handoff}</td></tr>` : ""}`;
  }).join("");
}

function renderInvitationTable() {
  const tbody = document.getElementById("invitationTableBody");
  if (!isTeamWorkspace()) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-state">个人空间没有团队邀请。请切换到团队空间后管理成员邀请。</td></tr>';
    return;
  }
  if (!invitations.length) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty-state">暂无邀请。创建邀请后，邀请码只会在创建成功时显示一次。</td></tr>';
    return;
  }
  tbody.innerHTML = invitations.map((item) => {
    const canRevoke = item.status === "pending";
    return `<tr>
      <td><strong>${escapeHtml(item.mobile)}</strong><small class="invite-detail">创建于 ${new Date(item.created_at).toLocaleString("zh-CN")}</small></td>
      <td>${escapeHtml(roleLabels[item.role] || item.role)}</td>
      <td>${item.supervisor_user_id ? escapeHtml(supervisorName(item.supervisor_user_id)) : "无需设置"}</td>
      <td><span class="tag tag-${escapeHtml(item.status)}">${escapeHtml(invitationStatusLabels[item.status] || item.status)}</span></td>
      <td>${new Date(item.expires_at).toLocaleString("zh-CN")}</td>
      <td><div class="row-actions"><button type="button" class="danger" data-revoke-invitation="${item.invitation_id}" ${canRevoke ? "" : "disabled"}>撤销邀请</button></div></td>
    </tr>`;
  }).join("");
}

function ownerTransferCandidates() {
  return users.filter((user) => user.status === "active" && user.user_id !== currentUser.user_id && !user.is_workspace_owner);
}

function renderOwnerTransfer() {
  const section = document.getElementById("ownerTransferSection");
  const notice = document.getElementById("ownerTransferNotice");
  const actions = document.getElementById("ownerTransferActions");
  const badge = document.getElementById("ownerTransferBadge");
  const button = document.getElementById("openOwnerTransferBtn");
  const workspaceLabel = document.getElementById("ownerTransferWorkspaceLabel");
  section.classList.toggle("owner-transfer-locked", !isWorkspaceOwner());
  actions.classList.add("hidden");
  button.disabled = true;
  workspaceLabel.textContent = currentUser?.workspace_name || "当前机构";
  setOwnerTransferStatus("");

  if (!isTeamWorkspace()) {
    badge.textContent = "团队空间可用";
    notice.textContent = "当前是个人空间，不能执行机构所有者交接。请先切换到团队空间。";
    return;
  }
  if (!isWorkspaceOwner()) {
    badge.textContent = "无所有者权限";
    notice.textContent = "当前账号不是机构所有者，只能查看成员和邀请，不能发起所有者交接。";
    return;
  }

  const candidates = ownerTransferCandidates();
  badge.textContent = "高风险操作";
  notice.textContent = `当前机构：${currentUser.workspace_name}。请选择当前团队内启用成员作为新所有者，并输入完整机构名称确认。`;
  actions.classList.remove("hidden");
  button.disabled = candidates.length === 0;
  if (!candidates.length) {
    setOwnerTransferStatus("当前团队没有可接收所有权的启用成员。请先启用或邀请成员后再交接。", true);
  }
}

async function loadOrganization() {
  users = await api("/api/v1/users");
  invitations = isTeamWorkspace() ? await api("/api/v1/workspaces/invitations") : [];
  renderSummary();
  renderRoleSelects();
  renderSupervisorOptions();
  renderOwnerTransfer();
  renderTable();
  renderInvitationTable();
}

function renderRoleSelects() {
  const options = allowedRoles().map((role) => `<option value="${role}">${roleLabels[role]}</option>`).join("");
  document.getElementById("inviteRole").innerHTML = options;
}

function fillRoleOptions(selectedRole = "consultant", selfEdit = false) {
  const roles = selfEdit ? [selectedRole] : allowedRoles();
  const select = document.getElementById("userRole");
  select.innerHTML = roles.map((role) => `<option value="${role}">${roleLabels[role]}</option>`).join("");
  select.value = selectedRole;
  select.disabled = selfEdit;
}

function supervisorOptions(selected = "", includePlaceholder = false) {
  let supervisors = activeSupervisors();
  if (currentUser.role === "consultant_manager" && !currentUser.is_workspace_owner) {
    supervisors = supervisors.filter((user) => user.user_id === currentUser.user_id);
  }
  const placeholder = includePlaceholder ? '<option value="">请选择直属主管</option>' : "";
  return `${placeholder}${supervisors.map((user) => `<option value="${escapeHtml(user.user_id)}" ${user.user_id === selected ? "selected" : ""}>${escapeHtml(user.name)} · ${escapeHtml(user.mobile || "无手机号")}</option>`).join("")}`;
}

function ownerTransferTargetOptions(selected = "") {
  const candidates = ownerTransferCandidates();
  const placeholder = '<option value="">请选择当前团队启用成员</option>';
  return `${placeholder}${candidates.map((user) => {
    const label = `${user.name} · ${roleLabels[user.role] || user.role} · ${user.mobile || "无手机号"}`;
    return `<option value="${escapeHtml(user.user_id)}" ${user.user_id === selected ? "selected" : ""}>${escapeHtml(label)}</option>`;
  }).join("")}`;
}

function renderSupervisorOptions() {
  const inviteRole = document.getElementById("inviteRole").value || "consultant";
  const inviteField = document.getElementById("inviteSupervisorField");
  inviteField.classList.toggle("hidden", inviteRole !== "consultant");
  document.getElementById("inviteSupervisor").innerHTML = supervisorOptions("", isOwnerOrPrincipalAdmin());
  document.getElementById("inviteSupervisor").required = inviteRole === "consultant" && isOwnerOrPrincipalAdmin();
}

function syncUserSupervisorField(selected = "") {
  const role = document.getElementById("userRole").value;
  const field = document.getElementById("supervisorField");
  const select = document.getElementById("userSupervisor");
  field.classList.toggle("hidden", role !== "consultant");
  select.required = role === "consultant";
  select.innerHTML = supervisorOptions(selected, isOwnerOrPrincipalAdmin());
}

function openUserDialog(user = null) {
  const editing = Boolean(user);
  const selfEdit = editing && user.user_id === currentUser.user_id;
  document.getElementById("userForm").reset();
  document.getElementById("formError").textContent = "";
  document.getElementById("editingUserId").value = user?.user_id || "";
  document.getElementById("userDialogTitle").textContent = editing ? "编辑成员账号" : "新增成员";
  document.getElementById("saveUserBtn").textContent = editing ? "保存修改" : "创建账号";
  document.getElementById("userName").value = user?.name || "";
  document.getElementById("userMobile").value = user?.mobile || "";
  document.getElementById("userEmail").value = user?.email || "";
  document.getElementById("userOpenId").value = user?.feishu_open_id || "";
  document.getElementById("userUnionId").value = user?.feishu_union_id || "";
  document.getElementById("userStatus").value = user?.status || "active";
  fillRoleOptions(user?.role || "consultant", selfEdit);
  syncUserSupervisorField(user?.supervisor_user_id || "");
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
  const role = document.getElementById("userRole").value;
  const supervisorId = document.getElementById("userSupervisor").value;
  const payload = {
    name: document.getElementById("userName").value,
    mobile: document.getElementById("userMobile").value,
    email: document.getElementById("userEmail").value || null,
    role,
    feishu_open_id: document.getElementById("userOpenId").value || null,
    feishu_union_id: document.getElementById("userUnionId").value || null,
  };
  if (role === "consultant") payload.supervisor_user_id = supervisorId || null;
  if (id) payload.status = document.getElementById("userStatus").value;
  else payload.password = document.getElementById("userPassword").value;
  button.disabled = true;
  document.getElementById("formError").textContent = "";
  try {
    const saved = await api(id ? `/api/v1/users/${id}` : "/api/v1/users", { method: id ? "PATCH" : "POST", body: JSON.stringify(payload) });
    if (id && role === "consultant" && supervisorId && supervisorId !== saved.supervisor_user_id) {
      await api(`/api/v1/users/${id}/supervisor`, { method: "PATCH", body: JSON.stringify({ supervisor_user_id: supervisorId }) });
    }
    document.getElementById("userDialog").close();
    setStatus(id ? "成员账号已更新，新的角色、状态、直属主管和飞书绑定已生效。" : "成员账号已创建，可以使用手机号和初始密码登录。", false);
    await loadOrganization();
  } catch (error) { document.getElementById("formError").textContent = error.message; }
  finally { button.disabled = false; }
}

function openSupervisorDialog(user) {
  const options = activeSupervisors();
  if (!options.length) {
    setStatus("当前没有启用中的主管，无法调整直属主管。", true);
    return;
  }
  supervisorTargetId = user.user_id;
  document.getElementById("supervisorUserLabel").textContent = `${user.name} · ${user.mobile || "无手机号"}`;
  document.getElementById("supervisorError").textContent = "";
  document.getElementById("supervisorSelect").innerHTML = supervisorOptions(user.supervisor_user_id || "", false);
  document.getElementById("supervisorDialog").showModal();
}

async function saveSupervisor(event) {
  event.preventDefault();
  const user = users.find((item) => item.user_id === supervisorTargetId);
  const supervisor = users.find((item) => item.user_id === document.getElementById("supervisorSelect").value);
  const button = document.getElementById("saveSupervisorBtn");
  if (!user || !supervisor) return;
  button.disabled = true;
  document.getElementById("supervisorError").textContent = "";
  try {
    await api(`/api/v1/users/${user.user_id}/supervisor`, { method: "PATCH", body: JSON.stringify({ supervisor_user_id: supervisor.user_id }) });
    document.getElementById("supervisorDialog").close();
    setStatus(`已把 ${user.name} 的直属主管调整为 ${supervisor.name}。`, false);
    await loadOrganization();
  } catch (error) { document.getElementById("supervisorError").textContent = error.message; }
  finally { button.disabled = false; }
}

async function createInvitation(event) {
  event.preventDefault();
  if (!isTeamWorkspace()) {
    setInviteStatus("个人空间不能创建团队邀请，请先切换到团队空间。", true);
    return;
  }
  const button = document.getElementById("createInviteBtn");
  const role = document.getElementById("inviteRole").value;
  const payload = {
    mobile: document.getElementById("inviteMobile").value,
    role,
    expires_in_days: Number(document.getElementById("inviteExpires").value),
  };
  if (role === "consultant") payload.supervisor_user_id = document.getElementById("inviteSupervisor").value || null;
  button.disabled = true;
  setInviteStatus("正在创建邀请...");
  try {
    const created = await api("/api/v1/workspaces/invitations", { method: "POST", body: JSON.stringify(payload) });
    document.getElementById("inviteForm").reset();
    renderSupervisorOptions();
    document.getElementById("latestInviteToken").value = created.invite_token;
    document.getElementById("inviteTokenPanel").classList.remove("hidden");
    setInviteStatus("邀请已创建。邀请码只显示这一次，受邀人可在邀请接受页预览后加入。", false);
    invitations = await api("/api/v1/workspaces/invitations");
    renderSummary();
    renderInvitationTable();
  } catch (error) { setInviteStatus(error.message, true); }
  finally { button.disabled = false; }
}

async function revokeInvitation(invitationId) {
  const invitation = invitations.find((item) => item.invitation_id === invitationId);
  if (!invitation) return;
  const confirmed = await askConfirmation(
    "撤销邀请",
    `确认撤销发给 ${invitation.mobile} 的邀请？撤销后该邀请码不能再加入团队。`,
    "确认撤销",
  );
  if (!confirmed) return;
  try {
    await api(`/api/v1/workspaces/invitations/${invitationId}/revoke`, { method: "POST" });
    setInviteStatus("邀请已撤销，原邀请码不能再使用。", false);
    invitations = await api("/api/v1/workspaces/invitations");
    renderSummary();
    renderInvitationTable();
  } catch (error) { setInviteStatus(error.message, true); }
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
  const confirmed = await askConfirmation(
    `${action}成员`,
    `确认${action}“${user.name}”的账号？`,
    `确认${action}`,
  );
  if (!confirmed) return;
  try {
    await api(`/api/v1/users/${user.user_id}`, { method: "PATCH", body: JSON.stringify({ status: nextStatus }) });
    const handoffMessage = nextStatus === "inactive" && user.role === "consultant"
      ? "如该咨询师有直属主管，客户、未完成任务和未来有效邀约已按后端规则进入主管资源池；具体客户请到客户池筛选“主管资源池”核对。"
      : nextStatus === "inactive"
        ? "该成员现有登录凭证也已失效。"
        : "该成员可以重新登录。";
    setStatus(`账号已${action}。${handoffMessage}`, false);
    await loadOrganization();
  } catch (error) { setStatus(error.message, true); }
}

function openOwnerTransferDialog() {
  const candidates = ownerTransferCandidates();
  if (!isTeamWorkspace()) {
    setOwnerTransferStatus("个人空间不能执行机构所有者交接。", true);
    return;
  }
  if (!isWorkspaceOwner()) {
    setOwnerTransferStatus("只有当前机构所有者可以执行所有权交接。", true);
    return;
  }
  if (!candidates.length) {
    setOwnerTransferStatus("当前团队没有可接收所有权的启用成员。", true);
    return;
  }
  document.getElementById("ownerTransferForm").reset();
  document.getElementById("ownerTransferTarget").innerHTML = ownerTransferTargetOptions();
  document.getElementById("ownerTransferDialogWorkspace").textContent = currentUser.workspace_name;
  document.getElementById("ownerTransferDialogCurrentOwner").textContent = `${currentUser.name} · ${roleLabels[currentUser.role] || currentUser.role}`;
  document.getElementById("ownerTransferConfirmHint").textContent = `请输入完整机构名称“${currentUser.workspace_name}”后才能提交。`;
  document.getElementById("ownerTransferError").textContent = "";
  validateOwnerTransferForm();
  document.getElementById("ownerTransferDialog").showModal();
}

function validateOwnerTransferForm() {
  const targetId = document.getElementById("ownerTransferTarget").value;
  const confirmName = document.getElementById("ownerTransferConfirmName").value.trim();
  const ready = Boolean(targetId) && confirmName === currentUser?.workspace_name;
  document.getElementById("ownerTransferSubmitBtn").disabled = !ready;
}

function showAccessDenied(message = "当前账号没有管理权限。", title = "当前账号没有管理权限") {
  document.getElementById("adminContent").classList.add("hidden");
  document.getElementById("accessDenied").classList.remove("hidden");
  document.getElementById("accessDeniedTitle").textContent = title;
  document.getElementById("accessDeniedMessage").textContent = message;
}

async function submitOwnerTransfer(event) {
  event.preventDefault();
  const button = document.getElementById("ownerTransferSubmitBtn");
  const targetId = document.getElementById("ownerTransferTarget").value;
  const target = users.find((user) => user.user_id === targetId);
  if (!target) {
    document.getElementById("ownerTransferError").textContent = "请选择当前团队内启用成员。";
    return;
  }
  button.disabled = true;
  document.getElementById("ownerTransferError").textContent = "";
  setOwnerTransferStatus("正在提交所有者交接...");
  try {
    const result = await api("/api/v1/workspaces/owner-transfer", {
      method: "POST",
      body: JSON.stringify({
        new_owner_user_id: target.user_id,
        confirm_workspace_name: document.getElementById("ownerTransferConfirmName").value,
      }),
    });
    document.getElementById("ownerTransferDialog").close();
    currentUser = await api("/api/v1/users/me");
    localStorage.setItem("eduAiUser", JSON.stringify(currentUser));
    if (globalThis.AppWorkspaceNav?.refresh) await globalThis.AppWorkspaceNav.refresh();
    const successMessage = `机构所有者已交接给 ${result.new_owner_name}。当前账号已立即失去所有者专属权限。`;
    setStatus(successMessage, false);
    setOwnerTransferStatus(successMessage, false);
    if (!canAccessOrganizationSettings()) {
      showAccessDenied(`${successMessage} 当前账号没有组织管理入口权限。`);
      return;
    }
    await loadOrganization();
  } catch (error) {
    document.getElementById("ownerTransferError").textContent = error.message;
    setOwnerTransferStatus(error.message, true);
    validateOwnerTransferForm();
  } finally {
    if (document.getElementById("ownerTransferDialog").open) validateOwnerTransferForm();
  }
}

function askConfirmation(title, message, okText = "确认") {
  const dialog = document.getElementById("confirmDialog");
  document.getElementById("confirmTitle").textContent = title;
  document.getElementById("confirmMessage").textContent = message;
  document.getElementById("confirmOkBtn").textContent = okText;
  dialog.showModal();
  return new Promise((resolve) => {
    confirmResolver = resolve;
  });
}

function settleConfirmation(value) {
  document.getElementById("confirmDialog").close();
  if (confirmResolver) confirmResolver(value);
  confirmResolver = null;
}

document.getElementById("userTableBody").addEventListener("click", (event) => {
  const button = event.target.closest("button");
  if (!button || button.disabled) return;
  const id = button.dataset.edit || button.dataset.password || button.dataset.toggleStatus || button.dataset.supervisor;
  const user = users.find((item) => item.user_id === id);
  if (!user) return;
  if (button.dataset.edit) openUserDialog(user);
  if (button.dataset.supervisor) openSupervisorDialog(user);
  if (button.dataset.password) openPasswordDialog(user);
  if (button.dataset.toggleStatus) toggleStatus(user);
});

document.getElementById("invitationTableBody").addEventListener("click", (event) => {
  const button = event.target.closest("[data-revoke-invitation]");
  if (!button || button.disabled) return;
  revokeInvitation(button.dataset.revokeInvitation);
});

document.querySelectorAll("#searchInput, #roleFilter, #statusFilter, #bindingFilter").forEach((element) => element.addEventListener("input", renderTable));
document.getElementById("createBtn").addEventListener("click", () => openUserDialog());
document.getElementById("refreshBtn").addEventListener("click", () => loadOrganization().catch((error) => setStatus(error.message, true)));
document.getElementById("userRole").addEventListener("change", () => syncUserSupervisorField());
document.getElementById("inviteRole").addEventListener("change", renderSupervisorOptions);
document.getElementById("inviteForm").addEventListener("submit", createInvitation);
document.getElementById("userForm").addEventListener("submit", saveUser);
document.getElementById("passwordForm").addEventListener("submit", resetPassword);
document.getElementById("supervisorForm").addEventListener("submit", saveSupervisor);
document.getElementById("openOwnerTransferBtn").addEventListener("click", openOwnerTransferDialog);
document.getElementById("ownerTransferForm").addEventListener("submit", submitOwnerTransfer);
document.getElementById("ownerTransferTarget").addEventListener("change", validateOwnerTransferForm);
document.getElementById("ownerTransferConfirmName").addEventListener("input", validateOwnerTransferForm);
document.getElementById("showPassword").addEventListener("change", (event) => { document.getElementById("userPassword").type = event.target.checked ? "text" : "password"; });
document.getElementById("showNewPassword").addEventListener("change", (event) => { document.getElementById("newPassword").type = event.target.checked ? "text" : "password"; });
document.querySelectorAll("[data-close-user]").forEach((button) => button.addEventListener("click", () => document.getElementById("userDialog").close()));
document.querySelectorAll("[data-close-password]").forEach((button) => button.addEventListener("click", () => document.getElementById("passwordDialog").close()));
document.querySelectorAll("[data-close-supervisor]").forEach((button) => button.addEventListener("click", () => document.getElementById("supervisorDialog").close()));
document.querySelectorAll("[data-close-owner-transfer]").forEach((button) => button.addEventListener("click", () => document.getElementById("ownerTransferDialog").close()));
document.getElementById("confirmForm").addEventListener("submit", (event) => {
  event.preventDefault();
  settleConfirmation(true);
});
document.querySelectorAll("[data-confirm-cancel]").forEach((button) => button.addEventListener("click", () => settleConfirmation(false)));

async function initialize() {
  const page = document.querySelector(".user-admin-page");
  try {
    if (!token) throw new Error("未登录");
    currentUser = await api("/api/v1/users/me");
    if (!canAccessOrganizationSettings()) throw new Error("无管理权限");
    document.getElementById("systemAdminLink")?.classList.toggle("hidden", currentUser.role !== "admin");
    document.getElementById("workspaceNotice").textContent = isTeamWorkspace()
      ? `${currentUser.workspace_name} · 团队空间：可管理成员、邀请和直属主管。`
      : "当前是个人空间：只能查看个人空间身份，不能创建团队邀请或成员。";
    document.getElementById("inviteForm").classList.toggle("hidden", !isTeamWorkspace());
    page.classList.remove("access-checking");
    await loadOrganization();
  } catch (error) {
    page.classList.remove("access-checking");
    if (error.message === "未登录") {
      showAccessDenied("请先登录后再进入组织设置。", "尚未登录");
    } else if (currentUser && canAccessOrganizationSettings()) {
      showAccessDenied(
        `账号权限校验已通过，但组织数据加载失败：${error.message}。请刷新页面；如果仍然出现，请检查当前服务是否已更新。`,
        "组织数据加载失败",
      );
    } else {
      showAccessDenied("当前账号没有组织管理权限。");
    }
  }
}

initialize();
