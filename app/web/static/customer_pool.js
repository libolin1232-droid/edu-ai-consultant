const state = {
  token: localStorage.getItem("eduAiToken") || "",
  customers: [],
  priorities: [],
  hoverCard: null,
  currentUser: null,
  users: [],
  selectedCustomerIds: new Set(),
  assigningCustomerIds: [],
  importMapping: {},
  importMappingInsights: {},
  importHeaders: [],
  importPreviewToken: "",
  importPreviewValid: false,
  importSubmitting: false,
  importBatches: [],
  keyword: "",
  filters: {
    school: "",
    grade: "",
    subject: "",
    stage: "",
    followupStatus: "",
    ownership: "",
  },
};

const $ = (id) => document.getElementById(id);
const queryParams = new URLSearchParams(window.location.search);
const queryStages = new Set((queryParams.get("stages") || "").split(",").filter(Boolean));
const queryLabel = queryParams.get("label") || "";
const queryOwnership = queryParams.get("ownership") || "";
if (["resource_pool", "assigned", "my_customer"].includes(queryOwnership)) {
  state.filters.ownership = queryOwnership;
}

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

function isManagerRole(role = state.currentUser?.role) {
  return ["consultant_manager", "principal", "admin"].includes(role);
}

function userName(userId) {
  const user = state.users.find((item) => item.user_id === userId);
  return user?.name || "未识别";
}

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2600);
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  if (!(options.body instanceof FormData)) headers["Content-Type"] = "application/json";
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

function isResourcePoolCustomer(item) {
  return Boolean(item.pool_manager_id) && item.owner_id === item.pool_manager_id;
}

function ownershipStatus(item) {
  if (isResourcePoolCustomer(item)) return "resource_pool";
  if (item.owner_id === state.currentUser?.user_id) return "my_customer";
  return "assigned";
}

function ownershipLabel(item) {
  if (isResourcePoolCustomer(item)) {
    const manager = userName(item.pool_manager_id);
    return item.can_assign ? `我的资源池 · 可分配` : `主管资源池 · ${manager}`;
  }
  const owner = userName(item.owner_id);
  if (state.currentUser?.role === "consultant" || item.owner_id === state.currentUser?.user_id) {
    return `我负责 · ${owner}`;
  }
  return `已分配 · ${owner}`;
}

function readOnlyReason(item) {
  if (item.can_edit) return "";
  if (isManagerRole()) {
    return isResourcePoolCustomer(item)
      ? "该资源池客户不属于当前主管，当前仅可查看。"
      : "客户已分配给咨询师，管理角色只能查看，不能代写资料、跟进、邀约或结果。";
  }
  return "当前账号只能维护本人客户。";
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
  $("ownershipFilterField").classList.toggle("hidden", !isManagerRole());
  $("ownershipFilter").value = state.filters.ownership;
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
      const levelText = item.task_type === "weekly_maintenance"
        ? "本周成交维护"
        : item.is_overdue
          ? "已超时"
          : isNewToday
            ? "今日新增"
            : "今日待跟进";
      return `
        <article class="priority-mini ${levelClass}">
          <span>${levelText} · ${stageLabel(item.current_stage)}</span>
          <strong>${item.parent_name} · ${item.student_grade}${item.intent_subject}</strong>
          <small>卡点：${objectionLabel(item.last_objection)}</small>
          <a href="/followup-workbench?customerId=${item.customer_id}&taskId=${encodeURIComponent(item.task_id)}">进入跟进</a>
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
      (!state.filters.followupStatus || followupStatus(item) === state.filters.followupStatus) &&
      (!state.filters.ownership || ownershipStatus(item) === state.filters.ownership);
    return keywordMatched && filtersMatched;
  });
}

function rowActions(item) {
  const detailHref = `/customer-detail?customerId=${item.customer_id}`;
  const actions = [`<a class="open-link" href="${detailHref}">详情</a>`];
  if (item.can_edit) {
    actions.push(`<a class="open-link" href="/followup-workbench?customerId=${item.customer_id}">跟进</a>`);
    actions.push(`<a class="open-link" href="/customer-detail?customerId=${item.customer_id}&action=outcome">登记结果</a>`);
  } else {
    actions.push(`<span class="readonly-chip" title="${escapeHtml(readOnlyReason(item))}">只读</span>`);
  }
  if (item.can_assign) {
    actions.push(`<button type="button" class="ghost assign-customer-btn" data-assign-customer="${escapeHtml(item.customer_id)}">分配</button>`);
  }
  return actions.join("");
}

function selectedAssignableCustomers() {
  return state.customers.filter(
    (item) => item.can_assign && state.selectedCustomerIds.has(item.customer_id),
  );
}

function updateBatchAssignBar(items = filteredCustomers()) {
  const visibleAssignable = items.filter((item) => item.can_assign);
  const selected = selectedAssignableCustomers();
  const selectedVisible = visibleAssignable.filter((item) => state.selectedCustomerIds.has(item.customer_id));
  $("batchAssignBar").classList.toggle("hidden", !visibleAssignable.length && !selected.length);
  $("selectedCustomerCount").textContent = `已选择 ${selected.length} 位`;
  $("openBatchAssignBtn").disabled = !selected.length;
  $("clearSelectedCustomersBtn").disabled = !selected.length;
  $("selectVisibleCustomers").checked =
    Boolean(visibleAssignable.length) && selectedVisible.length === visibleAssignable.length;
  $("selectVisibleCustomers").indeterminate =
    selectedVisible.length > 0 && selectedVisible.length < visibleAssignable.length;
}

function renderTable() {
  const rows = $("customerRows");
  const items = filteredCustomers();
  state.selectedCustomerIds = new Set(
    [...state.selectedCustomerIds].filter((customerId) =>
      state.customers.some((item) => item.customer_id === customerId && item.can_assign),
    ),
  );
  if (!items.length) {
    const emptyMessage = state.filters.ownership === "resource_pool"
      ? "当前没有匹配的主管资源池客户。离职交接或主管新建未指定负责人后，会进入这里等待分配。"
      : state.filters.ownership === "assigned"
        ? "当前没有匹配的已分配客户。"
        : "没有匹配客户。";
    rows.innerHTML = `<tr><td colspan="13">${emptyMessage}</td></tr>`;
    updateBatchAssignBar(items);
    return;
  }
  rows.innerHTML = items
    .map(
      (item) => `
        <tr data-customer-id="${item.customer_id}" class="${!item.can_edit ? "readonly-row" : ""}">
          <td class="select-column">${
            item.can_assign
              ? `<input class="customer-select" type="checkbox" data-select-customer="${escapeHtml(item.customer_id)}" aria-label="选择${escapeHtml(item.parent_name)}" ${state.selectedCustomerIds.has(item.customer_id) ? "checked" : ""} />`
              : ""
          }</td>
          <td>${escapeHtml(item.parent_name)}</td>
          <td>${escapeHtml(item.student_name || "未填写")}</td>
          <td>${escapeHtml(item.phone)}</td>
          <td>${escapeHtml(item.current_school || "未填写")}</td>
          <td>${escapeHtml(item.student_grade)}</td>
          <td>${escapeHtml(item.intent_subject)}</td>
          <td>${escapeHtml(stageLabel(item.current_stage))}</td>
          <td>${escapeHtml(item.current_score_level || "未填写")}</td>
          <td><span class="ownership-chip ${escapeHtml(ownershipStatus(item))}">${escapeHtml(ownershipLabel(item))}</span>${readOnlyReason(item) ? `<small class="readonly-reason">${escapeHtml(readOnlyReason(item))}</small>` : ""}</td>
          <td>${formatDateTime(item.last_followup_at)}</td>
          <td>${formatDateTime(item.next_followup_at)}</td>
          <td class="row-actions">${rowActions(item)}</td>
        </tr>
      `,
    )
    .join("");
  rows.querySelectorAll("[data-select-customer]").forEach((checkbox) => {
    checkbox.addEventListener("change", () => {
      if (checkbox.checked) state.selectedCustomerIds.add(checkbox.dataset.selectCustomer);
      else state.selectedCustomerIds.delete(checkbox.dataset.selectCustomer);
      updateBatchAssignBar(items);
    });
  });
  rows.querySelectorAll("[data-assign-customer]").forEach((button) => {
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      openAssignDialog(button.dataset.assignCustomer);
    });
  });
  rows.querySelectorAll("tr[data-customer-id]").forEach((row) => {
    row.addEventListener("mouseenter", (event) => {
      const item = state.customers.find((entry) => entry.customer_id === row.dataset.customerId);
      if (item) showCustomerIntro(item, event);
    });
    row.addEventListener("mousemove", moveHoverCard);
    row.addEventListener("mouseleave", hideCustomerIntro);
    row.addEventListener("click", (event) => {
      if (event.target.closest("a, button, input")) return;
      window.location.href = `/customer-detail?customerId=${row.dataset.customerId}`;
    });
  });
  updateBatchAssignBar(items);
}

function assignCandidates(customers) {
  const currentOwnerIds = new Set(customers.map((customer) => customer.owner_id));
  return state.users.filter(
    (user) => user.role === "consultant" && user.status === "active" && !currentOwnerIds.has(user.user_id),
  );
}

function setAssignStatus(message, type = "") {
  const node = $("assignStatus");
  node.textContent = message;
  node.className = `import-status ${type}`.trim();
}

function openAssignDialog(customerIds) {
  const ids = Array.isArray(customerIds) ? customerIds : [customerIds];
  const customers = ids
    .map((customerId) => state.customers.find((item) => item.customer_id === customerId))
    .filter(Boolean);
  if (!customers.length) return;
  const blockedCustomer = customers.find((customer) => !customer.can_assign);
  if (blockedCustomer) {
    toast(readOnlyReason(blockedCustomer) || "所选客户中包含不能分配的客户。");
    return;
  }
  const candidates = assignCandidates(customers);
  state.assigningCustomerIds = customers.map((customer) => customer.customer_id);
  $("assignTitle").textContent =
    customers.length === 1 ? `分配客户 · ${customers[0].parent_name}` : `批量分配 ${customers.length} 位客户`;
  $("assignContext").textContent =
    `分配后接手咨询师可以继续跟进，未完成任务和未来邀约会同步迁移；主管、校长和管理员只保留查看权限。`;
  $("assignCustomerSummary").textContent = customers
    .map((customer) => `${customer.parent_name} · ${customer.student_grade}${customer.intent_subject}`)
    .join("；");
  $("assignOwner").innerHTML = candidates.length
    ? candidates.map((user) => `<option value="${escapeHtml(user.user_id)}">${escapeHtml(user.name)} · ${escapeHtml(user.mobile || "无手机号")}</option>`).join("")
    : `<option value="">暂无启用中的咨询师</option>`;
  $("assignOwner").disabled = !candidates.length;
  $("saveAssignBtn").disabled = !candidates.length;
  $("assignReason").value = "";
  setAssignStatus(candidates.length ? "请选择接手咨询师并填写分配原因。" : "当前没有可接手的启用咨询师。", candidates.length ? "" : "error");
  $("assignDialog").showModal();
}

function closeAssignDialog() {
  $("assignDialog").close();
  state.assigningCustomerIds = [];
}

async function saveAssign(event) {
  event.preventDefault();
  const customerIds = state.assigningCustomerIds;
  const reason = $("assignReason").value.trim();
  if (reason.length < 2) {
    setAssignStatus("请填写分配原因，便于后续追溯。", "error");
    $("assignReason").focus();
    return;
  }
  $("saveAssignBtn").disabled = true;
  $("saveAssignBtn").textContent = "分配中...";
  setAssignStatus("正在分配客户，并同步未来邀约和未完成任务...");
  try {
    if (customerIds.length === 1) {
      await api(`/api/v1/customers/${customerIds[0]}/transfer-owner`, {
        method: "POST",
        body: JSON.stringify({ to_owner_id: $("assignOwner").value, reason }),
      });
    } else {
      await api("/api/v1/customers/actions/bulk-transfer-owner", {
        method: "POST",
        body: JSON.stringify({
          customer_ids: customerIds,
          to_owner_id: $("assignOwner").value,
          reason,
        }),
      });
    }
    closeAssignDialog();
    state.selectedCustomerIds.clear();
    await loadData();
    toast(`${customerIds.length} 位客户已分配，未来邀约和未完成任务已同步给接手咨询师。`);
  } catch (error) {
    setAssignStatus(error.message, "error");
  } finally {
    $("saveAssignBtn").disabled = false;
    $("saveAssignBtn").textContent = "确认分配客户";
  }
}

const importFieldOptions = [
  ["parent_name", "家长姓名"],
  ["student_name", "学生姓名"],
  ["phone", "联系电话"],
  ["student_grade", "年级"],
  ["intent_subject", "意向科目"],
  ["lead_source", "客户来源"],
  ["wechat_id", "微信号"],
  ["campus_name", "目标校区"],
  ["distance_km", "到校距离"],
  ["current_school", "当前学校"],
  ["current_score_level", "成绩层级"],
  ["current_learning_status", "学习现状"],
  ["has_previous_tutoring", "是否补过课"],
  ["is_learning_elsewhere", "是否在其他机构"],
];

function setImportStatus(message, type = "") {
  const node = $("importStatus");
  node.textContent = message;
  node.className = `import-status ${type}`.trim();
}

function setImportBusy(isBusy) {
  $("previewPrivacyPackageBtn").disabled = isBusy;
  $("analyzeImportMappingBtn").disabled = isBusy;
  $("previewCustomerImportBtn").disabled = isBusy;
  $("refreshImportPreviewBtn").disabled = isBusy;
  $("applyCustomerImportBtn").disabled = isBusy || !state.importPreviewValid;
  $("closeImportBtn").disabled = isBusy;
  $("cancelImportBtn").disabled = isBusy;
}

function privacyForm() {
  const file = $("customerImportFile").files[0];
  if (!file) throw new Error("请选择 Excel 或 CSV 客户文件。");
  const form = new FormData();
  form.append("file", file);
  return form;
}

function renderPrivacyPackage(report) {
  $("importPrivacySection").classList.remove("hidden");
  $("privacySummary").textContent =
    `本机已将 ${report.row_count} 行、${report.column_count} 列改写为安全结构；高敏感列 ${report.high_sensitivity_count} 个。` +
    (report.raw_values_included ? " 检测到原始值，禁止发送。" : " 对外分析包不含原始单元格值和源文件名。");
  $("privacyPreviewRows").innerHTML = report.local_columns.map((column) => `
    <tr>
      <td>${escapeHtml(column.column_id)}</td>
      <td>${escapeHtml(column.source_header)}</td>
      <td>${escapeHtml(column.safe_header)}</td>
      <td>${escapeHtml(column.inferred_kind)}</td>
      <td class="sensitivity-${escapeHtml(column.sensitivity)}">${escapeHtml(column.sensitivity)}</td>
    </tr>`).join("");
}

async function previewPrivacyPackage() {
  setImportBusy(true);
  setImportStatus("正在本机检查敏感信息并生成合成分析包……");
  try {
    const report = await api("/api/v1/customers/import/privacy-preview", {
      method: "POST",
      body: privacyForm(),
    });
    renderPrivacyPackage(report);
    setImportStatus(
      report.external_send_ready && !report.raw_values_included
        ? "脱敏分析包已生成，当前没有向外部模型发送任何内容。"
        : "脱敏检查未通过，禁止发送给外部模型。",
      report.external_send_ready && !report.raw_values_included ? "success" : "error",
    );
  } catch (error) {
    $("importPrivacySection").classList.add("hidden");
    setImportStatus(error.message, "error");
  } finally {
    setImportBusy(false);
  }
}

function selectedImportOwnerId() {
  if (state.currentUser?.role === "consultant") return state.currentUser.user_id;
  return $("importOwnerSelect").value;
}

function importAIFallbackLabel(reason) {
  return {
    provider_disabled: "外部 AI 尚未启用",
    provider_not_supported: "当前 AI 服务暂不支持字段分析",
    privacy_check_failed: "脱敏检查未通过",
    retry_cooldown: "相同文件刚分析过，请稍后再试",
    daily_request_limit: "今日 AI 调用次数已达上限",
    daily_token_limit: "今日 AI 用量已达上限",
    timeout: "AI 响应超时",
    invalid_output: "AI 返回格式不合格",
    provider_error: "AI 服务暂时不可用",
  }[reason] || "AI 分析未生效";
}

async function analyzeImportMapping() {
  setImportBusy(true);
  setImportStatus("正在发送脱敏分析包，原文件名、原表头和客户原值不会发送……");
  try {
    const report = await api("/api/v1/customers/import/ai-mapping", {
      method: "POST",
      body: privacyForm(),
    });
    const headers = report.suggestions.map((item) => item.source_header);
    const unmappedHeaders = headers.filter((header) => !report.detected_mapping[header]);
    renderImportMapping({
      headers,
      detected_mapping: report.detected_mapping,
      unmapped_headers: unmappedHeaders,
      suggestions: report.suggestions,
    });
    state.importPreviewValid = false;
    state.importPreviewToken = "";
    $("applyCustomerImportBtn").disabled = true;
    if (report.model_enhanced) {
      const aiApplied = report.suggestions.filter((item) => item.source === "ai" && item.applied).length;
      const structureText = report.table_structure === "one_customer_per_row"
        ? "已判断为一行一位客户"
        : "表格结构仍需人工确认";
      setImportStatus(
        `AI 已完成脱敏字段分析，${structureText}，新增采用 ${aiApplied} 条建议。请人工核对字段对应，再按当前对应重新预览。`,
        "success",
      );
    } else {
      setImportStatus(
        `${importAIFallbackLabel(report.fallback_reason)}，当前展示本机规则识别结果，请人工核对。`,
        report.fallback_reason === "provider_disabled" ? "" : "error",
      );
    }
  } catch (error) {
    setImportStatus(error.message, "error");
  } finally {
    setImportBusy(false);
  }
}

function canImportToSelf() {
  return state.currentUser?.role === "principal" || Boolean(state.currentUser?.is_workspace_owner);
}

async function loadImportIdentity() {
  state.currentUser = await api("/api/v1/users/me");
  const ownerField = $("importOwnerField");
  if (state.currentUser.role === "consultant") {
    ownerField.classList.add("hidden");
    return;
  }
  ownerField.classList.remove("hidden");
  const users = await api("/api/v1/users");
  const consultants = users.filter((user) => user.role === "consultant" && user.status === "active");
  $("importOwnerSelect").innerHTML = [
    canImportToSelf()
      ? `<option value="${escapeHtml(state.currentUser.user_id)}">我自己 · ${escapeHtml(state.currentUser.name)}（可直接跟进）</option>`
      : `<option value="">请选择负责咨询师</option>`,
    ...consultants.map(
      (user) => `<option value="${escapeHtml(user.user_id)}">${escapeHtml(user.name)} · ${escapeHtml(user.mobile || "无手机号")}</option>`,
    ),
  ].join("");
  if (!consultants.length && !canImportToSelf()) {
    setImportStatus("当前没有可分配的有效咨询师账号。", "error");
  }
}

function mappingPayload() {
  return Object.fromEntries(state.importHeaders.map((header) => [header, state.importMapping[header] || ""]));
}

function importForm(includeMapping = false) {
  const file = $("customerImportFile").files[0];
  if (!file) throw new Error("请选择 Excel 或 CSV 客户文件。");
  const ownerId = selectedImportOwnerId();
  if (state.currentUser?.role !== "consultant" && !ownerId) throw new Error("请选择客户负责人。");
  const form = new FormData();
  form.append("file", file);
  if (ownerId) form.append("owner_id", ownerId);
  form.append("import_history", $("importHistoryEnabled").checked ? "true" : "false");
  form.append("history_start_year", $("historyStartYear").value || "2025");
  if (includeMapping) form.append("column_mapping", JSON.stringify(mappingPayload()));
  if (includeMapping && state.importPreviewToken) form.append("preview_token", state.importPreviewToken);
  return form;
}

function renderImportMapping(report) {
  state.importHeaders = report.headers;
  state.importMapping = { ...report.detected_mapping };
  state.importMappingInsights = Object.fromEntries(
    (report.suggestions || []).map((item) => [item.source_header, item]),
  );
  $("importMappingSection").classList.remove("hidden");
  const hasFollowupHistory = report.unmapped_headers.some((header) => /^跟进情况\d*$/.test(header));
  const mappingMessage = report.unmapped_headers.length
    ? `${report.unmapped_headers.length} 列未使用，请核对后重新预览。`
    : "已识别全部列，请核对字段对应。";
  $("mappingSummary").textContent = hasFollowupHistory
    ? `${mappingMessage} 检测到横向跟进记录；是否迁移由上方“同时导入横向跟进历史”控制。`
    : mappingMessage;
  const options = [
    `<option value="">不导入此列</option>`,
    ...importFieldOptions.map(([value, label]) => `<option value="${value}">${label}</option>`),
  ].join("");
  $("importMappingGrid").innerHTML = report.headers
    .map(
      (header) => {
        const insight = state.importMappingInsights[header];
        const insightText = insight?.source === "ai"
          ? `AI ${Math.round(insight.confidence * 100)}%：${insight.reason}`
          : ["local_rule", "local_semantic"].includes(insight?.source)
            ? "本机规则已识别"
            : insight?.source === "local_excluded"
              ? "本机判断为辅助信息，不导入客户字段"
            : "请人工选择";
        return `
        <label class="mapping-row">
          <span>${escapeHtml(header)}<small>${escapeHtml(insightText)}</small></span>
          <span>→</span>
          <select data-import-header="${escapeHtml(header)}">${options}</select>
        </label>
      `;
      },
    )
    .join("");
  document.querySelectorAll("[data-import-header]").forEach((select) => {
    select.value = state.importMapping[select.dataset.importHeader] || "";
    select.addEventListener("change", () => {
      state.importMapping[select.dataset.importHeader] = select.value;
      state.importPreviewValid = false;
      state.importPreviewToken = "";
      $("applyCustomerImportBtn").disabled = true;
      setImportStatus("字段对应已修改，请重新预览后再确认导入。", "");
    });
  });
}

function importStatusLabel(status) {
  return { create: "可导入", skip: "跳过", invalid: "错误" }[status] || status;
}

function renderImportPreview(report) {
  $("importPreviewSection").classList.remove("hidden");
  const hiddenCount = report.total - report.displayed_count;
  $("importPreviewSummary").textContent =
    `共 ${report.total} 行，可导入 ${report.create_count}，跳过 ${report.skip_count}，错误 ${report.invalid_count}，需核对 ${report.warning_count}` +
    (report.historical_followup_count
      ? `；将迁移 ${report.historical_followup_count} 条历史，其中 ${report.undated_historical_followup_count} 条日期未标记`
      : "") +
    (hiddenCount > 0 ? `；当前展示前 ${report.displayed_count} 行` : "");
  $("importPreviewRows").innerHTML = report.items
    .map(
      (item) => `
        <tr>
          <td>${item.row_number}</td>
          <td><span class="import-row-status ${escapeHtml(item.status)}">${escapeHtml(importStatusLabel(item.status))}</span></td>
          <td>${escapeHtml(item.parent_name || "未识别")}<br /><small>${escapeHtml(item.student_name || "未填写学生")}</small></td>
          <td>${escapeHtml(item.phone || "未识别")}</td>
          <td>${escapeHtml(item.student_grade || "未识别")} / ${escapeHtml(item.intent_subject || "未识别")}</td>
          <td>${escapeHtml(item.current_school || "未填写")}</td>
          <td><div class="import-row-note"><span>${escapeHtml(item.reason)}</span>${item.warnings
            .map((warning) => `<small>${escapeHtml(warning)}</small>`)
            .join("")}</div></td>
        </tr>
      `,
    )
    .join("");
}

async function previewCustomerImport(useCurrentMapping = false) {
  setImportBusy(true);
  setImportStatus("正在读取并校验客户文件……");
  try {
    const report = await api("/api/v1/customers/import/preview", {
      method: "POST",
      body: importForm(useCurrentMapping),
    });
    renderImportMapping(report);
    renderImportPreview(report);
    state.importPreviewValid = report.create_count > 0 || report.historical_followup_count > 0;
    state.importPreviewToken = report.preview_token;
    $("applyCustomerImportBtn").disabled = !state.importPreviewValid;
    setImportStatus(
      state.importPreviewValid
        ? `预览完成：确认后将新增 ${report.create_count} 位客户${report.historical_followup_count ? `，迁移或补录 ${report.historical_followup_count} 条历史` : ""}。`
        : "没有可导入客户，请修正字段对应或文件内容。",
      state.importPreviewValid ? "success" : "error",
    );
  } catch (error) {
    state.importPreviewValid = false;
    state.importPreviewToken = "";
    $("applyCustomerImportBtn").disabled = true;
    setImportStatus(error.message, "error");
  } finally {
    setImportBusy(false);
  }
}

async function applyCustomerImport() {
  if (!state.importPreviewValid) return;
  state.importSubmitting = true;
  setImportBusy(true);
  setImportStatus("正在写入客户池，请勿重复提交……");
  try {
    const result = await api("/api/v1/customers/import/apply", {
      method: "POST",
      body: importForm(true),
    });
    state.importPreviewValid = false;
    state.importPreviewToken = "";
    renderImportPreview(result);
    setImportStatus(
      `导入完成：新增 ${result.create_count} 位，迁移 ${result.historical_followup_count} 条历史，跳过 ${result.skip_count} 位，错误 ${result.invalid_count} 位。客户池已刷新。`,
      "success",
    );
    await Promise.all([loadData(), loadImportBatches()]);
  } catch (error) {
    setImportStatus(error.message, "error");
  } finally {
    state.importSubmitting = false;
    setImportBusy(false);
  }
}

function batchStatusLabel(status) {
  return {
    completed: "已导入",
    partially_reverted: "部分保留",
    reverted: "已撤回",
  }[status] || status;
}

function renderImportBatches() {
  const box = $("importBatchList");
  if (!state.importBatches.length) {
    box.innerHTML = `<div class="profile-empty">暂无客户导入记录。</div>`;
    return;
  }
  box.innerHTML = state.importBatches
    .slice(0, 10)
    .map(
      (batch) => `
        <article class="import-batch-item">
          <div><strong>${escapeHtml(batch.source_name)}</strong><small>${escapeHtml(batch.importer_name || "未知操作人")} → ${escapeHtml(batch.owner_name || "未知负责人")} · ${new Date(batch.created_at).toLocaleString("zh-CN")}</small></div>
          <span>${escapeHtml(batchStatusLabel(batch.status))}</span>
          <span>新增 ${batch.created_count}</span>
          <span>撤回 ${batch.reverted_count} / 保留 ${batch.retained_count}</span>
          ${
            batch.status === "reverted"
              ? `<span>无需操作</span>`
              : `<button type="button" class="ghost" data-revert-import="${escapeHtml(batch.batch_id)}">${batch.status === "partially_reverted" ? "再次检查撤回" : "撤回批次"}</button>`
          }
        </article>
      `,
    )
    .join("");
  box.querySelectorAll("[data-revert-import]").forEach((button) => {
    button.addEventListener("click", () => revertImportBatch(button.dataset.revertImport));
  });
}

async function loadImportBatches() {
  state.importBatches = await api("/api/v1/customers/import/batches?limit=20");
  renderImportBatches();
}

async function revertImportBatch(batchId) {
  if (!window.confirm("确认撤回这个导入批次？已产生跟进、邀约、任务或结果的客户会保留。")) return;
  setImportStatus("正在检查批次中的客户业务记录……");
  try {
    const result = await api(`/api/v1/customers/import/batches/${batchId}/revert`, { method: "POST" });
    setImportStatus(
      `撤回完成：安全撤回 ${result.reverted} 位，因已有业务记录保留 ${result.retained} 位。`,
      result.retained ? "" : "success",
    );
    await Promise.all([loadData(), loadImportBatches()]);
  } catch (error) {
    setImportStatus(error.message, "error");
  }
}

async function downloadCustomerTemplate(format) {
  try {
    const response = await fetch(`/api/v1/customers/import/template?format=${format}`, {
      headers: { Authorization: `Bearer ${state.token}` },
    });
    if (!response.ok) {
      const data = await response.json().catch(() => ({}));
      throw new Error(data.detail || "模板下载失败。");
    }
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `customer_import_template.${format}`;
    link.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    setImportStatus(error.message, "error");
  }
}

async function openImportDialog() {
  $("customerImportDialog").showModal();
  setImportStatus("正在读取账号和导入记录……");
  try {
    await loadImportIdentity();
    await loadImportBatches();
    if (!$("importStatus").classList.contains("error")) setImportStatus("请选择客户文件。");
  } catch (error) {
    setImportStatus(error.message, "error");
  }
}

function closeImportDialog() {
  $("customerImportDialog").close();
}

async function loadData() {
  if (!state.token) {
    toast("请先从工作台登录。");
    return;
  }
  state.currentUser = await api("/api/v1/users/me");
  state.users = isManagerRole() ? await api("/api/v1/users") : [state.currentUser];
  state.customers = await api("/api/v1/customers");
  state.priorities = await api("/api/v1/followups/today-priorities");
  renderFilters();
  if (queryStages.size) {
    $("queryFilterBadge").textContent = `漏斗筛选：${queryLabel || "指定阶段"}`;
    $("queryFilterBadge").classList.remove("hidden");
  }
  if (state.filters.ownership && isManagerRole()) {
    $("queryFilterBadge").textContent =
      state.filters.ownership === "resource_pool" ? "归属筛选：主管资源池" : "归属筛选：指定归属";
    $("queryFilterBadge").classList.remove("hidden");
  }
  renderStats();
  renderStageBars();
  renderPriorities();
  renderTable();
}

$("refreshBtn").addEventListener("click", () => loadData().catch((error) => toast(error.message)));
$("openImportBtn").addEventListener("click", openImportDialog);
$("closeAssignBtn").addEventListener("click", closeAssignDialog);
$("cancelAssignBtn").addEventListener("click", closeAssignDialog);
$("assignForm").addEventListener("submit", saveAssign);
$("selectVisibleCustomers").addEventListener("change", (event) => {
  filteredCustomers()
    .filter((item) => item.can_assign)
    .forEach((item) => {
      if (event.target.checked) state.selectedCustomerIds.add(item.customer_id);
      else state.selectedCustomerIds.delete(item.customer_id);
    });
  renderTable();
});
$("clearSelectedCustomersBtn").addEventListener("click", () => {
  state.selectedCustomerIds.clear();
  renderTable();
});
$("openBatchAssignBtn").addEventListener("click", () => {
  openAssignDialog(selectedAssignableCustomers().map((item) => item.customer_id));
});
$("closeImportBtn").addEventListener("click", closeImportDialog);
$("cancelImportBtn").addEventListener("click", closeImportDialog);
$("previewCustomerImportBtn").addEventListener("click", () => previewCustomerImport(false));
$("previewPrivacyPackageBtn").addEventListener("click", previewPrivacyPackage);
$("analyzeImportMappingBtn").addEventListener("click", analyzeImportMapping);
$("refreshImportPreviewBtn").addEventListener("click", () => previewCustomerImport(true));
$("applyCustomerImportBtn").addEventListener("click", applyCustomerImport);
$("refreshImportBatchesBtn").addEventListener("click", () =>
  loadImportBatches().catch((error) => setImportStatus(error.message, "error")),
);
$("customerImportFile").addEventListener("change", () => {
  state.importMapping = {};
  state.importMappingInsights = {};
  state.importHeaders = [];
  state.importPreviewValid = false;
  state.importPreviewToken = "";
  $("applyCustomerImportBtn").disabled = true;
  $("importMappingSection").classList.add("hidden");
  $("importPreviewSection").classList.add("hidden");
  $("importPrivacySection").classList.add("hidden");
  setImportStatus($("customerImportFile").files[0] ? "文件已选择，请预览导入。" : "请选择客户文件。");
});
document.querySelectorAll(".customer-template-btn").forEach((button) => {
  button.addEventListener("click", () => downloadCustomerTemplate(button.dataset.format));
});
$("importOwnerSelect").addEventListener("change", () => {
  state.importPreviewValid = false;
  state.importPreviewToken = "";
  $("applyCustomerImportBtn").disabled = true;
  setImportStatus("负责咨询师已修改，请重新预览后再确认导入。");
});
function invalidateImportPreview(message) {
  state.importPreviewValid = false;
  state.importPreviewToken = "";
  $("applyCustomerImportBtn").disabled = true;
  setImportStatus(message);
}
$("importHistoryEnabled").addEventListener("change", () => {
  $("historyStartYearField").classList.toggle("hidden", !$("importHistoryEnabled").checked);
  invalidateImportPreview("历史跟进导入设置已修改，请重新预览后再确认导入。");
});
$("historyStartYear").addEventListener("change", () =>
  invalidateImportPreview("历史记录起始年份已修改，请重新预览后再确认导入。"),
);
$("customerImportDialog").addEventListener("cancel", (event) => {
  if (state.importSubmitting) event.preventDefault();
});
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
  ["ownershipFilter", "ownership"],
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
    if (key === "ownership" && queryParams.get("ownership")) {
      $("queryFilterBadge").classList.add("hidden");
      const cleanUrl = new URL(window.location.href);
      cleanUrl.searchParams.delete("ownership");
      window.history.replaceState({}, "", cleanUrl);
    }
    renderTable();
  });
});
loadData().catch((error) => toast(error.message));
