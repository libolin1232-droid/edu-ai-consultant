const state = {
  token: localStorage.getItem("eduAiToken") || "",
  data: null,
  filter: "all",
};

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(window.location.search);
const requestedFilter = params.get("filter");
const requestedTaskId = params.get("taskId");

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2600);
}

async function api(path, options = {}) {
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new Error(data?.detail || `请求失败：${response.status}`);
  return data;
}

function stageLabel(stage) {
  const labels = {
    new_lead: "新线索",
    first_contact: "首次接触",
    contacted_wait_invite: "待邀约",
    invited_wait_visit: "待到访",
    visited_wait_trial: "待试听",
    trial_wait_plan: "待方案",
    quoted_wait_close: "待成交",
    won: "已成交",
    paused: "暂缓",
    lost: "已流失",
  };
  return labels[stage] || stage || "未记录";
}

function typeLabel(type) {
  const labels = {
    first_touch: "首次触达",
    overdue_followup: "超期跟进",
    today_followup: "今日跟进",
    appointment_recovery: "邀约挽回",
    schedule_trial: "安排试听",
    plan_after_trial: "试听后方案",
    close_quote: "成交推进",
    weekly_maintenance: "成交后维护",
    pause_reactivation: "暂缓恢复",
    lost_reactivation: "流失重新激活",
    manual_task: "杂项任务",
  };
  return labels[type] || type;
}

function priorityLabel(priority) {
  return priority === "high" ? "高优先级" : priority === "medium" ? "中优先级" : "低优先级";
}

function formatDateTime(value) {
  if (!value) return "未指定时间";
  return new Date(value).toLocaleString("zh-CN");
}

function visibleTasks() {
  const items = state.data?.items || [];
  if (state.filter === "all") return items;
  if (state.filter === "high") return items.filter((item) => item.priority === "high");
  if (state.filter === "overdue") return items.filter((item) => item.is_overdue);
  if (state.filter === "close") return items.filter((item) => ["plan_after_trial", "close_quote"].includes(item.task_type));
  return items.filter((item) => item.task_type === state.filter);
}

function renderSummary() {
  const data = state.data || {};
  $("totalTasks").textContent = data.total || 0;
  $("highTasks").textContent = data.high_count || 0;
  $("overdueTasks").textContent = data.overdue_count || 0;
  $("recoveryTasks").textContent = data.appointment_recovery_count || 0;
}

function renderTasks() {
  const list = $("taskList");
  const items = visibleTasks();
  if (!items.length) {
    list.innerHTML = `<div class="empty-state">当前筛选下没有跨天风险或积压任务。</div>`;
    return;
  }
  list.innerHTML = items
    .map((item) => {
      const titleLine = item.customer_id
        ? `${item.title}：${item.parent_name} · ${item.student_grade}${item.intent_subject}`
        : `${item.title}：独立待办`;
      const isOutcomeTask = item.task_type === "close_quote";
      const actionHref = isOutcomeTask
        ? `/customer-detail?customerId=${item.customer_id}&action=outcome`
        : `/followup-workbench?customerId=${item.customer_id}&taskId=${encodeURIComponent(item.task_id)}`;
      const customerActions = item.customer_id
        ? `
            <a href="${actionHref}">${isOutcomeTask ? "登记客户结果" : "去处理"}</a>
            <a class="secondary" href="/customer-detail?customerId=${item.customer_id}">看详情</a>
          `
        : "";
      const canResolveDirectly = ["manual_task", "appointment_recovery"].includes(item.task_type);
      const resolveAction = canResolveDirectly
        ? `<button class="resolve-btn" data-task-id="${item.task_id}" data-task-type="${item.task_type}" type="button">${item.task_type === "appointment_recovery" ? "完成挽回" : "提交执行结果"}</button>`
        : "";
      return `
        <article class="task-item ${item.priority} ${item.is_overdue ? "overdue" : ""} ${item.task_id === requestedTaskId ? "focused" : ""}" data-task-id="${item.task_id}">
          <div class="task-main">
            <span>${typeLabel(item.task_type)} · ${priorityLabel(item.priority)} · ${stageLabel(item.current_stage)}</span>
            <strong>${titleLine}</strong>
            <p class="task-reason">${item.reason}</p>
            <div class="task-meta">建议动作：${item.suggested_action} · 时间：${formatDateTime(item.due_at)}</div>
          </div>
          <div class="task-action">
            ${customerActions}
            ${resolveAction}
            <button class="defer-btn ghost" data-task-id="${item.task_id}" type="button">${item.task_type === "appointment_recovery" ? "安排稍后" : "稍后"}</button>
          </div>
        </article>
      `;
    })
    .join("");
  list.querySelectorAll(".resolve-btn").forEach((button) => {
    button.addEventListener("click", () => resolveTask(button.dataset.taskId, button.dataset.taskType).catch((error) => toast(error.message)));
  });
  list.querySelectorAll(".defer-btn").forEach((button) => {
    button.addEventListener("click", () => deferTask(button.dataset.taskId).catch((error) => toast(error.message)));
  });
}

async function resolveTask(taskId, taskType) {
  const isRecovery = taskType === "appointment_recovery";
  const isManualTask = taskType === "manual_task";
  const isWeeklyMaintenance = taskType === "weekly_maintenance";
  const notes = window.prompt(
    isRecovery
      ? "请填写挽回处理结果（必填）："
      : isManualTask
        ? "请填写任务执行结果（必填）："
        : isWeeklyMaintenance
          ? "请填写本周维护结果、学习反馈或其他科目需求（必填）："
        : "处理备注（可留空）：",
    "",
  );
  if (notes === null) return;
  if (isRecovery && !notes.trim()) throw new Error("完成邀约挽回时请填写处理结果。");
  if (isManualTask && !notes.trim()) throw new Error("完成主管下发任务时请填写执行结果。");
  if (isWeeklyMaintenance && !notes.trim()) throw new Error("完成成交客户维护时请填写本周沟通结果。");
  await api(`/api/v1/tasks/${encodeURIComponent(taskId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({
      status: "resolved",
      notes: notes.trim() || null,
    }),
  });
  toast(
    isRecovery
      ? "邀约挽回已完成，主管可查看处理结果。"
      : isManualTask
        ? "执行结果已提交，主管可在任务台账查看。"
        : "任务已标记为已处理。",
  );
  await loadTasks();
}

async function deferTask(taskId) {
  const notes = window.prompt("稍后处理原因（可留空）：", "");
  if (notes === null) return;
  const resumeAt = new Date();
  resumeAt.setDate(resumeAt.getDate() + 1);
  resumeAt.setHours(9, 0, 0, 0);
  await api(`/api/v1/tasks/${encodeURIComponent(taskId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({
      status: "deferred",
      notes: notes.trim() || null,
      resume_at: resumeAt.toISOString(),
    }),
  });
  toast("任务已放到明天 09:00 后再提醒。");
  await loadTasks();
}

async function loadTasks() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  state.data = await api("/api/v1/tasks");
  renderSummary();
  renderTasks();
  if (requestedTaskId) {
    document.querySelector(`[data-task-id="${requestedTaskId}"]`)?.scrollIntoView({ block: "center" });
  }
}

$("refreshBtn").addEventListener("click", () => loadTasks().catch((error) => toast(error.message)));
document.querySelectorAll(".filter-btn").forEach((button) => {
  button.addEventListener("click", () => {
    document.querySelectorAll(".filter-btn").forEach((item) => item.classList.remove("active"));
    button.classList.add("active");
    state.filter = button.dataset.filter;
    renderTasks();
  });
});

if (["all", "high", "overdue", "appointment_recovery", "close"].includes(requestedFilter)) {
  state.filter = requestedFilter;
  document.querySelectorAll(".filter-btn").forEach((button) => {
    button.classList.toggle("active", button.dataset.filter === requestedFilter);
  });
}

loadTasks().catch((error) => toast(error.message));
