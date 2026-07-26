const roleLabels = { consultant: "咨询师", consultant_manager: "主管", principal: "校长", admin: "管理员" };
let preview = null;

function setMessage(id, message, isError = false) {
  const node = document.getElementById(id);
  node.textContent = message || "";
  node.classList.toggle("error", Boolean(isError));
}

async function postJson(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || `请求失败（${response.status}）`);
  return body;
}

function inviteToken() {
  return document.getElementById("inviteToken").value.trim();
}

function renderPreview(data) {
  preview = data;
  document.getElementById("workspaceName").textContent = data.workspace_name || "-";
  document.getElementById("maskedMobile").textContent = data.masked_mobile || "-";
  document.getElementById("inviteRoleLabel").textContent = roleLabels[data.role] || data.role || "-";
  document.getElementById("inviteExpiresAt").textContent = data.expires_at ? new Date(data.expires_at).toLocaleString("zh-CN") : "-";
  document.getElementById("accountHint").textContent = data.existing_account
    ? "这个手机号已有账号。请填写原账号登录密码，系统会把该账号加入这个团队空间。"
    : "这个手机号还没有账号。请填写姓名和初始密码，系统会创建账号并加入团队空间。";
  document.getElementById("nameField").classList.toggle("hidden", data.existing_account);
  document.getElementById("inviteName").required = !data.existing_account;
  document.getElementById("previewPanel").classList.remove("hidden");
}

async function previewInvitation(event) {
  event.preventDefault();
  const button = document.getElementById("previewBtn");
  button.disabled = true;
  setMessage("previewStatus", "正在读取邀请...");
  setMessage("acceptStatus", "");
  try {
    const data = await postJson("/api/v1/auth/invitation-preview", { invite_token: inviteToken() });
    renderPreview(data);
    setMessage("previewStatus", "邀请信息已读取，请核对后继续。");
  } catch (error) {
    preview = null;
    document.getElementById("previewPanel").classList.add("hidden");
    setMessage("previewStatus", error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function acceptInvitation(event) {
  event.preventDefault();
  if (!preview) {
    setMessage("acceptStatus", "请先预览并确认邀请信息。", true);
    return;
  }
  const button = document.getElementById("acceptBtn");
  button.disabled = true;
  setMessage("acceptStatus", "正在加入团队空间...");
  const payload = {
    invite_token: inviteToken(),
    password: document.getElementById("invitePassword").value,
  };
  if (!preview.existing_account) payload.name = document.getElementById("inviteName").value;
  try {
    const data = await postJson("/api/v1/auth/accept-invitation", payload);
    localStorage.setItem("eduAiToken", data.access_token);
    localStorage.setItem("eduAiUser", JSON.stringify(data.user));
    setMessage("acceptStatus", `已加入 ${data.user.workspace_name}，正在进入工作台...`);
    window.location.href = "/demo";
  } catch (error) {
    setMessage("acceptStatus", error.message, true);
  } finally {
    button.disabled = false;
  }
}

function initialize() {
  const params = new URLSearchParams(window.location.search);
  const tokenParam = params.get("token") || "";
  if (tokenParam) document.getElementById("inviteToken").value = tokenParam;
  document.getElementById("previewForm").addEventListener("submit", previewInvitation);
  document.getElementById("acceptForm").addEventListener("submit", acceptInvitation);
  document.getElementById("showInvitePassword").addEventListener("change", (event) => {
    document.getElementById("invitePassword").type = event.target.checked ? "text" : "password";
  });
  if (tokenParam) document.getElementById("previewForm").requestSubmit();
}

initialize();
