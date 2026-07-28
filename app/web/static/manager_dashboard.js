const state = {
  token: localStorage.getItem("eduAiToken") || "",
  data: null,
  resolutions: [],
  manualTasks: null,
  capabilityIssues: null,
  assignmentCustomerId: null,
  currentUser: null,
  dataQuality: null,
  recoveryTracking: null,
  conversionHistory: null,
  conversionDays: 30,
  knowledgePerformance: null,
  knowledgeEffectiveness: null,
  knowledgePeriod: "30d",
};

const $ = (id) => document.getElementById(id);

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2600);
}

function canViewManagerDashboard(user) {
  return ["consultant_manager", "principal", "admin"].includes(user?.role);
}

function showAccessDenied(title, message) {
  const page = document.querySelector(".manager-page");
  page.classList.remove("access-checking");
  page.classList.add("access-blocked");
  $("accessDeniedTitle").textContent = title;
  $("accessDeniedMessage").textContent = message;
  $("accessDenied").classList.remove("hidden");
}

function showManagerPage() {
  const page = document.querySelector(".manager-page");
  page.classList.remove("access-checking", "access-blocked");
  $("accessDenied").classList.add("hidden");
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

function riskLabel(risk) {
  const labels = {
    high: "高风险",
    medium: "中风险",
    low: "稳定",
  };
  return labels[risk] || risk;
}

function percent(value) {
  return `${Math.round((value || 0) * 100)}%`;
}

function currency(value) {
  return new Intl.NumberFormat("zh-CN", {
    style: "currency",
    currency: "CNY",
    maximumFractionDigits: 0,
  }).format(value || 0);
}

function applyRolePresentation() {
  const isGlobalRole = ["principal", "admin"].includes(state.currentUser?.role)
    || Boolean(state.currentUser?.is_workspace_owner);
  $("managerPageEyebrow").textContent = isGlobalRole ? "Organization Operations" : "Team Operations";
  $("managerPageTitle").textContent = isGlobalRole ? "全局经营看板" : "团队经营看板";
  $("managerPageDescription").textContent = isGlobalRole
    ? "汇总当前机构的客户、跟进、邀约、成交和任务风险。"
    : "查看团队客户、跟进、邀约、成交和任务风险。";
  document.title = isGlobalRole ? "全局经营看板" : "团队经营看板";
}

function taskTypeLabel(type) {
  const labels = {
    first_touch: "首次触达",
    overdue_followup: "超期跟进",
    today_followup: "今日跟进",
    appointment_recovery: "邀约挽回",
    schedule_trial: "安排试听",
    plan_after_trial: "试听后方案",
    close_quote: "成交推进",
    pause_reactivation: "暂缓恢复",
    lost_reactivation: "流失重新激活",
    manual_task: "主管任务",
  };
  return labels[type] || type || "任务";
}

function resolutionStatusLabel(status) {
  return status === "deferred" ? "稍后处理" : "已处理";
}

function manualTaskStatusLabel(status) {
  const labels = {
    pending: "待执行",
    overdue: "已逾期",
    deferred: "已延期",
    resolved: "已完成",
    cancelled: "已取消",
  };
  return labels[status] || status;
}

function formatDateTime(value) {
  if (!value) return "未记录";
  return new Date(value).toLocaleString("zh-CN");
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
    list.innerHTML = `<div class="empty-state">暂无数据质量检查结果。</div>`;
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
    list.innerHTML = `<div class="empty-state">团队当前没有需要修复的数据质量问题。</div>`;
    return;
  }
  const consultantNames = Object.fromEntries(
    (state.data?.items || []).map((item) => [item.consultant_id, item.consultant_name]),
  );
  list.innerHTML = report.issues
    .slice(0, 16)
    .map((issue) => {
      const action = dataQualityAction(issue);
      const ownerName = consultantNames[issue.owner_id] || "未识别咨询师";
      return `
        <article class="data-quality-item ${issue.severity}">
          <div>
            <span>${issue.severity === "high" ? "高优先级" : "需关注"} · ${escapeHtml(ownerName)} · ${escapeHtml(issue.customer_name)}</span>
            <strong>${escapeHtml(issue.title)}</strong>
            <p>${escapeHtml(issue.detail)}</p>
          </div>
          <a class="data-quality-action" href="${action.href}">${action.label}</a>
        </article>
      `;
    })
    .join("");
}

function appointmentStatusLabel(status) {
  const labels = {
    no_show: "爽约",
    cancelled: "取消",
    rescheduled: "改期",
  };
  return labels[status] || status;
}

function recoveryStatusLabel(status) {
  const labels = {
    pending: "待处理",
    deferred: "已延期",
    resolved: "已完成",
  };
  return labels[status] || status;
}

function renderRecoveryTracking() {
  const report = state.recoveryTracking;
  const summary = $("recoveryTrackingSummary");
  const list = $("recoveryTrackingList");
  if (!report) {
    summary.innerHTML = "";
    list.innerHTML = `<div class="empty-state">暂无邀约挽回数据。</div>`;
    return;
  }
  summary.innerHTML = `
    <div><span>待处理</span><strong>${report.pending}</strong></div>
    <div><span>已延期</span><strong>${report.deferred}</strong></div>
    <div><span>已完成</span><strong>${report.resolved}</strong></div>
    <div><span>当前异常记录</span><strong>${report.total}</strong></div>
  `;
  if (!report.items.length) {
    list.innerHTML = `<div class="empty-state">团队当前没有爽约、取消或改期后的挽回记录。</div>`;
    return;
  }
  list.innerHTML = report.items
    .slice(0, 20)
    .map((item) => {
      const action = item.tracking_status === "resolved"
        ? `<a href="/customer-detail?customerId=${item.customer_id}">查看客户</a>`
        : `<a href="/task-center?filter=appointment_recovery&taskId=${encodeURIComponent(item.task_id)}">${item.tracking_status === "deferred" ? "查看延期" : "督促处理"}</a>`;
      return `
        <article class="recovery-tracking-item ${item.tracking_status}">
          <div>
            <span>${appointmentStatusLabel(item.appointment_status)} · ${escapeHtml(item.consultant_name)} · 原安排 ${formatDateTime(item.scheduled_at)}</span>
            <strong>${escapeHtml(item.parent_name)} · ${escapeHtml(item.student_grade)}${escapeHtml(item.intent_subject)}</strong>
            <p>${item.notes ? escapeHtml(item.notes) : item.tracking_status === "pending" ? "尚未登记挽回结果" : "尚未填写处理备注"}</p>
          </div>
          <div class="recovery-tracking-side">
            <b>${recoveryStatusLabel(item.tracking_status)}</b>
            ${item.resume_at ? `<small>恢复：${formatDateTime(item.resume_at)}</small>` : ""}
            ${action}
          </div>
        </article>
      `;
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
    meta.textContent = "暂无团队历史转化数据。";
    rates.innerHTML = `<div class="empty-state">暂无阶段转化数据。</div>`;
    trend.innerHTML = `<div class="empty-state">暂无阶段推进数据。</div>`;
    return;
  }
  const coverage = percent(report.stage_log_coverage_rate);
  const coverageLow = report.stage_log_coverage_rate < 0.8;
  meta.classList.toggle("warning", coverageLow || !report.sample_sufficient);
  meta.textContent = `${report.cohort_start} 至 ${report.cohort_end} 团队新客 ${report.cohort_size} 人 · 阶段日志覆盖 ${coverage} · ${report.sample_sufficient ? "样本量可观察" : "样本不足，仅供观察"}${coverageLow ? " · 历史趋势仅反映已记录的阶段变化" : ""}`;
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

function knowledgePerformanceLabel(label) {
  const labels = {
    no_activity: "暂无使用记录",
    observe_more: "样本待积累",
    low_adoption: "采纳偏少",
    active: "正常使用",
  };
  return labels[label] || label;
}

function knowledgeValueLabel(label) {
  const labels = {
    high_value: "高价值",
    high_adoption_low_conversion: "低效候选",
    normal: "正常观察",
    observe_more: "样本不足",
  };
  return labels[label] || label;
}

function renderKnowledgePerformance() {
  const performance = state.knowledgePerformance;
  const effectiveness = state.knowledgeEffectiveness;
  const summary = $("knowledgePerformanceSummary");
  const consultantList = $("consultantKnowledgePerformance");
  const ranking = $("knowledgeValueRanking");
  if (!performance || !effectiveness) {
    summary.innerHTML = "";
    consultantList.innerHTML = `<div class="empty-state">暂无知识使用数据。</div>`;
    ranking.innerHTML = `<div class="empty-state">暂无知识效果数据。</div>`;
    return;
  }
  summary.innerHTML = `
    <div><span>使用动作</span><strong>${performance.total_events}</strong></div>
    <div><span>复制</span><strong>${performance.copied_events}</strong></div>
    <div><span>采纳</span><strong>${performance.adopted_events}</strong></div>
    <div><span>团队采纳率</span><strong>${percent(performance.adoption_rate)}</strong></div>
  `;
  consultantList.innerHTML = performance.items.length
    ? performance.items.map((item) => `
        <article class="consultant-knowledge-row ${item.performance_label}">
          <div><strong>${escapeHtml(item.consultant_name)}</strong><span>${knowledgePerformanceLabel(item.performance_label)}</span></div>
          <div><b>${percent(item.adoption_rate)}</b><small>采纳 ${item.adopted_events} / 动作 ${item.total_events}</small></div>
          <div><b>${item.outcome_customer_count ? percent(item.won_rate) : "待积累"}</b><small>关联结果 ${item.outcome_customer_count} 人</small></div>
        </article>
      `).join("")
    : `<div class="empty-state">暂无咨询师知识使用记录。</div>`;
  const rankedItems = effectiveness.items
    .filter((item) => ["high_value", "high_adoption_low_conversion"].includes(item.performance_label))
    .sort((a, b) => {
      const rank = { high_value: 0, high_adoption_low_conversion: 1 };
      return rank[a.performance_label] - rank[b.performance_label] || b.adopted_count - a.adopted_count;
    });
  ranking.innerHTML = rankedItems.length
    ? rankedItems.slice(0, 8).map((item) => `
        <article class="knowledge-ranking-item ${item.performance_label}">
          <span>${knowledgeValueLabel(item.performance_label)} · 采纳 ${item.adopted_count} · 结果 ${item.outcome_customer_count}</span>
          <strong>${escapeHtml(item.title)}</strong>
          <small>${item.outcome_customer_count ? `成交率 ${percent(item.won_rate)}` : "暂无结果样本"} · ${escapeHtml(item.category)}</small>
        </article>
      `).join("")
    : `<div class="empty-state">当前没有达到最低样本量的高价值或低效知识，继续积累使用与客户结果。</div>`;
}

async function loadKnowledgePerformance(period = state.knowledgePeriod) {
  state.knowledgePeriod = period;
  document.querySelectorAll("[data-knowledge-period]").forEach((button) => {
    button.classList.toggle("active", button.dataset.knowledgePeriod === period);
  });
  const [performance, effectiveness] = await Promise.all([
    api(`/api/v1/knowledge/consultant-performance?period=${period}`),
    api(`/api/v1/knowledge/effectiveness?period=${period}`),
  ]);
  state.knowledgePerformance = performance;
  state.knowledgeEffectiveness = effectiveness;
  renderKnowledgePerformance();
}

async function loadConversionHistory(days = state.conversionDays) {
  state.conversionDays = days;
  document.querySelectorAll("[data-conversion-days]").forEach((button) => {
    button.classList.toggle("active", Number(button.dataset.conversionDays) === days);
  });
  state.conversionHistory = await api(`/api/v1/dashboard/conversion-history?days=${days}`);
  renderConversionHistory();
}

function renderSummary() {
  const data = state.data || {};
  $("consultantTotal").textContent = data.total_sales_members || 0;
  $("customerTotal").textContent = data.total_customers || 0;
  $("activeCustomerHint").textContent = `活跃客户 ${data.active_customers || 0}`;
  $("outcomeTotal").textContent = `${data.won_customers || 0} / ${data.lost_customers || 0}`;
  $("dealAmountTotal").textContent = currency(data.total_deal_amount);
  $("validContactRate").textContent = percent(data.valid_contact_rate);
  $("validContactHint").textContent = `${data.valid_followups || 0} / ${data.total_followups || 0} 次跟进`;
  $("appointmentSuccessRate").textContent = percent(data.appointment_success_rate);
  $("appointmentSuccessHint").textContent = `${data.appointment_success_count || 0} / ${data.appointment_result_count || 0} 次已有结果`;
  $("highTaskTotal").textContent = data.high_tasks || 0;
  $("overdueTotal").textContent = data.overdue_tasks || 0;
  const scopeLabel = ["principal", "admin"].includes(state.currentUser?.role)
    || state.currentUser?.is_workspace_owner
    ? "全机构"
    : "当前团队";
  $("managerScopeSummary").textContent = `${scopeLabel} · ${data.total_sales_members || 0} 位销售成员 · 数据实时汇总`;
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
  const appointments = state.data?.weekly_appointments;
  if (!appointments) {
    $("weeklyAppointmentOverview").innerHTML = `<div class="empty-state">暂无本周邀约汇总。</div>`;
    $("conversionFunnel").innerHTML = `<div class="empty-state">暂无团队客户阶段数据。</div>`;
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
  $("weeklyAppointmentOverview").innerHTML = `
    <div class="operating-highlight"><span>本周正式邀约</span><strong>${appointments.total}</strong><small>到访 ${appointments.visit_total} · 试听 ${appointments.trial_total}</small></div>
    <div class="operating-highlight"><span>已出结果履约率</span><strong>${percent(appointments.success_rate)}</strong><small>${appointments.success_count} / ${appointments.result_count}</small></div>
    ${appointmentItems.map(([key, label, count]) => `<a href="/followup-calendar?status=${key}&label=${encodeURIComponent(label)}"><span>${label}</span><strong>${count}</strong></a>`).join("")}
    ${recoveryCount ? `<a class="operating-alert" href="/followup-calendar?status=no_show&label=${encodeURIComponent("爽约待挽回")}">团队本周有 ${recoveryCount} 个爽约或取消，建议优先检查挽回安排</a>` : ""}
  `;
  const funnel = state.data.conversion_funnel || [];
  const maxCount = Math.max(...funnel.map((item) => item.count), 1);
  $("conversionFunnel").innerHTML = funnel
    .map((item) => `<a href="/customer-pool?stages=${encodeURIComponent(funnelStages(item.key).join(","))}&label=${encodeURIComponent(item.label)}"><span>${item.label}</span><i><b style="width:${Math.max((item.count / maxCount) * 100, item.count ? 8 : 0)}%"></b></i><strong>${item.count}</strong></a>`)
    .join("");
}

function renderRows() {
  const rows = $("managerRows");
  const items = state.data?.items || [];
  if (!items.length) {
    rows.innerHTML = `<tr><td colspan="8">暂无咨询师数据。</td></tr>`;
    return;
  }
  rows.innerHTML = items
    .map(
      (item) => `
        <tr>
          <td><strong>${item.consultant_name}</strong></td>
          <td><span class="risk-pill risk-${item.risk_level}">${riskLabel(item.risk_level)}</span></td>
          <td>
            <div class="mini-stat">
              <strong>${item.total_customers}</strong>
              <span>活跃 ${item.active_customers}</span>
            </div>
          </td>
          <td>
            <div class="mini-stat">
              <strong>${item.won_customers} / ${item.lost_customers}</strong>
              <span>当前成交 / 当前流失</span>
            </div>
          </td>
          <td>
            <div class="mini-stat">
              <strong>${item.total_followups}</strong>
              <span>有效率 ${percent(item.valid_contact_rate)}</span>
            </div>
          </td>
          <td>
            <div class="mini-stat">
              <strong>${item.total_tasks}</strong>
              <span>高优先 ${item.high_tasks} · 超期 ${item.overdue_tasks}</span>
            </div>
          </td>
          <td>
            <div class="mini-stat">
              <strong>${item.appointment_total}</strong>
              <span>完成 ${item.appointment_success_count} · 挽回 ${item.appointment_recovery_count}</span>
            </div>
          </td>
          <td>${item.suggestion}</td>
        </tr>
      `,
    )
    .join("");
}

function consultants() {
  return state.data?.items || [];
}

function renderAssignmentOptions() {
  const select = $("assignedTo");
  const items = consultants();
  if (!items.length) {
    select.innerHTML = `<option value="">暂无可分配咨询师</option>`;
    select.disabled = true;
    $("assignTaskBtn").disabled = true;
    return;
  }
  select.disabled = false;
  $("assignTaskBtn").disabled = false;
  select.innerHTML = items
    .map((item) => `<option value="${item.consultant_id}">${item.consultant_name}</option>`)
    .join("");
  [$("manualTaskConsultantFilter"), $("capabilityConsultantFilter")].forEach((filter) => {
    const currentValue = filter.value;
    filter.innerHTML = `<option value="">全部咨询师</option>${items
      .map((item) => `<option value="${item.consultant_id}">${escapeHtml(item.consultant_name)}</option>`)
      .join("")}`;
    filter.value = currentValue;
  });
}

function renderManualTasks() {
  const list = $("manualTaskList");
  const report = state.manualTasks;
  if (!report) {
    $("manualTaskCount").textContent = "0 条任务";
    $("manualTaskSummary").innerHTML = "";
    list.innerHTML = `<div class="empty-state">暂无主管任务台账。</div>`;
    return;
  }
  const consultantId = $("manualTaskConsultantFilter").value;
  const status = $("manualTaskStatusFilter").value;
  const manualTasks = report.items.filter(
    (item) => (!consultantId || item.assigned_to === consultantId) && (!status || item.tracking_status === status),
  );
  $("manualTaskCount").textContent = `${manualTasks.length} / ${report.total} 条任务`;
  $("manualTaskSummary").innerHTML = `
    <span>待执行 <b>${report.pending}</b></span>
    <span>逾期 <b>${report.overdue}</b></span>
    <span>延期 <b>${report.deferred}</b></span>
    <span>完成 <b>${report.resolved}</b></span>
  `;
  if (!manualTasks.length) {
    list.innerHTML = `<div class="empty-state">当前筛选条件下没有任务。</div>`;
    return;
  }
  list.innerHTML = manualTasks
    .map((item) => {
      const customer = item.customer_id
        ? `${escapeHtml(item.parent_name || "家长")} · ${escapeHtml(item.student_grade || "")}${escapeHtml(item.intent_subject || "")}`
        : "独立待办";
      const feedback = item.notes
        ? `<p class="task-feedback"><b>${item.tracking_status === "resolved" ? "执行反馈" : "处理备注"}：</b>${escapeHtml(item.notes)}</p>`
        : `<p class="task-feedback muted">${item.tracking_status === "resolved" ? "已完成但未填写反馈" : "尚未提交执行反馈"}</p>`;
      const customerAction = item.customer_id
        ? `<a href="/customer-detail?customerId=${item.customer_id}">查看客户</a>`
        : "";
      return `
        <article class="manual-task-preview ${item.priority} ${item.tracking_status}">
          <span>${manualTaskStatusLabel(item.tracking_status)} · ${escapeHtml(item.assignee_name)} · 截止 ${formatDateTime(item.due_at)}</span>
          <strong>${escapeHtml(item.title)}</strong>
          <p>${customer} · 下发人 ${escapeHtml(item.creator_name)}</p>
          ${feedback}
          <div class="manual-task-actions">
            ${customerAction}
            ${item.tracking_status === "pending" || item.tracking_status === "overdue" || item.tracking_status === "deferred" ? `<a href="/task-center?filter=manual_task&taskId=manual-${item.task_id}">查看任务</a>` : ""}
          </div>
        </article>
      `;
    })
    .join("");
}

function renderCapabilityIssues() {
  const report = state.capabilityIssues;
  const list = $("capabilityIssueList");
  if (!report) {
    $("capabilityIssueBadge").textContent = "0 项信号";
    list.innerHTML = `<div class="empty-state">暂无能力问题分析结果。</div>`;
    return;
  }
  $("capabilityIssueBadge").textContent = `${report.affected_consultant_count} 人 · ${report.total} 项信号`;
  const categoryFilter = $("capabilityCategoryFilter");
  const categories = [...new Map(report.items.map((item) => [item.category, item.category_label])).entries()];
  const currentCategory = categoryFilter.value;
  categoryFilter.innerHTML = `<option value="">全部类型</option>${categories
    .map(([value, label]) => `<option value="${value}">${escapeHtml(label)}</option>`)
    .join("")}`;
  categoryFilter.value = currentCategory;
  const consultantId = $("capabilityConsultantFilter").value;
  const category = categoryFilter.value;
  const items = report.items.filter(
    (item) => (!consultantId || item.consultant_id === consultantId) && (!category || item.category === category),
  );
  if (!items.length) {
    list.innerHTML = `<div class="empty-state">当前筛选条件下没有需要追踪的能力问题。</div>`;
    return;
  }
  list.innerHTML = items
    .map((item) => `
      <article class="capability-issue ${item.severity}">
        <div>
          <span>${item.severity === "high" ? "优先辅导" : "持续观察"} · ${escapeHtml(item.consultant_name)} · ${escapeHtml(item.category_label)}</span>
          <strong>${escapeHtml(item.title)} <b>${item.issue_count}</b></strong>
          <p>${escapeHtml(item.detail)}</p>
          <small>建议：${escapeHtml(item.suggested_action)}</small>
        </div>
        <div class="capability-actions">
          ${item.sample_customer_id ? `<a href="/customer-detail?customerId=${item.sample_customer_id}">查看示例客户</a>` : ""}
          <button type="button" data-coaching-issue="${escapeHtml(item.issue_id)}">安排辅导</button>
        </div>
      </article>
    `)
    .join("");
  list.querySelectorAll("[data-coaching-issue]").forEach((button) => {
    button.addEventListener("click", () => prefillCoachingTask(button.dataset.coachingIssue));
  });
}

function prefillCoachingTask(issueId) {
  const issue = state.capabilityIssues?.items.find((item) => item.issue_id === issueId);
  if (!issue) return;
  $("assignedTo").value = issue.consultant_id;
  $("taskPriority").value = issue.severity === "high" ? "high" : "medium";
  $("taskTitle").value = issue.task_title;
  $("taskDescription").value = issue.task_description;
  state.assignmentCustomerId = issue.sample_customer_id || null;
  const context = $("assignmentContext");
  context.classList.remove("hidden");
  context.innerHTML = `辅导对象：<b>${escapeHtml(issue.consultant_name)}</b> · 问题类型：${escapeHtml(issue.category_label)}${issue.sample_customer_name ? ` · 示例客户：${escapeHtml(issue.sample_customer_name)}` : ""}`;
  document.querySelector(".assignment-panel").scrollIntoView({ behavior: "smooth", block: "start" });
  toast("辅导任务已预填，请确认内容和截止时间后下发。");
}

function renderResolutions() {
  const list = $("resolutionList");
  if (!state.resolutions.length) {
    list.innerHTML = `<div class="empty-state">暂无任务处理记录。</div>`;
    return;
  }
  list.innerHTML = state.resolutions
    .map(
      (item) => `
        <article class="resolution-item ${item.status}">
          <div>
            <span>${formatDateTime(item.created_at)} · ${item.resolver_name || "未知处理人"} · ${taskTypeLabel(item.task_type)}</span>
            <strong>${item.parent_name || "未知客户"} · ${item.student_grade || ""}${item.intent_subject || ""}</strong>
            <p>${item.notes || "暂无备注"}</p>
          </div>
          <div class="resolution-side">
            <b>${resolutionStatusLabel(item.status)}</b>
            ${item.resume_at ? `<small>恢复：${formatDateTime(item.resume_at)}</small>` : ""}
          </div>
        </article>
      `,
    )
    .join("");
}

async function loadData() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  const [dashboard, resolutions, manualTasks, dataQuality, recoveryTracking, conversionHistory, capabilityIssues, knowledgePerformance, knowledgeEffectiveness] = await Promise.all([
    api("/api/v1/dashboard/manager"),
    api("/api/v1/tasks/resolutions?limit=12"),
    api("/api/v1/tasks/manual?limit=200"),
    api("/api/v1/dashboard/data-quality"),
    api("/api/v1/dashboard/appointment-recovery"),
    api(`/api/v1/dashboard/conversion-history?days=${state.conversionDays}`),
    api("/api/v1/dashboard/capability-issues"),
    api(`/api/v1/knowledge/consultant-performance?period=${state.knowledgePeriod}`),
    api(`/api/v1/knowledge/effectiveness?period=${state.knowledgePeriod}`),
  ]);
  state.data = dashboard;
  state.resolutions = resolutions;
  state.manualTasks = manualTasks;
  state.dataQuality = dataQuality;
  state.recoveryTracking = recoveryTracking;
  state.conversionHistory = conversionHistory;
  state.capabilityIssues = capabilityIssues;
  state.knowledgePerformance = knowledgePerformance;
  state.knowledgeEffectiveness = knowledgeEffectiveness;
  renderSummary();
  renderAssignmentOptions();
  renderManualTasks();
  renderRows();
  renderResolutions();
  renderDataQuality();
  renderRecoveryTracking();
  renderConversionHistory();
  renderCapabilityIssues();
  renderKnowledgePerformance();
}

$("refreshBtn").addEventListener("click", () => loadData().catch((error) => toast(error.message)));

document.querySelectorAll("[data-conversion-days]").forEach((button) => {
  button.addEventListener("click", () => loadConversionHistory(Number(button.dataset.conversionDays)).catch((error) => toast(error.message)));
});

document.querySelectorAll("[data-knowledge-period]").forEach((button) => {
  button.addEventListener("click", () => loadKnowledgePerformance(button.dataset.knowledgePeriod).catch((error) => toast(error.message)));
});

$("manualTaskConsultantFilter").addEventListener("change", renderManualTasks);
$("manualTaskStatusFilter").addEventListener("change", renderManualTasks);
$("capabilityConsultantFilter").addEventListener("change", renderCapabilityIssues);
$("capabilityCategoryFilter").addEventListener("change", renderCapabilityIssues);

function toDatetimeLocalValue(date) {
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function setDefaultTaskDueAt() {
  const date = new Date();
  date.setHours(Math.max(date.getHours() + 2, 11), 0, 0, 0);
  $("taskDueAt").value = toDatetimeLocalValue(date);
}

function setButtonLoading(button, text) {
  button.dataset.originalText = button.dataset.originalText || button.textContent;
  button.disabled = true;
  button.textContent = text;
}

function clearButtonLoading(button) {
  button.disabled = false;
  button.textContent = button.dataset.originalText || button.textContent;
}

async function assignTask(event) {
  event.preventDefault();
  const title = $("taskTitle").value.trim();
  const assignedTo = $("assignedTo").value;
  const dueAt = $("taskDueAt").value;
  if (!assignedTo) throw new Error("请先选择执行咨询师。");
  if (!title) throw new Error("请填写任务内容。");
  if (!dueAt) throw new Error("请填写截止时间。");

  const button = $("assignTaskBtn");
  setButtonLoading(button, "下发中...");
  try {
    await api("/api/v1/tasks/manual", {
      method: "POST",
      body: JSON.stringify({
        title,
        description: $("taskDescription").value.trim() || null,
        priority: $("taskPriority").value,
        due_at: new Date(dueAt).toISOString(),
        assigned_to: assignedTo,
        customer_id: state.assignmentCustomerId,
      }),
    });
    toast("任务已下发，会出现在咨询师今日任务和任务中心。");
    $("taskTitle").value = "";
    $("taskDescription").value = "";
    $("taskPriority").value = "medium";
    state.assignmentCustomerId = null;
    $("assignmentContext").classList.add("hidden");
    $("assignmentContext").textContent = "";
    setDefaultTaskDueAt();
    await loadData();
  } finally {
    clearButtonLoading(button);
  }
}

$("assignmentForm").addEventListener("submit", (event) => {
  assignTask(event).catch((error) => toast(error.message));
});

setDefaultTaskDueAt();

async function initializePage() {
  if (!state.token) {
    showAccessDenied("请先登录", "请返回工作台登录后再进入主管看板。");
    return;
  }
  state.currentUser = await api("/api/v1/users/me");
  if (!canViewManagerDashboard(state.currentUser)) {
    showAccessDenied("当前账号没有主管看板权限", "主管看板包含团队数据和任务下发，只对咨询主管、校长和管理员开放。");
    return;
  }
  applyRolePresentation();
  showManagerPage();
  await loadData();
}

initializePage().catch((error) => showAccessDenied("无法确认访问权限", error.message));
