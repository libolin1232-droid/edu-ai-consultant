const state = {
  token: localStorage.getItem("eduAiToken") || "",
  data: null,
  filter: "all",
  pendingAction: null,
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
    contacted_wait_trial: "已沟通待试听",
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
    manual_task: "主管任务",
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
  openTaskActionDialog(taskId, taskType, "resolved");
}

async function deferTask(taskId) {
  const task = (state.data?.items || []).find((item) => item.task_id === taskId);
  openTaskActionDialog(taskId, task?.task_type || "", "deferred");
}

function taskActionCopy(taskType, status) {
  if (status === "deferred") {
    return {
      title: "安排稍后处理",
      label: "稍后处理原因（选填）",
      placeholder: "例如：家长今晚不方便，明早再次联系",
      hint: "确认后任务将在明天 09:00 重新出现。",
      confirm: "确认明天提醒",
    };
  }
  if (taskType === "appointment_recovery") {
    return {
      title: "完成邀约挽回",
      label: "挽回处理结果（必填）",
      placeholder: "例如：已联系家长，确认周六 10:00 重新到访",
      hint: "请记录真实处理结果，提交后主管可在挽回进度中查看。",
      confirm: "提交挽回结果",
    };
  }
  return {
    title: "提交任务执行结果",
    label: "执行结果（必填）",
    placeholder: "请填写已经完成的具体事项和结果",
    hint: "提交后主管可在任务台账中查看执行反馈。",
    confirm: "提交执行结果",
  };
}

function openTaskActionDialog(taskId, taskType, status) {
  const task = (state.data?.items || []).find((item) => item.task_id === taskId);
  if (!task) throw new Error("任务已变化，请刷新后重试。");
  const copy = taskActionCopy(taskType, status);
  state.pendingAction = { taskId, taskType, status };
  $("taskActionTitle").textContent = copy.title;
  $("taskActionContext").textContent = task.customer_id
    ? `${task.parent_name} · ${task.student_grade}${task.intent_subject}｜${task.title}`
    : task.title;
  $("taskActionNotesLabel").textContent = copy.label;
  $("taskActionNotes").value = "";
  $("taskActionNotes").placeholder = copy.placeholder;
  $("taskActionHint").textContent = copy.hint;
  $("taskActionError").textContent = "";
  $("confirmTaskActionBtn").textContent = copy.confirm;
  $("taskActionDialog").showModal();
  $("taskActionNotes").focus();
}

function closeTaskActionDialog() {
  state.pendingAction = null;
  $("taskActionDialog").close();
}

async function submitTaskAction() {
  const action = state.pendingAction;
  if (!action) return;
  const notes = $("taskActionNotes").value.trim();
  const notesRequired = action.status === "resolved";
  if (notesRequired && !notes) {
    $("taskActionError").textContent = action.taskType === "appointment_recovery"
      ? "完成邀约挽回时请填写处理结果。"
      : "完成主管下发任务时请填写执行结果。";
    return;
  }
  const resumeAt = new Date();
  if (action.status === "deferred") {
    resumeAt.setDate(resumeAt.getDate() + 1);
    resumeAt.setHours(9, 0, 0, 0);
  }
  const button = $("confirmTaskActionBtn");
  button.disabled = true;
  try {
    await api(`/api/v1/tasks/${encodeURIComponent(action.taskId)}/resolve`, {
      method: "POST",
      body: JSON.stringify({
        status: action.status,
        notes: notes || null,
        resume_at: action.status === "deferred" ? resumeAt.toISOString() : null,
      }),
    });
    closeTaskActionDialog();
    toast(
      action.status === "deferred"
        ? "任务已放到明天 09:00 后再提醒。"
        : action.taskType === "appointment_recovery"
          ? "邀约挽回已完成，主管可查看处理结果。"
          : "执行结果已提交，主管可在任务台账查看。",
    );
    await loadTasks();
  } catch (error) {
    $("taskActionError").textContent = error.message;
  } finally {
    button.disabled = false;
  }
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
$("closeTaskActionBtn").addEventListener("click", closeTaskActionDialog);
$("cancelTaskActionBtn").addEventListener("click", closeTaskActionDialog);
$("confirmTaskActionBtn").addEventListener("click", submitTaskAction);
$("taskActionDialog").addEventListener("cancel", () => {
  state.pendingAction = null;
});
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
