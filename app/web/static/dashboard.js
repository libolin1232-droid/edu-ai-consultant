const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  followups: [],
  priorities: [],
  suggestions: {},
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
  $("metricFollowups").textContent = state.customers.filter((item) => !["won", "lost"].includes(item.current_stage)).length;
  $("metricTrustRisk").textContent = state.followups.filter((item) => item.primary_objection === "consultant_not_trusted").length;
  const selectedSuggestion = state.suggestions[state.selectedFollowupId];
  $("metricStrategy").textContent = selectedSuggestion ? "攻单建议已生成" : "先建信任";
  $("metricStrategyTip").textContent = selectedSuggestion?.strategy_direction || "围绕年级特点和学科方法建立信任";
}

function priorityBuckets() {
  return {
    close: state.priorities.filter((item) => ["quoted_wait_close", "visited_wait_trial"].includes(item.current_stage)).length,
    trial: state.priorities.filter((item) => ["contacted_wait_invite", "invited_wait_visit"].includes(item.current_stage)).length,
    trust: state.priorities.filter((item) => item.last_objection === "consultant_not_trusted").length,
    overdue: state.priorities.filter((item) => item.is_overdue).length,
  };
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
    price_high: "价格太高",
    studying_elsewhere: "已在别家",
    distance_far: "距离太远",
    schedule_conflict: "时间不合适",
    need_consideration: "考虑一下",
    child_unwilling: "孩子不愿意",
    effect_uncertain: "对效果不确定",
    consultant_not_trusted: "专业信任不足",
    progress_mismatch_need_custom_class: "进度不匹配",
    demand_not_urgent: "需求不紧急",
    just_asking: "仅咨询了解",
    insufficient_information: "信息不足",
  };
  return labels[objection] || "待判断";
}

function formatDateTime(value) {
  if (!value) return "需安排";
  return new Date(value).toLocaleString("zh-CN", {
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function renderCustomers() {
  renderCustomerPoolSummary();
  renderCustomerProfile(state.customers.find((item) => item.customer_id === state.selectedCustomerId) || state.customers[0]);
}

function renderPriorities() {
  const board = $("priorityBoard");
  if (!state.priorities.length) {
    board.innerHTML = `<div class="profile-empty">今天暂时没有到期回访客户。可以从客户池继续推进高潜客户。</div>`;
    return;
  }

  const buckets = priorityBuckets();
  board.innerHTML = `
    <div class="priority-compact">
      <div><span>今日需回访</span><strong>${state.priorities.length}</strong></div>
      <div><span>抓紧收单</span><strong>${buckets.close}</strong></div>
      <div><span>预约试听</span><strong>${buckets.trial}</strong></div>
      <div><span>信任补强</span><strong>${buckets.trust}</strong></div>
      <div><span>已超时</span><strong>${buckets.overdue}</strong></div>
      <a href="/followup-calendar">跟进日历</a>
    </div>
  `;
}

function stageCounts() {
  return state.customers.reduce((acc, item) => {
    acc[item.current_stage] = (acc[item.current_stage] || 0) + 1;
    return acc;
  }, {});
}

function renderCustomerPoolSummary() {
  $("poolTotal").textContent = state.customers.length;
  const chart = $("stageChart");
  if (!state.customers.length) {
    chart.innerHTML = `<div class="profile-empty">暂无客户数据。</div>`;
    return;
  }
  const counts = stageCounts();
  chart.innerHTML = Object.entries(counts)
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

function boolLabel(value) {
  if (value === true) return "是";
  if (value === false) return "否";
  return "未填写";
}

function renderCustomerProfile(customer) {
  const node = $("customerProfile");
  if (!customer) {
    node.className = "profile-empty";
    node.textContent = "请选择客户，查看家长画像、学习风险、当前阶段和攻单建议。";
    return;
  }

  const latestFollowup = state.followups.find((item) => item.customer_id === customer.customer_id);
  const suggestion = latestFollowup ? state.suggestions[latestFollowup.followup_id] : null;
  node.className = "profile-card";
  node.innerHTML = `
    <div class="profile-title">
      <div>
        <strong>${customer.parent_name}</strong>
        <span>${customer.student_name || "学生姓名未填写"} · ${customer.student_grade} · ${customer.intent_subject}</span>
      </div>
      <span class="badge">${stageLabel(customer.current_stage)}</span>
    </div>
    <div class="profile-grid">
      <div><span>家长电话</span><strong>${customer.phone}</strong></div>
      <div><span>在读学校</span><strong>${customer.current_school || "未填写"}</strong></div>
      <div><span>成绩层级</span><strong>${customer.current_score_level || "未填写"}</strong></div>
      <div><span>距离校区</span><strong>${customer.distance_km ?? "未填"} km</strong></div>
      <div><span>正在别家学习</span><strong>${boolLabel(customer.is_learning_elsewhere)}</strong></div>
      <div><span>历史补习经历</span><strong>${boolLabel(customer.has_previous_tutoring)}</strong></div>
    </div>
    <div class="strategy-box">
      <span>学习现状</span>
      <p>${customer.current_learning_status || "暂无学习现状记录。"}</p>
    </div>
    <div class="strategy-box">
      <span>当前 AI 攻单建议</span>
      <strong>${suggestion?.strategy_direction || "先补充有效跟进，再生成攻单建议"}</strong>
      <p>${suggestion?.recommended_script || "建议先围绕家长最关心的学习阶段变化、机构专业度和到访测评价值展开。"}</p>
    </div>
    <a class="workbench-link" href="/followup-workbench?customerId=${customer.customer_id}" target="_blank">打开独立跟进页</a>
  `;
}

function selectCustomer(customerId) {
  state.selectedCustomerId = customerId;
  const latestFollowup = state.followups.find((item) => item.customer_id === customerId);
  state.selectedFollowupId = latestFollowup?.followup_id || "";
  renderCustomers();
  renderMetrics();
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
  localStorage.setItem("eduAiToken", state.token);
  $("loginBox").classList.add("hidden");
  $("userCard").classList.remove("hidden");
  $("userName").textContent = data.user.name;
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
  state.priorities = await api("/api/v1/followups/today-priorities");
  if (state.customers[0]) {
    state.selectedCustomerId = state.selectedCustomerId || state.customers[0].customer_id;
  }
  if (state.followups[0]) {
    const selectedFollowup = state.followups.find((item) => item.customer_id === state.selectedCustomerId);
    state.selectedFollowupId = selectedFollowup?.followup_id || state.followups[0].followup_id;
  }
  renderCustomers();
  renderPriorities();
  renderMetrics();
}

async function createCustomer() {
  const data = await api("/api/v1/customers", {
    method: "POST",
    body: JSON.stringify({
      parent_name: $("parentName").value,
      student_name: $("studentName").value,
      student_grade: $("studentGrade").value,
      intent_subject: $("intentSubject").value,
      lead_source: $("leadSource").value,
      phone: $("phone").value,
      wechat_id: $("wechatId").value,
      current_school: $("currentSchool").value,
      current_score_level: $("scoreLevel").value,
      distance_km: Number($("distanceKm").value || 0),
      is_learning_elsewhere: $("learningElsewhere").value === "true",
      current_learning_status: $("learningStatus").value,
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
  state.suggestions[state.selectedFollowupId] = data;
  renderSuggestion(data);
  renderMetrics();
  renderCustomerProfile(state.customers.find((item) => item.customer_id === state.selectedCustomerId));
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
if (state.token) {
  $("loginBox").classList.add("hidden");
  $("userCard").classList.remove("hidden");
  refreshData().catch((error) => toast(error.message));
}
