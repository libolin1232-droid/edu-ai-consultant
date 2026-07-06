const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  followups: [],
  weekStart: startOfWeek(new Date()),
  selectedEvent: null,
};

const $ = (id) => document.getElementById(id);
const hours = Array.from({ length: 14 }, (_, index) => index + 8);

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

function scheduledFollowups() {
  return state.followups.filter((item) => item.next_followup_at);
}

function isTrial(item) {
  return item.stage_at_followup === "visited_wait_trial";
}

function conflictsFor(item) {
  const target = new Date(item.next_followup_at).getTime();
  return scheduledFollowups().filter((other) => {
    if (other.followup_id === item.followup_id) return false;
    const otherTime = new Date(other.next_followup_at).getTime();
    return Math.abs(otherTime - target) < 60 * 60 * 1000;
  });
}

function eventsFor(day, hour) {
  return scheduledFollowups().filter((item) => {
    const date = new Date(item.next_followup_at);
    return isSameDate(date, day) && date.getHours() === hour;
  });
}

function renderSummary() {
  const weekEnd = addDays(state.weekStart, 6);
  const weekEvents = scheduledFollowups().filter((item) => {
    const date = new Date(item.next_followup_at);
    return date >= state.weekStart && date <= addDays(weekEnd, 1);
  });
  $("weekTotal").textContent = weekEvents.length;
  $("visitTotal").textContent = weekEvents.filter((item) => item.stage_at_followup === "invited_wait_visit").length;
  $("trialTotal").textContent = weekEvents.filter((item) => item.stage_at_followup === "visited_wait_trial").length;
  $("conflictTotal").textContent = weekEvents.filter((item) => conflictsFor(item).length).length;
  $("weekLabel").textContent = `${state.weekStart.toLocaleDateString("zh-CN")} - ${weekEnd.toLocaleDateString("zh-CN")}`;
}

function renderCalendar() {
  const grid = $("calendarGrid");
  const days = Array.from({ length: 7 }, (_, index) => addDays(state.weekStart, index));
  const header = [`<div class="calendar-day">时间</div>`]
    .concat(days.map((day) => `<div class="calendar-day">${day.toLocaleDateString("zh-CN", { weekday: "short", month: "2-digit", day: "2-digit" })}</div>`))
    .join("");
  const body = hours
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
                return `
                  <button class="calendar-event ${isTrial(item) ? "trial" : ""} ${conflict ? "conflict" : ""}" data-followup-id="${item.followup_id}">
                    <strong>${customer?.parent_name || "未知客户"}</strong>
                    <span>${new Date(item.next_followup_at).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" })} · ${item.next_action}</span>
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
    button.addEventListener("click", () => openModal(button.dataset.followupId));
  });
}

function openModal(followupId) {
  const item = state.followups.find((followup) => followup.followup_id === followupId);
  const customer = customerById(item.customer_id);
  state.selectedEvent = item;
  $("modalTitle").textContent = `${customer?.parent_name || "未知客户"} · ${customer?.student_grade || ""}${customer?.intent_subject || ""}`;
  $("modalBody").innerHTML = `
    <div><span>客户电话</span><strong>${customer?.phone || "未填写"}</strong></div>
    <div><span>当前动作</span><strong>${item.next_action}</strong></div>
    <div><span>沟通摘要</span><p>${item.communication_summary || item.surface_feedback}</p></div>
  `;
  $("modalTime").value = toDatetimeLocalValue(new Date(item.next_followup_at));
  $("openWorkbenchLink").href = `/followup-workbench?customerId=${item.customer_id}`;
  $("eventModal").classList.remove("hidden");
}

function closeModal() {
  $("eventModal").classList.add("hidden");
  state.selectedEvent = null;
}

async function saveEventTime() {
  if (!state.selectedEvent) return;
  const nextTime = new Date($("modalTime").value).toISOString();
  const target = new Date(nextTime).getTime();
  const conflicts = scheduledFollowups().filter((item) => {
    if (item.followup_id === state.selectedEvent.followup_id) return false;
    return Math.abs(new Date(item.next_followup_at).getTime() - target) < 60 * 60 * 1000;
  });
  if (conflicts.length && !window.confirm("该时间段已有其他邀约安排，仍然保存吗？")) return;
  await api(`/api/v1/followups/${state.selectedEvent.followup_id}`, {
    method: "PATCH",
    body: JSON.stringify({ next_followup_at: nextTime }),
  });
  toast("时间已更新。");
  closeModal();
  await loadData();
}

async function loadData() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  state.customers = await api("/api/v1/customers");
  state.followups = await api("/api/v1/followups");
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

loadData().catch((error) => toast(error.message));
