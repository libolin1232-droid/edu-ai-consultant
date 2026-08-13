const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customer: null,
  customers: [],
  followups: [],
  importedFollowups: [],
  featureReadiness: null,
  allFollowups: [],
  appointments: [],
  knowledgeItems: [],
  adoptedKnowledgeIds: new Set(),
  currentUser: null,
  currentSuggestionId: "",
  currentSuggestion: null,
  savedFollowupId: "",
  taskCompleted: false,
  submissionMarker: "",
};

const $ = (id) => document.getElementById(id);
const { escapeHtml } = window.AppShared;
const params = new URLSearchParams(window.location.search);
const customerId = params.get("customerId");
const taskId = params.get("taskId");
const submissionStorageKey = `followupSubmission:${customerId || "missing"}:${taskId || "direct"}`;

function submissionMarker() {
  if (state.submissionMarker) return state.submissionMarker;
  let key = sessionStorage.getItem(submissionStorageKey);
  if (!key) {
    key = crypto.randomUUID();
    sessionStorage.setItem(submissionStorageKey, key);
  }
  state.submissionMarker = `__submission_key__:${key}`;
  return state.submissionMarker;
}

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2600);
}

function setButtonLoading(button, loadingText) {
  button.dataset.originalText = button.dataset.originalText || button.textContent;
  button.disabled = true;
  button.textContent = loadingText;
}

function clearButtonLoading(button) {
  button.disabled = false;
  button.textContent = button.dataset.originalText || button.textContent;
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

async function completeTaskAfterFollowup() {
  if (!taskId) return false;
  await api(`/api/v1/tasks/${encodeURIComponent(taskId)}/resolve`, {
    method: "POST",
    body: JSON.stringify({
      status: "resolved",
      notes: "独立跟进页保存跟进后自动完成任务",
    }),
  });
  return true;
}

function stageLabel(stage) {
  const labels = {
    new_lead: "新线索待跟进",
    first_contact: "首次接触中",
    contacted_wait_invite: "已建立联系待邀约",
    contacted_wait_trial: "已沟通待试听/测评",
    invited_wait_visit: "已邀约待到访",
    visited_wait_trial: "已到访待试听",
    trial_wait_plan: "已试听待方案",
    quoted_wait_close: "已报价待成交",
    won: "已成交",
    paused: "暂缓跟进",
    lost: "已流失",
  };
  return labels[stage] || stage;
}

function courseTypeLabel(value) {
  return { group_class: "班课", one_to_one: "一对一", undecided: "待评估班型" }[value] || "课程类型未确认";
}

function isManagerRole(role = state.currentUser?.role) {
  return ["consultant_manager", "principal", "admin"].includes(role);
}

function isResourcePoolCustomer(customer = state.customer) {
  return Boolean(customer?.pool_manager_id) && customer.owner_id === customer.pool_manager_id;
}

function readonlyReason() {
  if (!state.customer || state.customer.can_edit) return "";
  if (isManagerRole()) {
    return isResourcePoolCustomer()
      ? "该客户在主管资源池中，只有所属主管可维护和分配；当前账号只能查看历史。"
      : "该客户已分配给咨询师，管理角色只能查看画像、历史和建议，不能代写跟进、采纳知识或生成新的业务记录。";
  }
  return "当前账号只能维护本人负责客户。";
}

function setFollowupReadOnly() {
  const reason = readonlyReason();
  $("readonlyNotice").classList.toggle("hidden", !reason);
  $("readonlyNotice").innerHTML = reason ? `<strong>当前客户只读</strong><span>${escapeHtml(reason)}</span>` : "";
  $("editProfileLink").classList.toggle("hidden", Boolean(reason));
  [
    "contactResult",
    "invalidReason",
    "summary",
    "stage",
    "objection",
    "customObjection",
    "scheduledAt",
    "nextFollowupAt",
    "realReason",
    "nextAction",
  ].forEach((id) => {
    const field = $(id);
    if (field) field.disabled = Boolean(reason);
  });
  $("saveFollowupBtn").classList.toggle("hidden", Boolean(reason));
  $("generateLatestSuggestionBtn").disabled = Boolean(reason) || $("generateLatestSuggestionBtn").disabled;
  if (reason) $("generateLatestSuggestionBtn").title = reason;
}

function renderCustomerSwitcher() {
  $("customerSwitcher").innerHTML = state.customers
    .map(
      (item) =>
        `<option value="${item.customer_id}" ${item.customer_id === customerId ? "selected" : ""}>${escapeHtml(item.parent_name)} · ${escapeHtml(item.student_name || "学生未填")} · ${escapeHtml(stageLabel(item.current_stage))}</option>`,
    )
    .join("");
  renderWorkbenchCustomerList($("workbenchCustomerSearch")?.value || "");
}

function renderWorkbenchCustomerList(query = "") {
  const list = $("workbenchCustomerList");
  if (!list) return;
  const keyword = query.trim().toLowerCase();
  const visible = state.customers
    .filter((item) => {
      if (!keyword) return true;
      return [item.parent_name, item.student_name, item.phone, item.student_grade, item.intent_subject, stageLabel(item.current_stage)]
        .filter(Boolean)
        .some((value) => String(value).toLowerCase().includes(keyword));
    })
    .slice(0, 80);
  list.innerHTML = visible.length
    ? visible
        .map((item) => {
          const active = item.customer_id === customerId ? " active" : "";
          return `
            <a class="workbench-customer-item${active}" href="/followup-workbench?customerId=${encodeURIComponent(item.customer_id)}">
              <strong>${escapeHtml(item.parent_name || "未填写家长")}</strong>
              <span>${escapeHtml(item.student_name || "学生未填")} · ${escapeHtml(item.student_grade || "年级未填")} · ${escapeHtml(item.intent_subject || "科目未填")}</span>
              <small>${escapeHtml(stageLabel(item.current_stage))}</small>
            </a>
          `;
        })
        .join("")
    : `<div class="profile-empty">没有匹配的客户。</div>`;
}

function objectionLabel(objection, customText = "") {
  const labels = {
    consultant_not_trusted: "专业信任不足",
    need_consideration: "考虑一下",
    price_high: "价格太高",
    studying_elsewhere: "已在别家",
    distance_far: "距离太远",
    progress_mismatch_need_custom_class: "进度不匹配需组班",
    other: customText ? `其他：${customText}` : "其他（自定义）",
  };
  return labels[objection] || objection || "待判断";
}

function itemTypeLabel(type) {
  const labels = {
    sales: "销售话术",
    subject: "学科知识",
    student_psychology: "心理提示",
    inspiration_case: "启发案例",
  };
  return labels[type] || type || "知识";
}

function firstUsefulText(item) {
  return item.script || item.talking_points || item.strategy || item.content || item.recommended_action || "暂无可直接引用内容。";
}

function copyText(text) {
  const value = text || "";
  if (navigator.clipboard?.writeText) {
    return navigator.clipboard.writeText(value);
  }
  const area = document.createElement("textarea");
  area.value = value;
  area.style.position = "fixed";
  area.style.left = "-9999px";
  document.body.appendChild(area);
  area.focus();
  area.select();
  document.execCommand("copy");
  area.remove();
  return Promise.resolve();
}

function tomorrowIso() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  return date.toISOString();
}

function invalidReasonLabel(reason) {
  const labels = {
    not_answered: "无人接听",
    rejected: "拒接",
    hung_up: "接通后挂断",
    invalid_number: "号码无效",
    contact_later: "家长要求稍后联系",
  };
  return labels[reason] || "未形成有效沟通";
}

function isScheduleStage(stage) {
  return ["contacted_wait_trial", "invited_wait_visit", "visited_wait_trial"].includes(stage);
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
  const validContact = $("contactResult").value === "valid";
  const stage = $("stage").value;
  const scheduleMode = validContact && isScheduleStage(stage);
  document.querySelectorAll(".valid-only").forEach((node) => node.classList.toggle("hidden", !validContact));
  $("invalidReasonField").classList.toggle("hidden", validContact);
  $("objectionField").classList.toggle("hidden", !validContact);
  const customObjectionMode = validContact && $("objection").value === "other";
  $("customObjectionField").classList.toggle("hidden", !customObjectionMode);
  $("scheduleField").classList.toggle("hidden", !scheduleMode);
  $("nextFollowupField").classList.toggle("hidden", scheduleMode);
  if (scheduleMode && !$("scheduledAt").value) {
    $("scheduledAt").value = defaultScheduleValue();
  }
  if (!scheduleMode) {
    $("scheduledAt").value = "";
  }
  if (!customObjectionMode) {
    $("customObjection").value = "";
  }
  if (!validContact && !$("nextAction").value.trim()) {
    $("nextAction").value = "按约定时间再次联系";
  } else if (stage === "invited_wait_visit") {
    $("nextAction").value = "确认来访时间并提前发送测评价值说明";
  } else if (stage === "contacted_wait_trial") {
    $("nextAction").value = "确认试听/测评时间并提醒家长携带近期试卷";
  } else if (stage === "visited_wait_trial") {
    $("nextAction").value = "确认试听/测评时间并提醒家长携带试卷";
  }
}

function selectedNextFollowupAt() {
  const field = $("contactResult").value === "valid" && isScheduleStage($("stage").value)
    ? $("scheduledAt")
    : $("nextFollowupAt");
  if (!field.value) {
    throw new Error("请填写下次联系或来访时间。");
  }
  return new Date(field.value).toISOString();
}

function findScheduleConflicts(nextTimeIso) {
  const nextTime = new Date(nextTimeIso).getTime();
  const appointmentConflicts = state.appointments.filter((item) => {
    if (item.customer_id === customerId || !["scheduled", "rescheduled"].includes(item.status)) return false;
    const existingTime = new Date(item.scheduled_at).getTime();
    return Math.abs(existingTime - nextTime) < 60 * 60 * 1000;
  });
  const followupConflicts = state.allFollowups.filter((item) => {
    if (!item.next_followup_at || item.customer_id === customerId) return false;
    const existingTime = new Date(item.next_followup_at).getTime();
    return Math.abs(existingTime - nextTime) < 60 * 60 * 1000;
  });
  return [...appointmentConflicts, ...followupConflicts];
}

function renderProfile() {
  const customer = state.customer;
  $("callTitle").textContent = `${customer.parent_name} · ${customer.student_grade}${customer.intent_subject}`;
  $("callSubtitle").textContent = `${customer.current_school || "学校未填"} · ${customer.phone}`;
  $("profileBox").className = "profile-card";
  $("profileBox").innerHTML = `
    <div class="profile-title">
      <div>
        <strong>${escapeHtml(customer.parent_name)}</strong>
        <span>${escapeHtml(customer.student_name || "学生未填")} · ${escapeHtml(customer.student_grade)} · ${escapeHtml(customer.intent_subject)}</span>
      </div>
      <span class="badge">${escapeHtml(stageLabel(customer.current_stage))}</span>
    </div>
    <div class="profile-grid">
      <div><span>家长电话</span><strong>${escapeHtml(customer.phone)}</strong></div>
      <div><span>在读学校</span><strong>${escapeHtml(customer.current_school || "未填写")}</strong></div>
      <div><span>成绩层级</span><strong>${escapeHtml(customer.current_score_level || "未填写")}</strong></div>
      <div><span>距离校区</span><strong>${escapeHtml(customer.distance_km ?? "未填")} km</strong></div>
      <div><span>目标课程</span><strong>${escapeHtml(courseTypeLabel(customer.target_course_type))}</strong></div>
    </div>
    <div class="strategy-box">
      <span>学习现状</span>
      <p>${escapeHtml(customer.current_learning_status || "暂无学习现状。")}</p>
    </div>
  `;
}

function renderHistory() {
  const list = $("historyList");
  if (!state.followups.length && !state.importedFollowups.length) {
    list.innerHTML = `<div class="profile-empty">暂无历史跟进，适合先做首次有效沟通。</div>`;
    return;
  }
  const standardItems = state.followups.map((item) => ({
    sortTime: new Date(item.followup_time).getTime(),
    html: `
        <article class="timeline-item">
          <span>${new Date(item.followup_time).toLocaleString("zh-CN")} · ${escapeHtml(objectionLabel(item.primary_objection, item.guessed_real_reason))}</span>
          <strong>${escapeHtml(item.next_action)}</strong>
          <p>${escapeHtml(item.communication_summary || item.surface_feedback)}</p>
        </article>
      `,
  }));
  const importedItems = state.importedFollowups.map((item) => ({
    sortTime: item.occurred_at ? new Date(item.occurred_at).getTime() : 0,
    html: `
      <article class="timeline-item imported-history">
        <span>${item.occurred_at ? new Date(item.occurred_at).toLocaleDateString("zh-CN") : "日期未标记"} · 导入历史</span>
        <strong>${escapeHtml(item.consultant_name || "原负责咨询师")}</strong>
        <p>${escapeHtml(item.content)}</p>
      </article>
    `,
  }));
  list.innerHTML = [...standardItems, ...importedItems]
    .sort((left, right) => right.sortTime - left.sortTime)
    .map((item) => item.html)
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
  $("callGoal").textContent = taskId ? `${goal}（保存后自动完成当前任务）` : goal;
}

function renderTalkingPoint() {
  if (!state.featureReadiness?.knowledge_ready) {
    $("talkingPoint").textContent = state.featureReadiness?.message || "先补充学生年级和意向科目，完成后这里会显示参考内容。";
    return;
  }
  const subjectItem = state.knowledgeItems.find((item) => item.item_type === "subject");
  const salesItem = state.knowledgeItems.find((item) => item.item_type === "sales");
  const preferred = subjectItem || salesItem;
  if (preferred) {
    $("talkingPoint").textContent = firstUsefulText(preferred);
    return;
  }
  $("talkingPoint").textContent = "当前没有经过审核且与该客户匹配的知识，请先记录真实沟通内容或补充知识库。";
}

function renderKnowledgeItems() {
  const list = $("knowledgeList");
  const ready = state.featureReadiness?.knowledge_ready;
  if (!ready) {
    $("knowledgeCount").textContent = "待补资料";
    list.innerHTML = `<div class="profile-empty">${escapeHtml(state.featureReadiness?.message || "先补充客户基础资料。")}<br /><a href="/customer-detail?customerId=${encodeURIComponent(customerId)}&action=profile">去补充客户资料</a></div>`;
    renderTalkingPoint();
    return;
  }
  $("knowledgeCount").textContent = state.knowledgeItems.length ? `${state.knowledgeItems.length} 条可参考` : "暂无匹配";
  if (!state.knowledgeItems.length) {
    list.innerHTML = `<div class="profile-empty">暂无匹配知识。可以先到知识库维护页补充本年级、本科目或当前抗拒点的话术。</div>`;
    renderTalkingPoint();
    return;
  }
  list.innerHTML = state.knowledgeItems
    .map((item) => {
      const text = firstUsefulText(item);
      const detailRows = [
        item.diagnostic_questions ? `<p><b>可追问：</b>${escapeHtml(item.diagnostic_questions)}</p>` : "",
        item.next_action ? `<p><b>下一步：</b>${escapeHtml(item.next_action)}</p>` : "",
        item.confidence_feedback ? `<p><b>信心反馈：</b>${escapeHtml(item.confidence_feedback)}</p>` : "",
      ].join("");
      return `
        <article class="knowledge-card">
          <div class="knowledge-card-head">
            <div>
              <span>${escapeHtml(itemTypeLabel(item.item_type))} · ${escapeHtml(item.priority)}</span>
              <strong>${escapeHtml(item.title)}</strong>
            </div>
            <div class="knowledge-actions">
              <button class="ghost small-btn copy-knowledge" data-id="${escapeHtml(item.knowledge_id)}" ${state.customer?.can_edit ? "" : "disabled"}>
                复制
              </button>
              <button class="ghost small-btn adopt-knowledge" data-id="${escapeHtml(item.knowledge_id)}" ${state.customer?.can_edit ? "" : "disabled"}>
                ${state.adoptedKnowledgeIds.has(item.knowledge_id) ? "已采纳" : "采纳"}
              </button>
            </div>
          </div>
          <p>${escapeHtml(text)}</p>
          ${detailRows}
        </article>
      `;
    })
    .join("");
  list.querySelectorAll(".copy-knowledge").forEach((button) => {
    if (button.disabled) return;
    button.addEventListener("click", async () => {
      const item = state.knowledgeItems.find((entry) => entry.knowledge_id === button.dataset.id);
      if (!item) return;
      await copyText(firstUsefulText(item));
      await recordKnowledgeUsage(item.knowledge_id, "copied");
      toast("已复制推荐话术/知识点。");
    });
  });
  list.querySelectorAll(".adopt-knowledge").forEach((button) => {
    button.disabled = state.adoptedKnowledgeIds.has(button.dataset.id);
    if (!state.customer?.can_edit) button.disabled = true;
    button.addEventListener("click", async () => {
      await recordKnowledgeUsage(button.dataset.id, "adopted");
      state.adoptedKnowledgeIds.add(button.dataset.id);
      renderKnowledgeItems();
      toast("已记录采纳，后续可用于转化效果分析。");
    });
  });
  renderTalkingPoint();
}

async function recordKnowledgeUsage(knowledgeId, eventType) {
  const latestFollowup = state.followups[0];
  await api(`/api/v1/knowledge/${knowledgeId}/usage-events`, {
    method: "POST",
    body: JSON.stringify({
      event_type: eventType,
      customer_id: customerId,
      followup_id: latestFollowup?.followup_id || null,
      suggestion_id: state.currentSuggestionId || null,
    }),
  });
}

function normalizeKnowledgeItem(item) {
  return {
    knowledge_id: item.knowledge_id,
    item_type: item.item_type,
    title: item.title,
    category: item.category || "",
    grade: item.grade || "",
    subject: item.subject || "",
    objection: item.objection || "",
    script: item.script || "",
    strategy: item.strategy || "",
    content: item.content || "",
    talking_points: item.talking_points || "",
    diagnostic_questions: item.diagnostic_questions || "",
    next_action: item.next_action || "",
    confidence_feedback: item.confidence_feedback || "",
    priority: item.priority || "P1",
  };
}

function knowledgeFromSuggestion(data) {
  return (data.referenced_knowledge || data.raw_json?.matched_knowledge || []).map((item) => ({
    knowledge_id: item.knowledge_id,
    item_type: item.item_type,
    title: item.title,
    category: item.category || "",
    grade: item.grade || "",
    subject: item.subject || "",
    objection: item.objection || "",
    script: item.script || "",
    talking_points: item.talking_points || "",
    strategy: "",
    content: "",
    diagnostic_questions: "",
    next_action: "",
    confidence_feedback: "",
    priority: "P0",
  }));
}

async function loadKnowledgeRecommendations() {
  if (!state.customer) return;
  if (!state.featureReadiness?.knowledge_ready) {
    state.knowledgeItems = [];
    renderKnowledgeItems();
    return;
  }
  const latest = state.followups[0];
  const objection = $("objection").value || latest?.primary_objection;
  const data = await api("/api/v1/knowledge/recommendations", {
    method: "POST",
    body: JSON.stringify({
      customer_id: state.customer.customer_id,
      grade: state.customer.student_grade,
      subject: state.customer.intent_subject,
      school_name: state.customer.current_school,
      objection,
      keyword: state.customer.current_score_level,
      limit: 5,
    }),
  });
  if (!data.ready) {
    state.featureReadiness.knowledge_ready = false;
    state.featureReadiness.message = data.message;
  }
  state.knowledgeItems = data.items.map(normalizeKnowledgeItem);
  renderKnowledgeItems();
}

function latestValidFollowup() {
  return state.followups.find((item) => item.is_valid_contact) || null;
}

function suggestionMatchesCurrentProfile(suggestion) {
  const context = suggestion.raw_json?.customer_context || {};
  return (
    context.grade === state.customer.student_grade &&
    context.subject === state.customer.intent_subject &&
    context.school === (state.customer.current_school || "在读学校未填写") &&
    context.score_level === (state.customer.current_score_level || "成绩层级未填写") &&
    context.course_type === courseTypeLabel(state.customer.target_course_type)
  );
}

function updateLatestSuggestionButton() {
  const button = $("generateLatestSuggestionBtn");
  const latest = latestValidFollowup();
  if (!state.customer?.can_edit) {
    button.disabled = true;
    button.title = readonlyReason();
    return;
  }
  button.disabled = !state.featureReadiness?.knowledge_ready || !latest;
  button.title = !state.featureReadiness?.knowledge_ready
    ? "请先补充学生年级和意向科目"
    : !latest
      ? "请先保存一次有效沟通"
      : "使用最新客户资料和最近一次有效沟通重新生成，不会新增跟进记录";
}

async function loadLatestExistingSuggestion() {
  const latest = latestValidFollowup();
  updateLatestSuggestionButton();
  if (!latest || !state.featureReadiness?.knowledge_ready) return;
  const suggestions = await api(`/api/v1/ai/followups/${latest.followup_id}/suggestions`);
  const current = suggestions.find(suggestionMatchesCurrentProfile);
  if (current) {
    renderSuggestion(current);
    return;
  }
  if (suggestions.length) {
    $("aiOutput").innerHTML = `
      <strong>客户资料已更新，旧建议未继续展示</strong>
      <p>点击下方按钮，系统会结合最新资料和最近一次有效沟通重新生成，不会新增跟进记录。</p>
    `;
  }
}

async function generateLatestSuggestion() {
  if (!state.customer?.can_edit) throw new Error(readonlyReason());
  const latest = latestValidFollowup();
  if (!latest) throw new Error("请先保存一次有效沟通，再生成通话建议。");
  if (!state.featureReadiness?.knowledge_ready) throw new Error(state.featureReadiness?.message || "请先补充客户资料。");
  const button = $("generateLatestSuggestionBtn");
  setButtonLoading(button, "正在生成...");
  try {
    const suggestion = await api(`/api/v1/ai/followups/${latest.followup_id}/suggestions`, { method: "POST" });
    renderSuggestion(suggestion);
    toast("已根据最新资料生成建议，没有新增跟进记录。");
  } finally {
    clearButtonLoading(button);
    updateLatestSuggestionButton();
  }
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
  state.currentUser = await api("/api/v1/users/me");
  state.customers = await api("/api/v1/customers");
  state.customer = await api(`/api/v1/customers/${customerId}`);
  state.featureReadiness = await api(`/api/v1/customers/${customerId}/feature-readiness`);
  state.followups = await api(`/api/v1/followups?customer_id=${customerId}`);
  state.importedFollowups = await api(`/api/v1/customers/${customerId}/imported-followups`);
  state.allFollowups = await api("/api/v1/followups");
  state.appointments = await api("/api/v1/appointments");
  $("customerDetailLink").href = `/customer-detail?customerId=${state.customer.customer_id}`;
  const returnTo = `/followup-workbench?customerId=${encodeURIComponent(state.customer.customer_id)}`;
  $("editProfileLink").href = `/customer-detail?customerId=${state.customer.customer_id}&action=profile&returnTo=${encodeURIComponent(returnTo)}`;
  if (!state.savedFollowupId && [...$("stage").options].some((option) => option.value === state.customer.current_stage)) {
    $("stage").value = state.customer.current_stage;
  }
  if (!$("nextFollowupAt").value) {
    $("nextFollowupAt").value = toDatetimeLocalValue(new Date(tomorrowIso()));
  }
  renderProfile();
  setFollowupReadOnly();
  renderCustomerSwitcher();
  renderHistory();
  renderGoal();
  updateStageFields();
  await loadKnowledgeRecommendations();
  await loadLatestExistingSuggestion();
}

function renderSaveStatus({ needsAttention = false, detail, retrySuggestion = false, retryTask = false }) {
  const box = $("saveStatus");
  box.classList.remove("hidden");
  box.classList.toggle("needs-attention", needsAttention);
  $("saveStatusTitle").textContent = needsAttention ? "跟进已保存，部分后续动作待处理" : "本次跟进已保存";
  $("saveStatusDetail").textContent = detail;
  $("retrySuggestionBtn").classList.toggle("hidden", !retrySuggestion);
  $("retryTaskBtn").classList.toggle("hidden", !retryTask);
}

function lockSavedFollowupForm() {
  [
    "contactResult",
    "invalidReason",
    "summary",
    "stage",
    "objection",
    "customObjection",
    "scheduledAt",
    "nextFollowupAt",
    "realReason",
    "nextAction",
  ].forEach((id) => {
    $(id).disabled = true;
  });
  $("saveFollowupBtn").classList.add("is-saved");
}

async function generateSuggestionForSavedFollowup() {
  if (!state.savedFollowupId) return false;
  const existing = await api(`/api/v1/ai/followups/${state.savedFollowupId}/suggestions`);
  const suggestion = existing[0] || await api(`/api/v1/ai/followups/${state.savedFollowupId}/suggestions`, {
    method: "POST",
  });
  renderSuggestion(suggestion);
  $("retrySuggestionBtn").classList.add("hidden");
  return true;
}

async function retryTaskCompletion() {
  const completed = await completeTaskAfterFollowup();
  state.taskCompleted = completed || !taskId;
  $("retryTaskBtn").classList.add("hidden");
  return completed;
}

function renderSuggestion(data) {
  state.currentSuggestionId = data.suggestion_id || "";
  state.currentSuggestion = data;
  const fallbackReason = data.raw_json?.model_fallback_reason || "";
  const protectedFallbackLabels = {
    retry_cooldown: "短时间内已生成过建议，本次未重复调用模型",
    daily_request_limit: "今日模型调用次数已达保护上限",
    daily_token_limit: "今日模型 Token 已达保护上限",
  };
  const sourceLabel = data.model_provider
    ? data.status === "fallback_rule"
      ? protectedFallbackLabels[fallbackReason]
        ? `${protectedFallbackLabels[fallbackReason]}，已使用规则与知识库建议`
        : `模型调用失败，已使用规则与知识库建议 · ${data.model_provider}`
      : `模型增强建议 · ${data.model_name || data.model_provider}`
    : "规则与已发布知识库建议";
  const feedbackDecision = data.feedback?.decision || "";
  const feedbackLabel = feedbackDecision === "adopted"
    ? "已记录：准备采纳本次建议"
    : feedbackDecision === "not_applicable"
      ? "已记录：本次建议不适用"
      : "记录后将用于分析 AI 建议的实际效果";
  const adoptedSelected = feedbackDecision === "adopted";
  const notApplicableSelected = feedbackDecision === "not_applicable";
  const feedbackActions = state.customer?.can_edit
    ? `
      <div class="ai-feedback-panel ${feedbackDecision ? "recorded" : ""}">
        <div class="ai-feedback-actions" aria-label="AI 建议反馈">
          <button
            class="small-btn ai-feedback-btn ai-feedback-primary ${adoptedSelected ? "selected" : ""}"
            data-decision="adopted"
            aria-pressed="${adoptedSelected ? "true" : "false"}"
            ${adoptedSelected ? "disabled" : ""}
          >采纳本次建议</button>
          <button
            class="ghost small-btn ai-feedback-btn ai-feedback-secondary ${notApplicableSelected ? "selected" : ""}"
            data-decision="not_applicable"
            aria-pressed="${notApplicableSelected ? "true" : "false"}"
            ${notApplicableSelected ? "disabled" : ""}
          >本次不适用</button>
        </div>
        <small class="ai-feedback-status">${escapeHtml(feedbackLabel)}</small>
      </div>
    `
    : feedbackDecision
      ? `<small class="ai-feedback-status">${escapeHtml(feedbackLabel)}</small>`
      : "";
  $("aiOutput").innerHTML = `
    <small class="ai-source">${escapeHtml(sourceLabel)}</small>
    <strong>${escapeHtml(data.strategy_direction || "已生成建议")}</strong>
    <p><b>参考话术：</b>${escapeHtml(data.recommended_script || "本次无需话术。")}</p>
    <p><b>信心反馈：</b>${escapeHtml(data.confidence_feedback || "保持节奏，继续推进。")}</p>
    <p><b>知识补充：</b>${escapeHtml(data.knowledge_tip || "暂无推荐语料。")}</p>
    ${feedbackActions}
  `;
  $("aiOutput").querySelectorAll(".ai-feedback-btn").forEach((button) => {
    button.addEventListener("click", async () => {
      setButtonLoading(button, "记录中...");
      try {
        const feedback = await api(`/api/v1/ai/suggestions/${state.currentSuggestionId}/feedback`, {
          method: "PUT",
          body: JSON.stringify({ decision: button.dataset.decision }),
        });
        state.currentSuggestion.feedback = feedback;
        renderSuggestion(state.currentSuggestion);
        toast(feedback.decision === "adopted" ? "已记录采纳。" : "已记录本次不适用。");
      } finally {
        clearButtonLoading(button);
      }
    });
  });
  const matchedKnowledge = knowledgeFromSuggestion(data);
  if (matchedKnowledge.length) {
    state.knowledgeItems = matchedKnowledge;
    renderKnowledgeItems();
  }
}

async function saveFollowup() {
  if (!state.customer?.can_edit) {
    toast(readonlyReason());
    return;
  }
  if (state.savedFollowupId) {
    toast("本次跟进已经保存，请勿重复提交。");
    return;
  }
  const button = $("saveFollowupBtn");
  const validContact = $("contactResult").value === "valid";
  if (validContact && !$("summary").value.trim()) {
    throw new Error("有效沟通请填写通话速记。");
  }
  const customObjection = validContact && $("objection").value === "other"
    ? $("customObjection").value.trim()
    : "";
  if (validContact && $("objection").value === "other" && !customObjection) {
    throw new Error("选择其他抗拒点时，请填写具体情况。");
  }
  if (!$("nextAction").value.trim()) {
    throw new Error("请填写下一步动作。");
  }
  const nextFollowupAt = selectedNextFollowupAt();
  setButtonLoading(button, "正在保存跟进...");
  try {
    if (validContact && isScheduleStage($("stage").value)) {
      const conflicts = findScheduleConflicts(nextFollowupAt);
      if (conflicts.length) {
        const names = conflicts
          .map((item) => new Date(item.scheduled_at || item.next_followup_at).toLocaleString("zh-CN"))
          .join("、");
        const confirmed = window.confirm(`该时间段已有其他邀约安排：${names}。仍然保存吗？`);
        if (!confirmed) return;
      }
    }

    const invalidReason = validContact ? null : $("invalidReason").value;
    const followup = await api("/api/v1/followups", {
      method: "POST",
      body: JSON.stringify({
        customer_id: customerId,
        followup_time: new Date().toISOString(),
        channel: "phone",
        is_valid_contact: validContact,
        invalid_reason: invalidReason,
        stage_at_followup: validContact ? $("stage").value : state.customer.current_stage,
        surface_feedback: validContact ? $("summary").value.trim() : invalidReasonLabel(invalidReason),
        primary_objection: validContact ? $("objection").value : "insufficient_information",
        guessed_real_reason: validContact ? customObjection || $("realReason").value.trim() || null : null,
        willing_to_visit: validContact && isScheduleStage($("stage").value) ? true : null,
        willing_to_trial: validContact && ["contacted_wait_trial", "visited_wait_trial"].includes($("stage").value) ? true : null,
        communication_summary: $("summary").value.trim() || null,
        next_action: $("nextAction").value,
        next_followup_at: nextFollowupAt,
        manual_notes: submissionMarker(),
        raw_input_text: $("summary").value.trim() || null,
      }),
    });
    state.savedFollowupId = followup.followup_id;
    sessionStorage.removeItem(submissionStorageKey);
    button.textContent = "本次跟进已保存";
    button.disabled = true;
    lockSavedFollowupForm();
    renderSaveStatus({ detail: "跟进记录和下次安排已写入，正在处理关联任务和建议。" });

    const results = await Promise.allSettled([
      validContact ? generateSuggestionForSavedFollowup() : Promise.resolve(false),
      retryTaskCompletion(),
    ]);
    const suggestionFailed = validContact && results[0].status === "rejected";
    const taskFailed = Boolean(taskId) && results[1].status === "rejected";
    if (!validContact) {
      $("aiOutput").innerHTML = `
        <strong>本次为无效沟通，不生成 AI 攻单建议</strong>
        <p>系统已记录“${escapeHtml(invalidReasonLabel(invalidReason))}”，请按已安排时间再次联系。</p>
      `;
    }
    renderSaveStatus({
      needsAttention: suggestionFailed || taskFailed,
      detail: suggestionFailed || taskFailed
        ? "跟进记录不会重复保存。请仅重试下方未完成的后续动作。"
        : `${validContact ? `客户阶段已同步为“${stageLabel($("stage").value)}”，AI 建议已生成` : "无效沟通已记录，客户阶段保持不变"}${taskId ? "，当前任务已完成" : "，下次安排已生效"}。`,
      retrySuggestion: suggestionFailed,
      retryTask: taskFailed,
    });
    toast("本次跟进已保存。");
    await loadPage();
  } finally {
    if (!state.savedFollowupId) clearButtonLoading(button);
  }
}

$("refreshBtn").addEventListener("click", () => loadPage().catch((error) => toast(error.message)));
$("generateLatestSuggestionBtn").addEventListener("click", () => generateLatestSuggestion().catch((error) => toast(error.message)));
$("saveFollowupBtn").addEventListener("click", () => saveFollowup().catch((error) => toast(error.message)));
$("retrySuggestionBtn").addEventListener("click", () => {
  setButtonLoading($("retrySuggestionBtn"), "正在重试...");
  generateSuggestionForSavedFollowup()
    .then(() => renderSaveStatus({ detail: "AI 建议已生成，跟进记录没有重复保存。", retryTask: !state.taskCompleted && Boolean(taskId) }))
    .catch((error) => toast(error.message))
    .finally(() => clearButtonLoading($("retrySuggestionBtn")));
});
$("retryTaskBtn").addEventListener("click", () => {
  setButtonLoading($("retryTaskBtn"), "正在重试...");
  retryTaskCompletion()
    .then(() => renderSaveStatus({ detail: "当前任务已完成，跟进记录没有重复保存。" }))
    .catch((error) => toast(error.message))
    .finally(() => clearButtonLoading($("retryTaskBtn")));
});
$("contactResult").addEventListener("change", updateStageFields);
$("stage").addEventListener("change", () => {
  updateStageFields();
  loadKnowledgeRecommendations().catch((error) => toast(error.message));
});
$("objection").addEventListener("change", () => {
  updateStageFields();
  loadKnowledgeRecommendations().catch((error) => toast(error.message));
});
$("customerSwitcher").addEventListener("change", (event) => {
  window.location.href = `/followup-workbench?customerId=${encodeURIComponent(event.target.value)}`;
});
$("workbenchCustomerSearch")?.addEventListener("input", (event) => renderWorkbenchCustomerList(event.target.value));
loadPage().catch((error) => toast(error.message));
