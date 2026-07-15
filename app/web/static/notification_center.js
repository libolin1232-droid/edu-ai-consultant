const token = localStorage.getItem("eduAiToken") || "";
const managerRoles = new Set(["principal", "consultant_manager", "admin"]);
const sceneLabels = { overdue_followup: "逾期跟进", appointment_reminder: "邀约前提醒", appointment_recovery: "爽约挽回", manager_daily_report: "主管日报" };
const statusLabels = { preview: "预览", sent: "已发送", failed: "失败", skipped: "已跳过" };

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

function selectedScenes() {
  return [...document.querySelectorAll('.scene-picker input:checked')].map((item) => item.value);
}

function actionHref(item) {
  if (item.source_type === "appointment") return "/followup-calendar";
  if (item.source_type === "manager_dashboard") return "/manager-dashboard";
  return "/task-center";
}

function renderCandidates(items) {
  document.getElementById("candidateMetric").textContent = String(items.length);
  document.getElementById("blockedMetric").textContent = String(items.filter((item) => !item.can_send).length);
  const container = document.getElementById("candidateList");
  if (!items.length) {
    container.className = "notification-list empty-state";
    container.textContent = "当前条件下没有需要发送的通知";
    return;
  }
  container.className = "notification-list";
  container.innerHTML = items.map((item) => `
    <article class="notification-card">
      <header>
        <div><span class="scene-tag">${escapeHtml(sceneLabels[item.scene] || item.scene)}</span><h3>${escapeHtml(item.title)}</h3></div>
        <a href="${actionHref(item)}">查看业务</a>
      </header>
      <p>${escapeHtml(item.content)}</p>
      <div class="notification-meta ${item.can_send ? "" : "blocked"}">接收人：${escapeHtml(item.recipient_name)} · ${item.can_send ? "飞书账号已绑定" : escapeHtml(item.blocked_reason)}</div>
    </article>`).join("");
}

function renderDeliveries(items) {
  document.getElementById("historyMetric").textContent = String(items.length);
  const container = document.getElementById("deliveryList");
  if (!items.length) {
    container.className = "delivery-list empty-state";
    container.textContent = "暂无通知记录";
    return;
  }
  container.className = "delivery-list";
  container.innerHTML = items.map((item) => `
    <div class="delivery-row">
      <div class="delivery-main"><strong>${escapeHtml(item.title)}</strong><small>${escapeHtml(sceneLabels[item.scene] || item.scene)} · ${new Date(item.created_at).toLocaleString("zh-CN")}${item.error_message ? ` · ${escapeHtml(item.error_message)}` : ""}</small></div>
      <span class="status-tag status-${escapeHtml(item.status)}">${escapeHtml(statusLabels[item.status] || item.status)}</span>
    </div>`).join("");
}

function setStatus(message, isError = false) {
  const element = document.getElementById("statusMessage");
  element.textContent = message;
  element.classList.toggle("error", isError);
}

async function loadConfig() {
  const config = await api("/api/v1/notifications/config");
  document.getElementById("modeMetric").textContent = config.live_ready ? "真实发送" : "安全预览";
  document.getElementById("sendLiveBtn").disabled = !config.live_ready;
}

async function loadDeliveries() {
  renderDeliveries(await api("/api/v1/notifications/deliveries?limit=100"));
}

async function preview() {
  const scenes = selectedScenes();
  if (!scenes.length) return setStatus("请至少选择一个通知场景。", true);
  setStatus("正在生成通知预览…");
  try {
    const items = await api("/api/v1/notifications/preview", { method: "POST", body: JSON.stringify({ scenes }) });
    renderCandidates(items);
    setStatus(`已生成 ${items.length} 条通知，其中 ${items.filter((item) => !item.can_send).length} 条尚未绑定真实飞书账号。`);
  } catch (error) { setStatus(error.message, true); }
}

async function dispatch(confirmLive) {
  const scenes = selectedScenes();
  if (!scenes.length) return setStatus("请至少选择一个通知场景。", true);
  if (confirmLive && !window.confirm("确认向已绑定的真实飞书账号发送本批通知？")) return;
  setStatus(confirmLive ? "正在发送…" : "正在记录预览…");
  try {
    const result = await api("/api/v1/notifications/dispatch", { method: "POST", body: JSON.stringify({ scenes, confirm_live: confirmLive }) });
    setStatus(`本次共 ${result.total} 条：发送 ${result.sent}，预览 ${result.previewed}，跳过 ${result.skipped}，失败 ${result.failed}。`);
    await loadDeliveries();
  } catch (error) { setStatus(error.message, true); }
}

async function initialize() {
  const page = document.querySelector(".notification-page");
  try {
    if (!token) throw new Error("未登录");
    const user = await api("/api/v1/users/me");
    if (!managerRoles.has(user.role)) throw new Error("无管理权限");
    document.getElementById("systemAdminLink")?.classList.toggle("hidden", user.role !== "admin");
    page.classList.remove("access-checking");
    await Promise.all([loadConfig(), loadDeliveries()]);
    await preview();
  } catch (error) {
    page.classList.remove("access-checking");
    document.getElementById("notificationContent").classList.add("hidden");
    document.getElementById("accessDenied").classList.remove("hidden");
  }
}

document.getElementById("previewBtn").addEventListener("click", preview);
document.getElementById("recordPreviewBtn").addEventListener("click", () => dispatch(false));
document.getElementById("sendLiveBtn").addEventListener("click", () => dispatch(true));
document.getElementById("refreshBtn").addEventListener("click", initialize);
initialize();
