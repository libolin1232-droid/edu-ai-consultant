const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  priorities: [],
  keyword: "",
};

const $ = (id) => document.getElementById(id);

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
    .map(
      (item) => `
        <article class="priority-mini ${item.is_overdue ? "overdue" : ""}">
          <span>${item.is_overdue ? "已超时" : "今日"} · ${stageLabel(item.current_stage)}</span>
          <strong>${item.parent_name} · ${item.student_grade}${item.intent_subject}</strong>
          <small>卡点：${objectionLabel(item.last_objection)}</small>
          <a href="/followup-workbench?customerId=${item.customer_id}" target="_blank">进入跟进</a>
        </article>
      `,
    )
    .join("");
}

function filteredCustomers() {
  const keyword = state.keyword.trim().toLowerCase();
  if (!keyword) return state.customers;
  return state.customers.filter((item) =>
    [item.parent_name, item.student_name, item.phone, item.current_school, item.student_grade, item.intent_subject]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(keyword),
  );
}

function renderTable() {
  const rows = $("customerRows");
  const items = filteredCustomers();
  if (!items.length) {
    rows.innerHTML = `<tr><td colspan="9">没有匹配客户。</td></tr>`;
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
          <td><a class="open-link" href="/followup-workbench?customerId=${item.customer_id}" target="_blank">打开</a></td>
        </tr>
      `,
    )
    .join("");
  rows.querySelectorAll("tr[data-customer-id]").forEach((row) => {
    row.addEventListener("click", (event) => {
      if (event.target.tagName.toLowerCase() === "a") return;
      window.open(`/followup-workbench?customerId=${row.dataset.customerId}`, "_blank");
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

loadData().catch((error) => toast(error.message));
