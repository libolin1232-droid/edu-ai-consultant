const token = localStorage.getItem("eduAiToken") || "";
const managerRoles = new Set(["principal", "consultant_manager", "admin"]);
const sceneLabels = { overdue_followup: "逾期跟进", appointment_reminder: "邀约前提醒", appointment_recovery: "爽约挽回", manager_daily_report: "主管日报" };
const statusLabels = { preview: "预览", sent: "已发送", failed: "失败", skipped: "已跳过" };
let lastCandidates = [];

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
  if (item.action_url) return item.action_url;
  if (item.source_type === "appointment") return "/followup-calendar";
  if (item.source_type === "manager_dashboard") return "/manager-dashboard";
  return "/task-center";
}

function renderCandidates(items) {
  lastCandidates = items;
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
        <div><span class="scene-tag">${escapeHtml(sceneLabels[item.scene] || item.scene)} · ${item.message_type === "interactive" ? "飞书卡片" : "文本"}</span><h3>${escapeHtml(item.title)}</h3></div>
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

function setStatus(message, type = "") {
  const element = document.getElementById("statusMessage");
  element.textContent = message;
  element.classList.toggle("error", type === "error");
  element.classList.toggle("warning", type === "warning");
}

function candidateName(recipientUserId) {
  return lastCandidates.find((item) => item.recipient_user_id === recipientUserId)?.recipient_name || "未知接收人";
}

function renderDispatchDetails(result) {
  const container = document.getElementById("dispatchDetails");
  const notable = result.items.filter((item) => item.status === "skipped" || item.status === "failed");
  if (!notable.length) {
    container.classList.add("hidden");
    container.innerHTML = "";
    return;
  }
  container.innerHTML = `
    <strong>${result.failed ? "以下通知发送失败或被跳过：" : "以下通知未重复发送："}</strong>
    <ul>${notable.map((item) => `
      <li>${escapeHtml(candidateName(item.recipient_user_id))} · ${escapeHtml(item.title)}：${escapeHtml(item.error_message || statusLabels[item.status] || item.status)}</li>
    `).join("")}</ul>`;
  container.classList.remove("hidden");
}

async function loadConfig() {
  const config = await api("/api/v1/notifications/config");
  document.getElementById("modeMetric").textContent = config.live_ready
    ? config.interactive_cards_ready ? "真实卡片" : "真实文本"
    : config.interactive_cards_ready ? "卡片预览" : "安全预览";
  document.getElementById("sendLiveBtn").disabled = !config.live_ready;
}

async function loadDeliveries() {
  renderDeliveries(await api("/api/v1/notifications/deliveries?limit=100"));
}

async function preview(focusResults = false) {
  const scenes = selectedScenes();
  if (!scenes.length) return setStatus("请至少选择一个通知场景。", "error");
  setStatus("正在生成通知预览…");
  document.getElementById("dispatchDetails").classList.add("hidden");
  try {
    const items = await api("/api/v1/notifications/preview", { method: "POST", body: JSON.stringify({ scenes }) });
    renderCandidates(items);
    const blocked = items.filter((item) => !item.can_send);
    const reasons = [...new Set(blocked.map((item) => item.blocked_reason).filter(Boolean))];
    setStatus(
      items.length
        ? `已在下方生成 ${items.length} 条完整预览；当前可发送 ${items.length - blocked.length} 条，受限 ${blocked.length} 条${reasons.length ? `（${reasons.join("；")}）` : ""}。`
        : "当前业务数据没有形成需要发送的通知。",
      blocked.length ? "warning" : "",
    );
    if (focusResults) {
      document.getElementById("candidateList").scrollIntoView({ behavior: "smooth", block: "start" });
    }
  } catch (error) { setStatus(error.message, "error"); }
}

async function dispatch(confirmLive) {
  const scenes = selectedScenes();
  if (!scenes.length) return setStatus("请至少选择一个通知场景。", "error");
  if (confirmLive && !window.confirm("确认向已绑定的真实飞书账号发送本批通知？")) return;
  setStatus(confirmLive ? "正在发送…" : "正在记录预览…");
  try {
    const result = await api("/api/v1/notifications/dispatch", { method: "POST", body: JSON.stringify({ scenes, confirm_live: confirmLive }) });
    renderDispatchDetails(result);
    const summary = `本次共 ${result.total} 条：发送 ${result.sent}，预览 ${result.previewed}，跳过 ${result.skipped}，失败 ${result.failed}。`;
    setStatus(
      result.skipped === result.total && result.total > 0
        ? `${summary} 本次没有重复发送，请查看下方具体原因。`
        : summary,
      result.failed ? "error" : result.skipped ? "warning" : "",
    );
    await loadDeliveries();
  } catch (error) { setStatus(error.message, "error"); }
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
    await preview(false);
  } catch (error) {
    page.classList.remove("access-checking");
    document.getElementById("notificationContent").classList.add("hidden");
    document.getElementById("accessDenied").classList.remove("hidden");
  }
}

document.getElementById("previewBtn").addEventListener("click", () => preview(true));
document.getElementById("recordPreviewBtn").addEventListener("click", () => dispatch(false));
document.getElementById("sendLiveBtn").addEventListener("click", () => dispatch(true));
document.getElementById("refreshBtn").addEventListener("click", initialize);
initialize();
