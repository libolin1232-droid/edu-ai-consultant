const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  priorities: [],
  hoverCard: null,
  keyword: "",
  filters: {
    school: "",
    grade: "",
    subject: "",
    stage: "",
    followupStatus: "",
  },
};

const $ = (id) => document.getElementById(id);
const queryParams = new URLSearchParams(window.location.search);
const queryStages = new Set((queryParams.get("stages") || "").split(",").filter(Boolean));
const queryLabel = queryParams.get("label") || "";

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function fallback(value) {
  return value === null || value === undefined || value === "" ? "未填写" : value;
}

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
  return labels[stage] || stage;
}

function objectionLabel(objection) {
  const labels = {
    consultant_not_trusted: "专业信任不足",
    need_consideration: "考虑一下",
    price_high: "价格太高",
    studying_elsewhere: "已在别家",
    distance_far: "距离太远",
  };
  return labels[objection] || "待判断";
}

function startOfToday() {
  const date = new Date();
  date.setHours(0, 0, 0, 0);
  return date;
}

function endOfToday() {
  const date = new Date();
  date.setHours(23, 59, 59, 999);
  return date;
}

function isToday(value) {
  if (!value) return false;
  const time = new Date(value);
  return time >= startOfToday() && time <= endOfToday();
}

function formatDateTime(value) {
  if (!value) return "未安排";
  return new Date(value).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function followupStatus(item) {
  if (isToday(item.created_at) && !item.last_followup_at) return "new_today";
  if (!item.last_followup_at) return "no_followup";
  if (!item.next_followup_at) return "no_followup";
  const next = new Date(item.next_followup_at);
  if (next < startOfToday()) return "overdue";
  if (next <= endOfToday()) return "today";
  return "future";
}

function followupStatusLabel(item) {
  const status = followupStatus(item);
  const labels = {
    new_today: "今日新增，待首次触达",
    no_followup: "暂无跟进计划",
    overdue: "已超期，需要优先回访",
    today: "今日待跟进",
    future: "已有后续跟进安排",
  };
  return labels[status] || status;
}

function ensureHoverCard() {
  if (state.hoverCard) return state.hoverCard;
  const card = document.createElement("aside");
  card.className = "customer-hover-card";
  card.setAttribute("role", "tooltip");
  card.hidden = true;
  document.body.appendChild(card);
  state.hoverCard = card;
  return card;
}

function buildCustomerIntro(item) {
  const distance = item.distance_km || item.distance_km === 0 ? `${item.distance_km}km` : "未填写";
  const objection = item.last_objection ? objectionLabel(item.last_objection) : "暂无最近抗拒点";
  return `
    <div class="hover-card-head">
      <strong>${escapeHtml(item.parent_name)} · ${escapeHtml(item.student_grade)}${escapeHtml(item.intent_subject)}</strong>
      <span>${escapeHtml(stageLabel(item.current_stage))}</span>
    </div>
    <p>${escapeHtml(fallback(item.student_name))}，${escapeHtml(fallback(item.current_school))}，成绩层级：${escapeHtml(fallback(item.current_score_level))}。</p>
    <dl>
      <div><dt>电话</dt><dd>${escapeHtml(item.phone)}</dd></div>
      <div><dt>距离</dt><dd>${escapeHtml(distance)}</dd></div>
      <div><dt>最近卡点</dt><dd>${escapeHtml(objection)}</dd></div>
      <div><dt>跟进状态</dt><dd>${escapeHtml(followupStatusLabel(item))}</dd></div>
    </dl>
  `;
}

function moveHoverCard(event) {
  const card = ensureHoverCard();
  const margin = 14;
  const rect = card.getBoundingClientRect();
  let left = event.clientX + margin;
  let top = event.clientY + margin;
  if (left + rect.width > window.innerWidth - margin) {
    left = event.clientX - rect.width - margin;
  }
  if (top + rect.height > window.innerHeight - margin) {
    top = window.innerHeight - rect.height - margin;
  }
  card.style.left = `${Math.max(margin, left)}px`;
  card.style.top = `${Math.max(margin, top)}px`;
}

function showCustomerIntro(item, event) {
  const card = ensureHoverCard();
  card.innerHTML = buildCustomerIntro(item);
  card.hidden = false;
  moveHoverCard(event);
}

function hideCustomerIntro() {
  if (state.hoverCard) state.hoverCard.hidden = true;
}

function uniqueOptions(field) {
  return [...new Set(state.customers.map((item) => item[field]).filter(Boolean))].sort((a, b) =>
    String(a).localeCompare(String(b), "zh-CN"),
  );
}

function fillSelectOptions(id, values, labeler = (value) => value) {
  const select = $(id);
  const current = select.value;
  const first = select.options[0]?.outerHTML || `<option value="">全部</option>`;
  select.innerHTML = first + values.map((value) => `<option value="${value}">${labeler(value)}</option>`).join("");
  select.value = values.includes(current) ? current : "";
}

function renderFilters() {
  fillSelectOptions("schoolFilter", uniqueOptions("current_school"));
  fillSelectOptions("gradeFilter", uniqueOptions("student_grade"));
  fillSelectOptions("subjectFilter", uniqueOptions("intent_subject"));
  fillSelectOptions("stageFilter", uniqueOptions("current_stage"), stageLabel);
}

function renderStats() {
  $("totalCustomers").textContent = state.customers.length;
  $("activeCustomers").textContent = state.customers.filter((item) => !["won", "lost"].includes(item.current_stage)).length;
  $("todayPriorities").textContent = state.priorities.length;
}

function renderStageBars() {
  const box = $("stageBars");
  if (!state.customers.length) {
    box.innerHTML = `<div class="profile-empty">暂无客户数据。</div>`;
    return;
  }
  const counts = state.customers.reduce((acc, item) => {
    acc[item.current_stage] = (acc[item.current_stage] || 0) + 1;
    return acc;
  }, {});
  box.innerHTML = Object.entries(counts)
    .map(([stage, count]) => {
      const percent = Math.round((count / state.customers.length) * 100);
      return `
        <div class="stage-row">
          <span>${stageLabel(stage)}</span>
          <div class="stage-track"><i style="width:${percent}%"></i></div>
          <strong>${count}人 · ${percent}%</strong>
        </div>
      `;
    })
    .join("");
}

function renderPriorities() {
  const box = $("prioritySummary");
  if (!state.priorities.length) {
    box.innerHTML = `<div class="profile-empty">今日暂无重点回访。</div>`;
    return;
  }
  box.innerHTML = state.priorities
    .slice(0, 8)
    .map((item) => {
      const isNewToday = !item.followup_id && isToday(item.created_at);
      const levelClass = item.is_overdue ? "overdue" : isNewToday ? "new-today" : "today";
      const levelText = item.is_overdue ? "已超时" : isNewToday ? "今日新增" : "今日待跟进";
      return `
        <article class="priority-mini ${levelClass}">
          <span>${levelText} · ${stageLabel(item.current_stage)}</span>
          <strong>${item.parent_name} · ${item.student_grade}${item.intent_subject}</strong>
          <small>卡点：${objectionLabel(item.last_objection)}</small>
          <a href="/followup-workbench?customerId=${item.customer_id}">进入跟进</a>
        </article>
      `;
    })
    .join("");
}

function filteredCustomers() {
  const keyword = state.keyword.trim().toLowerCase();
  return state.customers.filter((item) => {
    const keywordMatched =
      !keyword ||
      [item.parent_name, item.student_name, item.phone, item.current_school, item.student_grade, item.intent_subject]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(keyword);
    const filtersMatched =
      (!state.filters.school || item.current_school === state.filters.school) &&
      (!state.filters.grade || item.student_grade === state.filters.grade) &&
      (!state.filters.subject || item.intent_subject === state.filters.subject) &&
      (!state.filters.stage || item.current_stage === state.filters.stage) &&
      (!queryStages.size || queryStages.has(item.current_stage)) &&
      (!state.filters.followupStatus || followupStatus(item) === state.filters.followupStatus);
    return keywordMatched && filtersMatched;
  });
}

function renderTable() {
  const rows = $("customerRows");
  const items = filteredCustomers();
  if (!items.length) {
    rows.innerHTML = `<tr><td colspan="11">没有匹配客户。</td></tr>`;
    return;
  }
  rows.innerHTML = items
    .map(
      (item) => `
        <tr data-customer-id="${item.customer_id}">
          <td>${item.parent_name}</td>
          <td>${item.student_name || "未填写"}</td>
          <td>${item.phone}</td>
          <td>${item.current_school || "未填写"}</td>
          <td>${item.student_grade}</td>
          <td>${item.intent_subject}</td>
          <td>${stageLabel(item.current_stage)}</td>
          <td>${item.current_score_level || "未填写"}</td>
          <td>${formatDateTime(item.last_followup_at)}</td>
          <td>${formatDateTime(item.next_followup_at)}</td>
          <td class="row-actions">
            <a class="open-link" href="/customer-detail?customerId=${item.customer_id}">详情</a>
            <a class="open-link" href="/followup-workbench?customerId=${item.customer_id}">跟进</a>
            <a class="open-link" href="/customer-detail?customerId=${item.customer_id}&action=outcome">登记结果</a>
          </td>
        </tr>
      `,
    )
    .join("");
  rows.querySelectorAll("tr[data-customer-id]").forEach((row) => {
    row.addEventListener("mouseenter", (event) => {
      const item = state.customers.find((entry) => entry.customer_id === row.dataset.customerId);
      if (item) showCustomerIntro(item, event);
    });
    row.addEventListener("mousemove", moveHoverCard);
    row.addEventListener("mouseleave", hideCustomerIntro);
    row.addEventListener("click", (event) => {
      if (event.target.closest("a, button")) return;
      window.location.href = `/customer-detail?customerId=${row.dataset.customerId}`;
    });
  });
}

async function loadData() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  state.customers = await api("/api/v1/customers");
  state.priorities = await api("/api/v1/followups/today-priorities");
  renderFilters();
  if (queryStages.size) {
    $("queryFilterBadge").textContent = `漏斗筛选：${queryLabel || "指定阶段"}`;
    $("queryFilterBadge").classList.remove("hidden");
  }
  renderStats();
  renderStageBars();
  renderPriorities();
  renderTable();
}

$("refreshBtn").addEventListener("click", () => loadData().catch((error) => toast(error.message)));
$("keyword").addEventListener("input", (event) => {
  state.keyword = event.target.value;
  renderTable();
});
[
  ["schoolFilter", "school"],
  ["gradeFilter", "grade"],
  ["subjectFilter", "subject"],
  ["stageFilter", "stage"],
  ["followupStatusFilter", "followupStatus"],
].forEach(([id, key]) => {
  $(id).addEventListener("change", (event) => {
    state.filters[key] = event.target.value;
    if (key === "stage" && queryStages.size) {
      queryStages.clear();
      $("queryFilterBadge").classList.add("hidden");
      const cleanUrl = new URL(window.location.href);
      cleanUrl.searchParams.delete("stages");
      cleanUrl.searchParams.delete("label");
      window.history.replaceState({}, "", cleanUrl);
    }
    renderTable();
  });
});
loadData().catch((error) => toast(error.message));
