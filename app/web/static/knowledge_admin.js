const state = {
  token: localStorage.getItem("eduAiToken") || "",
  items: [],
  selectedId: "",
  importPreview: null,
  usageSummary: {},
  effectiveness: null,
  effectivenessPeriod: "30d",
  currentUser: null,
  reviewQueue: null,
  importBatches: [],
  reviewDialogAction: null,
};

const $ = (id) => document.getElementById(id);
const { escapeHtml } = window.AppShared;

const typeLabels = {
  sales: "销售转化",
  subject: "学科知识",
  student_psychology: "学生心理",
  school_info: "学校信息",
  inspiration_case: "启发案例",
};

const objectionLabels = {
  price_high: "价格太高",
  studying_elsewhere: "已在别家",
  distance_far: "距离太远",
  schedule_conflict: "时间不合适",
  need_consideration: "考虑一下",
  child_unwilling: "孩子不愿意",
  effect_uncertain: "效果不确定",
  consultant_not_trusted: "专业信任不足",
  progress_mismatch_need_custom_class: "进度不匹配",
  demand_not_urgent: "需求不紧急",
  just_asking: "仅咨询了解",
  insufficient_information: "信息不足",
  other: "其他（自定义）",
};

const reviewStatusLabels = {
  pending_review: "待审核",
  changes_requested: "需修改",
  approved: "已通过待发布",
  published: "已发布",
  rejected: "已驳回",
  archived: "已归档",
};

const batchStatusLabels = {
  pending_review: "审核中",
  partially_published: "部分已发布",
  published: "已发布",
  reverted: "已撤回",
};

function toast(message) {
  const node = $("toast");
  node.textContent = message;
  node.classList.add("show");
  window.setTimeout(() => node.classList.remove("show"), 2600);
}

function canManageKnowledge(user) {
  return ["consultant_manager", "principal", "admin"].includes(user?.role);
}

function showAccessDenied(title, message) {
  const page = document.querySelector(".knowledge-page");
  page.classList.remove("access-checking");
  page.classList.add("access-blocked");
  $("accessDeniedTitle").textContent = title;
  $("accessDeniedMessage").textContent = message;
  $("accessDenied").classList.remove("hidden");
}

function showKnowledgePage() {
  const page = document.querySelector(".knowledge-page");
  page.classList.remove("access-checking", "access-blocked");
  $("accessDenied").classList.add("hidden");
}

async function api(path, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = { ...(isFormData ? {} : { "Content-Type": "application/json" }), ...(options.headers || {}) };
  if (state.token) headers.Authorization = `Bearer ${state.token}`;
  const response = await fetch(path, { ...options, headers });
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new Error(data?.detail || `请求失败：${response.status}`);
  return data;
}

function shortText(item) {
  return item.talking_points || item.strategy || item.content || item.script || "暂无摘要。";
}

function renderStats() {
  $("totalItems").textContent = state.items.length;
  $("salesItems").textContent = state.items.filter((item) => item.item_type === "sales").length;
  $("subjectItems").textContent = state.items.filter((item) => item.item_type === "subject").length;
  $("psychologyItems").textContent = state.items.filter((item) => item.item_type === "student_psychology").length;
  $("listCount").textContent = `${state.items.length} 条`;
}

function percent(value) {
  return `${Math.round((value || 0) * 100)}%`;
}

function renderEffectiveness() {
  const report = state.effectiveness;
  const summary = $("effectivenessSummary");
  const highValueList = $("highValueKnowledgeList");
  const cleanupList = $("cleanupKnowledgeList");
  if (!report) {
    summary.innerHTML = "";
    highValueList.innerHTML = `<div class="profile-empty">暂无知识效果数据。</div>`;
    cleanupList.innerHTML = `<div class="profile-empty">暂无清理候选。</div>`;
    return;
  }
  summary.innerHTML = `
    <div><span>使用动作</span><strong>${report.total_events}</strong></div>
    <div><span>有结果客户</span><strong>${report.outcome_customer_count}</strong></div>
    <div><span>高价值</span><strong>${report.high_value_item_count}</strong></div>
    <div><span>低效候选</span><strong>${report.low_conversion_item_count}</strong></div>
    <div><span>样本不足</span><strong>${report.insufficient_sample_item_count}</strong></div>
  `;
  const highValue = report.items.filter((item) => item.performance_label === "high_value");
  const cleanup = report.items.filter((item) => item.performance_label === "high_adoption_low_conversion");
  highValueList.innerHTML = highValue.length
    ? highValue.slice(0, 10).map((item) => `
        <article class="effectiveness-item high-value">
          <span>采纳 ${item.adopted_count} · 结果 ${item.outcome_customer_count} · 成交率 ${percent(item.won_rate)}</span>
          <strong>${escapeHtml(item.title)}</strong>
          <button type="button" class="ghost small-btn inspect-effect-item" data-id="${item.knowledge_id}">查看条目</button>
        </article>
      `).join("")
    : `<div class="profile-empty">当前没有达到最低样本量的高价值知识。</div>`;
  cleanupList.innerHTML = cleanup.length
    ? cleanup.slice(0, 10).map((item) => `
        <article class="effectiveness-item cleanup">
          <span>采纳 ${item.adopted_count} · 结果 ${item.outcome_customer_count} · 成交率 ${percent(item.won_rate)}</span>
          <strong>${escapeHtml(item.title)}</strong>
          <div>
            <button type="button" class="ghost small-btn inspect-effect-item" data-id="${item.knowledge_id}">先查看</button>
            ${item.is_active ? `<button type="button" class="small-btn disable-candidate" data-id="${item.knowledge_id}">确认停用</button>` : `<span class="mini-badge off">已停用</span>`}
          </div>
        </article>
      `).join("")
    : `<div class="profile-empty">当前没有达到最低样本量的低效知识，系统不会自动停用条目。</div>`;
  document.querySelectorAll(".inspect-effect-item").forEach((button) => {
    button.addEventListener("click", () => {
      selectItem(button.dataset.id);
      document.querySelector(".knowledge-main").scrollIntoView({ behavior: "smooth", block: "start" });
    });
  });
  document.querySelectorAll(".disable-candidate").forEach((button) => {
    button.addEventListener("click", async () => {
      const item = report.items.find((entry) => entry.knowledge_id === button.dataset.id);
      if (!item) return;
      const confirmed = window.confirm(`确认停用“${item.title}”吗？停用后 AI 将不再推荐，历史使用数据仍会保留。`);
      if (!confirmed) return;
      await toggleItemStatus(item.knowledge_id, false);
      await loadEffectiveness();
    });
  });
}

async function loadEffectiveness(period = state.effectivenessPeriod) {
  state.effectivenessPeriod = period;
  document.querySelectorAll("[data-effect-period]").forEach((button) => {
    button.classList.toggle("active", button.dataset.effectPeriod === period);
  });
  state.effectiveness = await api(`/api/v1/knowledge/effectiveness?period=${period}`);
  renderEffectiveness();
}

function renderImportPreview(data) {
  state.importPreview = data;
  $("importSummary").innerHTML = `
    <div><span>待解析</span><strong>${data.total}</strong></div>
    <div><span>可新增</span><strong>${data.create_count}</strong></div>
    <div><span>会跳过</span><strong>${data.skip_count}</strong></div>
    <div><span>格式错误</span><strong>${data.invalid_count || 0}</strong></div>
    <div><span>需人工确认</span><strong>${data.warning_count || 0}</strong></div>
  `;
  const box = $("importPreviewList");
  if (!data.items.length) {
    box.innerHTML = `<div class="profile-empty">没有解析到可导入条目。</div>`;
    return;
  }
  box.innerHTML = data.items
    .map(
      (item) => `
        <article class="import-preview-item ${item.status}">
          <div>
            <span>${escapeHtml(typeLabels[item.item_type] || item.item_type)} · ${escapeHtml(item.category)} · ${escapeHtml(item.source_file || "未知来源")}</span>
            <strong>${escapeHtml(item.title)}</strong>
            ${item.warnings?.length ? `<ul class="import-warnings">${item.warnings.map((warning) => `<li>${escapeHtml(warning)}</li>`).join("")}</ul>` : ""}
          </div>
          <span class="mini-badge ${["skip", "invalid"].includes(item.status) ? "off" : item.warnings?.length ? "warning" : ""}">${escapeHtml(item.reason)}</span>
        </article>
      `,
    )
    .join("");
}

function selectedReviewIds() {
  return Array.from(document.querySelectorAll(".review-select:checked")).map((input) => input.value);
}

function renderReviewQueue() {
  const report = state.reviewQueue;
  if (!report) return;
  const summary = report.summary;
  $("reviewSummary").innerHTML = `
    <div><span>待审核</span><strong>${summary.pending_review}</strong></div>
    <div><span>需修改</span><strong>${summary.changes_requested}</strong></div>
    <div><span>已通过待发布</span><strong>${summary.approved}</strong></div>
    <div><span>已发布</span><strong>${summary.published}</strong></div>
    <div><span>已驳回</span><strong>${summary.rejected}</strong></div>
  `;
  const box = $("reviewQueue");
  if (!report.items.length) {
    box.innerHTML = `<div class="profile-empty">当前筛选下没有待处理知识。</div>`;
    return;
  }
  box.innerHTML = report.items.map((item) => `
    <article class="review-item ${item.review_status}">
      <label class="review-check"><input class="review-select" type="checkbox" value="${item.knowledge_id}" /><span></span></label>
      <div class="review-item-content">
        <span>${escapeHtml(typeLabels[item.item_type] || item.item_type)} · ${escapeHtml(item.category)} · ${escapeHtml(item.source_file || "未记录来源")}</span>
        <strong>${escapeHtml(item.title)}</strong>
        <p>${escapeHtml(shortText(item))}</p>
        ${item.review_notes ? `<small>审核说明：${escapeHtml(item.review_notes)}</small>` : ""}
      </div>
      <div class="review-item-actions">
        <span class="mini-badge ${item.review_status === "rejected" ? "off" : ""}">${reviewStatusLabels[item.review_status] || item.review_status}</span>
        <button type="button" class="ghost small-btn review-inspect" data-id="${item.knowledge_id}">查看编辑</button>
        ${item.review_status === "approved" ? `<button type="button" class="small-btn review-publish" data-id="${item.knowledge_id}">发布</button>` : ""}
        ${["pending_review", "changes_requested", "rejected"].includes(item.review_status) ? `<button type="button" class="small-btn review-approve" data-id="${item.knowledge_id}">通过</button>` : ""}
        ${item.review_status !== "approved" ? `<button type="button" class="ghost small-btn review-change" data-id="${item.knowledge_id}">需修改</button>` : ""}
        ${item.review_status !== "approved" ? `<button type="button" class="ghost small-btn review-reject" data-id="${item.knowledge_id}">驳回</button>` : ""}
      </div>
    </article>
  `).join("");
  box.querySelectorAll(".review-inspect").forEach((button) => button.addEventListener("click", () => {
    selectItem(button.dataset.id);
    document.querySelector(".knowledge-main").scrollIntoView({ behavior: "smooth", block: "start" });
  }));
  box.querySelectorAll(".review-approve").forEach((button) => button.addEventListener("click", () => decideReview(button.dataset.id, "approve")));
  box.querySelectorAll(".review-publish").forEach((button) => button.addEventListener("click", () => publishKnowledge([button.dataset.id])));
  box.querySelectorAll(".review-change").forEach((button) => button.addEventListener("click", () => openReviewDialog(button.dataset.id, "request_changes")));
  box.querySelectorAll(".review-reject").forEach((button) => button.addEventListener("click", () => openReviewDialog(button.dataset.id, "reject")));
}

function renderImportBatches() {
  const box = $("batchList");
  if (!state.importBatches.length) {
    box.innerHTML = `<div class="profile-empty">暂无导入批次。</div>`;
    return;
  }
  box.innerHTML = state.importBatches.map((batch) => `
    <article class="batch-item">
      <div>
        <span>${new Date(batch.created_at).toLocaleString("zh-CN")} · ${batch.source_type}</span>
        <strong>${escapeHtml(batch.source_name)}</strong>
        <p>解析 ${batch.total_count} 条，进入审核 ${batch.created_count} 条，跳过 ${batch.skipped_count} 条</p>
      </div>
      <div class="batch-actions">
        <span class="mini-badge ${batch.status === "reverted" ? "off" : ""}">${batchStatusLabels[batch.status] || batch.status}</span>
        ${batch.status !== "reverted" ? `<button type="button" class="ghost small-btn batch-review" data-id="${batch.batch_id}">查看本批</button>` : ""}
        ${batch.status !== "reverted" ? `<button type="button" class="small-btn batch-publish" data-id="${batch.batch_id}">发布本批已通过</button>` : ""}
        ${batch.status !== "reverted" ? `<button type="button" class="ghost small-btn batch-revert" data-id="${batch.batch_id}">撤回整批</button>` : ""}
      </div>
    </article>
  `).join("");
  box.querySelectorAll(".batch-review").forEach((button) => button.addEventListener("click", () => loadReviewQueue(button.dataset.id)));
  box.querySelectorAll(".batch-publish").forEach((button) => button.addEventListener("click", () => publishKnowledge([], button.dataset.id)));
  box.querySelectorAll(".batch-revert").forEach((button) => button.addEventListener("click", () => revertBatch(button.dataset.id)));
}

function renderList() {
  const box = $("itemList");
  if (!state.items.length) {
    box.innerHTML = `<div class="profile-empty">暂无知识条目。可以先运行种子导入脚本，或手动新增。</div>`;
    return;
  }
  box.innerHTML = state.items
    .map(
      (item) => `
        <article class="knowledge-item ${item.knowledge_id === state.selectedId ? "active" : ""}" data-id="${item.knowledge_id}">
          <header>
            <strong>${escapeHtml(item.title)}</strong>
            ${item.review_status === "published" ? `<button class="ghost small-btn toggle-status" data-id="${item.knowledge_id}" data-active="${item.is_active}">${item.is_active ? "停用" : "启用"}</button>` : `<span class="mini-badge">${reviewStatusLabels[item.review_status] || item.review_status}</span>`}
          </header>
          <div class="meta-row">
            <span class="mini-badge">${escapeHtml(typeLabels[item.item_type] || item.item_type)}</span>
            <span class="mini-badge">${escapeHtml(item.priority)}</span>
            ${item.category ? `<span class="mini-badge">${escapeHtml(item.category)}</span>` : ""}
            ${item.grade ? `<span class="mini-badge">${escapeHtml(item.grade)}</span>` : ""}
            ${item.subject ? `<span class="mini-badge">${escapeHtml(item.subject)}</span>` : ""}
            ${item.objection ? `<span class="mini-badge">${escapeHtml(item.objection)}</span>` : ""}
            ${item.is_active ? "" : `<span class="mini-badge off">停用</span>`}
            <span class="mini-badge">${reviewStatusLabels[item.review_status] || item.review_status}</span>
            <span class="mini-badge">复制 ${state.usageSummary[item.knowledge_id]?.copied_count || 0}</span>
            <span class="mini-badge">采纳 ${state.usageSummary[item.knowledge_id]?.adopted_count || 0}</span>
          </div>
          <p>${escapeHtml(shortText(item))}</p>
        </article>
      `,
    )
    .join("");
  box.querySelectorAll(".knowledge-item").forEach((card) => {
    card.addEventListener("click", () => selectItem(card.dataset.id));
  });
  box.querySelectorAll(".toggle-status").forEach((button) => {
    button.addEventListener("click", async (event) => {
      event.stopPropagation();
      try {
        await toggleItemStatus(button.dataset.id, button.dataset.active !== "true");
      } catch (error) {
        toast(error.message);
      }
    });
  });
}

function renderGaps(data) {
  const missingSchools = data.school_gaps.filter((item) => !item.has_knowledge);
  const missingObjections = data.objection_gaps.filter((item) => !item.has_knowledge);
  $("schoolGapCount").textContent = `${missingSchools.length} 个待补`;
  $("objectionGapCount").textContent = `${missingObjections.length} 个待补`;

  const schoolBox = $("schoolGapList");
  if (!data.school_gaps.length) {
    schoolBox.innerHTML = `<div class="profile-empty">客户表里暂时没有学校信息。</div>`;
  } else {
    schoolBox.innerHTML = data.school_gaps
      .map(
        (item) => `
          <article class="gap-item ${item.has_knowledge ? "" : "missing"}">
            <div>
              <span>${item.customer_count} 个客户 · ${item.has_knowledge ? "已有资料" : "待补资料"}</span>
              <strong>${escapeHtml(item.school_name)}</strong>
            </div>
            <button class="ghost small-btn school-template" data-school="${escapeHtml(item.school_name)}">建模板</button>
          </article>
        `,
      )
      .join("");
    schoolBox.querySelectorAll(".school-template").forEach((button) => {
      button.addEventListener("click", () => fillSchoolTemplate(button.dataset.school));
    });
  }

  const objectionBox = $("objectionGapList");
  if (!data.objection_gaps.length) {
    objectionBox.innerHTML = `<div class="profile-empty">当前抗拒点话术覆盖较完整。</div>`;
    return;
  }
  objectionBox.innerHTML = data.objection_gaps
    .slice(0, 12)
    .map(
      (item) => `
        <article class="gap-item ${item.has_knowledge ? "" : "missing"}">
          <div>
            <span>${item.followup_count} 次跟进 · ${item.has_knowledge ? "已有话术" : "待补话术"}</span>
            <strong>${escapeHtml(objectionLabels[item.objection] || item.objection)}</strong>
          </div>
          ${
            item.has_knowledge
              ? `<span class="mini-badge">已覆盖</span>`
              : `<button class="ghost small-btn objection-template" data-objection="${escapeHtml(item.objection)}">建模板</button>`
          }
        </article>
      `,
    )
    .join("");
  objectionBox.querySelectorAll(".objection-template").forEach((button) => {
    button.addEventListener("click", () => fillObjectionTemplate(button.dataset.objection));
  });
}

function fieldMap() {
  return {
    title: "title",
    itemType: "item_type",
    category: "category",
    priority: "priority",
    stage: "stage",
    scenario: "scenario",
    objection: "objection",
    grade: "grade",
    subject: "subject",
    schoolName: "school_name",
    topic: "topic",
    sourceFile: "source_file",
    parentExpression: "parent_expression",
    realReason: "real_reason",
    wrongWay: "wrong_way",
    strategy: "strategy",
    script: "script",
    content: "content",
    talkingPoints: "talking_points",
    diagnosticQuestions: "diagnostic_questions",
    nextAction: "next_action",
    confidenceFeedback: "confidence_feedback",
  };
}

function resetEditor() {
  state.selectedId = "";
  Object.keys(fieldMap()).forEach((id) => {
    $(id).value = "";
  });
  $("itemType").value = "sales";
  $("category").value = "抗拒点处理";
  $("priority").value = "P0";
  $("isActive").checked = true;
  $("tags").value = "";
  $("editorTitle").textContent = "新增条目";
  $("editMode").textContent = "新建 · 保存后待审核";
  $("cancelSelectBtn").classList.add("hidden");
  $("deleteBtn").classList.add("hidden");
  renderList();
}

function fillSchoolTemplate(schoolName) {
  resetEditor();
  $("itemType").value = "school_info";
  $("title").value = `${schoolName} 学校信息`;
  $("category").value = "学校信息";
  $("schoolName").value = schoolName;
  $("priority").value = "P1";
  $("sourceFile").value = "后台手动补充";
  $("topic").value = "学校进度、考试特点与家长关注点";
  $("content").value = "待补充：学校所在区域、年级范围、公开资料来源、教学进度、考试特点、作业压力和家长常见关注点。";
  $("talkingPoints").value = "待补充：咨询师可引用的谨慎表达，必须基于公开资料或真实业务反馈。";
  $("diagnosticQuestions").value = "家长反馈学校作业量如何？最近考试范围是什么？孩子在哪类题型或学习节奏上最不适应？";
  $("tags").value = `学校信息，${schoolName}`;
  $("editorTitle").textContent = `${schoolName} 学校信息`;
  toast(`已生成 ${schoolName} 的学校信息模板。`);
}

function fillObjectionTemplate(objection) {
  const label = objectionLabels[objection] || objection;
  resetEditor();
  $("itemType").value = "sales";
  $("title").value = `${label}处理话术`;
  $("category").value = "抗拒点处理";
  $("objection").value = objection;
  $("priority").value = "P1";
  $("sourceFile").value = "后台缺口看板手动补充";
  $("scenario").value = "电话跟进/微信沟通/面谈";
  $("stage").value = "contacted_wait_invite";
  $("parentExpression").value = `待补充：家长关于“${label}”的常见原话。`;
  $("realReason").value = "待补充：这类表达背后可能的真实顾虑。";
  $("wrongWay").value = "待补充：咨询师容易踩坑的回应方式。";
  $("strategy").value = "待补充：推荐处理策略，先诊断真实原因，再推进低压力下一步。";
  $("script").value = "待补充：咨询师可直接参考的话术。";
  $("nextAction").value = "待补充：建议推进到测评、到访、试听、二次沟通或补充资料。";
  $("confidenceFeedback").value = "待补充：给咨询师的信心反馈。";
  $("tags").value = `抗拒点处理，${label}`;
  $("editorTitle").textContent = `${label}处理话术`;
  toast(`已生成“${label}”的话术模板。`);
}

function selectItem(id) {
  const item = state.items.find((entry) => entry.knowledge_id === id);
  if (!item) return;
  state.selectedId = id;
  Object.entries(fieldMap()).forEach(([fieldId, key]) => {
    $(fieldId).value = item[key] || "";
  });
  $("tags").value = (item.tags || []).join("，");
  $("isActive").checked = item.is_active;
  $("editorTitle").textContent = item.title;
  $("editMode").textContent = reviewStatusLabels[item.review_status] || "编辑";
  $("cancelSelectBtn").classList.remove("hidden");
  $("deleteBtn").classList.remove("hidden");
  renderList();
}

function tagList(value) {
  return value
    .split(/[，,]/)
    .map((item) => item.trim())
    .filter(Boolean);
}

function payloadFromEditor() {
  const payload = {};
  Object.entries(fieldMap()).forEach(([fieldId, key]) => {
    const value = $(fieldId).value.trim();
    payload[key] = value || null;
  });
  payload.title = payload.title || "未命名知识条目";
  payload.category = payload.category || "未分类";
  payload.item_type = $("itemType").value;
  payload.priority = $("priority").value || "P1";
  payload.tags = tagList($("tags").value);
  payload.is_active = $("isActive").checked;
  return payload;
}

function queryString() {
  const params = new URLSearchParams();
  params.set("limit", "300");
  const filters = [
    ["keyword", $("keyword").value.trim()],
    ["item_type", $("typeFilter").value],
    ["is_active", $("statusFilter").value],
    ["review_status", $("knowledgeReviewFilter").value],
    ["objection", $("objectionFilter").value],
    ["grade", $("gradeFilter").value.trim()],
    ["subject", $("subjectFilter").value.trim()],
  ];
  filters.forEach(([key, value]) => {
    if (value) params.set(key, value);
  });
  return params.toString();
}

async function toggleItemStatus(id, isActive) {
  const updated = await api(`/api/v1/knowledge/${id}`, {
    method: "PATCH",
    body: JSON.stringify({ is_active: isActive }),
  });
  toast(updated.is_active ? "知识条目已启用，可供 AI 引用。" : "知识条目已停用，AI 将不再引用。 ");
  await loadItems();
  if (state.selectedId === id) selectItem(id);
}

async function loadReviewQueue(batchId = "") {
  const params = new URLSearchParams({ limit: "300" });
  const status = $("reviewStatusFilter").value;
  if (status) params.set("review_status", status);
  if (batchId) params.set("batch_id", batchId);
  state.reviewQueue = await api(`/api/v1/knowledge/review/queue?${params}`);
  renderReviewQueue();
  if (batchId) $("knowledgeReviewPanel").scrollIntoView({ behavior: "smooth", block: "start" });
}

async function loadImportBatches() {
  state.importBatches = await api("/api/v1/knowledge/import/batches?limit=100");
  renderImportBatches();
}

async function decideReview(id, decision, notes = null) {
  await api(`/api/v1/knowledge/review/${id}/decision`, {
    method: "POST",
    body: JSON.stringify({ decision, notes }),
  });
  toast(decision === "approve" ? "审核已通过，等待发布。" : "审核决定已保存。");
  await Promise.all([loadReviewQueue(), loadItems(), loadImportBatches()]);
}

function openReviewDialog(id, decision) {
  const item = state.reviewQueue?.items.find((entry) => entry.knowledge_id === id);
  state.reviewDialogAction = { ids: [id], decision };
  $("reviewDialogTitle").textContent = decision === "reject" ? "驳回知识" : "要求修改";
  $("reviewDialogHint").textContent = item ? item.title : "请填写审核说明。";
  $("reviewNotes").value = "";
  $("reviewDialog").showModal();
  $("reviewNotes").focus();
}

function closeReviewDialog() {
  $("reviewDialog").close();
  state.reviewDialogAction = null;
}

async function submitReviewDialog(event) {
  event.preventDefault();
  const action = state.reviewDialogAction;
  const notes = $("reviewNotes").value.trim();
  if (!action || !notes) {
    toast("请填写需要修改或驳回的具体原因。");
    return;
  }
  for (const id of action.ids) {
    await decideReview(id, action.decision, notes);
  }
  closeReviewDialog();
}

async function approveSelected() {
  const ids = selectedReviewIds();
  if (!ids.length) throw new Error("请先选择需要通过的知识条目。");
  for (const id of ids) await decideReview(id, "approve");
}

async function publishKnowledge(ids, batchId = null) {
  if (!ids.length && !batchId) throw new Error("请先选择已通过的知识条目。");
  const data = await api("/api/v1/knowledge/review/publish", {
    method: "POST",
    body: JSON.stringify({ knowledge_ids: ids, batch_id: batchId }),
  });
  toast(`发布完成：发布 ${data.published} 条，跳过 ${data.skipped} 条未通过内容。`);
  await Promise.all([loadReviewQueue(), loadItems(), loadImportBatches()]);
}

async function publishSelected() {
  await publishKnowledge(selectedReviewIds());
}

async function revertBatch(batchId) {
  const batch = state.importBatches.find((item) => item.batch_id === batchId);
  if (!batch) return;
  const confirmed = window.confirm(`确认撤回“${batch.source_name}”整批资料吗？本批知识将停止被 AI 使用，但历史使用记录会保留。`);
  if (!confirmed) return;
  const data = await api(`/api/v1/knowledge/import/batches/${batchId}/revert`, { method: "POST" });
  toast(`整批已撤回，共归档 ${data.archived} 条知识。`);
  await Promise.all([loadReviewQueue(), loadItems(), loadImportBatches()]);
}

async function loadItems() {
  if (!state.token) {
    toast("请先从工作台登录演示账号。");
    return;
  }
  const [items, usage] = await Promise.all([
    api(`/api/v1/knowledge?${queryString()}`),
    api("/api/v1/knowledge/usage-summary"),
  ]);
  state.items = items;
  state.usageSummary = Object.fromEntries(usage.items.map((item) => [item.knowledge_id, item]));
  if (state.selectedId && !state.items.some((item) => item.knowledge_id === state.selectedId)) {
    state.selectedId = "";
  }
  renderStats();
  renderList();
}

async function saveItem() {
  if (!state.token) {
    throw new Error("请先登录。");
  }
  const payload = payloadFromEditor();
  if (state.selectedId) {
    const updated = await api(`/api/v1/knowledge/${state.selectedId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    });
    toast("知识条目已更新并进入待审核，发布前 AI 不会引用。");
    state.selectedId = updated.knowledge_id;
  } else {
    const created = await api("/api/v1/knowledge", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    toast("知识条目已新增到待审核区。");
    state.selectedId = created.knowledge_id;
  }
  await loadItems();
  if (state.selectedId) selectItem(state.selectedId);
  await loadReviewQueue();
}

async function deleteItem() {
  if (!state.selectedId) return;
  await api(`/api/v1/knowledge/${state.selectedId}`, { method: "DELETE" });
  toast("知识条目已停用并删除。");
  resetEditor();
  await loadItems();
}

async function previewImport() {
  if (!state.token) {
    throw new Error("请先登录。");
  }
  const file = $("importFile").files[0];
  let data;
  if (file) {
    const formData = new FormData();
    formData.append("file", file);
    data = await api("/api/v1/knowledge/import/file-preview", { method: "POST", body: formData });
  } else {
    data = await api("/api/v1/knowledge/import/seed-preview");
  }
  renderImportPreview(data);
  toast(`预览完成：可新增 ${data.create_count} 条，跳过 ${data.skip_count} 条，需人工确认 ${data.warning_count || 0} 条。`);
}

async function downloadImportTemplate(format) {
  const headers = state.token ? { Authorization: `Bearer ${state.token}` } : {};
  const response = await fetch(`/api/v1/knowledge/import/template?format=${format}`, { headers });
  if (!response.ok) {
    const data = await response.json().catch(() => null);
    throw new Error(data?.detail || "模板下载失败。");
  }
  const disposition = response.headers.get("Content-Disposition") || "";
  const fileName = disposition.match(/filename="([^"]+)"/)?.[1] || `knowledge_import_template.${format}`;
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(url);
  toast(`${format.toUpperCase()} 导入模板已生成。`);
}

async function applyImport() {
  if (!state.token) {
    throw new Error("请先登录。");
  }
  if (!state.importPreview) {
    await previewImport();
  }
  const createCount = state.importPreview?.create_count || 0;
  if (!createCount) {
    toast("当前没有新的种子条目需要导入。");
    return;
  }
  const warningCount = state.importPreview?.warning_count || 0;
  const warningText = warningCount ? `其中 ${warningCount} 条有相似或合规提示，导入后请重点审核。` : "";
  const confirmed = window.confirm(`确认将 ${createCount} 条新增知识导入待审核区吗？${warningText}审核发布前 AI 不会使用。`);
  if (!confirmed) return;
  const file = $("importFile").files[0];
  let data;
  if (file) {
    const formData = new FormData();
    formData.append("file", file);
    data = await api("/api/v1/knowledge/import/file-apply", { method: "POST", body: formData });
  } else {
    data = await api("/api/v1/knowledge/import/seed-apply", { method: "POST" });
  }
  toast(`导入完成：${data.created} 条进入待审核，跳过 ${data.skipped} 条。`);
  await previewImport();
  await Promise.all([loadItems(), loadReviewQueue(), loadImportBatches()]);
}

async function loadGaps() {
  if (!state.token) {
    throw new Error("请先登录。");
  }
  const data = await api("/api/v1/knowledge/gaps");
  renderGaps(data);
  toast("知识缺口已刷新。");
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

bind("refreshBtn", loadItems);
bind("newBtn", resetEditor);
bind("blankBtn", resetEditor);
bind("cancelSelectBtn", resetEditor);
bind("applyFilterBtn", loadItems);
bind("saveBtn", saveItem);
bind("deleteBtn", deleteItem);
bind("previewImportBtn", previewImport);
bind("applyImportBtn", applyImport);
bind("refreshGapsBtn", loadGaps);
bind("refreshReviewBtn", loadReviewQueue);
bind("approveSelectedBtn", approveSelected);
bind("publishSelectedBtn", publishSelected);
bind("refreshBatchesBtn", loadImportBatches);

document.querySelectorAll(".template-download").forEach((button) => {
  button.addEventListener("click", () => downloadImportTemplate(button.dataset.format).catch((error) => toast(error.message)));
});

$("importFile").addEventListener("change", () => {
  state.importPreview = null;
  const file = $("importFile").files[0];
  if (file) toast(`已选择 ${file.name}，请先预览再导入。`);
});

$("reviewStatusFilter").addEventListener("change", () => loadReviewQueue().catch((error) => toast(error.message)));
$("knowledgeReviewFilter").addEventListener("change", () => loadItems().catch((error) => toast(error.message)));
$("closeReviewDialogBtn").addEventListener("click", closeReviewDialog);
$("cancelReviewBtn").addEventListener("click", closeReviewDialog);
$("reviewForm").addEventListener("submit", submitReviewDialog);

["keyword", "gradeFilter", "subjectFilter"].forEach((id) => {
  $(id).addEventListener("keydown", (event) => {
    if (event.key === "Enter") loadItems().catch((error) => toast(error.message));
  });
});

resetEditor();

async function initializePage() {
  if (!state.token) {
    showAccessDenied("请先登录", "请返回工作台登录后再进入知识库维护页面。");
    return;
  }
  state.currentUser = await api("/api/v1/users/me");
  if (!canManageKnowledge(state.currentUser)) {
    showAccessDenied(
      "当前账号没有知识库维护权限",
      "咨询师仍可在跟进工作台查看和采纳知识建议；新增、编辑、导入和停用知识由主管、校长或管理员处理。",
    );
    return;
  }
  showKnowledgePage();
  await Promise.all([loadItems(), loadEffectiveness(), loadReviewQueue(), loadImportBatches()]);
  if (new URLSearchParams(window.location.search).get("effect") === "cleanup") {
    $("knowledgeEffectivenessPanel").scrollIntoView({ block: "start" });
  }
}

document.querySelectorAll("[data-effect-period]").forEach((button) => {
  button.addEventListener("click", () => loadEffectiveness(button.dataset.effectPeriod).catch((error) => toast(error.message)));
});

initializePage().catch((error) => showAccessDenied("无法确认访问权限", error.message));
