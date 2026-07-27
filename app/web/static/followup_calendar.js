const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  appointments: [],
  weekStart: startOfWeek(new Date()),
  selectedEvent: null,
  modalBusy: false,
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

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function appointmentRecoveryTaskId(item) {
  const eventVersion = Math.floor(new Date(item.scheduled_at).getTime() / 1000);
  return `appointment-recovery-${item.id}-${item.status}-${eventVersion}`;
}

function formatDateTime(value) {
  return new Date(value).toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function renderAppointmentHistory(changes) {
  const history = $("appointmentHistory");
  if (!changes.length) {
    history.innerHTML = `<p class="history-empty">暂无改期或结果变更记录</p>`;
    return;
  }
  const typeLabels = {
    rescheduled: "改期",
    time_changed: "调整时间",
    status_changed: "登记结果",
    notes_updated: "更新备注",
  };
  history.innerHTML = changes.map((change) => {
    const details = [];
    if (change.from_scheduled_at !== change.to_scheduled_at) {
      details.push(`${formatDateTime(change.from_scheduled_at)} 至 ${formatDateTime(change.to_scheduled_at)}`);
    }
    if (change.from_status !== change.to_status) {
      details.push(`${statusLabel(change.from_status)} 至 ${statusLabel(change.to_status)}`);
    }
    if (!details.length) details.push("结果备注已更新");
    return `
      <article class="history-item">
        <div><strong>${escapeHtml(typeLabels[change.change_type] || "邀约变更")}</strong><time>${escapeHtml(formatDateTime(change.changed_at))}</time></div>
        <p>${escapeHtml(details.join("；"))}</p>
      </article>
    `;
  }).join("");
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

function isResourcePoolCustomer(customer) {
  return Boolean(customer?.pool_manager_id) && customer.owner_id === customer.pool_manager_id;
}

function readonlyReason(customer) {
  if (!customer || customer.can_edit) return "";
  return isResourcePoolCustomer(customer)
    ? "当前账号只能查看该资源池客户的邀约，不能登记结果或改期。"
    : "该客户已分配给咨询师，管理角色只能查看邀约，不能代写到访、试听、爽约、取消或改期结果。";
}

function appointmentTypeLabel(type) {
  return type === "trial" ? "试听/测评" : "到访";
}

function statusLabel(status) {
  const labels = {
    scheduled: "待到店",
    arrived: "已到访",
    completed: "试听完成",
    no_show: "爽约",
    cancelled: "已取消",
    rescheduled: "已改期",
  };
  return labels[status] || status;
}

function isTrial(item) {
  return item.appointment_type === "trial";
}

function normalizeAppointment(item) {
  return {
    id: item.appointment_id,
    customer_id: item.customer_id,
    appointment_type: item.appointment_type,
    scheduled_at: item.scheduled_at,
    status: item.status,
    notes: item.result_notes || "",
    title: `${appointmentTypeLabel(item.appointment_type)} · ${statusLabel(item.status)}`,
    source_followup_id: item.source_followup_id,
  };
}

function scheduledEvents() {
  const events = state.appointments.map(normalizeAppointment);
  if (appointmentStatusFilter) {
    return events.filter((item) => item.status === appointmentStatusFilter);
  }
  return events;
}

function conflictsFor(item) {
  const target = new Date(item.scheduled_at).getTime();
  return scheduledEvents().filter((other) => {
    if (other.id === item.id) return false;
    if (!["scheduled", "rescheduled"].includes(other.status)) return false;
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
  $("pendingTotal").textContent = weekEvents.filter((item) => ["scheduled", "rescheduled"].includes(item.status)).length;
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
            const ownerLabel = customer?.parent_name || "未知客户";
            return `<button class="agenda-event ${item.status}" data-event-id="${item.id}"><span>${new Date(item.scheduled_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })}</span><strong>${ownerLabel} · ${appointmentTypeLabel(item.appointment_type)}</strong><small>${statusLabel(item.status)}</small></button>`;
          }).join("") : `<div class="agenda-empty">暂无安排</div>`}
        </section>`;
    }).join("");
    grid.querySelectorAll(".agenda-event").forEach((button) => button.addEventListener("click", () => {
      openModal(button.dataset.eventId).catch((error) => toast(error.message));
    }));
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
                const ownerLabel = customer?.parent_name || "未知客户";
                const tooltip = `${ownerLabel}｜${customer?.phone || "无绑定电话"}｜${appointmentTypeLabel(item.appointment_type)}｜${statusLabel(item.status)}｜${item.title || ""}`;
                return `
                  <button class="calendar-event ${isTrial(item) ? "trial" : ""} ${conflict ? "conflict" : ""} ${item.status}" data-event-id="${item.id}" title="${tooltip}">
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
    button.addEventListener("click", () => {
      openModal(button.dataset.eventId).catch((error) => toast(error.message));
    });
  });
}

async function openModal(eventId) {
  const item = scheduledEvents().find((event) => event.id === eventId);
  if (!item) return;
  const customer = customerById(item.customer_id);
  state.selectedEvent = item;
  const ownerLabel = customer?.parent_name || "未知客户";
  $("modalTitle").textContent = `${ownerLabel} · ${appointmentTypeLabel(item.appointment_type)}`;
  $("modalBody").innerHTML = `
    <div><span>客户电话</span><strong>${customer?.phone || "未填写"}</strong></div>
    <div><span>当前状态</span><strong>${statusLabel(item.status)}</strong></div>
    <div><span>记录类型</span><strong>正式邀约</strong></div>
    <div><span>安排说明</span><p>${item.notes || item.title || "暂无备注"}</p></div>
  `;
  const reason = readonlyReason(customer);
  $("modalReadonlyNotice").classList.toggle("hidden", !reason);
  $("modalReadonlyNotice").textContent = reason;
  $("modalTime").value = toDatetimeLocalValue(new Date(item.scheduled_at));
  $("modalNotes").value = item.notes || "";
  $("modalTime").disabled = Boolean(reason);
  $("modalNotes").disabled = Boolean(reason);
  $("saveTimeBtn").classList.toggle("hidden", Boolean(reason));
  $("openWorkbenchLink").classList.toggle("hidden", !item.customer_id);
  $("openCustomerLink").classList.toggle("hidden", !item.customer_id);
  const needsRecovery = ["no_show", "cancelled", "rescheduled"].includes(item.status);
  $("openRecoveryLink").classList.toggle("hidden", !needsRecovery);
  if (item.customer_id) {
    $("openWorkbenchLink").href = `/followup-workbench?customerId=${item.customer_id}`;
    $("openCustomerLink").href = `/customer-detail?customerId=${item.customer_id}`;
  }
  if (needsRecovery) {
    const taskId = appointmentRecoveryTaskId(item);
    $("openRecoveryLink").href = `/task-center?filter=appointment_recovery&taskId=${encodeURIComponent(taskId)}`;
  }
  $("openWorkbenchLink").textContent = reason ? "查看跟进页" : "进入跟进页";
  $("appointmentResultActions").classList.toggle("hidden", Boolean(reason));
  $("eventModal").classList.remove("hidden");
  document.body.classList.add("modal-open");
  $("appointmentHistory").innerHTML = `<p class="history-empty">正在加载变更记录...</p>`;
  const changes = await api(`/api/v1/appointments/${item.id}/history`);
  if (state.selectedEvent?.id === item.id) renderAppointmentHistory(changes);
}

function closeModal() {
  if (state.modalBusy) return;
  $("eventModal").classList.add("hidden");
  document.body.classList.remove("modal-open");
  state.selectedEvent = null;
}

function setModalBusy(busy) {
  state.modalBusy = busy;
  ["closeModalBtn", "saveTimeBtn", "arrivedBtn", "completedBtn", "noShowBtn", "cancelBtn", "rescheduleBtn"]
    .forEach((id) => {
      const control = $(id);
      if (control) control.disabled = busy;
    });
}

function selectedTimeIso() {
  return new Date($("modalTime").value).toISOString();
}

async function saveEventTime() {
  if (!state.selectedEvent) return;
  const customer = customerById(state.selectedEvent.customer_id);
  const reason = readonlyReason(customer);
  if (reason) {
    toast(reason);
    return;
  }
  const nextTime = selectedTimeIso();
  const target = new Date(nextTime).getTime();
  const conflicts = scheduledEvents().filter((item) => {
    if (item.id === state.selectedEvent.id) return false;
    if (!["scheduled", "rescheduled"].includes(item.status)) return false;
    return Math.abs(new Date(item.scheduled_at).getTime() - target) < 60 * 60 * 1000;
  });
  if (conflicts.length && !window.confirm("该时间段已有其他邀约安排，仍然保存吗？")) return;

  await api(`/api/v1/appointments/${state.selectedEvent.id}`, {
    method: "PATCH",
    body: JSON.stringify({ scheduled_at: nextTime, result_notes: $("modalNotes").value }),
  });
  toast("时间已更新。");
  closeModal();
  await loadData();
}

async function updateAppointmentResult(status) {
  if (!state.selectedEvent) return;
  if (state.modalBusy) return;
  const customer = customerById(state.selectedEvent.customer_id);
  const reason = readonlyReason(customer);
  if (reason) {
    toast(reason);
    return;
  }
  const payload = {
    status,
    result_notes: $("modalNotes").value,
  };
  if (status === "rescheduled") {
    payload.rescheduled_to = selectedTimeIso();
  }
  setModalBusy(true);
  try {
    await api(`/api/v1/appointments/${state.selectedEvent.id}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    toast(`已登记：${statusLabel(status)}。`);
    $("eventModal").classList.add("hidden");
    document.body.classList.remove("modal-open");
    state.selectedEvent = null;
    await loadData();
  } finally {
    setModalBusy(false);
  }
}

async function loadData() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  state.customers = await api("/api/v1/customers");
  const customerQuery = focusCustomerId ? `?customer_id=${encodeURIComponent(focusCustomerId)}` : "";
  state.appointments = await api(`/api/v1/appointments${customerQuery}`);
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
$("eventModal").addEventListener("click", (event) => {
  if (event.target === $("eventModal")) closeModal();
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && !$("eventModal").classList.contains("hidden")) closeModal();
});
$("saveTimeBtn").addEventListener("click", () => saveEventTime().catch((error) => toast(error.message)));
$("arrivedBtn").addEventListener("click", () => updateAppointmentResult("arrived").catch((error) => toast(error.message)));
$("completedBtn").addEventListener("click", () => updateAppointmentResult("completed").catch((error) => toast(error.message)));
$("noShowBtn").addEventListener("click", () => updateAppointmentResult("no_show").catch((error) => toast(error.message)));
$("cancelBtn").addEventListener("click", () => updateAppointmentResult("cancelled").catch((error) => toast(error.message)));
$("rescheduleBtn").addEventListener("click", () => updateAppointmentResult("rescheduled").catch((error) => toast(error.message)));

loadData().catch((error) => toast(error.message));
window.addEventListener("resize", renderCalendar);
