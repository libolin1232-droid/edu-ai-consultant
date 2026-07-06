const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customer: null,
  followups: [],
  allFollowups: [],
};

const $ = (id) => document.getElementById(id);
const params = new URLSearchParams(window.location.search);
const customerId = params.get("customerId");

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
    throw new Error(data?.detail || `请求失败：${response.status}`);
  }
  return data;
}

function stageLabel(stage) {
  const labels = {
    contacted_wait_invite: "已建立联系待邀约",
    invited_wait_visit: "已邀约待到访",
    visited_wait_trial: "已到访待试听",
    quoted_wait_close: "已报价待成交",
    won: "已成交",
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
    progress_mismatch_need_custom_class: "进度不匹配需组班",
  };
  return labels[objection] || objection || "待判断";
}

function tomorrowIso() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  return date.toISOString();
}

function isScheduleStage(stage) {
  return ["invited_wait_visit", "visited_wait_trial"].includes(stage);
}

function toDatetimeLocalValue(date) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function defaultScheduleValue() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  return toDatetimeLocalValue(date);
}

function updateStageFields() {
  const stage = $("stage").value;
  const scheduleMode = isScheduleStage(stage);
  $("objectionField").classList.toggle("hidden", scheduleMode);
  $("scheduleField").classList.toggle("hidden", !scheduleMode);
  if (scheduleMode && !$("scheduledAt").value) {
    $("scheduledAt").value = defaultScheduleValue();
  }
  if (stage === "invited_wait_visit") {
    $("nextAction").value = "确认来访时间并提前发送测评价值说明";
  } else if (stage === "visited_wait_trial") {
    $("nextAction").value = "确认试听/测评时间并提醒家长携带试卷";
  }
}

function selectedNextFollowupAt() {
  if (isScheduleStage($("stage").value)) {
    return new Date($("scheduledAt").value).toISOString();
  }
  return tomorrowIso();
}

function findScheduleConflicts(nextTimeIso) {
  const nextTime = new Date(nextTimeIso).getTime();
  return state.allFollowups.filter((item) => {
    if (!item.next_followup_at || item.customer_id === customerId) return false;
    const existingTime = new Date(item.next_followup_at).getTime();
    return Math.abs(existingTime - nextTime) < 60 * 60 * 1000;
  });
}

function renderProfile() {
  const customer = state.customer;
  $("callTitle").textContent = `${customer.parent_name} · ${customer.student_grade}${customer.intent_subject}`;
  $("callSubtitle").textContent = `${customer.current_school || "学校未填"} · ${customer.phone}`;
  $("profileBox").className = "profile-card";
  $("profileBox").innerHTML = `
    <div class="profile-title">
      <div>
        <strong>${customer.parent_name}</strong>
        <span>${customer.student_name || "学生未填"} · ${customer.student_grade} · ${customer.intent_subject}</span>
      </div>
      <span class="badge">${stageLabel(customer.current_stage)}</span>
    </div>
    <div class="profile-grid">
      <div><span>家长电话</span><strong>${customer.phone}</strong></div>
      <div><span>在读学校</span><strong>${customer.current_school || "未填写"}</strong></div>
      <div><span>成绩层级</span><strong>${customer.current_score_level || "未填写"}</strong></div>
      <div><span>距离校区</span><strong>${customer.distance_km ?? "未填"} km</strong></div>
    </div>
    <div class="strategy-box">
      <span>学习现状</span>
      <p>${customer.current_learning_status || "暂无学习现状。"}</p>
    </div>
  `;
}

function renderHistory() {
  const list = $("historyList");
  if (!state.followups.length) {
    list.innerHTML = `<div class="profile-empty">暂无历史跟进，适合先做首次有效沟通。</div>`;
    return;
  }
  list.innerHTML = state.followups
    .map(
      (item) => `
        <article class="timeline-item">
          <span>${new Date(item.followup_time).toLocaleString("zh-CN")} · ${objectionLabel(item.primary_objection)}</span>
          <strong>${item.next_action}</strong>
          <p>${item.communication_summary || item.surface_feedback}</p>
        </article>
      `,
    )
    .join("");
}

function renderGoal() {
  const latest = state.followups[0];
  let goal = "完成首次有效触达，确认需求、真实抗拒点和到访可能性";
  if (latest?.primary_objection === "consultant_not_trusted") {
    goal = "先建立专业信任，再锁定到校测评";
  } else if (latest?.primary_objection === "price_high") {
    goal = "重塑课程价值，确认预算顾虑和决策人";
  } else if (latest?.primary_objection === "studying_elsewhere") {
    goal = "做差异化诊断，争取试听对比机会";
  } else if (latest?.next_action) {
    goal = latest.next_action;
  }
  $("callGoal").textContent = goal;
}

async function loadPage() {
  if (!state.token) {
    toast("请先从 /demo 登录演示账号。");
    return;
  }
  if (!customerId) {
    toast("缺少客户 ID，请从客户池进入。");
    return;
  }
  state.customer = await api(`/api/v1/customers/${customerId}`);
  state.followups = await api(`/api/v1/followups?customer_id=${customerId}`);
  state.allFollowups = await api("/api/v1/followups");
  renderProfile();
  renderHistory();
  renderGoal();
  updateStageFields();
}

function renderSuggestion(data) {
  $("aiOutput").innerHTML = `
    <strong>${data.strategy_direction || "已生成建议"}</strong>
    <p><b>参考话术：</b>${data.recommended_script || "本次无需话术。"}</p>
    <p><b>信心反馈：</b>${data.confidence_feedback || "保持节奏，继续推进。"}</p>
    <p><b>知识补充：</b>${data.knowledge_tip || "暂无推荐语料。"}</p>
  `;
}

async function saveFollowup() {
  const nextFollowupAt = selectedNextFollowupAt();
  if (isScheduleStage($("stage").value)) {
    const conflicts = findScheduleConflicts(nextFollowupAt);
    if (conflicts.length) {
      const names = conflicts.map((item) => new Date(item.next_followup_at).toLocaleString("zh-CN")).join("、");
      const confirmed = window.confirm(`该时间段已有其他邀约安排：${names}。仍然保存吗？`);
      if (!confirmed) return;
    }
  }

  const followup = await api("/api/v1/followups", {
    method: "POST",
    body: JSON.stringify({
      customer_id: customerId,
      followup_time: new Date().toISOString(),
      channel: "phone",
      is_valid_contact: true,
      stage_at_followup: $("stage").value,
      surface_feedback: "电话沟通后记录",
      primary_objection: isScheduleStage($("stage").value) ? "need_consideration" : $("objection").value,
      guessed_real_reason: $("realReason").value,
      willing_to_visit: true,
      willing_to_trial: true,
      communication_summary: $("summary").value,
      next_action: $("nextAction").value,
      next_followup_at: nextFollowupAt,
      raw_input_text: $("summary").value,
    }),
  });
  const suggestion = await api(`/api/v1/ai/followups/${followup.followup_id}/suggestions`, {
    method: "POST",
  });
  renderSuggestion(suggestion);
  toast("已保存跟进并生成建议。");
  await loadPage();
}

$("refreshBtn").addEventListener("click", () => loadPage().catch((error) => toast(error.message)));
$("saveFollowupBtn").addEventListener("click", () => saveFollowup().catch((error) => toast(error.message)));
$("stage").addEventListener("change", updateStageFields);
loadPage().catch((error) => toast(error.message));
