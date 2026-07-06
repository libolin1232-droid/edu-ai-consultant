const state = {
  token: "",
  customers: [],
  followups: [],
  suggestions: 0,
  selectedCustomerId: "",
  selectedFollowupId: "",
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
  if (state.token) {
    headers.Authorization = `Bearer ${state.token}`;
  }

  const response = await fetch(path, { ...options, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) {
    throw new Error(data?.detail || data?.message || `请求失败：${response.status}`);
  }
  return data;
}

function renderMetrics() {
  $("metricCustomers").textContent = state.customers.length;
  $("metricFollowups").textContent = state.followups.length;
  $("metricSuggestions").textContent = state.suggestions;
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

function renderCustomers() {
  const rows = $("customerRows");
  rows.innerHTML = "";
  if (!state.customers.length) {
    rows.innerHTML = `<tr><td colspan="4">暂无客户，先创建一条演示客户。</td></tr>`;
    return;
  }

  rows.innerHTML = state.customers
    .map(
      (item) => `
        <tr>
          <td>${item.parent_name}</td>
          <td>${item.student_grade}</td>
          <td>${item.intent_subject}</td>
          <td>${stageLabel(item.current_stage)}</td>
        </tr>
      `,
    )
    .join("");
}

async function login() {
  const data = await api("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({
      mobile: $("mobile").value,
      password: $("password").value,
    }),
  });
  state.token = data.access_token;
  $("loginStatus").textContent = `已登录：${data.user.name}`;
  toast("登录成功，可以开始演示。");
  await refreshData();
}

async function refreshData() {
  if (!state.token) {
    toast("请先登录演示账号。");
    return;
  }
  state.customers = await api("/api/v1/customers");
  state.followups = await api("/api/v1/followups");
  if (state.customers[0]) {
    state.selectedCustomerId = state.customers[0].customer_id;
  }
  if (state.followups[0]) {
    state.selectedFollowupId = state.followups[0].followup_id;
  }
  renderCustomers();
  renderMetrics();
}

async function createCustomer() {
  const data = await api("/api/v1/customers", {
    method: "POST",
    body: JSON.stringify({
      parent_name: $("parentName").value,
      student_grade: $("studentGrade").value,
      intent_subject: $("intentSubject").value,
      lead_source: $("leadSource").value,
      phone: $("phone").value,
    }),
  });
  state.selectedCustomerId = data.customer_id;
  toast(`客户创建成功：${data.parent_name}`);
  await refreshData();
}

function tomorrowIso() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  return date.toISOString();
}

async function createFollowup() {
  if (!state.selectedCustomerId) {
    throw new Error("请先创建或刷新客户。");
  }

  const data = await api("/api/v1/followups", {
    method: "POST",
    body: JSON.stringify({
      customer_id: state.selectedCustomerId,
      followup_time: new Date().toISOString(),
      channel: "phone",
      is_valid_contact: true,
      stage_at_followup: $("stage").value,
      surface_feedback: "家长说先考虑一下",
      primary_objection: $("objection").value,
      guessed_real_reason: "对机构专业度仍不够信任",
      willing_to_visit: true,
      willing_to_trial: true,
      communication_summary: $("summary").value,
      next_action: $("nextAction").value,
      next_followup_at: tomorrowIso(),
      raw_input_text: $("summary").value,
    }),
  });
  state.selectedFollowupId = data.followup_id;
  toast("跟进记录已提交。");
  await refreshData();
}

function renderSuggestion(data) {
  $("aiOutput").innerHTML = `
    <strong>${data.strategy_direction || "已生成建议"}</strong>
    <p><b>参考话术：</b>${data.recommended_script || "本次无需话术。"}</p>
    <p><b>信心反馈：</b>${data.confidence_feedback || "保持节奏，继续推进。"}</p>
    <p><b>知识补充：</b>${data.knowledge_tip || "暂无推荐语料。"}</p>
  `;
}

async function generateSuggestion() {
  if (!state.selectedFollowupId) {
    throw new Error("请先提交一条跟进记录。");
  }
  const data = await api(`/api/v1/ai/followups/${state.selectedFollowupId}/suggestions`, {
    method: "POST",
  });
  state.suggestions += 1;
  renderSuggestion(data);
  renderMetrics();
  toast("AI 建议已生成。");
}

async function runSeedFlow() {
  if (!state.token) {
    await login();
  }
  await createCustomer();
  await createFollowup();
  await generateSuggestion();
}

function bind(id, handler) {
  $(id).addEventListener("click", async () => {
    try {
      await handler();
    } catch (error) {
      toast(error.message);
    }
  });
}

bind("loginBtn", login);
bind("refreshBtn", refreshData);
bind("createCustomerBtn", createCustomer);
bind("createFollowupBtn", createFollowup);
bind("suggestBtn", generateSuggestion);
bind("seedBtn", runSeedFlow);

renderCustomers();
renderMetrics();
