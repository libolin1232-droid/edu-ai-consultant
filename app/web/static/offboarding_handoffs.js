const state = {
  token: localStorage.getItem("eduAiToken") || "",
  currentUser: null,
  handoffs: [],
};

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatDateTime(value) {
  return value ? new Date(value).toLocaleString("zh-CN") : "未记录";
}

function stageLabel(stage) {
  const labels = {
    new_lead: "新线索",
    first_contact: "首次接触",
    contacted_wait_invite: "待邀约",
    contacted_wait_trial: "已沟通待试听",
    invited_wait_visit: "待到访",
    visited_wait_trial: "待试听",
    trial_wait_plan: "待方案",
    quoted_wait_close: "待成交",
    won: "已成交",
    paused: "暂缓",
    lost: "已流失",
  };
  return labels[stage] || stage || "未知阶段";
}

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2400);
}

async function api(path) {
  const response = await fetch(path, {
    headers: state.token ? { Authorization: `Bearer ${state.token}` } : {},
  });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new Error(data?.detail || `请求失败：${response.status}`);
  return data;
}

function canView(user) {
  return Boolean(user?.is_workspace_owner)
    || ["consultant_manager", "principal", "admin"].includes(user?.role);
}

function showAccessDenied(title, message) {
  document.querySelector(".handoff-page").classList.remove("access-checking");
  $("accessDeniedTitle").textContent = title;
  $("accessDeniedMessage").textContent = message;
  $("accessDenied").classList.remove("hidden");
  $("handoffContent").classList.add("hidden");
}

function renderSummary() {
  const total = (field) => state.handoffs.reduce((sum, item) => sum + Number(item[field] || 0), 0);
  $("batchMetric").textContent = state.handoffs.length;
  $("customerMetric").textContent = total("customer_count");
  $("taskMetric").textContent = total("pending_task_count");
  $("appointmentMetric").textContent = total("active_appointment_count");
  $("ledgerCount").textContent = `${state.handoffs.length} 批`;
}

function renderRows() {
  if (!state.handoffs.length) {
    $("handoffRows").innerHTML = `<tr><td colspan="8" class="empty-state">当前没有离职交接批次。</td></tr>`;
    return;
  }
  $("handoffRows").innerHTML = state.handoffs.map((item) => `
    <tr>
      <td><strong>${escapeHtml(item.departed_user_name)}</strong></td>
      <td>${escapeHtml(item.receiving_manager_name)}</td>
      <td>${item.customer_count}</td>
      <td>${item.pending_task_count}</td>
      <td>${item.active_appointment_count}</td>
      <td>${escapeHtml(item.triggered_by_name)}</td>
      <td>${escapeHtml(formatDateTime(item.created_at))}</td>
      <td><button type="button" data-handoff-id="${item.handoff_id}">查看明细</button></td>
    </tr>
  `).join("");
  $("handoffRows").querySelectorAll("[data-handoff-id]").forEach((button) => {
    button.addEventListener("click", () => openDetail(button.dataset.handoffId));
  });
}

async function loadHandoffs() {
  $("statusMessage").textContent = "正在读取交接台账…";
  state.handoffs = await api("/api/v1/users/offboarding-handoffs?limit=100");
  renderSummary();
  renderRows();
  $("statusMessage").textContent = state.handoffs.length
    ? "台账只记录已完成的原子交接；任何中途失败都不会留下部分迁移。"
    : "停用有直属主管的咨询师后，系统会在这里生成交接批次。";
}

async function openDetail(handoffId) {
  const detail = await api(`/api/v1/users/offboarding-handoffs/${handoffId}`);
  $("handoffDialogTitle").textContent = `${detail.departed_user_name} · 交接明细`;
  $("handoffContext").innerHTML = `
    <div><span>接收主管</span><strong>${escapeHtml(detail.receiving_manager_name)}</strong></div>
    <div><span>交接客户</span><strong>${detail.customer_count}</strong></div>
    <div><span>迁移任务 / 邀约</span><strong>${detail.pending_task_count} / ${detail.active_appointment_count}</strong></div>
    <div><span>交接时间</span><strong>${escapeHtml(formatDateTime(detail.created_at))}</strong></div>
  `;
  $("handoffDetailRows").innerHTML = detail.items.length
    ? detail.items.map((item) => `
      <tr>
        <td><strong>${escapeHtml(item.customer_name)}</strong></td>
        <td>${escapeHtml(stageLabel(item.stage_at_handoff))}</td>
        <td>${escapeHtml(stageLabel(item.current_stage))}</td>
        <td>${escapeHtml(item.receiving_manager_name)}</td>
        <td>${escapeHtml(item.current_owner_name)}</td>
        <td>${item.pending_tasks_moved}</td>
        <td>${item.active_appointments_moved}</td>
        <td><a href="/customer-detail?customerId=${encodeURIComponent(item.customer_id)}">打开</a></td>
      </tr>
    `).join("")
    : `<tr><td colspan="8" class="empty-state">该成员离职时没有负责客户。</td></tr>`;
  $("handoffDialog").showModal();
}

function closeDialog() {
  $("handoffDialog").close();
}

$("refreshBtn").addEventListener("click", () => {
  loadHandoffs().then(() => toast("交接台账已刷新。")).catch((error) => toast(error.message));
});
$("closeDialogBtn").addEventListener("click", closeDialog);
$("closeDialogFooterBtn").addEventListener("click", closeDialog);
$("handoffDialog").addEventListener("click", (event) => {
  if (event.target === $("handoffDialog")) closeDialog();
});

async function initialize() {
  if (!state.token) {
    showAccessDenied("请先登录", "返回工作台登录后再查看离职交接台账。");
    return;
  }
  state.currentUser = await api("/api/v1/users/me");
  if (!canView(state.currentUser)) {
    showAccessDenied("当前账号没有管理权限", "离职交接台账仅向主管、校长、管理员和机构所有者开放。");
    return;
  }
  document.querySelector(".handoff-page").classList.remove("access-checking");
  $("accessDenied").classList.add("hidden");
  $("handoffContent").classList.remove("hidden");
  await loadHandoffs();
}

initialize().catch((error) => showAccessDenied("台账加载失败", error.message));
