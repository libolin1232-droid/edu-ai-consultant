const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  followups: [],
  priorities: [],
  taskCenter: null,
  overview: null,
  dataQuality: null,
  knowledgePerformance: null,
  aiPerformance: null,
  conversionHistory: null,
  conversionDays: 30,
  reviewPeriod: "week",
  suggestions: {},
  selectedCustomerId: "",
  selectedFollowupId: "",
  selectedTaskId: "",
  sessionVersion: 0,
  customerCreationComplete: false,
  customerCreationFollowupSaved: false,
  activeModule: "home",
  currentUser: JSON.parse(localStorage.getItem("eduAiUser") || "null"),
};

const $ = (id) => document.getElementById(id);
const FEISHU_LOGIN_STATE_KEY = "eduAiFeishuLoginState";

function setText(id, value) {
  const node = $(id);
  if (node) node.textContent = value;
}

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2600);
}

const customerFormFieldIds = [
  "parentName",
  "studentName",
  "studentGrade",
  "intentSubject",
  "phone",
  "wechatId",
  "currentSchool",
  "scoreLevel",
  "distanceKm",
  "learningElsewhere",
  "leadSource",
  "learningStatus",
];

function setButtonLoading(button, loadingText) {
  button.dataset.originalText = button.dataset.originalText || button.textContent;
  button.disabled = true;
  button.textContent = loadingText;
}

function clearButtonLoading(button) {
  button.disabled = false;
  button.textContent = button.dataset.originalText || button.textContent;
}

function setCustomerFormDisabled(disabled) {
  customerFormFieldIds.forEach((id) => {
    const field = $(id);
    if (field) field.disabled = disabled;
  });
}

function resetCustomerFormForNext() {
  state.customerCreationComplete = false;
  state.customerCreationFollowupSaved = false;
  state.selectedCustomerId = "";
  state.selectedFollowupId = "";
  $("customerCreateStatus").classList.add("hidden");
  $("customerCreateStatus").innerHTML = "";
  setCustomerFormDisabled(false);
  customerFormFieldIds.forEach((id) => {
    const field = $(id);
    if (!field) return;
    if (field.tagName.toLowerCase() === "select") {
      field.selectedIndex = 0;
    } else {
      field.value = "";
    }
  });
  $("createCustomerBtn").textContent = "创建客户";
  $("createCustomerBtn").dataset.mode = "create";
  $("summary").value = "";
  $("customObjection").value = "";
  $("appointmentAt").value = "";
  setDefaultNextFollowupTime();
  updateInitialFollowupFields();
  $("followupSaveStatus").classList.add("hidden");
  $("followupSaveStatus").innerHTML = "";
  $("createFollowupBtn").classList.remove("is-confirmed");
  $("createFollowupBtn").dataset.originalText = "提交首次跟进";
  $("aiOutput").innerHTML = `
    <strong>等待生成建议</strong>
    <p>请先创建客户并提交跟进记录，系统会基于当前客户生成 AI 建议。</p>
  `;
  renderMetrics();
  syncFlowState();
}

function markCustomerCreated(customer) {
  state.customerCreationComplete = true;
  state.customerCreationFollowupSaved = false;
  setCustomerFormDisabled(true);
  $("customerCreateStatus").classList.remove("hidden");
  $("customerCreateStatus").innerHTML = `
    <strong>已创建：${customer.parent_name} · ${customer.student_grade}${customer.intent_subject}</strong>
    <span>现在可以直接记录这个客户的首次跟进；如需录入下一位客户，请点击“继续新建客户”。</span>
  `;
  $("createCustomerBtn").textContent = "继续新建客户";
  $("createCustomerBtn").dataset.mode = "reset";
  $("createCustomerBtn").disabled = false;
  $("followupSaveStatus").classList.add("hidden");
  $("followupSaveStatus").innerHTML = "";
  $("summary").focus();
  syncFlowState();
}

function syncFlowState() {
  const hasCustomer = Boolean(state.selectedCustomerId);
  const hasFollowup = Boolean(state.selectedFollowupId);
  if ($("createFollowupBtn")) {
    const followupSaved = state.customerCreationComplete && state.customerCreationFollowupSaved;
    $("createFollowupBtn").disabled = !hasCustomer || !state.customerCreationComplete || followupSaved;
    $("createFollowupBtn").textContent = followupSaved ? "首次跟进已保存" : "提交首次跟进";
    $("createFollowupBtn").classList.toggle("is-confirmed", followupSaved);
  }
  if ($("suggestBtn")) $("suggestBtn").disabled = !hasFollowup;
}

function markFirstFollowupSaved(customerId, stage, appointmentCreated) {
  const customer = state.customers.find((item) => item.customer_id === customerId);
  state.customerCreationFollowupSaved = true;
  const status = $("followupSaveStatus");
  status.classList.remove("hidden");
  status.innerHTML = `
    <strong>首次跟进已保存到：${customer?.parent_name || "当前客户"}</strong>
    <span>当前阶段：${stageLabel(stage)}。${appointmentCreated ? "正式邀约已同步到邀约日历。" : "下次提醒已进入今日任务和任务中心。"}</span>
    <span>页面会保留在这位客户，方便继续生成 AI 建议；系统不会自动切换到下一位。</span>
    <div class="flow-status-actions">
      <a href="/customer-detail?customerId=${customerId}">查看客户详情</a>
      <a href="/followup-workbench?customerId=${customerId}">继续跟进</a>
    </div>
  `;
  syncFlowState();
}

function canViewManagerDashboard() {
  return ["consultant_manager", "principal", "admin"].includes(state.currentUser?.role);
}

function syncRoleNavigation() {
  document.querySelectorAll(".manager-only").forEach((item) => {
    item.classList.toggle("hidden", !canViewManagerDashboard());
  });
}

function showLoggedOut(message = "请重新登录后继续。") {
  state.token = "";
  state.currentUser = null;
  state.customers = [];
  state.followups = [];
  state.priorities = [];
  state.taskCenter = null;
  state.overview = null;
  state.dataQuality = null;
  state.knowledgePerformance = null;
  state.conversionHistory = null;
  state.selectedCustomerId = "";
  state.selectedFollowupId = "";
  state.selectedTaskId = "";
  state.customerCreationComplete = false;
  state.customerCreationFollowupSaved = false;
  localStorage.removeItem("eduAiToken");
  localStorage.removeItem("eduAiUser");
  $("loginBox").classList.remove("hidden");
  $("userCard").classList.add("hidden");
  $("loginStatus").textContent = message;
  syncRoleNavigation();
  window.AppWorkspaceNav?.refresh();
  renderMetrics();
  renderReview();
  renderDataQuality();
  renderPersonalKnowledgePerformance();
  renderConversionHistory();
  renderCustomers();
  renderPriorities();
  syncFlowState();
}

function showLoggedIn(user = state.currentUser) {
  $("loginBox").classList.add("hidden");
  $("userCard").classList.remove("hidden");
  $("userName").textContent = user?.name || "演示咨询师";
  syncRoleNavigation();
  window.AppWorkspaceNav?.refresh();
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
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = { detail: text };
    }
  }
  if (!response.ok) {
    if (response.status === 401 && state.token && path !== "/api/v1/auth/login") {
      showLoggedOut("登录已过期，请重新登录。");
    }
    throw new Error(data?.detail || data?.message || `请求失败：${response.status}`);
  }
  return data;
}

function renderMetrics() {
  const selectedSuggestion = state.suggestions[state.selectedFollowupId];
  setText("metricStrategy", selectedSuggestion ? "攻单建议已生成" : "先建信任");
  setText("metricStrategyTip", selectedSuggestion?.strategy_direction || "围绕年级特点和学科方法建立信任");
  const overview = state.overview;
  const tasks = state.taskCenter || {};
  setText("homeTotalCustomers", overview?.total_customers || 0);
  setText("homeActiveCustomers", overview?.active_customers || 0);
  setText("homeTodayTasks", tasks.total || 0);
  setText("homeOverdueTasks", tasks.overdue_count || 0);
  setText("homeValidRate", percent(overview?.valid_contact_rate || 0));
  setText("homeWonCustomers", overview?.won_customers || 0);
  setText("homeTaskBadge", tasks.total ? `${tasks.total} 项待处理` : "已清空");
  let action = overview?.action_suggestions?.[0] || "登录后根据客户、任务和跟进数据生成今日经营提示。";
  if ((overview?.total_customers || 0) === 0) {
    action = "当前暂无客户，请先新建或导入客户；形成真实跟进后再生成经营判断。";
  } else if ((tasks.overdue_count || 0) > 0) {
    action = `当前有 ${tasks.overdue_count} 条超期任务，建议先完成这些真实待办，再处理常规跟进。`;
  } else if (overview?.weekly_review?.action_suggestions?.length) {
    action = overview.weekly_review.action_suggestions[0];
  }
  const insight = $("homeInsight");
  if (insight) {
    insight.classList.toggle("is-empty", (overview?.total_customers || 0) === 0);
    insight.classList.toggle("is-risk", (overview?.total_customers || 0) > 0 && (tasks.overdue_count || 0) > 0);
    insight.classList.toggle("is-normal", (overview?.total_customers || 0) > 0 && (tasks.overdue_count || 0) === 0);
  }
  setText("homeActionSuggestion", action);
  renderOperatingOverview();
}

function funnelStages(key) {
  const groups = {
    new: ["new_lead", "first_contact"],
    contacted: ["contacted_wait_invite"],
    invited: ["contacted_wait_trial", "invited_wait_visit"],
    visited: ["visited_wait_trial"],
    trial: ["trial_wait_plan"],
    closing: ["quoted_wait_close"],
    won: ["won"],
  };
  return groups[key] || [];
}

function renderOperatingOverview() {
  const appointments = state.overview?.weekly_appointments;
  const appointmentBox = $("weeklyAppointmentOverview");
  const funnelBox = $("conversionFunnel");
  if (!appointments) {
    appointmentBox.innerHTML = `<div class="profile-empty">登录后显示本周邀约结果。</div>`;
    funnelBox.innerHTML = `<div class="profile-empty">登录后显示当前客户阶段。</div>`;
    return;
  }
  const appointmentItems = [
    ["scheduled", "待到店", appointments.scheduled],
    ["arrived", "已到访", appointments.arrived],
    ["completed", "试听完成", appointments.completed],
    ["no_show", "爽约", appointments.no_show],
    ["cancelled", "取消", appointments.cancelled],
    ["rescheduled", "改期", appointments.rescheduled],
  ];
  const recoveryCount = appointments.no_show + appointments.cancelled;
  appointmentBox.innerHTML = `
    <div class="operating-highlight"><span>本周正式邀约</span><strong>${appointments.total}</strong><small>到访 ${appointments.visit_total} · 试听 ${appointments.trial_total}</small></div>
    <div class="operating-highlight"><span>已出结果履约率</span><strong>${percent(appointments.success_rate)}</strong><small>${appointments.success_count} / ${appointments.result_count}</small></div>
    ${appointmentItems.map(([key, label, count]) => `<a href="/followup-calendar?status=${key}&label=${encodeURIComponent(label)}"><span>${label}</span><strong>${count}</strong></a>`).join("")}
    ${recoveryCount ? `<a class="operating-alert" href="/followup-calendar?status=no_show&label=${encodeURIComponent("爽约待挽回")}">本周有 ${recoveryCount} 个爽约或取消，建议优先安排挽回</a>` : ""}
  `;
  const funnel = state.overview.conversion_funnel || [];
  const maxCount = Math.max(...funnel.map((item) => item.count), 1);
  funnelBox.innerHTML = funnel
    .map((item) => {
      const stages = funnelStages(item.key).join(",");
      return `<a href="/customer-pool?stages=${encodeURIComponent(stages)}&label=${encodeURIComponent(item.label)}"><span>${item.label}</span><i><b style="width:${Math.max((item.count / maxCount) * 100, item.count ? 8 : 0)}%"></b></i><strong>${item.count}</strong></a>`;
    })
    .join("");
}

function renderConversionHistory() {
  const report = state.conversionHistory;
  const meta = $("conversionHistoryMeta");
  const rates = $("stageConversionRates");
  const trend = $("conversionTrend");
  if (!report) {
    meta.classList.remove("warning");
    meta.textContent = "登录后查看历史转化。";
    rates.innerHTML = `<div class="profile-empty">暂无阶段转化数据。</div>`;
    trend.innerHTML = `<div class="profile-empty">暂无阶段推进数据。</div>`;
    return;
  }
  const coverage = percent(report.stage_log_coverage_rate);
  const coverageLow = report.stage_log_coverage_rate < 0.8;
  meta.classList.toggle("warning", coverageLow || !report.sample_sufficient);
  meta.textContent = `${report.cohort_start} 至 ${report.cohort_end} 新客 ${report.cohort_size} 人 · 阶段日志覆盖 ${coverage} · ${report.sample_sufficient ? "样本量可观察" : "样本不足，仅供观察"}${coverageLow ? " · 历史趋势仅反映已记录的阶段变化" : ""}`;
  rates.innerHTML = report.stage_rates
    .map((item) => `
      <div class="stage-rate-row">
        <span>${item.label}</span>
        <div><i><b style="width:${Math.round(item.from_previous_rate * 100)}%"></b></i><small>${item.reached} / ${item.previous_reached} · 新客累计 ${percent(item.from_lead_rate)}</small></div>
        <strong>${percent(item.from_previous_rate)}</strong>
      </div>
    `)
    .join("");
  trend.innerHTML = `
    <table>
      <thead><tr><th>周起始</th><th>新增</th><th>邀约</th><th>到访</th><th>试听</th><th>成交</th></tr></thead>
      <tbody>${report.trend.map((item) => `<tr><td>${item.week_label}</td><td>${item.new_customers}</td><td>${item.invited}</td><td>${item.visited}</td><td>${item.trial}</td><td>${item.won}</td></tr>`).join("")}</tbody>
    </table>
  `;
}

async function loadConversionHistory(days = state.conversionDays) {
  state.conversionDays = days;
  document.querySelectorAll("[data-conversion-days]").forEach((button) => {
    button.classList.toggle("active", Number(button.dataset.conversionDays) === days);
  });
  state.conversionHistory = await api(`/api/v1/dashboard/conversion-history?days=${days}`);
  renderConversionHistory();
}

function setActiveModule(moduleName) {
  state.activeModule = moduleName;
  document.querySelectorAll(".module-section").forEach((section) => {
    section.classList.toggle("hidden", moduleName === "home" || section.id !== `module-${moduleName}`);
  });
  document.querySelectorAll("[data-module-link]").forEach((link) => {
    link.classList.toggle("active", link.dataset.moduleLink === moduleName);
  });
  if ($("module-home")) {
    $("module-home").classList.toggle("hidden", moduleName !== "home");
  }
}

function percent(value) {
  return `${Math.round((value || 0) * 100)}%`;
}

function integer(value) {
  return Number(value || 0).toLocaleString("zh-CN");
}

function latencyLabel(value) {
  if (value === null || value === undefined) return "-";
  if (value >= 1000) return `${(value / 1000).toFixed(1)}秒`;
  return `${value}ms`;
}

function renderReview() {
  const node = $("reviewList");
  const summaryNode = $("reviewPeriodSummary");
  const overview = state.overview;
  if (!overview) {
    summaryNode.innerHTML = `
      <div><span>跟进</span><strong>0</strong></div>
      <div><span>有效沟通</span><strong>0%</strong></div>
      <div><span>到访意向</span><strong>0</strong></div>
      <div><span>试听意向</span><strong>0</strong></div>
    `;
    node.innerHTML = `<div><span>等待数据</span><strong>登录后自动生成复盘</strong></div>`;
    return;
  }

  const review = state.reviewPeriod === "month" ? overview.monthly_review : overview.weekly_review;
  const topLossReason = review.loss_reason_distribution[0];
  summaryNode.innerHTML = `
    <div><span>跟进</span><strong>${review.total_followups}</strong></div>
    <div><span>有效沟通</span><strong>${percent(review.valid_contact_rate)}</strong></div>
    <div><span>到访意向</span><strong>${review.visit_intent_count}</strong></div>
    <div><span>试听意向</span><strong>${review.trial_intent_count}</strong></div>
  `;
  node.innerHTML = `
    <div><span>高频抗拒点</span><strong>${review.top_objection ? `${review.top_objection.label} · ${review.top_objection.count}次` : "暂无跟进记录"}</strong></div>
    <div><span>超期未跟进</span><strong>${review.overdue_followup_count} 个客户</strong></div>
    <div><span>专业信任风险</span><strong>${review.trust_risk_count} 次</strong></div>
    <div><span>流失结果</span><strong>${review.lost_count} 次${topLossReason ? ` · ${topLossReason.label}` : ""}</strong></div>
    ${review.action_suggestions.map((item) => `<div><span>建议动作</span><strong>${item}</strong></div>`).join("")}
  `;
}

function renderAiSuggestionPerformance() {
  const report = state.aiPerformance;
  const summary = $("aiPerformanceSummary");
  const message = $("aiPerformanceMessage");
  const scopeNode = $("aiPerformanceScope");
  if (!summary || !message || !scopeNode) return;
  if (!report) {
    scopeNode.textContent = "登录后查看";
    summary.innerHTML = `
      <div><span>建议数</span><strong>0</strong></div>
      <div><span>模型增强</span><strong>0</strong></div>
      <div><span>规则回退</span><strong>0</strong></div>
      <div><span>反馈覆盖率</span><strong>0%</strong></div>
      <div><span>采纳率</span><strong>0%</strong></div>
      <div><span>平均耗时</span><strong>-</strong></div>
      <div><span>Token 用量</span><strong>0 / 0</strong></div>
    `;
    message.textContent = "登录后读取近30天 AI 建议反馈。样本不足时只提示继续积累，不做排名或绩效定性。";
    return;
  }

  const isWorkspaceScope = report.scope === "workspace";
  const sampleInsufficient = report.suggestion_count < 10 || report.feedback_count < 5;
  scopeNode.textContent = isWorkspaceScope ? "工作空间统计" : "个人统计";
  summary.innerHTML = `
    <div><span>建议数</span><strong>${integer(report.suggestion_count)}</strong></div>
    <div><span>模型增强</span><strong>${integer(report.model_enhanced_count)}</strong></div>
    <div><span>规则回退</span><strong>${integer(report.fallback_count)}</strong></div>
    <div><span>反馈覆盖率</span><strong>${percent(report.feedback_coverage_rate)}</strong></div>
    <div><span>采纳率</span><strong>${percent(report.adoption_rate)}</strong></div>
    <div><span>平均耗时</span><strong>${latencyLabel(report.average_latency_ms)}</strong></div>
    <div><span>Token 用量</span><strong>${integer(report.token_input)} / ${integer(report.token_output)}</strong></div>
  `;

  if (!report.suggestion_count) {
    message.textContent = "近30天暂无 AI 建议记录。先从有效跟进生成建议，再观察采纳与不适用反馈。";
  } else if (sampleInsufficient) {
    message.textContent = `近30天已有 ${integer(report.suggestion_count)} 条建议、${integer(report.feedback_count)} 条反馈，样本仍少。继续积累真实反馈，暂不做咨询师排名或绩效定性。`;
  } else {
    message.textContent = `近30天覆盖 ${integer(report.customer_count)} 位客户；纯规则建议 ${integer(report.rule_only_count)} 条，不适用反馈 ${integer(report.not_applicable_count)} 条。这里只用于观察建议质量，不做个人排名。`;
  }
}

function renderPersonalKnowledgePerformance() {
  const report = state.knowledgePerformance;
  const summary = $("personalKnowledgeSummary");
  const message = $("personalKnowledgeMessage");
  const isManagerView = canViewManagerDashboard();
  $("personalKnowledgeTitle").textContent = isManagerView ? "团队知识采纳摘要" : "我的知识采纳";
  if (!report || !report.items?.length) {
    summary.innerHTML = `
      <div><span>使用动作</span><strong>0</strong></div>
      <div><span>复制</span><strong>0</strong></div>
      <div><span>采纳</span><strong>0</strong></div>
      <div><span>采纳率</span><strong>0%</strong></div>
    `;
    message.textContent = "当前周期暂无知识使用记录。可在跟进工作台复制或采纳推荐知识。";
    return;
  }
  if (isManagerView) {
    summary.innerHTML = `
      <div><span>使用动作</span><strong>${report.total_events}</strong></div>
      <div><span>复制</span><strong>${report.copied_events}</strong></div>
      <div><span>采纳</span><strong>${report.adopted_events}</strong></div>
      <div><span>团队采纳率</span><strong>${percent(report.adoption_rate)}</strong></div>
    `;
    message.textContent = "当前为管理账号，这里显示团队摘要；咨询师对比和知识价值排行请进入主管看板。";
    return;
  }
  const item = report.items[0];
  summary.innerHTML = `
    <div><span>使用动作</span><strong>${item.total_events}</strong></div>
    <div><span>复制</span><strong>${item.copied_events}</strong></div>
    <div><span>采纳</span><strong>${item.adopted_events}</strong></div>
    <div><span>采纳率</span><strong>${percent(item.adoption_rate)}</strong></div>
  `;
  if (!item.sample_sufficient) {
    message.textContent = "当前样本较少，先持续记录复制与采纳，不急于判断效果。";
  } else if (item.performance_label === "low_adoption") {
    message.textContent = "推荐知识已有使用，但采纳记录偏少。请确认实际用于沟通后及时点击采纳。";
  } else {
    message.textContent = `已关联 ${item.outcome_customer_count} 个有结果客户${item.outcome_customer_count ? `，成交率 ${percent(item.won_rate)}` : ""}。`;
  }
}

async function loadPersonalKnowledgePerformance() {
  const period = state.reviewPeriod === "month" ? "30d" : "7d";
  state.knowledgePerformance = await api(`/api/v1/knowledge/consultant-performance?period=${period}`);
  renderPersonalKnowledgePerformance();
}

function escapeHtml(value) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function dataQualityAction(issue) {
  if (issue.issue_type === "missing_profile") {
    return {
      href: `/customer-detail?customerId=${issue.customer_id}&action=profile`,
      label: "补充客户资料",
    };
  }
  if (["missing_outcome", "outcome_stage_mismatch"].includes(issue.issue_type)) {
    return {
      href: `/customer-detail?customerId=${issue.customer_id}&action=outcome`,
      label: issue.issue_type === "missing_outcome" ? "补充客户结果" : "核对客户结果",
    };
  }
  if (issue.issue_type === "missing_summary") {
    return {
      href: `/followup-workbench?customerId=${issue.customer_id}`,
      label: "进入跟进修复",
    };
  }
  return { href: `/followup-workbench?customerId=${issue.customer_id}`, label: "进入跟进处理" };
}

function renderDataQuality() {
  const report = state.dataQuality;
  const summary = report?.summary;
  const list = $("dataQualityList");
  if (!report) {
    $("dataQualityBadge").textContent = "0 个客户受影响";
    $("dataQualitySummary").innerHTML = "";
    list.innerHTML = `<div class="profile-empty">登录后显示需要补充结果或跟进信息的客户。</div>`;
    return;
  }
  $("dataQualityBadge").textContent = `${summary.affected_customer_count} 个客户受影响`;
  $("dataQualitySummary").innerHTML = `
    <div><span>资料缺失</span><strong>${summary.profile_quality_count}</strong></div>
    <div><span>全部问题</span><strong>${summary.total_issue_count}</strong></div>
    <div><span>高优先级</span><strong>${summary.high_issue_count}</strong></div>
    <div><span>结果缺失</span><strong>${summary.missing_outcome_count}</strong></div>
    <div><span>跟进质量</span><strong>${summary.followup_quality_count}</strong></div>
  `;
  if (!report.issues.length) {
    list.innerHTML = `<div class="profile-empty">当前没有需要修复的数据质量问题。</div>`;
    return;
  }
  list.innerHTML = report.issues
    .slice(0, 12)
    .map((issue) => {
      const action = dataQualityAction(issue);
      return `
        <article class="data-quality-item ${issue.severity}">
          <div>
            <span>${issue.severity === "high" ? "高优先级" : "需关注"} · ${escapeHtml(issue.customer_name)} · ${stageLabel(issue.customer_stage)}</span>
            <strong>${escapeHtml(issue.title)}</strong>
            <p>${escapeHtml(issue.detail)}</p>
          </div>
          <a class="data-quality-action" href="${action.href}">${action.label}</a>
        </article>
      `;
    })
    .join("");
}

function setReviewPeriod(period) {
  state.reviewPeriod = period;
  $("reviewWeekBtn").classList.toggle("active", period === "week");
  $("reviewMonthBtn").classList.toggle("active", period === "month");
  renderReview();
  loadPersonalKnowledgePerformance().catch((error) => toast(error.message));
}

function priorityBuckets() {
  return {
    close: state.priorities.filter((item) => ["quoted_wait_close", "visited_wait_trial"].includes(item.current_stage)).length,
    trial: state.priorities.filter((item) => ["contacted_wait_invite", "contacted_wait_trial", "invited_wait_visit"].includes(item.current_stage)).length,
    trust: state.priorities.filter((item) => item.last_objection === "consultant_not_trusted").length,
    overdue: state.priorities.filter((item) => item.is_overdue).length,
  };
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
    other: "其他（自定义）",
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

function taskTypeLabel(type) {
  const labels = {
    first_touch: "首次触达",
    overdue_followup: "超时跟进",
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

function taskPriorityLabel(priority) {
  if (priority === "high") return "高优先级";
  if (priority === "medium") return "中优先级";
  return "低优先级";
}

function renderCustomers() {
  renderCustomerPoolSummary();
  renderCustomerProfile(state.customers.find((item) => item.customer_id === state.selectedCustomerId) || state.customers[0]);
}

function renderPriorities() {
  const board = $("priorityBoard");
  const tasks = state.taskCenter?.items || [];
  if (!tasks.length) {
    state.selectedTaskId = "";
    board.innerHTML = state.token
      ? `<div class="profile-empty">今日任务已清空。可以从全部客户里提前跟进高潜客户，或进入经营复盘查看本周节奏。</div>`
      : `<div class="profile-empty">登录后显示今日需要处理的客户和任务。</div>`;
    return;
  }

  if (!tasks.some((item) => item.task_id === state.selectedTaskId)) {
    state.selectedTaskId = tasks[0].task_id;
  }
  const selectedTask = tasks.find((item) => item.task_id === state.selectedTaskId) || tasks[0];
  const customerLine = selectedTask.customer_id
    ? `${selectedTask.parent_name} · ${selectedTask.student_grade}${selectedTask.intent_subject}`
    : selectedTask.parent_name;
  const stageText = selectedTask.current_stage ? stageLabel(selectedTask.current_stage) : "独立待办";
  const taskEditor = selectedTask.task_type === "manual_task"
    ? renderManualTaskDetail(selectedTask)
    : selectedTask.task_type === "close_quote"
      ? renderOutcomeTaskDetail(selectedTask, customerLine, stageText)
      : renderTaskFollowupEditor(selectedTask, customerLine, stageText);
  const taskTotal = state.taskCenter?.total ?? tasks.length;
  const hiddenTaskCount = Math.max(taskTotal - tasks.length, 0);
  board.innerHTML = `
    <div class="today-task-shell">
      <div class="today-task-list">
        <div class="today-task-summary">
          <div><span>全部待办</span><strong>${taskTotal}</strong></div>
          <div><span>高优先级</span><strong>${state.taskCenter?.high_count ?? 0}</strong></div>
          <div><span>已超期</span><strong>${state.taskCenter?.overdue_count ?? 0}</strong></div>
          <a href="/task-center">${hiddenTaskCount ? `任务中心还有 ${hiddenTaskCount} 条` : "打开任务中心"}</a>
        </div>
        ${tasks
          .map(
            (item) => `
              <button class="today-task-card ${item.task_id === selectedTask.task_id ? "active" : ""} ${item.task_type} ${item.priority} ${item.is_overdue ? "overdue" : ""}" data-task-id="${item.task_id}" type="button">
                <span>${taskTypeLabel(item.task_type)} · ${taskPriorityLabel(item.priority)}</span>
                <strong>${item.customer_id ? `${item.parent_name} · ${item.student_grade}${item.intent_subject}` : item.title}</strong>
                <small>${formatDateTime(item.due_at)} · ${item.current_stage ? stageLabel(item.current_stage) : "独立待办"}</small>
              </button>
            `,
          )
          .join("")}
      </div>
      ${taskEditor}
    </div>
  `;
  board.querySelectorAll(".today-task-card").forEach((button) => {
    button.addEventListener("click", () => selectTask(button.dataset.taskId));
  });
  if ($("taskStage") && [...$("taskStage").options].some((option) => option.value === selectedTask.current_stage)) {
    $("taskStage").value = selectedTask.current_stage;
  }
  const saveButton = $("saveTaskFollowupBtn");
  if (saveButton) saveButton.addEventListener("click", () => createTaskFollowup().catch((error) => toast(error.message)));
  const completeButton = $("completeTaskBtn");
  if (completeButton) completeButton.addEventListener("click", () => completeSelectedTask().catch((error) => toast(error.message)));
}

function renderTaskFollowupEditor(task, customerLine, stageText) {
  return `
    <div class="today-task-detail task-editor">
      <div class="task-editor-head">
        <span class="badge ${task.is_overdue ? "hot" : ""}">${task.is_overdue ? "已超时" : "待处理"}</span>
        <div>
          <h3>${customerLine}</h3>
          <p>${task.title}｜${stageText}｜${formatDateTime(task.due_at)}</p>
        </div>
      </div>
      <div class="task-next-action"><span>建议动作</span><strong>${task.suggested_action}</strong></div>
      <label class="wide">本次跟进记录
        <textarea id="taskSummary" placeholder="记录本次电话/微信/到访沟通情况，保存后这条今日任务会自动完成。"></textarea>
      </label>
      <div class="form-grid">
        <label>当前阶段
          <select id="taskStage">
            <option value="contacted_wait_invite">已建立联系待邀约</option>
            <option value="contacted_wait_trial">已沟通待试听/测评</option>
            <option value="invited_wait_visit">已邀约待到访</option>
            <option value="visited_wait_trial">已到访待试听</option>
            <option value="trial_wait_plan">试听后待方案</option>
            <option value="quoted_wait_close">报价后待成交</option>
            <option value="won">成交后维护（保持成交）</option>
          </select>
        </label>
        <label>主抗拒点
          <select id="taskObjection">
            <option value="need_consideration">家长要再考虑</option>
            <option value="consultant_not_trusted">对咨询专业度不够信任</option>
            <option value="price_high">价格太高</option>
            <option value="studying_elsewhere">已在别家补习</option>
            <option value="distance_far">距离太远</option>
          </select>
        </label>
        <label>下次动作<input id="taskNextAction" value="${task.suggested_action}" /></label>
        <label>下次跟进/到访时间<input id="taskNextFollowupAt" type="datetime-local" value="${toDatetimeLocalValue(new Date(tomorrowIso()))}" /></label>
      </div>
      <button id="saveTaskFollowupBtn" type="button">保存跟进并完成任务</button>
    </div>
  `;
}

function renderOutcomeTaskDetail(task, customerLine, stageText) {
  return `
    <div class="today-task-detail">
      <span class="badge ${task.is_overdue ? "hot" : ""}">${task.is_overdue ? "已超时" : "待处理"}</span>
      <h3>${customerLine}</h3>
      <p>${task.title}｜${stageText}｜${formatDateTime(task.due_at)}</p>
      <div class="task-next-action"><span>需要正式结果</span><strong>${task.suggested_action}</strong></div>
      <p>成交推进任务不能直接标记完成。请登记成交、流失或暂缓结果，保存后任务会自动消失并同步经营复盘。</p>
      <div class="today-task-actions">
        <a href="/customer-detail?customerId=${task.customer_id}&action=outcome">登记客户结果</a>
        <a class="secondary" href="/followup-workbench?customerId=${task.customer_id}&taskId=${encodeURIComponent(task.task_id)}">继续沟通</a>
      </div>
    </div>
  `;
}

function renderManualTaskDetail(task) {
  return `
    <div class="today-task-detail">
      <span class="badge ${task.is_overdue ? "hot" : ""}">${task.is_overdue ? "已超时" : "待处理"}</span>
      <h3>${task.title}</h3>
      <p>${task.reason}</p>
      <div class="task-contact"><span>${task.phone}</span><span>${formatDateTime(task.due_at)}</span></div>
      <div class="today-task-actions">
        <button id="completeTaskBtn" type="button">完成这项任务</button>
        <a class="secondary" href="/task-center">任务中心</a>
      </div>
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
      <p>${suggestion?.recommended_script || "保存一次有效沟通和家长真实反馈后，这里才会显示针对该客户的建议。"}</p>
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
  syncFlowState();
}

function selectTask(taskId) {
  const task = (state.taskCenter?.items || []).find((item) => item.task_id === taskId);
  if (!task) return;
  state.selectedTaskId = task.task_id;
  if (task.customer_id) {
    selectCustomer(task.customer_id);
  }
  renderPriorities();
}

async function resolveTask(task, notes) {
  return api(`/api/v1/tasks/${encodeURIComponent(task.task_id)}/resolve`, {
    method: "POST",
    body: JSON.stringify({
      status: "resolved",
      notes,
    }),
  });
}

async function resolveTaskIfPossible(task, notes) {
  try {
    await resolveTask(task, notes);
  } catch (error) {
    if (!String(error.message || "").includes("Task not found")) {
      throw error;
    }
  }
}

async function completeSelectedTask() {
  const task = (state.taskCenter?.items || []).find((item) => item.task_id === state.selectedTaskId);
  if (!task) {
    throw new Error("请先选择一条今日任务。");
  }
  const button = $("completeTaskBtn");
  setButtonLoading(button, "正在处理...");
  try {
    await resolveTask(task, "已在首页今日任务中处理");
    toast("已处理，自动切到下一位。");
    state.selectedTaskId = "";
    await refreshData();
  } finally {
    if (document.body.contains(button)) {
      clearButtonLoading(button);
    }
  }
}

async function createTaskFollowup() {
  const task = (state.taskCenter?.items || []).find((item) => item.task_id === state.selectedTaskId);
  if (!task || !task.customer_id) {
    throw new Error("请选择一条客户跟进任务。");
  }
  const summary = $("taskSummary").value.trim();
  if (!summary) {
    throw new Error("请先记录本次跟进内容。");
  }
  const button = $("saveTaskFollowupBtn");
  setButtonLoading(button, "保存中...");
  try {
    const data = await api("/api/v1/followups", {
      method: "POST",
      body: JSON.stringify({
        customer_id: task.customer_id,
        followup_time: new Date().toISOString(),
        channel: "phone",
        is_valid_contact: true,
        stage_at_followup: $("taskStage").value,
        surface_feedback: "已在今日任务中完成本次跟进。",
        primary_objection: $("taskObjection").value,
        guessed_real_reason: "待根据本次沟通继续观察。",
        willing_to_visit: ["contacted_wait_trial", "invited_wait_visit", "visited_wait_trial"].includes($("taskStage").value),
        willing_to_trial: ["contacted_wait_trial", "visited_wait_trial"].includes($("taskStage").value),
        communication_summary: summary,
        next_action: $("taskNextAction").value,
        next_followup_at: new Date($("taskNextFollowupAt").value).toISOString(),
        raw_input_text: summary,
      }),
    });
    state.selectedFollowupId = data.followup_id;
    await resolveTaskIfPossible(task, "在首页今日任务中保存跟进后自动完成");
    state.selectedTaskId = "";
    toast("跟进已保存，当前任务已完成，自动进入下一位。");
    await refreshData();
  } finally {
    if (document.body.contains(button)) clearButtonLoading(button);
  }
}

function defaultManualTaskDueValue() {
  const date = new Date();
  date.setHours(Math.max(date.getHours() + 1, 10), 0, 0, 0);
  return toDatetimeLocalValue(date);
}

function bindManualTaskForm(root) {
  const input = root.querySelector("#manualTaskTitle");
  const dueInput = root.querySelector("#manualTaskDueAt");
  const button = root.querySelector("#createManualTaskBtn");
  if (!input || !dueInput || !button) return;
  dueInput.value = dueInput.value || defaultManualTaskDueValue();
  button.addEventListener("click", () => createManualTask(input, dueInput, button).catch((error) => toast(error.message)));
}

async function createManualTask(input, dueInput, button) {
  const title = input.value.trim();
  if (!title) {
    throw new Error("请先填写杂项任务内容。");
  }
  setButtonLoading(button, "加入中...");
  try {
    await api("/api/v1/tasks/manual", {
      method: "POST",
      body: JSON.stringify({
        title,
        due_at: new Date(dueInput.value || defaultManualTaskDueValue()).toISOString(),
        priority: "medium",
      }),
    });
    toast("杂项任务已加入今日任务。");
    state.selectedTaskId = "";
    await refreshData();
  } finally {
    if (document.body.contains(button)) clearButtonLoading(button);
  }
}

async function login() {
  const data = await api("/api/v1/auth/login", {
    method: "POST",
    body: JSON.stringify({
      mobile: $("mobile").value,
      password: $("password").value,
    }),
  });
  await applyLogin(data, "登录成功，可以开始演示。");
}

async function applyLogin(data, successMessage) {
  state.token = data.access_token;
  state.sessionVersion += 1;
  state.currentUser = data.user;
  localStorage.setItem("eduAiToken", state.token);
  localStorage.setItem("eduAiUser", JSON.stringify(data.user));
  showLoggedIn(data.user);
  $("loginStatus").textContent = `已登录：${data.user.name}`;
  toast(successMessage);
  await refreshData();
}

function randomLoginState() {
  const bytes = new Uint8Array(24);
  window.crypto.getRandomValues(bytes);
  return Array.from(bytes, (value) => value.toString(16).padStart(2, "0")).join("");
}

async function loadFeishuLoginConfig() {
  const config = await api("/api/v1/auth/feishu/config");
  const button = $("feishuLoginBtn");
  if (button) {
    button.classList.toggle("hidden", !config.enabled);
    button.disabled = !config.enabled;
    button.dataset.authorizeUrl = config.authorize_url || "";
    button.dataset.redirectUri = config.redirect_uri || "";
  }
  return config;
}

async function startFeishuLogin() {
  const config = await loadFeishuLoginConfig();
  if (!config.enabled) {
    throw new Error(config.unavailable_reason || "飞书免登尚未配置完成。");
  }
  const loginState = randomLoginState();
  sessionStorage.setItem(FEISHU_LOGIN_STATE_KEY, loginState);
  const authorizeUrl = new URL(config.authorize_url);
  authorizeUrl.searchParams.set("state", loginState);
  window.location.assign(authorizeUrl.toString());
}

async function completeFeishuLogin() {
  const url = new URL(window.location.href);
  const code = url.searchParams.get("code");
  const returnedState = url.searchParams.get("state");
  const oauthError = url.searchParams.get("error");
  if (!code && !oauthError) return false;

  const expectedState = sessionStorage.getItem(FEISHU_LOGIN_STATE_KEY);
  sessionStorage.removeItem(FEISHU_LOGIN_STATE_KEY);
  url.searchParams.delete("code");
  url.searchParams.delete("state");
  url.searchParams.delete("error");
  url.searchParams.delete("error_description");
  window.history.replaceState({}, document.title, `${url.pathname}${url.search}${url.hash}`);

  if (oauthError) {
    throw new Error("飞书授权未完成，请重新登录。");
  }
  if (!expectedState || !returnedState || expectedState !== returnedState) {
    throw new Error("飞书登录状态校验失败，请重新发起登录。");
  }

  const button = $("feishuLoginBtn");
  if (button) setButtonLoading(button, "正在登录...");
  try {
    const data = await api("/api/v1/auth/feishu/login", {
      method: "POST",
      body: JSON.stringify({ code }),
    });
    await applyLogin(data, "飞书身份验证成功。");
  } finally {
    if (button) clearButtonLoading(button);
  }
  return true;
}

async function refreshData() {
  if (!state.token) {
    toast("请先登录演示账号。");
    return;
  }
  const requestToken = state.token;
  const requestSessionVersion = state.sessionVersion;
  const currentUser = await api("/api/v1/users/me");
  if (requestSessionVersion !== state.sessionVersion || requestToken !== state.token) return;
  state.currentUser = currentUser;
  localStorage.setItem("eduAiUser", JSON.stringify(state.currentUser));
  showLoggedIn(state.currentUser);
  state.customers = await api("/api/v1/customers");
  state.followups = await api("/api/v1/followups");
  state.priorities = await api("/api/v1/followups/today-priorities");
  state.taskCenter = await api("/api/v1/tasks");
  state.overview = await api("/api/v1/dashboard/overview");
  state.dataQuality = await api("/api/v1/dashboard/data-quality");
  state.knowledgePerformance = await api(`/api/v1/knowledge/consultant-performance?period=${state.reviewPeriod === "month" ? "30d" : "7d"}`);
  state.aiPerformance = await api("/api/v1/ai/performance?days=30");
  await loadConversionHistory(state.conversionDays);
  const selectedTask = (state.taskCenter.items || []).find((item) => item.task_id === state.selectedTaskId) || state.taskCenter.items?.[0];
  if (selectedTask) {
    state.selectedTaskId = selectedTask.task_id;
  }
  const selectedCustomerExists = state.customers.some((item) => item.customer_id === state.selectedCustomerId);
  if (!selectedCustomerExists) {
    state.selectedCustomerId = selectedTask?.customer_id || state.customers[0]?.customer_id || "";
  }
  const selectedFollowup = state.followups.find((item) => item.customer_id === state.selectedCustomerId);
  state.selectedFollowupId = selectedFollowup?.followup_id || "";
  renderCustomers();
  renderPriorities();
  renderMetrics();
  renderReview();
  renderAiSuggestionPerformance();
  renderDataQuality();
  renderPersonalKnowledgePerformance();
  syncFlowState();
}

async function createCustomer() {
  if ($("createCustomerBtn").dataset.mode === "reset") {
    resetCustomerFormForNext();
    return;
  }
  const parentName = $("parentName").value.trim();
  const studentGrade = $("studentGrade").value.trim();
  const intentSubject = $("intentSubject").value.trim();
  const phone = $("phone").value.trim();
  if (!parentName || !studentGrade || !intentSubject || !phone) {
    throw new Error("请填写家长称呼、年级、意向科目和手机号。");
  }
  if (!state.token) {
    showLoggedOut("请先登录，再创建客户。");
    throw new Error("请先登录演示账号。");
  }

  const button = $("createCustomerBtn");
  setButtonLoading(button, "正在创建...");
  try {
    const data = await api("/api/v1/customers", {
      method: "POST",
      body: JSON.stringify({
        parent_name: parentName,
        student_name: $("studentName").value.trim(),
        student_grade: studentGrade,
        intent_subject: intentSubject,
        lead_source: $("leadSource").value,
        phone,
        wechat_id: $("wechatId").value.trim(),
        current_school: $("currentSchool").value.trim(),
        current_score_level: $("scoreLevel").value,
        distance_km: Number($("distanceKm").value || 0),
        is_learning_elsewhere: $("learningElsewhere").value === "true",
        current_learning_status: $("learningStatus").value.trim(),
      }),
    });
    state.selectedCustomerId = data.customer_id;
    toast(`客户创建成功：${data.parent_name}`);
    await refreshData();
    markCustomerCreated(data);
  } finally {
    if ($("createCustomerBtn").dataset.mode !== "reset") {
      clearButtonLoading(button);
    }
  }
}

function logout() {
  state.sessionVersion += 1;
  showLoggedOut("已退出登录。");
  toast("已退出，请重新登录。");
}

function tomorrowIso() {
  const date = new Date();
  date.setDate(date.getDate() + 1);
  date.setHours(10, 0, 0, 0);
  return date.toISOString();
}

function toDatetimeLocalValue(date) {
  const offsetDate = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return offsetDate.toISOString().slice(0, 16);
}

function selectedNextFollowupIso() {
  const field = isInitialScheduleStage($("stage").value) ? $("appointmentAt") : $("nextFollowupAt");
  if (!field.value) {
    throw new Error(isInitialScheduleStage($("stage").value) ? "请填写正式邀约时间。" : "请填写下次跟进时间。");
  }
  return new Date(field.value).toISOString();
}

function setDefaultNextFollowupTime() {
  $("nextFollowupAt").value = toDatetimeLocalValue(new Date(tomorrowIso()));
}

function isInitialScheduleStage(stage) {
  return ["contacted_wait_trial", "invited_wait_visit", "visited_wait_trial"].includes(stage);
}

function updateInitialFollowupFields() {
  const stage = $("stage").value;
  const scheduleMode = isInitialScheduleStage(stage);
  $("appointmentAtField").classList.toggle("hidden", !scheduleMode);
  $("nextFollowupAtField")?.classList.toggle("hidden", scheduleMode);
  if (scheduleMode && !$("appointmentAt").value) {
    $("appointmentAt").value = toDatetimeLocalValue(new Date(tomorrowIso()));
  }
  if (!scheduleMode) {
    $("appointmentAt").value = "";
  }
  const customObjection = $("objection").value === "other";
  $("customObjectionField").classList.toggle("hidden", !customObjection);
  if (!customObjection) $("customObjection").value = "";
}

async function createFollowup() {
  if (!state.customerCreationComplete || !state.selectedCustomerId) {
    throw new Error("请先在上方创建客户，再记录首次跟进。");
  }
  if (state.customerCreationFollowupSaved) {
    throw new Error("这位客户的首次跟进已经保存，请从“继续跟进”进入后续记录。");
  }
  const summary = $("summary").value.trim();
  if (!summary) {
    throw new Error("请先填写本次沟通摘要。");
  }
  const customObjection = $("objection").value === "other" ? $("customObjection").value.trim() : "";
  if ($("objection").value === "other" && !customObjection) {
    throw new Error("选择其他抗拒点时，请填写具体情况。");
  }

  const button = $("createFollowupBtn");
  const customerId = state.selectedCustomerId;
  setButtonLoading(button, "正在提交...");
  try {
    const stage = $("stage").value;
    const data = await api("/api/v1/followups", {
      method: "POST",
      body: JSON.stringify({
        customer_id: customerId,
        followup_time: new Date().toISOString(),
        channel: "phone",
        is_valid_contact: true,
        stage_at_followup: stage,
        surface_feedback: summary,
        primary_objection: $("objection").value,
        guessed_real_reason: customObjection || null,
        willing_to_visit: isInitialScheduleStage(stage) ? true : null,
        willing_to_trial: ["contacted_wait_trial", "visited_wait_trial"].includes(stage) ? true : null,
        communication_summary: summary,
        next_action: $("nextAction").value,
        next_followup_at: selectedNextFollowupIso(),
        raw_input_text: summary,
      }),
    });
    state.selectedFollowupId = data.followup_id;
    const appointmentCreated = isInitialScheduleStage(stage);
    await refreshData();
    markFirstFollowupSaved(customerId, stage, appointmentCreated);
    toast("首次跟进已保存，当前仍停留在这位客户。");
  } finally {
    clearButtonLoading(button);
    syncFlowState();
  }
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
  const button = $("suggestBtn");
  setButtonLoading(button, "正在生成...");
  try {
    const data = await api(`/api/v1/ai/followups/${state.selectedFollowupId}/suggestions`, {
      method: "POST",
    });
    state.suggestions[state.selectedFollowupId] = data;
    renderSuggestion(data);
    renderMetrics();
    renderCustomerProfile(state.customers.find((item) => item.customer_id === state.selectedCustomerId));
    toast("AI 建议已生成。");
  } finally {
    clearButtonLoading(button);
  }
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
  const node = $(id);
  if (!node) return;
  node.addEventListener("click", async () => {
    try {
      await handler();
    } catch (error) {
      toast(error.message);
    }
  });
}

bind("loginBtn", login);
bind("feishuLoginBtn", startFeishuLogin);
bind("logoutBtn", logout);
bind("refreshBtn", refreshData);
bind("createCustomerBtn", createCustomer);
bind("createFollowupBtn", createFollowup);
bind("suggestBtn", generateSuggestion);
bind("seedBtn", runSeedFlow);
bind("reviewWeekBtn", () => setReviewPeriod("week"));
bind("reviewMonthBtn", () => setReviewPeriod("month"));
document.querySelectorAll("[data-module]").forEach((button) => {
  button.addEventListener("click", () => setActiveModule(button.dataset.module));
});
document.querySelectorAll("[data-module-link]").forEach((link) => {
  link.addEventListener("click", (event) => {
    event.preventDefault();
    setActiveModule(link.dataset.moduleLink);
  });
});

document.querySelectorAll("[data-conversion-days]").forEach((button) => {
  button.addEventListener("click", () => loadConversionHistory(Number(button.dataset.conversionDays)).catch((error) => toast(error.message)));
});
$("stage").addEventListener("change", updateInitialFollowupFields);
$("objection").addEventListener("change", updateInitialFollowupFields);

renderCustomers();
renderMetrics();
renderReview();
renderConversionHistory();
setActiveModule("home");
setDefaultNextFollowupTime();
updateInitialFollowupFields();
syncFlowState();
syncRoleNavigation();
completeFeishuLogin()
  .then((handled) => {
    if (!handled && state.token) return refreshData();
    return null;
  })
  .catch((error) => {
    showLoggedOut(error.message);
    toast(error.message);
  });
loadFeishuLoginConfig().catch(() => {
  $("feishuLoginBtn")?.classList.add("hidden");
});
