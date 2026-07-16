const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  followups: [],
  appointments: [],
  tasks: [],
  weekStart: startOfWeek(new Date()),
  selectedEvent: null,
};

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(window.location.search);
const focusCustomerId = params.get("customerId");
const appointmentStatusFilter = params.get("status");
const appointmentStatusLabel = params.get("label");
const defaultHours = Array.from({ length: 14 }, (_, index) => index + 8);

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

function startOfWeek(date) {
  const result = new Date(date);
  const day = result.getDay() || 7;
  result.setDate(result.getDate() - day + 1);
  result.setHours(0, 0, 0, 0);
  return result;
}

function addDays(date, days) {
  const result = new Date(date);
  result.setDate(result.getDate() + days);
  return result;
}

function isSameDate(a, b) {
  return a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();
}

function toDatetimeLocalValue(date) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function customerById(customerId) {
  return state.customers.find((item) => item.customer_id === customerId);
}

function appointmentTypeLabel(type) {
  if (type === "manual") return "杂项待办";
  if (type === "followup") return "跟进提醒";
  return type === "trial" ? "试听/测评" : "到访";
}

function statusLabel(status) {
  const labels = {
    scheduled: "待到店",
    followup_scheduled: "待跟进",
    followup_overdue: "跟进已超期",
    arrived: "已到访",
    completed: "试听完成",
    no_show: "爽约",
    cancelled: "已取消",
    rescheduled: "已改期",
    overdue: "已超时",
  };
  return labels[status] || status;
}

function isTrial(item) {
  return item.appointment_type === "trial" || item.stage_at_followup === "visited_wait_trial";
}

function normalizeAppointment(item) {
  return {
    id: item.appointment_id,
    source: "appointment",
    customer_id: item.customer_id,
    appointment_type: item.appointment_type,
    scheduled_at: item.scheduled_at,
    status: item.status,
    notes: item.result_notes || "",
    title: `${appointmentTypeLabel(item.appointment_type)} · ${statusLabel(item.status)}`,
    source_followup_id: item.source_followup_id,
  };
}

function normalizeFollowup(item) {
  const isOverdue = new Date(item.next_followup_at).getTime() < Date.now();
  return {
    id: item.followup_id,
    source: "followup",
    customer_id: item.customer_id,
    appointment_type: "followup",
    scheduled_at: item.next_followup_at,
    status: isOverdue ? "followup_overdue" : "followup_scheduled",
    notes: item.communication_summary || item.surface_feedback || "",
    title: item.next_action,
    source_followup_id: item.followup_id,
  };
}

function normalizeManualTask(item) {
  return {
    id: item.source_id,
    source: "manual_task",
    customer_id: item.customer_id,
    appointment_type: "manual",
    scheduled_at: item.due_at,
    status: item.is_overdue ? "overdue" : "scheduled",
    notes: item.reason || "",
    title: item.title,
    source_followup_id: null,
  };
}

function scheduledEvents() {
  const linkedFollowups = new Set(state.appointments.map((item) => item.source_followup_id).filter(Boolean));
  const activeFollowupTaskIds = new Set(
    (state.tasks?.items || [])
      .filter((item) => ["today_followup", "overdue_followup"].includes(item.task_type) && item.source_id)
      .map((item) => item.source_id),
  );
  const appointmentEvents = state.appointments.map(normalizeAppointment);
  const legacyFollowupEvents = state.followups
    .filter(
      (item) =>
        item.next_followup_at &&
        !linkedFollowups.has(item.followup_id) &&
        (new Date(item.next_followup_at).getTime() > Date.now() || activeFollowupTaskIds.has(item.followup_id)),
    )
    .map(normalizeFollowup);
  const manualTaskEvents = (state.tasks?.items || [])
    .filter((item) => item.task_type === "manual_task" && item.due_at && (!focusCustomerId || item.customer_id === focusCustomerId))
    .map(normalizeManualTask);
  const events = [...appointmentEvents, ...legacyFollowupEvents, ...manualTaskEvents];
  if (appointmentStatusFilter) {
    return events.filter((item) => item.source === "appointment" && item.status === appointmentStatusFilter);
  }
  return events;
}

function conflictsFor(item) {
  const target = new Date(item.scheduled_at).getTime();
  return scheduledEvents().filter((other) => {
    if (other.id === item.id) return false;
    if (!["scheduled", "rescheduled", "followup_scheduled", "followup_overdue"].includes(other.status)) return false;
    const otherTime = new Date(other.scheduled_at).getTime();
    return Math.abs(otherTime - target) < 60 * 60 * 1000;
  });
}

function eventsFor(day, hour) {
  return scheduledEvents().filter((item) => {
    const date = new Date(item.scheduled_at);
    return isSameDate(date, day) && date.getHours() === hour;
  });
}

function visibleHours() {
  const weekEnd = addDays(state.weekStart, 7);
  const eventHours = scheduledEvents()
    .filter((item) => {
      const date = new Date(item.scheduled_at);
      return date >= state.weekStart && date < weekEnd;
    })
    .map((item) => new Date(item.scheduled_at).getHours());
  if (!eventHours.length) return defaultHours;
  const start = Math.max(0, Math.min(8, Math.min(...eventHours)));
  const end = Math.min(23, Math.max(21, Math.max(...eventHours)));
  return Array.from({ length: end - start + 1 }, (_, index) => start + index);
}

function renderSummary() {
  const weekEnd = addDays(state.weekStart, 6);
  const weekEvents = scheduledEvents().filter((item) => {
    const date = new Date(item.scheduled_at);
    return date >= state.weekStart && date <= addDays(weekEnd, 1);
  });
  $("weekTotal").textContent = weekEvents.length;
  $("phoneTotal").textContent = weekEvents.filter((item) => item.source === "followup" && !isTrial(item)).length;
  $("visitTotal").textContent = weekEvents.filter((item) => item.appointment_type === "visit").length;
  $("trialTotal").textContent = weekEvents.filter((item) => item.appointment_type === "trial").length;
  $("conflictTotal").textContent = weekEvents.filter((item) => conflictsFor(item).length).length;
  const range = `${state.weekStart.toLocaleDateString("zh-CN")} - ${weekEnd.toLocaleDateString("zh-CN")}`;
  $("weekLabel").textContent = $("weekLabel").dataset.focusLabel ? `${$("weekLabel").dataset.focusLabel} · ${range}` : range;
}

function renderCalendar() {
  const grid = $("calendarGrid");
  const days = Array.from({ length: 7 }, (_, index) => addDays(state.weekStart, index));
  if (window.matchMedia("(max-width: 760px)").matches) {
    grid.className = "calendar-agenda";
    grid.innerHTML = days.map((day) => {
      const events = scheduledEvents()
        .filter((item) => isSameDate(new Date(item.scheduled_at), day))
        .sort((a, b) => new Date(a.scheduled_at) - new Date(b.scheduled_at));
      return `
        <section class="agenda-day">
          <header><strong>${day.toLocaleDateString("zh-CN", { weekday: "long", month: "2-digit", day: "2-digit" })}</strong><span>${events.length} 项</span></header>
          ${events.length ? events.map((item) => {
            const customer = customerById(item.customer_id);
            const ownerLabel = customer?.parent_name || (item.source === "manual_task" ? "独立待办" : "未知客户");
            return `<button class="agenda-event ${item.status}" data-event-id="${item.id}"><span>${new Date(item.scheduled_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}</span><strong>${ownerLabel} · ${appointmentTypeLabel(item.appointment_type)}</strong><small>${statusLabel(item.status)}</small></button>`;
          }).join("") : `<div class="agenda-empty">暂无安排</div>`}
        </section>`;
    }).join("");
    grid.querySelectorAll(".agenda-event").forEach((button) => button.addEventListener("click", () => openModal(button.dataset.eventId)));
    return;
  }
  grid.className = "calendar-grid";
  const header = [`<div class="calendar-day">时间</div>`]
    .concat(days.map((day) => `<div class="calendar-day">${day.toLocaleDateString("zh-CN", { weekday: "short", month: "2-digit", day: "2-digit" })}</div>`))
    .join("");
  const body = visibleHours()
    .map((hour) => {
      const row = [`<div class="calendar-time">${String(hour).padStart(2, "0")}:00</div>`];
      days.forEach((day) => {
        const events = eventsFor(day, hour);
        row.push(`
          <div class="calendar-cell">
            ${events
              .map((item) => {
                const customer = customerById(item.customer_id);
                const conflict = conflictsFor(item).length > 0;
                const ownerLabel = customer?.parent_name || (item.source === "manual_task" ? "独立待办" : "未知客户");
                const tooltip = `${ownerLabel}｜${customer?.phone || "无绑定电话"}｜${appointmentTypeLabel(item.appointment_type)}｜${statusLabel(item.status)}｜${item.title || ""}`;
                return `
                  <button class="calendar-event ${isTrial(item) ? "trial" : ""} ${item.source === "manual_task" ? "manual" : ""} ${conflict ? "conflict" : ""} ${item.status}" data-event-id="${item.id}" title="${tooltip}">
                    <strong>${ownerLabel} · ${appointmentTypeLabel(item.appointment_type)}</strong>
                    <span>${new Date(item.scheduled_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })} · ${statusLabel(item.status)}</span>
                  </button>
                `;
              })
              .join("")}
          </div>
        `);
      });
      return row.join("");
    })
    .join("");
  grid.innerHTML = header + body;
  grid.querySelectorAll(".calendar-event").forEach((button) => {
    button.addEventListener("click", () => openModal(button.dataset.eventId));
  });
}

function openModal(eventId) {
  const item = scheduledEvents().find((event) => event.id === eventId);
  if (!item) return;
  const customer = customerById(item.customer_id);
  state.selectedEvent = item;
  const ownerLabel = customer?.parent_name || (item.source === "manual_task" ? "独立待办" : "未知客户");
  $("modalTitle").textContent = `${ownerLabel} · ${appointmentTypeLabel(item.appointment_type)}`;
  $("modalBody").innerHTML = `
    <div><span>客户电话</span><strong>${customer?.phone || "未填写"}</strong></div>
    <div><span>当前状态</span><strong>${statusLabel(item.status)}</strong></div>
    <div><span>记录类型</span><strong>${item.source === "appointment" ? "正式邀约" : item.source === "followup" ? "下次跟进提醒" : "手工待办"}</strong></div>
    <div><span>安排说明</span><p>${item.notes || item.title || "暂无备注"}</p></div>
    ${item.source === "followup" ? "<div><span>处理说明</span><p>这不是到访邀约，因此不提供到访、爽约等结果按钮。完成每日任务后，该提醒会同步消失。</p></div>" : ""}
  `;
  $("modalTime").value = toDatetimeLocalValue(new Date(item.scheduled_at));
  $("modalNotes").value = item.notes || "";
  $("openWorkbenchLink").classList.toggle("hidden", !item.customer_id);
  $("openCustomerLink").classList.toggle("hidden", !item.customer_id);
  const needsRecovery = item.source === "appointment" && ["no_show", "cancelled", "rescheduled"].includes(item.status);
  $("openRecoveryLink").classList.toggle("hidden", !needsRecovery);
  if (item.customer_id) {
    $("openWorkbenchLink").href = `/followup-workbench?customerId=${item.customer_id}`;
    $("openCustomerLink").href = `/customer-detail?customerId=${item.customer_id}`;
  }
  if (needsRecovery) {
    const taskId = `appointment-recovery-${item.id}`;
    $("openRecoveryLink").href = `/task-center?filter=appointment_recovery&taskId=${encodeURIComponent(taskId)}`;
  }
  $("appointmentResultActions").classList.toggle("hidden", item.source !== "appointment");
  $("eventModal").classList.remove("hidden");
}

function closeModal() {
  $("eventModal").classList.add("hidden");
  state.selectedEvent = null;
}

function selectedTimeIso() {
  return new Date($("modalTime").value).toISOString();
}

async function saveEventTime() {
  if (!state.selectedEvent) return;
  const nextTime = selectedTimeIso();
  const target = new Date(nextTime).getTime();
  const conflicts = scheduledEvents().filter((item) => {
    if (item.id === state.selectedEvent.id) return false;
    if (!["scheduled", "rescheduled", "followup_scheduled", "followup_overdue"].includes(item.status)) return false;
    return Math.abs(new Date(item.scheduled_at).getTime() - target) < 60 * 60 * 1000;
  });
  if (conflicts.length && !window.confirm("该时间段已有其他邀约安排，仍然保存吗？")) return;

  if (state.selectedEvent.source === "appointment") {
    await api(`/api/v1/appointments/${state.selectedEvent.id}`, {
      method: "PATCH",
      body: JSON.stringify({ scheduled_at: nextTime, result_notes: $("modalNotes").value }),
    });
  } else if (state.selectedEvent.source === "manual_task") {
    await api(`/api/v1/tasks/manual/${state.selectedEvent.id}`, {
      method: "PATCH",
      body: JSON.stringify({ due_at: nextTime, notes: $("modalNotes").value }),
    });
  } else {
    await api(`/api/v1/followups/${state.selectedEvent.id}`, {
      method: "PATCH",
      body: JSON.stringify({ next_followup_at: nextTime }),
    });
  }
  toast("时间已更新。");
  closeModal();
  await loadData();
}

async function updateAppointmentResult(status) {
  if (!state.selectedEvent || state.selectedEvent.source !== "appointment") return;
  const payload = {
    status,
    result_notes: $("modalNotes").value,
  };
  if (status === "rescheduled") {
    payload.rescheduled_to = selectedTimeIso();
  }
  await api(`/api/v1/appointments/${state.selectedEvent.id}`, {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
  toast("邀约结果已登记。");
  closeModal();
  await loadData();
}

async function loadData() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  state.customers = await api("/api/v1/customers");
  const customerQuery = focusCustomerId ? `?customer_id=${encodeURIComponent(focusCustomerId)}` : "";
  state.followups = await api(`/api/v1/followups${customerQuery}`);
  state.appointments = await api(`/api/v1/appointments${customerQuery}`);
  state.tasks = await api("/api/v1/tasks");
  if (focusCustomerId) {
    const customer = customerById(focusCustomerId);
    $("weekLabel").dataset.focusLabel = customer ? `${customer.parent_name}的安排` : "客户安排";
  } else if (appointmentStatusFilter) {
    $("weekLabel").dataset.focusLabel = `筛选：${appointmentStatusLabel || statusLabel(appointmentStatusFilter)}`;
  }
  renderSummary();
  renderCalendar();
}

$("prevWeekBtn").addEventListener("click", () => {
  state.weekStart = addDays(state.weekStart, -7);
  renderSummary();
  renderCalendar();
});
$("nextWeekBtn").addEventListener("click", () => {
  state.weekStart = addDays(state.weekStart, 7);
  renderSummary();
  renderCalendar();
});
$("todayBtn").addEventListener("click", () => {
  state.weekStart = startOfWeek(new Date());
  renderSummary();
  renderCalendar();
});
$("closeModalBtn").addEventListener("click", closeModal);
$("saveTimeBtn").addEventListener("click", () => saveEventTime().catch((error) => toast(error.message)));
$("arrivedBtn").addEventListener("click", () => updateAppointmentResult("arrived").catch((error) => toast(error.message)));
$("completedBtn").addEventListener("click", () => updateAppointmentResult("completed").catch((error) => toast(error.message)));
$("noShowBtn").addEventListener("click", () => updateAppointmentResult("no_show").catch((error) => toast(error.message)));
$("cancelBtn").addEventListener("click", () => updateAppointmentResult("cancelled").catch((error) => toast(error.message)));
$("rescheduleBtn").addEventListener("click", () => updateAppointmentResult("rescheduled").catch((error) => toast(error.message)));

loadData().catch((error) => toast(error.message));
window.addEventListener("resize", renderCalendar);
