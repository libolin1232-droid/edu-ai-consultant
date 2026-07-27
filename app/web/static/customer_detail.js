const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customer: null,
  customers: [],
  followups: [],
  importedFollowups: [],
  appointments: [],
  appointmentChanges: {},
  outcome: null,
  outcomeHistory: [],
  currentUser: null,
  users: [],
  profileCompleteness: null,
  outcomeActionHandled: false,
  profileActionHandled: false,
};

const $ = (id) => document.getElementById(id);
const { escapeHtml } = window.AppShared;
const params = new URLSearchParams(window.location.search);
const customerId = params.get("customerId");
const requestedAction = params.get("action");
const requestedReturnTo = params.get("returnTo");
const safeReturnTo = requestedReturnTo?.startsWith("/") && !requestedReturnTo.startsWith("//") ? requestedReturnTo : "";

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
    contacted_wait_trial: "已沟通待试听",
    invited_wait_visit: "待到访",
    visited_wait_trial: "待试听",
    trial_wait_plan: "待方案",
    quoted_wait_close: "待成交",
    won: "已成交",
    paused: "暂缓",
    lost: "已流失",
  };
  return labels[stage] || stage || "未记录";
}

function objectionLabel(objection) {
  const labels = {
    price_high: "价格高",
    studying_elsewhere: "已在别家",
    distance_far: "距离远",
    schedule_conflict: "时间冲突",
    need_consideration: "考虑一下",
    child_unwilling: "孩子不愿意",
    effect_uncertain: "效果不确定",
    consultant_not_trusted: "专业信任不足",
    progress_mismatch_need_custom_class: "进度不匹配",
    demand_not_urgent: "需求不急",
    just_asking: "随便问问",
    insufficient_information: "信息不足",
    other: "其他（自定义）",
  };
  return labels[objection] || objection || "未判断";
}

function courseTypeLabel(value) {
  return { group_class: "班课", one_to_one: "一对一", undecided: "待评估" }[value] || "未确认";
}

function isManagerRole(role = state.currentUser?.role) {
  return ["consultant_manager", "principal", "admin"].includes(role);
}

function isResourcePoolCustomer(customer = state.customer) {
  return Boolean(customer?.pool_manager_id) && customer.owner_id === customer.pool_manager_id;
}

function ownerName(ownerId) {
  const owner = state.users.find((item) => item.user_id === ownerId);
  return owner?.name || "未识别";
}

function readonlyReason() {
  if (!state.customer || state.customer.can_edit) return "";
  if (isManagerRole()) {
    return isResourcePoolCustomer()
      ? "该客户在其他主管资源池中，当前账号只能查看，不能分配或代写业务记录。"
      : "该客户已分配给咨询师，管理角色只能查看客户档案、历史跟进、邀约和结果，不能代写资料、跟进、邀约或成交/流失结果。";
  }
  return "当前账号只能维护本人负责客户。";
}

function ownershipText() {
  if (!state.customer) return "未识别";
  if (isResourcePoolCustomer()) return `主管资源池 · ${ownerName(state.customer.pool_manager_id)}`;
  if (state.customer.owner_id === state.currentUser?.user_id) return `我负责 · ${ownerName(state.customer.owner_id)}`;
  return `已分配 · ${ownerName(state.customer.owner_id)}`;
}

function renderCustomerNavigator(query = "") {
  const keyword = query.trim().toLowerCase();
  const current = state.customers.find((item) => item.customer_id === customerId);
  const ordered = current
    ? [current, ...state.customers.filter((item) => item.customer_id !== customerId)]
    : state.customers;
  const visible = ordered.filter((item) =>
    [item.parent_name, item.student_name, item.phone, item.student_grade, item.intent_subject]
      .filter(Boolean)
      .join(" ")
      .toLowerCase()
      .includes(keyword),
  );
  $("customerCount").textContent = keyword ? `${visible.length}/${state.customers.length} 位` : `${state.customers.length} 位`;
  $("customerList").innerHTML = visible.length
    ? visible
        .map((item) => {
          const active = item.customer_id === customerId;
          return `
            <a class="customer-switch-item ${active ? "active" : ""}" href="/customer-detail?customerId=${encodeURIComponent(item.customer_id)}" ${active ? 'aria-current="page"' : ""}>
              <div class="customer-switch-name"><strong>${escapeHtml(item.parent_name)}</strong><span>${escapeHtml(item.student_name || "学生未填")}</span></div>
              <span class="customer-switch-stage">${active ? "当前 · " : ""}${escapeHtml(stageLabel(item.current_stage))}</span>
              <small>${escapeHtml(item.student_grade || "年级未填")} · ${escapeHtml(item.intent_subject || "科目未填")}</small>
            </a>
          `;
        })
        .join("")
    : `<div class="empty-state">没有匹配的客户。</div>`;
}

function appointmentTypeLabel(type) {
  return type === "trial" ? "试听/测评" : "到访";
}

function appointmentStatusLabel(status) {
  const labels = {
    scheduled: "待到店",
    arrived: "已到访",
    completed: "试听完成",
    no_show: "爽约",
    cancelled: "已取消",
    rescheduled: "已改期",
  };
  return labels[status] || status || "未记录";
}

function outcomeStatusLabel(status) {
  const labels = {
    won: "已成交",
    lost: "已流失",
    paused: "暂缓跟进",
  };
  return labels[status] || status || "未登记";
}

function formatDateTime(value) {
  if (!value) return "未记录";
  return new Date(value).toLocaleString("zh-CN");
}

function renderProfile() {
  const customer = state.customer;
  const owner = state.users.find((item) => item.user_id === customer.owner_id);
  const canTransfer = customer.can_assign === true;
  $("openTransferBtn").classList.toggle("hidden", !canTransfer);
  $("openProfileBtn").classList.toggle("hidden", !customer.can_edit);
  const reason = readonlyReason();
  $("readonlyNotice").classList.toggle("hidden", !reason);
  $("readonlyNotice").innerHTML = reason
    ? `<strong>当前为只读查看</strong><span>${escapeHtml(reason)}</span>`
    : "";
  $("detailTitle").textContent = `${customer.parent_name} · ${customer.student_grade}${customer.intent_subject}`;
  $("detailSubtitle").textContent = `${customer.current_school || "学校未填写"} · ${customer.phone}`;
  $("stageBadge").textContent = stageLabel(customer.current_stage);
  $("workbenchLink").href = `/followup-workbench?customerId=${customer.customer_id}`;
  $("workbenchLink").textContent = customer.can_edit ? "进入跟进" : "查看跟进";
  $("calendarLink").href = `/followup-calendar?customerId=${customer.customer_id}`;
  const completeness = state.profileCompleteness;
  const missingLabels = completeness.missing_fields.map((item) => item.label).join("、");
  $("profileCompleteness").classList.toggle("warning", completeness.missing_count > 0);
  $("profileCompleteness").innerHTML = completeness.missing_count
    ? `<strong>资料完整度 ${Math.round(completeness.completion_rate * 100)}%</strong><span>当前阶段建议补充：${escapeHtml(missingLabels)}</span>`
    : `<strong>当前阶段资料已完整</strong><span>可以继续用于跟进准备、邀约安排和 AI 建议。</span>`;
  $("profileBox").innerHTML = `
    <div class="detail-facts">
      <div class="fact"><span>学生</span><strong>${escapeHtml(customer.student_name || "未填写")}</strong></div>
      <div class="fact"><span>电话</span><strong>${escapeHtml(customer.phone)}</strong></div>
      <div class="fact"><span>负责人</span><strong>${escapeHtml(owner?.name || state.currentUser?.name || "未识别")}</strong></div>
      <div class="fact"><span>归属状态</span><strong>${escapeHtml(ownershipText())}</strong></div>
      <div class="fact"><span>学校</span><strong>${escapeHtml(customer.current_school || "未填写")}</strong></div>
      <div class="fact"><span>年级</span><strong>${escapeHtml(customer.student_grade)}</strong></div>
      <div class="fact"><span>意向科目</span><strong>${escapeHtml(customer.intent_subject)}</strong></div>
      <div class="fact"><span>目标课程</span><strong>${escapeHtml(courseTypeLabel(customer.target_course_type))}</strong></div>
      <div class="fact"><span>成绩层级</span><strong>${escapeHtml(customer.current_score_level || "未填写")}</strong></div>
      <div class="fact"><span>距离校区</span><strong>${escapeHtml(customer.distance_km ?? "未填写")} km</strong></div>
      <div class="fact"><span>曾补习</span><strong>${customer.has_previous_tutoring ? "是" : "否"}</strong></div>
      <div class="fact"><span>别家在读</span><strong>${customer.is_learning_elsewhere ? "是" : "否"}</strong></div>
    </div>
    <div class="note-box">
      <span>学习现状</span>
      <p>${escapeHtml(customer.current_learning_status || "暂无记录")}</p>
    </div>
  `;
}

function openTransfer() {
  const candidates = state.users.filter(
    (item) => item.role === "consultant" && item.status === "active" && item.user_id !== state.customer.owner_id,
  );
  if (!candidates.length) {
    toast("没有其他启用中的咨询师，请先在员工账号管理中创建或启用账号。");
    return;
  }
  $("transferTitle").textContent = `转交客户 · ${state.customer.parent_name}`;
  $("transferOwner").innerHTML = candidates
    .map((item) => `<option value="${item.user_id}">${escapeHtml(item.name)} · ${escapeHtml(item.mobile || "未填手机号")}</option>`)
    .join("");
  $("transferReason").value = "";
  $("transferDialog").showModal();
}

function closeTransfer() {
  $("transferDialog").close();
}

async function saveTransfer(event) {
  event.preventDefault();
  const reason = $("transferReason").value.trim();
  if (reason.length < 2) {
    toast("请填写客户转交原因。");
    $("transferReason").focus();
    return;
  }
  const button = $("saveTransferBtn");
  button.disabled = true;
  button.textContent = "转交中...";
  try {
    await api(`/api/v1/customers/${customerId}/transfer-owner`, {
      method: "POST",
      body: JSON.stringify({to_owner_id: $("transferOwner").value, reason}),
    });
    closeTransfer();
    await loadPage();
    toast("客户已转交，未来邀约和未完成任务已同步给新负责人。");
  } catch (error) {
    toast(error.message);
  } finally {
    button.disabled = false;
    button.textContent = "确认转交";
  }
}

function fillProfileForm() {
  const customer = state.customer;
  $("profileParentName").value = customer.parent_name || "";
  $("profileStudentName").value = customer.student_name || "";
  $("profilePhone").value = customer.phone || "";
  $("profileWechat").value = customer.wechat_id || "";
  $("profileGrade").value = customer.student_grade || "";
  $("profileSubject").value = customer.intent_subject || "";
  $("profileCourseType").value = customer.target_course_type || "";
  $("profileSchool").value = customer.current_school || "";
  $("profileScore").value = customer.current_score_level || "";
  $("profileCampus").value = customer.campus_name || "";
  $("profileDistance").value = customer.distance_km ?? "";
  $("profileLearningStatus").value = customer.current_learning_status || "";
  $("profilePreviousTutoring").checked = customer.has_previous_tutoring;
  $("profileLearningElsewhere").checked = customer.is_learning_elsewhere;
}

function openProfile() {
  if (!state.customer?.can_edit) {
    toast(readonlyReason());
    return;
  }
  fillProfileForm();
  $("profileDialog").showModal();
}

function closeProfile() {
  $("profileDialog").close();
}

async function saveProfile(event) {
  event.preventDefault();
  const saveButton = $("saveProfileBtn");
  saveButton.disabled = true;
  saveButton.textContent = "保存中...";
  try {
    await api(`/api/v1/customers/${customerId}`, {
      method: "PATCH",
      body: JSON.stringify({
        parent_name: $("profileParentName").value.trim(),
        student_name: $("profileStudentName").value.trim() || null,
        phone: $("profilePhone").value.trim(),
        wechat_id: $("profileWechat").value.trim() || null,
        student_grade: $("profileGrade").value.trim(),
        intent_subject: $("profileSubject").value.trim(),
        target_course_type: $("profileCourseType").value || null,
        current_school: $("profileSchool").value.trim() || null,
        current_score_level: $("profileScore").value.trim() || null,
        campus_name: $("profileCampus").value.trim() || null,
        distance_km: $("profileDistance").value === "" ? null : Number($("profileDistance").value),
        current_learning_status: $("profileLearningStatus").value.trim() || null,
        has_previous_tutoring: $("profilePreviousTutoring").checked,
        is_learning_elsewhere: $("profileLearningElsewhere").checked,
      }),
    });
    closeProfile();
    await loadPage();
    toast("客户资料已保存，完整度和问题清单已更新。");
    if (safeReturnTo) window.location.href = safeReturnTo;
  } catch (error) {
    toast(error.message);
  } finally {
    saveButton.disabled = false;
    saveButton.textContent = "保存客户资料";
  }
}

function renderOutcome() {
  const box = $("outcomeBox");
  $("openOutcomeBtn").textContent = state.outcome ? "修改结果" : "登记结果";
  $("openOutcomeBtn").classList.toggle("hidden", !state.customer?.can_edit);
  $("openReactivationBtn").classList.toggle(
    "hidden",
    !(state.customer?.can_edit && state.outcome?.status === "lost" && state.outcome?.can_reactivate === true),
  );
  const historyMarkup = state.outcomeHistory.length
    ? `
      <div class="note-box">
        <span>历史结果</span>
        ${state.outcomeHistory
          .map(
            (history) => `
              <p>${formatDateTime(history.outcome_updated_at)}登记${outcomeStatusLabel(history.status)}：${escapeHtml(history.loss_reason || history.course_name || history.notes || "未记录详情")}；${formatDateTime(history.reactivated_at)}重新激活至${escapeHtml(stageLabel(history.reactivated_to_stage))}。</p>
            `,
          )
          .join("")}
      </div>
    `
    : "";
  if (!state.outcome) {
    box.innerHTML = `
      <div class="empty-state">${state.outcomeHistory.length ? "当前转化已重新开启，原结果已转入历史档案。" : "暂未登记成交、流失或暂缓结果。"}</div>
      ${historyMarkup}
    `;
    return;
  }
  const item = state.outcome;
  const detailRows = [];
  if (item.status === "won") {
    detailRows.push(
      `<div class="result-box"><span>课程/产品</span><strong>${escapeHtml(item.course_name || "未填写")}</strong></div>`,
      `<div class="result-box"><span>成交金额</span><strong>${item.deal_amount ?? "未填写"}</strong></div>`,
      `<div class="result-box"><span>课时</span><strong>${item.lesson_hours ?? "未填写"}</strong></div>`,
    );
  } else if (item.status === "lost") {
    detailRows.push(
      `<div class="result-box"><span>流失原因</span><strong>${escapeHtml(item.loss_reason || "未填写")}</strong></div>`,
      `<div class="result-box"><span>可重新激活</span><strong>${item.can_reactivate === true ? "是" : "否"}</strong></div>`,
    );
  } else if (item.status === "paused") {
    detailRows.push(
      `<div class="result-box"><span>建议恢复日期</span><strong>${escapeHtml(item.pause_until || "未填写")}</strong></div>`,
    );
  }
  box.innerHTML = `
    <div class="result-box"><span>结果</span><strong>${outcomeStatusLabel(item.status)}</strong></div>
    ${detailRows.join("")}
    <div class="note-box"><span>补充说明</span><p>${escapeHtml(item.notes || "暂无记录")}</p></div>
    ${historyMarkup}
  `;
}

function openReactivation() {
  if (!state.customer?.can_edit) {
    toast(readonlyReason());
    return;
  }
  $("reactivationTitle").textContent = `重新激活 · ${state.customer.parent_name}`;
  $("reactivationStage").value = "first_contact";
  $("reactivationReason").value = "";
  $("reactivationDialog").showModal();
}

function closeReactivation() {
  $("reactivationDialog").close();
}

async function saveReactivation(event) {
  event.preventDefault();
  const reason = $("reactivationReason").value.trim();
  if (reason.length < 2) {
    toast("请填写重新激活原因。");
    $("reactivationReason").focus();
    return;
  }
  const saveButton = $("saveReactivationBtn");
  saveButton.disabled = true;
  saveButton.textContent = "处理中...";
  try {
    await api(`/api/v1/customers/${customerId}/reactivate`, {
      method: "POST",
      body: JSON.stringify({
        to_stage: $("reactivationStage").value,
        reason,
      }),
    });
    closeReactivation();
    await loadPage();
    toast("客户已重新激活，历史流失结果已保留，并已生成跟进任务。");
  } catch (error) {
    toast(error.message);
  } finally {
    saveButton.disabled = false;
    saveButton.textContent = "确认重新激活";
  }
}

function syncOutcomeFields() {
  const status = $("outcomeStatus").value;
  $("wonFields").classList.toggle("hidden", status !== "won");
  $("lostFields").classList.toggle("hidden", status !== "lost");
  $("pausedFields").classList.toggle("hidden", status !== "paused");
  $("pauseUntil").required = status === "paused";
  $("outcomeFormError").textContent = "";
}

function fillOutcomeForm() {
  const item = state.outcome;
  $("outcomeStatus").value = item?.status || "won";
  $("courseName").value = item?.course_name || "";
  $("dealAmount").value = item?.deal_amount ?? "";
  $("lessonHours").value = item?.lesson_hours ?? "";
  $("lossReason").value = item?.loss_reason || "";
  $("canReactivate").checked = item?.can_reactivate === true;
  $("pauseUntil").value = item?.pause_until || "";
  $("outcomeNotes").value = item?.notes || "";
  syncOutcomeFields();
}

function openOutcome() {
  if (!state.customer?.can_edit) {
    toast(readonlyReason());
    return;
  }
  fillOutcomeForm();
  $("outcomeFormError").textContent = "";
  const actionLabel = state.outcome ? "修改客户结果" : "登记客户结果";
  $("outcomeTitle").textContent = state.customer ? `${actionLabel} · ${state.customer.parent_name}` : actionLabel;
  $("outcomeDialog").showModal();
}

function closeOutcome() {
  $("outcomeDialog").close();
}

async function saveOutcome(event) {
  event.preventDefault();
  const status = $("outcomeStatus").value;
  if (status === "won" && !$("courseName").value.trim()) {
    $("outcomeFormError").textContent = "登记成交结果时，请填写课程或产品名称。";
    $("courseName").focus();
    return;
  }
  if (status === "lost" && !$("lossReason").value.trim()) {
    $("outcomeFormError").textContent = "登记流失结果时，请填写流失原因。";
    $("lossReason").focus();
    return;
  }
  if (status === "paused" && !$("pauseUntil").value) {
    $("outcomeFormError").textContent = "登记暂缓结果时，请选择建议恢复日期。";
    $("pauseUntil").focus();
    return;
  }

  $("outcomeFormError").textContent = "";

  const saveButton = $("saveOutcomeBtn");
  saveButton.disabled = true;
  saveButton.textContent = "保存中...";
  try {
    await api(`/api/v1/customers/${customerId}/outcome`, {
      method: "PUT",
      body: JSON.stringify({
        status,
        course_name: status === "won" ? $("courseName").value.trim() || null : null,
        deal_amount: status === "won" && $("dealAmount").value ? Number($("dealAmount").value) : null,
        lesson_hours: status === "won" && $("lessonHours").value ? Number($("lessonHours").value) : null,
        loss_reason: status === "lost" ? $("lossReason").value.trim() || null : null,
        can_reactivate: status === "lost" ? $("canReactivate").checked : null,
        pause_until: status === "paused" ? $("pauseUntil").value || null : null,
        notes: $("outcomeNotes").value.trim() || null,
      }),
    });
    closeOutcome();
    await loadPage();
    toast("客户结果已保存，阶段、任务和经营复盘已同步。");
  } catch (error) {
    $("outcomeFormError").textContent = error.message;
    toast(error.message);
  } finally {
    saveButton.disabled = false;
    saveButton.textContent = "保存客户结果";
  }
}

function renderAppointments() {
  const box = $("appointmentList");
  if (!state.appointments.length) {
    box.innerHTML = `<div class="empty-state">暂未生成正式邀约记录。</div>`;
    return;
  }
  box.innerHTML = state.appointments
    .map((item) => {
      const warning = ["no_show", "cancelled", "rescheduled"].includes(item.status);
      const statusChanges = [...(state.appointmentChanges[item.appointment_id] || [])]
        .reverse()
        .filter((change) => change.from_status !== change.to_status);
      const statusFlow = statusChanges.length
        ? statusChanges.map((change) => appointmentStatusLabel(change.to_status))
        : [appointmentStatusLabel(item.status)];
      if (statusFlow[statusFlow.length - 1] !== appointmentStatusLabel(item.status)) {
        statusFlow.push(appointmentStatusLabel(item.status));
      }
      const resultHistory = statusChanges.length
        ? statusChanges.map((change) => `
            <div class="appointment-result-entry">
              <span>${formatDateTime(change.changed_at)}</span>
              <strong>${escapeHtml(appointmentStatusLabel(change.to_status))}</strong>
              <p>${escapeHtml(change.to_result_notes || "未填写结果备注")}</p>
            </div>
          `).join("")
        : `
            <div class="appointment-result-entry">
              <span>${formatDateTime(item.updated_at || item.scheduled_at)}</span>
              <strong>${escapeHtml(appointmentStatusLabel(item.status))}</strong>
              <p>${escapeHtml(item.result_notes || "暂无备注")}</p>
            </div>
          `;
      return `
        <article class="timeline-item ${item.appointment_type === "trial" ? "trial" : ""} ${warning ? "warning" : ""}">
          <span>${formatDateTime(item.scheduled_at)} · ${appointmentTypeLabel(item.appointment_type)}</span>
          <div class="appointment-status-flow" aria-label="邀约状态流转">${statusFlow.map((label) => `<strong>${escapeHtml(label)}</strong>`).join("<span>→</span>")}</div>
          <div class="appointment-result-history">${resultHistory}</div>
        </article>
      `;
    })
    .join("");
}

function renderFollowups() {
  const box = $("followupList");
  if (!state.followups.length && !state.importedFollowups.length) {
    box.innerHTML = `<div class="empty-state">暂未记录跟进。</div>`;
    return;
  }
  const standardItems = state.followups.map((item) => ({
    sortTime: new Date(item.followup_time).getTime(),
    html: `
        <article class="timeline-item">
          <span>${formatDateTime(item.followup_time)} · ${objectionLabel(item.primary_objection)}${item.primary_objection === "other" && item.guessed_real_reason ? `：${escapeHtml(item.guessed_real_reason)}` : ""}</span>
          <strong>${escapeHtml(item.next_action)}</strong>
          <p>${escapeHtml(item.communication_summary || item.surface_feedback || "暂无摘要")}</p>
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
  box.innerHTML = [...standardItems, ...importedItems]
    .sort((left, right) => right.sortTime - left.sortTime)
    .map((item) => item.html)
    .join("");
}

async function loadPage() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  if (!customerId) {
    toast("缺少客户 ID，请从客户池进入。");
    return;
  }
  state.currentUser = await api("/api/v1/users/me");
  if (["consultant_manager", "principal", "admin"].includes(state.currentUser.role)) {
    state.users = await api("/api/v1/users");
  } else {
    state.users = [state.currentUser];
  }
  state.customers = await api("/api/v1/customers");
  state.customer = await api(`/api/v1/customers/${customerId}`);
  state.profileCompleteness = await api(`/api/v1/customers/${customerId}/profile-completeness`);
  state.followups = await api(`/api/v1/followups?customer_id=${customerId}`);
  state.importedFollowups = await api(`/api/v1/customers/${customerId}/imported-followups`);
  state.appointments = await api(`/api/v1/appointments?customer_id=${customerId}`);
  state.appointmentChanges = Object.fromEntries(
    await Promise.all(
      state.appointments.map(async (appointment) => [
        appointment.appointment_id,
        await api(`/api/v1/appointments/${appointment.appointment_id}/history`).catch(() => []),
      ]),
    ),
  );
  state.outcome = await api(`/api/v1/customers/${customerId}/outcome`);
  state.outcomeHistory = await api(`/api/v1/customers/${customerId}/outcome-history`);
  renderProfile();
  renderCustomerNavigator($("customerSearch").value);
  renderOutcome();
  renderAppointments();
  renderFollowups();
  if (requestedAction === "outcome" && !state.outcomeActionHandled) {
    state.outcomeActionHandled = true;
    const cleanUrl = new URL(window.location.href);
    cleanUrl.searchParams.delete("action");
    window.history.replaceState({}, "", cleanUrl);
    if (state.customer.can_edit) openOutcome();
    else toast(readonlyReason());
  }
  if (requestedAction === "profile" && !state.profileActionHandled) {
    state.profileActionHandled = true;
    const cleanUrl = new URL(window.location.href);
    cleanUrl.searchParams.delete("action");
    window.history.replaceState({}, "", cleanUrl);
    if (state.customer.can_edit) openProfile();
    else toast(readonlyReason());
  }
}

$("refreshBtn").addEventListener("click", () => loadPage().catch((error) => toast(error.message)));
$("openOutcomeBtn").addEventListener("click", openOutcome);
$("openTransferBtn").addEventListener("click", openTransfer);
$("closeTransferBtn").addEventListener("click", closeTransfer);
$("cancelTransferBtn").addEventListener("click", closeTransfer);
$("transferForm").addEventListener("submit", saveTransfer);
$("openReactivationBtn").addEventListener("click", openReactivation);
$("closeReactivationBtn").addEventListener("click", closeReactivation);
$("cancelReactivationBtn").addEventListener("click", closeReactivation);
$("reactivationForm").addEventListener("submit", saveReactivation);
$("outcomeStatus").addEventListener("change", syncOutcomeFields);
$("closeOutcomeBtn").addEventListener("click", closeOutcome);
$("cancelOutcomeBtn").addEventListener("click", closeOutcome);
$("outcomeForm").addEventListener("submit", saveOutcome);
$("openProfileBtn").addEventListener("click", openProfile);
$("closeProfileBtn").addEventListener("click", closeProfile);
$("cancelProfileBtn").addEventListener("click", closeProfile);
$("profileForm").addEventListener("submit", saveProfile);
$("customerSearch").addEventListener("input", (event) => renderCustomerNavigator(event.target.value));

loadPage().catch((error) => toast(error.message));
