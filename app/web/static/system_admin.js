const token = localStorage.getItem("eduAiToken") || "";
const escapeHtml = window.AppShared?.escapeHtml || ((value) => String(value ?? ""));
const statusLabels = { ok: "正常", warning: "需注意", error: "异常" };
const actionLabels = {
  "user.create": "新增员工账号",
  "user.update": "修改员工账号",
  "user.reset_password": "重置员工密码",
  "user.update_feishu_binding": "修改飞书绑定",
  "customer.save_outcome": "登记客户结果",
  "customer.import": "导入客户",
  "customer.revert_import_batch": "撤回客户导入",
  "knowledge.review": "审核知识",
  "knowledge.publish": "发布知识",
  "knowledge.revert_batch": "撤回知识批次",
};
const entityLabels = {
  user: "员工账号",
  customer: "客户",
  customer_import_batch: "客户导入批次",
  knowledge_item: "知识条目",
  knowledge_batch: "知识导入批次",
  knowledge_item_set: "知识条目集合",
};

let errors = [];
let audits = [];

async function api(path) {
  const response = await fetch(path, { headers: { Authorization: `Bearer ${token}` } });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `请求失败（${response.status}）`);
  }
  return response.json();
}

function formatDate(value) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "-" : date.toLocaleString("zh-CN", { hour12: false });
}

function renderStatus(status) {
  const issues = status.checks.filter((item) => item.status !== "ok");
  const overall = document.getElementById("overallMetric");
  overall.textContent = statusLabels[status.overall_status] || status.overall_status;
  overall.className = `metric-${status.overall_status}`;
  document.getElementById("environmentMetric").textContent = status.environment || "-";
  document.getElementById("issueMetric").textContent = String(issues.length);
  document.getElementById("generatedAt").textContent = `检查时间：${formatDate(status.generated_at)}`;
  document.getElementById("checkList").innerHTML = status.checks.map((check) => `
    <article class="check-item check-${escapeHtml(check.status)}">
      <span class="status-mark" aria-hidden="true"></span>
      <div>
        <div class="check-title"><strong>${escapeHtml(check.name)}</strong><span>${escapeHtml(statusLabels[check.status] || check.status)}</span></div>
        <p>${escapeHtml(check.message)}</p>
      </div>
    </article>`).join("");
}

function renderErrors() {
  const query = document.getElementById("errorSearch").value.trim().toLowerCase();
  const filtered = errors.filter((item) => [item.request_id, item.path, item.method, item.actor_name, item.error_type, item.safe_message]
    .some((value) => String(value || "").toLowerCase().includes(query)));
  const body = document.getElementById("errorTableBody");
  if (!filtered.length) {
    body.innerHTML = `<tr><td colspan="5" class="empty-state">${errors.length ? "没有符合条件的系统错误。" : "暂无系统错误记录，当前没有未处理异常。"}</td></tr>`;
    return;
  }
  body.innerHTML = filtered.map((item) => `
    <tr>
      <td class="date-cell">${escapeHtml(formatDate(item.created_at))}</td>
      <td><code>${escapeHtml(item.request_id)}</code></td>
      <td><span class="method-tag">${escapeHtml(item.method)}</span><code>${escapeHtml(item.path)}</code></td>
      <td>${escapeHtml(item.actor_name || "未登录用户")}</td>
      <td><strong>${escapeHtml(item.error_type)}</strong><span class="secondary-text">${escapeHtml(item.safe_message)}</span></td>
    </tr>`).join("");
}

function renderAudits() {
  const query = document.getElementById("auditSearch").value.trim().toLowerCase();
  const filtered = audits.filter((item) => [item.actor_name, item.action, actionLabels[item.action], item.entity_type, entityLabels[item.entity_type], item.entity_id, item.summary]
    .some((value) => String(value || "").toLowerCase().includes(query)));
  const body = document.getElementById("auditTableBody");
  if (!filtered.length) {
    body.innerHTML = `<tr><td colspan="5" class="empty-state">${audits.length ? "没有符合条件的操作记录。" : "暂无关键操作记录。"}</td></tr>`;
    return;
  }
  body.innerHTML = filtered.map((item) => `
    <tr>
      <td class="date-cell">${escapeHtml(formatDate(item.created_at))}</td>
      <td>${escapeHtml(item.actor_name || "系统")}</td>
      <td><strong>${escapeHtml(actionLabels[item.action] || item.action)}</strong><code>${escapeHtml(item.action)}</code></td>
      <td>${escapeHtml(entityLabels[item.entity_type] || item.entity_type)}${item.entity_id ? `<code>${escapeHtml(item.entity_id)}</code>` : ""}</td>
      <td>${escapeHtml(item.summary)}</td>
    </tr>`).join("");
}

function selectTab(tabName) {
  const showErrors = tabName === "errors";
  document.getElementById("errorsPanel").classList.toggle("hidden", !showErrors);
  document.getElementById("auditsPanel").classList.toggle("hidden", showErrors);
  document.getElementById("errorsTab").classList.toggle("active", showErrors);
  document.getElementById("auditsTab").classList.toggle("active", !showErrors);
  document.getElementById("errorsTab").setAttribute("aria-selected", String(showErrors));
  document.getElementById("auditsTab").setAttribute("aria-selected", String(!showErrors));
}

async function loadSystemData() {
  const message = document.getElementById("statusMessage");
  message.textContent = "正在刷新系统状态和记录...";
  message.classList.remove("error");
  try {
    const [status, errorRows, auditRows] = await Promise.all([
      api("/api/v1/system/status"),
      api("/api/v1/system/errors?limit=200"),
      api("/api/v1/system/audit-logs?limit=200"),
    ]);
    errors = errorRows;
    audits = auditRows;
    renderStatus(status);
    document.getElementById("errorCount").textContent = String(errors.length);
    document.getElementById("auditCount").textContent = String(audits.length);
    renderErrors();
    renderAudits();
    message.textContent = "系统状态和记录已更新。";
  } catch (error) {
    message.textContent = error.message;
    message.classList.add("error");
  }
}

async function initialize() {
  const page = document.querySelector(".system-admin-page");
  try {
    if (!token) throw new Error("未登录");
    const currentUser = await api("/api/v1/users/me");
    if (currentUser.role !== "admin") throw new Error("无系统管理权限");
    page.classList.remove("access-checking");
    await loadSystemData();
  } catch (error) {
    page.classList.remove("access-checking");
    document.getElementById("systemContent").classList.add("hidden");
    document.getElementById("accessDenied").classList.remove("hidden");
  }
}

document.getElementById("refreshBtn").addEventListener("click", loadSystemData);
document.getElementById("errorsTab").addEventListener("click", () => selectTab("errors"));
document.getElementById("auditsTab").addEventListener("click", () => selectTab("audits"));
document.getElementById("errorSearch").addEventListener("input", renderErrors);
document.getElementById("auditSearch").addEventListener("input", renderAudits);

initialize();
