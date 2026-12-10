"use strict";

const $ = (selector, root = document) => root.querySelector(selector);
const state = {
  token: sessionStorage.getItem("otter-token") || "",
  user: null, groups: [], group: null, channel: null, assignment: null,
  viewVersion: 0, detailVersion: 0, dialogSubject: null, registering: false,
  expandedGroups: new Set(), collapsedSubjects: new Set(),
  reorderingGroups: false, groupOrderBusy: false, draggedGroupId: null,
};
const authView = $("#auth-view");
const workspace = $("#workspace");
const mainContent = $("#main-content");
const detailPanel = $("#detail-panel");
const detailIntro = detailPanel.firstElementChild.cloneNode(true);

function node(tag, className, text) {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text !== undefined) element.textContent = text;
  return element;
}

function notice(message, error = false) {
  const target = $("#notice");
  target.textContent = message;
  target.classList.toggle("error", error);
  target.hidden = !message;
}

function empty(target, title, description, symbol = "#") {
  const container = node("div", "empty-state");
  container.append(node("span", "empty-icon", symbol), node("h3", "", title), node("p", "", description));
  target.replaceChildren(container);
}

function displayDate(value) {
  if (!value) return "日時未設定";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "日時不明";
  return new Intl.DateTimeFormat("ja-JP", {
    timeZone: "Asia/Tokyo", month: "numeric", day: "numeric",
    hour: "2-digit", minute: "2-digit",
  }).format(date);
}

function deadlineDate(value) {
  if (!value) return null;
  return new Date(/[Zz]|[+-]\d\d:\d\d$/.test(value) ? value : value + "+09:00");
}

function deadlineText(assignment) {
  return assignment.deadline
    ? displayDate(deadlineDate(assignment.deadline)) + " 締切（日本時間）"
    : "締切なし";
}

function isOverdue(assignment) {
  return Boolean(assignment.deadline && deadlineDate(assignment.deadline).getTime() < Date.now());
}

function signOut(message = "") {
  window.supportterMobile?.reset();
  window.supportterLearningProgress?.stop();
  window.supportterLearningFeedback?.stop();
  window.supportterLivePosts?.stop();
  window.supportterSearch?.stop();
  window.supportterNotifications?.stop();
  window.supportterMyAssignments?.stop();
  window.supportterPostFiles?.stop();
  window.supportterImages?.clear();
  setAuthMode(false);
  state.token = "";
  state.user = null;
  state.groups = [];
  state.expandedGroups.clear();
  state.collapsedSubjects.clear();
  state.reorderingGroups = false;
  state.groupOrderBusy = false;
  state.draggedGroupId = null;
  state.group = null;
  state.channel = null;
  state.assignment = null;
  state.viewVersion += 1;
  state.detailVersion += 1;
  sessionStorage.removeItem("otter-token");
  document.querySelectorAll("dialog[open]").forEach(dialog => dialog.close());
  workspace.hidden = true;
  workspace.classList.remove("detail-open");
  authView.hidden = false;
  $("#auth-form").reset();
  $("#auth-error").textContent = message;
}

function apiUrl(path) {
  const config = window.supportterConfig;
  if (config?.siteMode === "static" && !config.apiBaseUrl && config.apiProxy !== "php") throw new Error("公開用APIの接続先が未設定です。管理者がsite-config.jsを設定してください。");
  if (config?.apiProxy === "php") {
    const proxy = new URL("api.php", document.baseURI); proxy.searchParams.set("path", path); return proxy.href;
  }
  return (config?.apiBaseUrl || "").replace(/\/$/, "") + path;
}

function publicUiUrl() {
  return window.supportterConfig?.siteMode === "static" ? new URL("./", document.baseURI) : new URL("/ui", window.location.origin);
}

async function api(path, options = {}, authenticated = true) {
  const token = state.token;
  const headers = new Headers(options.headers);
  if (authenticated && token) headers.set("Authorization", "Bearer " + token);
  let body = options.body;
  if (body && !(body instanceof FormData)) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(body);
  }
  let response;
  try {
    if (window.supportterConfig?.apiProxy === "php") {
      const outgoing = new Request(apiUrl(path), { ...options, body, headers });
      const forwarding = new Headers(outgoing.headers);
      if (forwarding.has("Authorization")) { forwarding.set("X-Supportter-Authorization", forwarding.get("Authorization")); forwarding.delete("Authorization"); }
      if (body instanceof FormData) {
        forwarding.set("X-Supportter-Content-Type", forwarding.get("Content-Type"));
        forwarding.set("Content-Type", "application/octet-stream");
      }
      response = await fetch(new Request(outgoing, {headers: forwarding}));
    } else response = await fetch(apiUrl(path), { ...options, body, headers });
  } catch {
    throw new Error("通信に失敗しました。更新して結果を確認してください。");
  }
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && authenticated && token === state.token) {
      signOut("セッションが切れました。もう一度ログインしてください。");
    }
    const detail = Array.isArray(data.detail)
      ? data.detail.map(item => item.msg).join("\n")
      : data.detail;
    const failure = new Error(detail || "処理に失敗しました（" + response.status + "）。");
    failure.status = response.status;
    throw failure;
  }
  return data;
}

async function submitForm(form, action, errorTarget) {
  if (form.dataset.busy) return;
  form.dataset.busy = "true";
  const controls = Array.from(form.querySelectorAll("button, input, textarea, select"));
  const disabled = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  if (errorTarget) errorTarget.textContent = "";
  try {
    await action();
  } catch (error) {
    if (errorTarget) errorTarget.textContent = error.message;
    else notice(error.message, true);
  } finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    delete form.dataset.busy;
  }
}

function isPostChannel(channel) {
  return ["chat", "announcement", "group"].includes(channel?.channel_type);
}

function canPostToChannel(channel) {
  return isPostChannel(channel) && (channel.channel_type !== "announcement" || state.user?.user_type === "teacher");
}

window.supportterGroupChannelAccessLost = channelId => {
  if (state.channel?.id !== channelId || state.channel.channel_type !== "group") return;
  ++state.viewVersion; state.channel = null;
  window.supportterPostFiles?.resetComposer(null); window.supportterImages?.clear(); clearDetail();
  $("#post-form").hidden = true; $("#search-this-channel").hidden = true;
  document.querySelector('[data-channel-id="' + channelId + '"]')?.closest(".channel-row")?.remove();
  $("#channel-name").textContent = "利用できないチャネル";
  empty(mainContent, "このグループチャネルは現在利用できません。", "所属や参加メンバーが変更されています。一覧から別のチャネルを選んでください。");
};

function channelSymbol(channel) {
  return channel.channel_type === "assignment" ? "▤" : channel.channel_type === "announcement" ? "📢" : channel.channel_type === "group" ? "👥" : "#";
}

function channelTypeLabel(channel) {
  return {chat: "チャット", assignment: "課題", announcement: "連絡", group: "グループ"}[channel.channel_type] || "未設定";
}

function clearDetail() {
  $("#channel-readonly-note").hidden = true;
  $("#channel-group-note").hidden = true;
  state.assignment = null;
  state.detailVersion += 1;
  workspace.classList.remove("detail-open");
  detailPanel.replaceChildren(detailIntro.cloneNode(true));
  mainContent.querySelectorAll(".assignment-row.active").forEach(row => row.classList.remove("active"));
}

function renderAccount() {
  window.supportterMobile?.account(state.user);
  $("#open-learning-progress").hidden = state.user.user_type !== "student";
  $("#open-learning-feedback").hidden = state.user.user_type !== "student";
  $("#open-my-assignments").hidden = state.user.user_type !== "student";
  const labels = { teacher: "教員", student: "生徒", other: "その他" };
  const role = ["teacher", "student"].includes(state.user.user_type) ? state.user.user_type : "other";
  const label = labels[role];
  $("#account-name").textContent = state.user.username;
  $("#account-role").textContent = label;
  $("#role-label").textContent = label + "アカウント";
  $("#account-avatar").dataset.role = role;
  document.querySelectorAll("[data-role-icon]").forEach(icon => {
    icon.toggleAttribute("hidden", icon.dataset.roleIcon !== role);
  });
  $("#account-settings").setAttribute("aria-label", state.user.username + "（" + label + "）のユーザー設定を開く");
  $("#account-settings").title = "ユーザー設定";
  $("#settings-email").textContent = state.user.email;
  $("#settings-role").textContent = label;
  $("#email-change-pending").hidden = !state.user.pending_email;
  if (state.user.pending_email) {
    const expired = new Date(state.user.email_change_expires_at).getTime() <= Date.now();
    $("#pending-email-description").textContent = state.user.pending_email
      + (expired ? " の確認期限が切れています。確認メールを再送してください。"
        : " への変更を確認待ちです。有効期限 " + displayDate(state.user.email_change_expires_at));
  }
}

function showSettingsTab(name) {
  document.querySelectorAll("[data-settings-tab]").forEach(button => {
    const active = button.dataset.settingsTab === name;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    $("#settings-panel-" + button.dataset.settingsTab).hidden = !active;
  });
}

function clearSettingsPasswords() {
  const dialog = $("#user-settings-dialog");
  dialog.querySelectorAll("[data-password]").forEach(input => {
    input.value = "";
    input.type = "password";
  });
  dialog.querySelectorAll(".settings-password-toggle").forEach(input => { input.checked = false; });
}

async function submitSettingsForm(form, action) {
  const dialog = $("#user-settings-dialog");
  if (dialog.dataset.busy) return;
  dialog.dataset.busy = "true";
  const controls = Array.from(dialog.querySelectorAll("button, input")).filter(control => !form.contains(control));
  const disabled = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  try {
    await submitForm(form, action, $(".form-error", form));
  } finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    delete dialog.dataset.busy;
  }
}

document.querySelectorAll("[data-settings-tab]").forEach((button, index, buttons) => {
  button.addEventListener("click", () => showSettingsTab(button.dataset.settingsTab));
  button.addEventListener("keydown", event => {
    const directions = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };
    if (!directions[event.key]) return;
    event.preventDefault();
    const next = buttons[(index + directions[event.key] + buttons.length) % buttons.length];
    showSettingsTab(next.dataset.settingsTab);
    next.focus();
  });
});

document.querySelectorAll(".settings-password-toggle").forEach(toggle => {
  toggle.addEventListener("change", () => {
    toggle.closest("form").querySelectorAll("[data-password]").forEach(input => {
      input.type = toggle.checked ? "text" : "password";
    });
  });
});

$("#user-settings-dialog").addEventListener("close", clearSettingsPasswords);

$("#account-settings").addEventListener("click", () => {
  if (!state.user) return;
  const dialog = $("#user-settings-dialog");
  $("#user-settings-form").elements.username.value = state.user.username;
  $("#email-settings-form").elements.email.value = state.user.pending_email || "";
  dialog.querySelectorAll(".form-error, .settings-success").forEach(target => { target.textContent = ""; });
  clearSettingsPasswords();
  renderAccount();
  showSettingsTab("profile");
  dialog.showModal();
  $("#user-settings-form").elements.username.focus();
});

$("#user-settings-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const username = form.elements.username.value.trim();
  const token = state.token;
  if (!username) {
    $(".form-error", form).textContent = "ユーザー名を入力してください。";
    return;
  }
  $("#settings-status").textContent = "";
  submitSettingsForm(form, async () => {
    const user = await api("/auth/me", { method: "PATCH", body: { username } });
    if (state.token !== token) return;
    state.user = user;
    renderAccount();
    form.elements.username.value = user.username;
    $("#settings-status").textContent = "保存しました。";
  });
});

$("#email-settings-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const body = { email: form.elements.email.value.trim(), current_password: form.elements.current_password.value };
  const token = state.token;
  $("#email-settings-status").textContent = "";
  submitSettingsForm(form, async () => {
    const result = await api("/auth/me/email-change", { method: "POST", body });
    if (state.token !== token) return;
    state.user = result.user;
    renderAccount();
    clearSettingsPasswords();
    $("#email-settings-status").textContent = result.message;
  });
});

$("#cancel-email-change").addEventListener("click", () => {
  const form = $("#email-settings-form");
  const token = state.token;
  $("#email-settings-status").textContent = "";
  submitSettingsForm(form, async () => {
    const user = await api("/auth/me/email-change", { method: "DELETE" });
    if (state.token !== token) return;
    state.user = user;
    form.reset();
    clearSettingsPasswords();
    renderAccount();
    $("#email-settings-status").textContent = "変更申請を取り消しました。";
  });
});

$("#password-settings-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const body = {
    current_password: form.elements.current_password.value,
    new_password: form.elements.new_password.value,
    confirm_password: form.elements.confirm_password.value,
  };
  const error = $(".form-error", form);
  if (body.new_password !== body.confirm_password) {
    error.textContent = "新しいパスワードと確認用パスワードが一致しません。";
    return;
  }
  if (body.new_password.length < 15 || new TextEncoder().encode(body.new_password).length > 72) {
    error.textContent = "新しいパスワードは15文字以上、72バイト以内にしてください。";
    return;
  }
  const token = state.token;
  $("#password-settings-status").textContent = "";
  submitSettingsForm(form, async () => {
    const result = await api("/auth/me/password", { method: "PATCH", body });
    if (state.token !== token) return;
    state.token = result.access_token;
    sessionStorage.setItem("otter-token", state.token);
    state.user = result.user;
    renderAccount();
    form.reset();
    clearSettingsPasswords();
    $("#password-settings-status").textContent = "パスワードを変更しました。ほかのタブや端末は再ログインが必要です。";
  });
});

async function enterWorkspace() {
  const token = state.token;
  const user = await api("/auth/me");
  if (token !== state.token) return;
  state.user = user;
  renderAccount();
  window.supportterNotifications?.start();
  authView.hidden = true;
  workspace.hidden = false;
  $("#auth-form").reset();
  await loadGroups();
  if (token === state.token && sessionStorage.getItem("supportter-invite")) {
    openJoinGroup(sessionStorage.getItem("supportter-invite"));
    $("#preview-invitation-form").requestSubmit();
  }
}

function setAuthMode(registering) {
  state.registering = registering;
  $("#username-label").hidden = !state.registering;
  $("#username").required = state.registering;
  $("#user-type-label").hidden = !state.registering;
  $("#user-type").disabled = !state.registering;
  $("#user-type").required = state.registering;
  if (!state.registering) $("#user-type").value = "student";
  $("#auth-title").textContent = state.registering ? "アカウント登録" : "ログイン";
  $("#auth-description").textContent = state.registering ? "教員または生徒を選んでアカウントを登録してください。" : "登録したアカウントでログインしてください。";
  $("#auth-submit").textContent = state.registering ? "登録してログイン" : "ログイン";
  $("#auth-toggle").textContent = state.registering ? "ログインに戻る" : "アカウントを作成";
  $("#auth-error").textContent = "";
  $("#auth-form").elements.password.autocomplete = state.registering ? "new-password" : "current-password";
}

$("#auth-toggle").addEventListener("click", () => setAuthMode(!state.registering));

$("#auth-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  const credentials = { email: data.get("email"), password: data.get("password") };
  submitForm(form, async () => {
    if (state.registering) {
      await api("/auth/register", {
        method: "POST", body: { ...credentials, username: data.get("username"), user_type: data.get("user_type") },
      }, false);
    }
    const result = await api("/auth/login", { method: "POST", body: credentials }, false);
    state.token = result.access_token;
    sessionStorage.setItem("otter-token", state.token);
    try {
      await enterWorkspace();
    } catch (error) {
      if (!state.user) signOut(error.message);
      else notice(error.message, true);
    }
  }, $("#auth-error"));
});

$("#logout").addEventListener("click", () => signOut());

async function loadGroups(preferredGroupId = null, preferredChannelId = null) {
  window.supportterLearningProgress?.leave();
  window.supportterLearningFeedback?.leave();
  window.supportterLivePosts?.stop();
  window.supportterSearch?.setGroup(null);
  $("#search-this-channel").hidden = true;
  window.supportterMyAssignments?.leave();
  window.supportterPostFiles?.resetComposer(null);
  window.supportterImages?.clear();
  const version = ++state.viewVersion;
  state.group = null;
  state.channel = null;
  $("#create-subject").hidden = true;
  $("#manage-subjects").hidden = true;
  $("#open-group-settings").hidden = true;
  $("#manage-group-invitations").hidden = true;
  $("#create-child-group").hidden = true;
  $("#post-form").hidden = true;
  $("#new-assignment").hidden = true;
  $("#subject-name").textContent = "チャンネル";
  $("#channel-name").textContent = "ワークスペース";
  clearDetail();
  mainContent.replaceChildren(node("p", "loading", "グループを読み込んでいます…"));
  try {
    const groups = await api("/groups");
    if (version !== state.viewVersion) return;
    state.groups = groups;
    renderGroups();
    if (groups.length) await selectGroup(groups.find(group => group.id === preferredGroupId) || groupHierarchy().roots[0], preferredChannelId);
    else {
      $("#group-name").textContent = "所属グループなし";
      $("#group-caption").textContent = "招待リンクから参加できます。";
      $("#channel-tree").replaceChildren();
      empty(mainContent, "所属グループがありません", "左端の参加ボタンから招待リンクを入力してください。教員は＋からグループを作成できます。");
    }
  } catch (error) {
    if (version !== state.viewVersion) return;
    empty(mainContent, "グループを取得できませんでした", "右上の更新ボタンでもう一度お試しください。");
    notice(error.message, true);
  }
}

function groupHierarchy() {
  const sorted = [...state.groups].sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.id - b.id);
  const byId = new Map(sorted.map(group => [group.id, group]));
  const parentById = new Map(state.groups.map(group => [
    group.id, byId.has(group.parent_id) && group.parent_id !== group.id ? group.parent_id : null,
  ]));
  // Existing data can contain cycles. Break one edge per cycle for display only.
  const checked = new Set();
  for (const group of state.groups) {
    const path = new Set();
    let id = group.id;
    while (id !== null && !checked.has(id)) {
      if (path.has(id)) {
        parentById.set(id, null);
        break;
      }
      path.add(id);
      id = parentById.get(id) ?? null;
    }
    path.forEach(value => checked.add(value));
  }
  const children = new Map(state.groups.map(group => [group.id, []]));
  const roots = [];
  sorted.forEach(group => {
    const parentId = parentById.get(group.id);
    if (parentId === null) roots.push(group);
    else children.get(parentId).push(group);
  });
  function pathTo(group) {
    const path = [];
    for (let current = group; current; current = byId.get(parentById.get(current.id))) path.unshift(current);
    return path;
  }
  return { byId, children, roots, pathTo };
}

function renderGroups() {
  const focusKey = document.activeElement?.dataset.groupFocus;
  const canReorder = state.user?.user_type === "teacher";
  const editingOrder = canReorder && state.reorderingGroups;
  $("#toggle-group-reorder").hidden = !canReorder;
  $("#toggle-group-reorder").textContent = editingOrder ? "完了" : "並び替え";
  $("#toggle-group-reorder").setAttribute("aria-pressed", String(editingOrder));
  $("#toggle-group-reorder").disabled = state.groupOrderBusy;
  $("#group-order-help").hidden = !editingOrder;
  const hierarchy = groupHierarchy();
  const activePath = state.group ? hierarchy.pathTo(state.group) : [];
  const activeIds = new Set(activePath.map(group => group.id));
  const rail = $("#group-list");
  rail.replaceChildren();
  function branch(group) {
    const item = node("li", "");
    const row = node("div", "group-tree-row");
    const children = hierarchy.children.get(group.id);
    item.classList.toggle("group-branch-open", children.length > 0 && state.expandedGroups.has(group.id));
    let toggle = null;
    if (children.length) {
      const expanded = state.expandedGroups.has(group.id);
      toggle = node("button", "group-tree-toggle", expanded ? "⌄" : "›");
      toggle.type = "button";
      toggle.setAttribute("aria-label", (group.name || "グループ") + (expanded ? "を折りたたむ" : "を展開"));
      toggle.setAttribute("aria-expanded", String(expanded));
      toggle.setAttribute("aria-controls", "group-children-" + group.id);
      toggle.dataset.groupFocus = "toggle-" + group.id;
      toggle.addEventListener("click", () => {
        if (state.expandedGroups.has(group.id)) state.expandedGroups.delete(group.id);
        else state.expandedGroups.add(group.id);
        renderGroups();
      });
    }
    const select = node("button", "group-tree-select");
    const icon = node("span", "group-node-icon");
    icon.setAttribute("aria-hidden", "true");
    select.append(icon, node("span", "group-node-name", group.name || "グループ"));
    select.type = "button";
    select.setAttribute("aria-label", group.name || "グループ");
    if (hierarchy.roots.includes(group)) select.dataset.rootGroupId = String(group.id);
    select.dataset.groupId = String(group.id);
    select.dataset.groupFocus = "select-" + group.id;
    select.title = hierarchy.pathTo(group).map(parent => parent.name || "グループ").join(" / ");
    if (state.group?.id === group.id) select.setAttribute("aria-current", "page");
    else if (activeIds.has(group.id)) row.classList.add("contains-current");
    select.addEventListener("click", () => selectGroup(group));
    row.append(select);
    if (editingOrder) {
      const siblings = orderedSiblings(group);
      if (siblings.length > 1) {
        const handle = node("span", "group-order-handle", "⠿");
        handle.draggable = !state.groupOrderBusy;
        handle.title = "ドラッグして移動";
        handle.setAttribute("aria-hidden", "true");
        handle.addEventListener("dragstart", event => {
          if (state.groupOrderBusy) { event.preventDefault(); return; }
          state.draggedGroupId = group.id;
          event.dataTransfer.setData("text/plain", String(group.id));
          event.dataTransfer.effectAllowed = "move";
          row.classList.add("group-order-dragging");
        });
        handle.addEventListener("dragend", () => {
          state.draggedGroupId = null;
          document.querySelectorAll(".group-order-dragging, .group-order-before, .group-order-after").forEach(element => {
            element.classList.remove("group-order-dragging", "group-order-before", "group-order-after");
          });
        });
        row.append(handle);
      }
      row.addEventListener("dragover", event => {
        const dragged = state.groups.find(item => item.id === state.draggedGroupId);
        if (state.groupOrderBusy || !dragged || dragged.id === group.id || (dragged.parent_id ?? null) !== (group.parent_id ?? null)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
        const after = event.clientY > row.getBoundingClientRect().top + row.getBoundingClientRect().height / 2;
        row.classList.toggle("group-order-before", !after);
        row.classList.toggle("group-order-after", after);
      });
      row.addEventListener("dragleave", () => row.classList.remove("group-order-before", "group-order-after"));
      row.addEventListener("drop", event => {
        const dragged = state.groups.find(item => item.id === state.draggedGroupId);
        if (state.groupOrderBusy || !dragged || dragged.id === group.id || (dragged.parent_id ?? null) !== (group.parent_id ?? null)) return;
        event.preventDefault();
        const ids = orderedSiblings(group).map(item => item.id).filter(id => id !== dragged.id);
        const index = ids.indexOf(group.id);
        const after = event.clientY > row.getBoundingClientRect().top + row.getBoundingClientRect().height / 2;
        ids.splice(index + (after ? 1 : 0), 0, dragged.id);
        state.draggedGroupId = null;
        saveGroupOrder(group, ids);
      });
    }
    if (toggle) row.append(toggle);
    item.append(row);
    if (children.length) {
      const list = node("ul", "");
      list.id = "group-children-" + group.id;
      list.hidden = !state.expandedGroups.has(group.id);
      children.forEach(child => list.append(branch(child)));
      item.append(list);
    }
    return item;
  }
  const list = node("ul", "group-tree");
  hierarchy.roots.forEach(group => list.append(branch(group)));
  rail.append(list);
  if (!hierarchy.roots.length) rail.append(node("p", "group-list-empty", "所属グループなし"));
  const actions = $("#group-global-actions");
  actions.replaceChildren();
  if (state.user?.user_type === "teacher") {
    const create = node("button", "group-rail-action", "＋ グループを作成");
    create.type = "button";
    create.setAttribute("aria-label", "グループを作成");
    create.addEventListener("click", () => openCreateGroup());
    actions.append(create);
  }
  const join = node("button", "group-rail-action", "招待リンクから参加");
  join.type = "button";
  join.setAttribute("aria-label", "グループに参加");
  join.addEventListener("click", () => openJoinGroup());
  actions.append(join);
  renderGroupBreadcrumbs(hierarchy, activePath);
  if (focusKey) document.querySelector('[data-group-focus="' + focusKey + '"]')?.focus({ preventScroll: true });
}


function orderedSiblings(group) {
  return state.groups.filter(item => (item.parent_id ?? null) === (group.parent_id ?? null))
    .sort((a, b) => (a.sort_order ?? 0) - (b.sort_order ?? 0) || a.id - b.id);
}

$("#toggle-group-reorder").addEventListener("click", () => {
  if (state.user?.user_type !== "teacher" || state.groupOrderBusy) return;
  state.reorderingGroups = !state.reorderingGroups;
  state.draggedGroupId = null;
  renderGroups();
});

async function saveGroupOrder(group, group_ids) {
  if (state.user?.user_type !== "teacher" || state.groupOrderBusy) return;
  const current = orderedSiblings(group).map(item => item.id);
  if (current.every((id, index) => id === group_ids[index])) return;
  const token = state.token;
  state.groupOrderBusy = true;
  notice("");
  renderGroups();
  try {
    const result = await api("/groups/order", {
      method: "PUT", body: { parent_id: group.parent_id ?? null, group_ids },
    });
    if (token !== state.token) return;
    const updated = new Map(result.map(item => [item.id, item]));
    state.groups = state.groups.map(item => updated.get(item.id) || item);
    if (state.group && updated.has(state.group.id)) state.group = updated.get(state.group.id);
    notice("グループの表示順を保存しました。");
  } catch (error) {
    if (token !== state.token) return;
    await loadGroups(state.group?.id ?? null, state.channel?.id ?? null);
    notice(error.message, true);
  } finally {
    if (token === state.token) {
      state.groupOrderBusy = false;
      renderGroups();
    }
  }
}

function renderGroupBreadcrumbs(hierarchy, activePath) {
  const breadcrumbs = $("#group-breadcrumbs");
  breadcrumbs.replaceChildren();
  breadcrumbs.hidden = !activePath.length;
  if (activePath.length) {
    const list = node("ol", "");
    const first = activePath[0];
    if (first.parent_id != null && !hierarchy.byId.has(first.parent_id)) {
      list.append(node("li", "unavailable-parent", "親グループには未参加"));
    }
    activePath.forEach((group, index) => {
      const item = node("li", "");
      if (index === activePath.length - 1) {
        const current = node("span", "", group.name || "グループ");
        current.setAttribute("aria-current", "page");
        item.append(current);
      } else {
        const button = node("button", "", group.name || "グループ");
        button.type = "button";
        button.setAttribute("aria-label", (group.name || "グループ") + "へ移動");
        button.dataset.groupFocus = "breadcrumb-" + group.id;
        button.addEventListener("click", () => selectGroup(group));
        item.append(button);
      }
      list.append(item);
    });
    breadcrumbs.append(list);
  }
}

async function selectGroup(group, preferredChannelId = null, preferredSubjectId = null, preferredPostId = null) {
  window.supportterLearningProgress?.leave();
  window.supportterLearningFeedback?.leave();
  window.supportterLivePosts?.stop();
  window.supportterSearch?.setGroup(group);
  $("#search-this-channel").hidden = true;
  window.supportterMyAssignments?.leave();
  window.supportterPostFiles?.resetComposer(null);
  window.supportterImages?.clear();
  const version = ++state.viewVersion;
  state.group = group;
  groupHierarchy().pathTo(group).forEach(parent => state.expandedGroups.add(parent.id));
  $("#create-child-group").hidden = state.user.user_type !== "teacher";
  $("#create-subject").hidden = state.user.user_type !== "teacher";
  $("#manage-subjects").hidden = state.user.user_type !== "teacher";
  $("#open-group-settings").hidden = state.user.user_type !== "teacher";
  $("#manage-group-invitations").hidden = state.user.user_type !== "teacher";
  state.channel = null;
  clearDetail();
  notice("");
  renderGroups();
  $("#group-name").textContent = group.name;
  $("#group-caption").textContent = "教科からチャンネルを選択";
  $("#post-form").hidden = true;
  $("#new-assignment").hidden = true;
  $("#channel-name").textContent = "チャンネルを選択";
  $("#subject-name").textContent = group.name;
  const tree = $("#channel-tree");
  tree.replaceChildren(node("p", "loading", "教科を読み込んでいます…"));
  empty(mainContent, "チャンネルを読み込んでいます", "所属する教科を確認しています。");
  try {
    const subjects = await api("/groups/" + group.id + "/subjects");
    const entries = await Promise.all(subjects.map(async subject => {
      try {
        const channels = await api("/subjects/" + subject.id + "/channels");
        return { subject, channels };
      } catch (error) {
        return { subject, channels: [], error: error.message };
      }
    }));
    if (version !== state.viewVersion) return;
    tree.replaceChildren();
    const allChannels = [];
    entries.forEach(entry => {
      const block = node("section", "subject-block");
      const heading = node("div", "subject-heading");
      const title = node("h2", "");
      const toggle = node("button", "subject-toggle");
      toggle.type = "button";
      toggle.dataset.subjectId = String(entry.subject.id);
      const arrow = node("span", "subject-toggle-arrow");
      arrow.setAttribute("aria-hidden", "true");
      toggle.append(arrow, node("span", "", entry.subject.name || "名前のない教科"));
      const channelList = node("div", "subject-channels");
      channelList.id = "subject-channels-" + entry.subject.id;
      toggle.setAttribute("aria-controls", channelList.id);
      function renderExpansion() {
        const collapsed = state.collapsedSubjects.has(entry.subject.id);
        channelList.hidden = collapsed;
        block.classList.toggle("is-collapsed", collapsed);
        toggle.setAttribute("aria-expanded", String(!collapsed));
        toggle.setAttribute("aria-label", (entry.subject.name || "教科") + "のチャネルを" + (collapsed ? "展開" : "折りたたむ"));
        arrow.textContent = collapsed ? "›" : "⌄";
      }
      toggle.addEventListener("click", () => {
        if (state.collapsedSubjects.has(entry.subject.id)) state.collapsedSubjects.delete(entry.subject.id);
        else state.collapsedSubjects.add(entry.subject.id);
        renderExpansion();
      });
      renderExpansion();
      title.append(toggle);
      heading.append(title);
      if (state.user.user_type === "teacher") {
        const settings = node("button", "quiet-button subject-settings-button", "⚙");
        settings.type = "button";
        settings.title = "教科設定";
        settings.setAttribute("aria-label", (entry.subject.name || "教科") + "の教科設定");
        settings.addEventListener("click", () => openSubjectSettings(entry.subject));
        heading.append(settings);
        const add = node("button", "quiet-button add-channel", "+");
        add.title = "チャンネルを作成";
        add.setAttribute("aria-label", (entry.subject.name || "教科") + "にチャンネルを作成");
        add.addEventListener("click", () => {
          state.dialogSubject = entry.subject;
          $("#channel-subject").textContent = entry.subject.name;
          $("#channel-form").reset();
          window.supportterChannelMembers?.prepare(entry.subject, state.group.id);
          $("#channel-form .form-error").textContent = "";
          $("#channel-dialog").showModal();
        });
        heading.append(add);
      }
      block.append(heading);
      entry.channels.forEach(channel => {
        const item = { ...channel, subject: entry.subject };
        allChannels.push(item);
        const button = node("button", "channel-button");
        button.type = "button";
        button.dataset.channelId = String(channel.id);
        button.append(
          node("span", "channel-symbol", channelSymbol(channel)),
          node("span", "channel-label", channel.name || "名前のないチャンネル"),
        );
        button.addEventListener("click", () => selectChannel(item));
        const row = node("div", "channel-row");
        row.append(button);
        if (state.user.user_type === "teacher") {
          const settings = node("button", "quiet-button channel-settings-button", "⚙");
          settings.type = "button";
          settings.dataset.settingsChannelId = String(channel.id);
          settings.setAttribute("aria-label", (channel.name || "チャネル") + "のチャネル設定");
          settings.title = "チャネル設定";
          settings.addEventListener("click", () => openChannelSettings(item));
          row.append(settings);
        }
        channelList.append(row);
      });
      if (!entry.channels.length) channelList.append(node("p", "muted", entry.error || "チャンネルはまだありません。"));
      block.append(channelList);
      tree.append(block);
    });
    window.supportterNotifications?.decorateChannels();
    if (!subjects.length) tree.append(node("p", "loading", "所属する教科がありません。"));
    const selected = allChannels.find(channel => channel.id === preferredChannelId) || allChannels.find(channel => channel.subject.id === preferredSubjectId) || allChannels[0];
    if (selected) await selectChannel(selected, selected.id === preferredChannelId ? preferredPostId : null);
    else empty(mainContent, "チャンネルはまだありません", state.user.user_type === "teacher" ? "教科名の横にある＋から作成できます。" : "教員がチャンネルを作成すると表示されます。");
  } catch (error) {
    if (version !== state.viewVersion) return;
    tree.replaceChildren(node("p", "loading", "教科を取得できませんでした。"));
    empty(mainContent, "読み込みに失敗しました", "更新ボタンでもう一度お試しください。");
    notice(error.message, true);
  }
}

async function selectChannel(channel, targetPostId = null) {
  window.supportterMobile?.channelSelected(channel);
  window.supportterLearningProgress?.leave();
  window.supportterLearningFeedback?.leave();
  window.supportterLivePosts?.stop();
  window.supportterSearch?.leave();
  $("#search-this-channel").hidden = !isPostChannel(channel);
  window.supportterMyAssignments?.leave();
  window.supportterPostFiles?.resetComposer(null);
  window.supportterImages?.clear();
  const version = ++state.viewVersion;
  state.channel = channel;
  clearDetail();
  notice("");
  $("#subject-name").textContent = channel.subject.name || "教科";
  $("#channel-name").textContent = (channelSymbol(channel) + " ") + (channel.name || "チャンネル");
  $("#new-assignment").hidden = !(state.user.user_type === "teacher" && channel.channel_type === "assignment");
  $("#post-form").hidden = !canPostToChannel(channel);
  $("#channel-readonly-note").hidden = !(channel.channel_type === "announcement" && !canPostToChannel(channel));
  $("#channel-group-note").hidden = channel.channel_type !== "group";
  $("#post-form").reset();
  if (canPostToChannel(channel)) window.supportterPostFiles?.resetComposer(channel.id);
  document.querySelectorAll(".channel-button").forEach(button => {
    const active = button.dataset.channelId === String(channel.id);
    button.classList.toggle("active", active);
    button.setAttribute("aria-current", active ? "page" : "false");
  });
  mainContent.replaceChildren(node("p", "loading", "読み込んでいます…"));
  if (!["chat", "assignment", "announcement", "group"].includes(channel.channel_type)) {
    empty(mainContent, "チャンネルの種類が未設定です", "チャット・連絡・グループ・課題の種類を設定してください。");
    return;
  }
  try {
    const cursor = await window.supportterNotifications?.beforeChannel(channel.id);
    if (version !== state.viewVersion) return;
    const suffix = isPostChannel(channel) ? "posts" : "assignments";
    const snapshot = isPostChannel(channel) && window.supportterLivePosts ? await api("/channels/" + channel.id + (targetPostId ? "/posts/history?around_id=" + targetPostId : "/posts/sync")) : null;
    const items = snapshot ? snapshot.posts : await api("/channels/" + channel.id + "/" + suffix);
    if (version !== state.viewVersion) return;
    if (isPostChannel(channel)) {
      renderPosts(items);
      if (snapshot) {
        window.supportterLivePosts.start(channel, snapshot.cursor, snapshot);
        if (targetPostId) window.supportterLivePosts.scrollToPost(targetPostId);
      }
    } else renderAssignments(items);
    if ((!snapshot || window.supportterLivePosts.canRead()) && !targetPostId) await window.supportterNotifications?.afterChannel(channel.id, cursor);
  } catch (error) {
    if (version !== state.viewVersion) return;
    if (channel.channel_type === "group" && [403, 404].includes(error.status)) { window.supportterGroupChannelAccessLost(channel.id); return; }
    empty(mainContent, "読み込みに失敗しました", "更新ボタンでもう一度お試しください。");
    notice(error.message, true);
  }
}

function renderPostAttachments(container, files) {
  if (window.supportterImages) { window.supportterImages.render(container, files); return; }
  container.replaceChildren();
  files.forEach(file => {
    const button = node("button", "file-link", "↓ " + (file.filename || "ファイル"));
    button.type = "button";
    button.addEventListener("click", () => downloadFile(file, button));
    container.append(button);
  });
}

function postActionIcon(kind) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  for (const [name, value] of Object.entries({ viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.7", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true", focusable: "false" })) svg.setAttribute(name, value);
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", kind === "edit" ? "M16 3l5 5M4 16L17 3l4 4L8 20H4z" : "M3 6h18M9 6V4h6v2M5 6l1 15h12l1-15M10 10v7M14 10v7");
  svg.append(path);
  return svg;
}

function renderPosts(posts, incremental = false) {
  if (incremental && !posts.length) return;
  if (!posts.length && !incremental) {
    empty(mainContent, "投稿はありません", canPostToChannel(state.channel) ? "メッセージを入力して送信してください。" : "教員からの連絡がここに表示されます。");
    return;
  }
  const token = state.token;
  const version = state.viewVersion;
  const channelId = state.channel?.id;
  const list = (incremental && mainContent.querySelector(".posts")) || node("div", "posts");
  posts.forEach(post => {
    const existing = incremental && list.querySelector('[data-post-id="' + post.id + '"]');
    if (existing) { existing.applyRemote?.(post); return; }
    const own = post.user_id === state.user.id;
    const username = (own ? state.user.username : post.username)?.trim() || "不明なユーザー";
    const article = node("article", "post");
    article.dataset.postId = String(post.id);
    article.postRecord = post;
    let pendingRemote;
    const body = node("div", "post-body");
    const header = node("div", "post-header");
    const author = node("strong", "", own ? username + "（あなた）" : username);
    const edited = node("span", "post-edited", "編集済み");
    edited.hidden = !post.is_update;
    header.append(author, node("time", "", displayDate(post.created_at)), edited);
    const content = node("p", "post-content", post.content || "（ファイルのみの投稿）");
    const attachments = node("div", "attachment-list post-attachments");
    renderPostAttachments(attachments, post.files || []);
    const remoteNotice = node("p", "remote-post-change muted"); remoteNotice.hidden = true;
    body.append(header, content, attachments, remoteNotice);
    if (own && canPostToChannel(state.channel)) {
      const actions = node("span", "post-actions");
      const edit = node("button", "post-edit-button quiet-button");
      edit.append(postActionIcon("edit"));
      edit.title = "編集";
      edit.type = "button";
      edit.setAttribute("aria-label", "自分の投稿を編集");
      const remove = node("button", "post-delete-button quiet-button");
      remove.append(postActionIcon("delete"));
      remove.title = "削除";
      remove.type = "button";
      remove.setAttribute("aria-label", "自分の投稿を削除");
      actions.append(edit, remove);
      header.append(actions);

      const form = node("form", "post-edit-form");
      form.hidden = true;
      const label = node("label", "");
      label.append(node("span", "sr-only", "投稿本文を編集"));
      const textarea = node("textarea", "");
      textarea.name = "content";
      textarea.rows = 3;
      textarea.required = !window.supportterPostFiles;
      label.append(textarea);
      const error = node("p", "form-error");
      error.setAttribute("role", "alert");
      const editActions = node("div", "post-form-actions");
      const save = node("button", "primary compact", "変更を保存");
      save.type = "submit";
      const cancelEdit = node("button", "quiet-button", "キャンセル");
      cancelEdit.type = "button";
      editActions.append(save, cancelEdit);
      form.append(label, error, editActions);
      const picker = window.supportterPostFiles?.createPicker(form, post.files || [], currentView);
      if (picker) form.insertBefore(picker.element, error);

      const confirmation = node("div", "post-delete-confirmation");
      confirmation.hidden = true;
      confirmation.append(node("p", "", "この投稿を削除します。この画面から元に戻すことはできません。"));
      const deleteError = node("p", "form-error");
      deleteError.setAttribute("role", "alert");
      const deleteActions = node("div", "post-form-actions");
      const executeDelete = node("button", "danger-button compact", "削除する");
      executeDelete.type = "button";
      const cancelDelete = node("button", "quiet-button", "キャンセル");
      cancelDelete.type = "button";
      deleteActions.append(executeDelete, cancelDelete);
      confirmation.append(deleteError, deleteActions);
      body.append(form, confirmation);

      function currentView() {
        return state.token === token && state.viewVersion === version && state.channel?.id === channelId && article.isConnected;
      }
      function stopEditing() {
        if (article.dataset.busy) return;
        form.hidden = true;
        content.hidden = false;
        actions.hidden = false;
        textarea.value = "";
        attachments.hidden = false;
        picker?.reset(post.files || []);
        article.flushRemote?.();
        if (article.isConnected) edit.focus();
      }
      async function mutate(action, errorTarget) {
        if (article.dataset.busy) return;
        article.dataset.busy = "true";
        const controls = Array.from(article.querySelectorAll("button, textarea, input"));
        controls.forEach(control => { control.disabled = true; });
        errorTarget.textContent = "";
        try {
          await action();
        } catch (failure) {
          if (currentView()) errorTarget.textContent = failure.message;
        } finally {
          controls.forEach(control => { control.disabled = false; });
          delete article.dataset.busy;
          picker?.refresh();
          article.flushRemote?.();
        }
      }
      edit.addEventListener("click", () => {
        if (article.dataset.busy) return;
        textarea.value = post.content || "";
        picker?.reset(post.files || []);
        attachments.hidden = true;
        error.textContent = "";
        form.hidden = false;
        confirmation.hidden = true;
        content.hidden = true;
        actions.hidden = true;
        textarea.focus();
      });
      cancelEdit.addEventListener("click", stopEditing);
      form.addEventListener("keydown", event => {
        if (event.key === "Escape" && !article.dataset.busy) {
          event.preventDefault();
          stopEditing();
        }
      });
      form.addEventListener("submit", event => {
        event.preventDefault();
        const updatedContent = textarea.value.trim();
        if (!updatedContent && !picker?.hasFiles()) { error.textContent = "本文または添付ファイルを指定してください。"; return; }
        mutate(async () => {
          const fileIds = picker ? await picker.upload() : undefined;
          const result = await api("/posts/" + post.id, { method: "PATCH", body: { content: updatedContent || null, ...(fileIds ? { file_ids: fileIds } : {}), ...(post.change_version !== undefined ? { expected_version: post.change_version } : {}) } });
          if (!currentView()) return;
          Object.assign(post, result);
          content.textContent = post.content || "（ファイルのみの投稿）";
          renderPostAttachments(attachments, post.files || []);
          attachments.hidden = false;
          author.textContent = state.user.username + "（あなた）";
          edited.hidden = !post.is_update;
          form.hidden = true;
          content.hidden = false;
          actions.hidden = false;
          textarea.value = "";
          notice("投稿を変更しました。");
        }, error);
      });
      remove.addEventListener("click", () => {
        if (article.dataset.busy) return;
        actions.hidden = true;
        form.hidden = true;
        content.hidden = false;
        attachments.hidden = false;
        deleteError.textContent = "";
        confirmation.hidden = false;
        cancelDelete.focus();
      });
      cancelDelete.addEventListener("click", () => {
        if (article.dataset.busy) return;
        confirmation.hidden = true;
        actions.hidden = false;
        article.flushRemote?.();
        if (article.isConnected) remove.focus();
      });
      executeDelete.addEventListener("click", () => {
        mutate(async () => {
          await api("/posts/" + post.id, { method: "DELETE" });
          if (!currentView()) return;
          article.remove();
          if (!list.children.length) empty(mainContent, "投稿はありません", canPostToChannel(state.channel) ? "メッセージを入力して送信してください。" : "教員からの連絡がここに表示されます。");
          notice("投稿を削除しました。");
        }, deleteError);
      });
    }
    article.applyRemote = updated => {
      if (state.token !== token || state.viewVersion !== version || state.channel?.id !== channelId || !article.isConnected) return false;
      if (updated && updated.change_version !== undefined && post.change_version !== undefined && updated.change_version <= post.change_version) return true;
      const editing = article.querySelector(".post-edit-form:not([hidden]), .post-delete-confirmation:not([hidden])");
      if (article.dataset.busy || editing) {
        pendingRemote = updated;
        remoteNotice.textContent = updated ? "別の画面で投稿が変更されました。入力内容は保持しています。キャンセルすると最新内容を表示します。" : "この投稿は削除されています。入力内容を控えてから編集をキャンセルしてください。";
        remoteNotice.hidden = false;
        return false;
      }
      if (updated === null) {
        article.remove();
        if (!list.children.length) empty(mainContent, "投稿はありません", canPostToChannel(state.channel) ? "メッセージを入力して送信してください。" : "教員からの連絡がここに表示されます。");
        return true;
      }
      remoteNotice.hidden = true;
      if ((updated.change_version ?? 0) < (post.change_version ?? 0)) return true;
      const filesChanged = JSON.stringify(post.files || []) !== JSON.stringify(updated.files || []);
      Object.assign(post, updated);
      content.textContent = post.content || "（ファイルのみの投稿）";
      const name = own ? state.user.username : post.username || "不明なユーザー";
      author.textContent = name + (own ? "（あなた）" : "");
      const avatar = article.querySelector(".avatar"); if (avatar) avatar.textContent = Array.from(name)[0];
      edited.hidden = !post.is_update;
      if (filesChanged) renderPostAttachments(attachments, post.files || []);
      return true;
    };
    article.flushRemote = () => {
      if (!article.isConnected || state.token !== token || state.viewVersion !== version || state.channel?.id !== channelId) return;
      if (pendingRemote === undefined || article.dataset.busy || article.querySelector(".post-edit-form:not([hidden]), .post-delete-confirmation:not([hidden])")) return;
      const updated = pendingRemote; pendingRemote = undefined; remoteNotice.hidden = true; article.applyRemote(updated);
    };
    article.append(node("span", "avatar", Array.from(username)[0]), body);
    const following = incremental && [...list.children].find(item => Number(item.dataset.postId) > post.id);
    list.insertBefore(article, following || null);
  });
  if (!list.isConnected) mainContent.replaceChildren(list);
  if (!incremental) mainContent.scrollTop = mainContent.scrollHeight;
}

function renderAssignments(assignments) {
  if (!assignments.length) {
    empty(mainContent, "課題はありません", state.user.user_type === "teacher" ? "右上のボタンから課題を作成できます。" : "教員が公開した課題がここに並びます。", "▤");
    return;
  }
  const list = node("div", "assignment-list");
  assignments.forEach(assignment => {
    const button = node("button", "assignment-row");
    button.dataset.assignmentId = String(assignment.id);
    button.assignmentRecord = assignment;
    const top = node("div", "assignment-row-top");
    top.append(
      node("span", "", "課題"),
      node("span", "deadline" + (isOverdue(assignment) ? " overdue" : ""), deadlineText(assignment)),
    );
    button.append(
      top, node("h3", "", assignment.title || "タイトル未設定"),
      node("p", "description", assignment.description || "説明はありません。"),
    );
    button.addEventListener("click", () => selectAssignment(assignment));
    list.append(button);
  });
  mainContent.replaceChildren(list);
}

$("#refresh").addEventListener("click", () => {
  if (window.supportterLearningProgress?.isActive()) { window.supportterLearningProgress.refresh(); return; }
  if (window.supportterLearningFeedback?.isActive()) { window.supportterLearningFeedback.refresh(); return; }
  if (window.supportterLivePosts?.isActive()) { window.supportterLivePosts.refresh(); return; }
  if (window.supportterSearch?.isActive()) { window.supportterSearch.refresh(); return; }
  if (window.supportterMyAssignments?.isActive()) { window.supportterMyAssignments.refresh(); return; }
  loadGroups(state.group?.id ?? null, state.channel?.id ?? null);
});

const postInput = $("#post-content");
let postInputComposing = false;
postInput.addEventListener("compositionstart", () => { postInputComposing = true; });
postInput.addEventListener("compositionend", () => { postInputComposing = false; });
postInput.addEventListener("blur", () => { postInputComposing = false; });
postInput.addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing || postInputComposing || event.keyCode === 229) return;
  if (window.supportterMobile?.small()) return;
  event.preventDefault();
  const form = $("#post-form");
  if (event.repeat || form.dataset.busy) return;
  form.requestSubmit();
});

$("#post-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  if (!canPostToChannel(state.channel)) { notice("このチャネルには投稿できません。連絡チャネルへの投稿は教員のみ行えます。", true); return; }
  const content = form.elements.content.value.trim();
  const picker = window.supportterPostFiles?.composer();
  if ((!content && !picker?.hasFiles()) || !state.channel) return;
  const channel = state.channel;
  const token = state.token;
  const version = state.viewVersion;
  submitForm(form, async () => {
    const fileIds = picker ? await picker.upload() : undefined;
    if (state.token !== token || state.viewVersion !== version) return;
    const result = await api("/channels/" + channel.id + "/posts", { method: "POST", body: { content: content || null, ...(fileIds ? { file_ids: fileIds } : {}) } });
    if (state.token !== token || state.channel?.id !== channel.id || state.viewVersion !== version) return;
    form.reset();
    if (window.supportterLivePosts?.isActive()) { picker?.reset(); window.supportterLivePosts.acceptLocal(result); return; }
    await selectChannel(channel);
  }).finally(() => { picker?.refresh(); window.supportterPostFiles?.composer()?.refresh(); });
});

document.querySelectorAll(".close-dialog").forEach(button => {
  button.addEventListener("click", () => {
    const dialog = button.closest("dialog");
    if (!dialog.dataset.busy) dialog.close();
  });
});

$("#channel-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  const subject = state.dialogSubject;
  const group = state.group;
  const token = state.token;
  submitForm(form, async () => {
    const channel = await api("/subjects/" + subject.id + "/channels", {
      method: "POST", body: { name: data.get("name").trim(), channel_type: data.get("channel_type"), ...(window.supportterChannelMembers?.payload() || {}) },
    });
    $("#channel-dialog").close();
    if (state.token === token && state.group?.id === group.id) {
      state.collapsedSubjects.delete(subject.id);
      await selectGroup(group, channel.id);
    }
  }, $(".form-error", form));
});

$("#new-assignment").addEventListener("click", () => {
  $("#assignment-form").reset();
  $("#assignment-form .form-error").textContent = "";
  $("#assignment-dialog").showModal();
});

$("#assignment-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const data = new FormData(form);
  const channel = state.channel;
  const token = state.token;
  submitForm(form, async () => {
    const assignment = await api("/channels/" + channel.id + "/assignments", {
      method: "POST", body: {
        title: data.get("title").trim(),
        description: data.get("description").trim() || null,
        deadline: data.get("deadline") || null,
        max_points: data.get("max_points") ? Number(data.get("max_points")) : null,
      },
    });
    $("#assignment-dialog").close();
    if (state.token !== token || state.channel?.id !== channel.id) return;
    await selectChannel(channel);
    if (state.token === token && state.channel?.id === channel.id) await selectAssignment(assignment);
  }, $(".form-error", form));
});

async function downloadFile(file, button) {
  button.disabled = true;
  try {
    const data = await api("/files/" + file.id + "/download");
    window.location.assign(data.url);
  } catch (error) {
    notice(error.message, true);
  } finally {
    button.disabled = false;
  }
}

async function selectAssignment(assignment, preferredStudentId = "") {
  const version = ++state.detailVersion;
  state.assignment = assignment;
  workspace.classList.add("detail-open");
  mainContent.querySelectorAll(".assignment-row").forEach(button => {
    button.classList.toggle("active", button.dataset.assignmentId === String(assignment.id));
  });
  const detail = $("#assignment-detail-template").content.firstElementChild.cloneNode(true);
  detailPanel.replaceChildren(detail);
  $(".assignment-title", detail).textContent = assignment.title || "タイトル未設定";
  $(".assignment-points", detail).textContent = assignment.max_points == null ? "点数評価なし" : assignment.max_points + "点満点";
  $(".assignment-description", detail).textContent = assignment.description || "説明はありません。";
  const due = $(".assignment-deadline", detail);
  due.textContent = deadlineText(assignment);
  due.classList.toggle("overdue", isOverdue(assignment));
  $(".detail-back", detail).addEventListener("click", clearDetail);
  const teacher = state.user.user_type === "teacher";
  $(".assignment-management", detail).hidden = !teacher;
  $(".edit-assignment", detail).addEventListener("click", () => openAssignmentSettings(assignment));
  $(".submission-overview", detail).hidden = !teacher;
  $(".history-filter-label", detail).hidden = !teacher;
  $(".history-title", detail).textContent = teacher ? "提出履歴" : "あなたの提出履歴";
  const form = $(".submission-form", detail);
  form.hidden = teacher;
  if (!teacher) wireSubmissionForm(form, assignment, version);
  const history = $(".submission-history", detail);
  const studentFilter = $(".history-student-filter", detail);
  $(".refresh-submission-status", detail).addEventListener("click", () => selectAssignment(assignment, studentFilter.value));
  history.replaceChildren(node("p", "loading", "提出履歴を読み込んでいます…"));
  const results = await Promise.allSettled([
    api("/assignments/" + assignment.id + (teacher ? "/submissions" : "/submissions/me")),
    teacher ? api("/assignments/" + assignment.id + "/submission-status") : Promise.resolve(null),
  ]);
  if (version !== state.detailVersion) return;
  const submissions = results[0].status === "fulfilled" ? results[0].value : [];
  const overview = teacher && results[1].status === "fulfilled" ? results[1].value : null;
  let updateFeedbackStatus = () => {};
  let historyVersion = 0;
  async function renderHistory() {
    const renderVersion = ++historyVersion;
    const selected = teacher && studentFilter.value
      ? submissions.filter(submission => String(submission.student_id) === studentFilter.value) : submissions;
    $(".history-count", detail).textContent = selected.length + "件";
    if (!teacher && selected.length) $("button[type=submit]", form).textContent = "再提出する";
    history.replaceChildren();
    if (results[0].status === "rejected") { history.append(node("p", "form-error", results[0].reason.message)); return; }
    if (!selected.length) history.append(node("p", "muted", teacher ? "提出はありません。" : "まだ提出していません。"));
    const seenStudents = new Set();
    await Promise.all(selected.map(async (submission, index) => {
      const section = node("article", "submission");
      section.dataset.submissionId = String(submission.id);
      const heading = node("div", "submission-heading");
      if (teacher) heading.append(node("strong", "", submission.student_username || "不明なユーザー"));
      heading.append(node("time", "", displayDate(submission.created_at)));
      if (!seenStudents.has(submission.student_id)) heading.append(node("span", "badge", "最新"));
      seenStudents.add(submission.student_id);
      if (submission.is_late) heading.append(node("span", "badge late", "遅延提出"));
      const attachments = node("div", "attachment-list");
      section.append(heading, node("p", "post-content", submission.content || "（ファイルのみの提出）"), attachments);
      history.append(section);
      const feedbackTask = window.supportterFeedback?.mount(section, submission, () => version === state.detailVersion && renderVersion === historyVersion, record => updateFeedbackStatus(submission.id, record));
      try {
        const files = await api("/submissions/" + submission.id + "/files");
        if (version !== state.detailVersion || renderVersion !== historyVersion) return;
        files.forEach(file => {
          const button = node("button", "file-link", "↓ " + (file.filename || "ファイル"));
          button.type = "button";
          button.addEventListener("click", () => downloadFile(file, button));
          attachments.append(button);
        });
        if (!teacher && index === 0 && files.length) {
          $(".reuse-files", form).hidden = false;
          files.forEach(file => {
            const label = node("label", "");
            const checkbox = node("input", "");
            checkbox.type = "checkbox";
            checkbox.name = "reuse";
            checkbox.value = String(file.id);
            label.append(checkbox, node("span", "", file.filename || "ファイル"));
            $(".reuse-options", form).append(label);
          });
        }
      } catch (error) {
        if (version === state.detailVersion && renderVersion === historyVersion) attachments.append(node("p", "form-error", "添付を取得できませんでした。更新してお試しください。"));
      }
      await feedbackTask;
    }));
  }
  if (teacher) {
    const people = new Map((overview?.students || []).map(student => [student.student_id, student.username]));
    submissions.forEach(submission => { if (submission.student_id != null && !people.has(submission.student_id)) people.set(submission.student_id, submission.student_username || "不明なユーザー"); });
    studentFilter.replaceChildren(new Option("全員の履歴（所属解除済みを含む）", ""));
    people.forEach((name, id) => studentFilter.add(new Option(name, String(id))));
    studentFilter.value = people.has(Number(preferredStudentId)) ? preferredStudentId : "";
    studentFilter.addEventListener("change", renderHistory);
    if (overview) {
      $(".submission-summary", detail).textContent = "提出 " + overview.submitted_count + " / " + overview.total_students + "人（締切後 " + overview.late_count + "人） / 未提出 " + overview.unsubmitted_count + "人";
      const search = $(".submission-status-search", detail);
      const filter = $(".submission-status-filter", detail);
      const gradingFilter = $(".grading-status-filter", detail);
      function renderStatus() {
        const list = $(".submission-status-list", detail);
        list.replaceChildren();
        const query = search.value.trim().toLocaleLowerCase();
        const students = overview.students.filter(student => student.username.toLocaleLowerCase().includes(query) && (!filter.value || student.status === filter.value) && (!gradingFilter.value || (student.grading_status || "ungraded") === gradingFilter.value));
        students.forEach(student => {
          const button = node("button", "student-status-row");
          button.type = "button";
          button.dataset.studentId = String(student.student_id);
          const labels = { not_submitted: "未提出", submitted: "提出済み", late: "締切後提出" };
          button.append(node("strong", "", student.username), node("span", "badge " + (student.status === "late" ? "late" : student.status === "not_submitted" ? "not-submitted" : ""), labels[student.status]));
          button.append(node("small", "", student.latest_submission ? displayDate(student.latest_submission.created_at) + " / " + student.submission_count + "回提出" : "提出なし"));
          button.addEventListener("click", () => {
            studentFilter.value = String(student.student_id);
            renderHistory();
            $(".submission-section", detail).scrollIntoView?.({ block: "nearest" });
          });
          const grade = student.grading_status || "ungraded";
          const gradeLabels = { ungraded: "未評価", graded: "評価済み（未返却・変更あり）", returned: "返却済み" };
          const grading = node("small", "student-grading-status", gradeLabels[grade]);
          if (student.draft_score != null) grading.textContent += " / 下書き " + student.draft_score + " / " + student.draft_max_points + "点";
          if (student.score != null) grading.textContent += " / 返却 " + student.score + " / " + student.score_max_points + "点";
          button.append(grading);
          list.append(button);
        });
        if (!students.length) list.append(node("p", "muted", overview.total_students ? "該当する生徒はいません。" : "現在の受講生徒はいません。"));
      }
      updateFeedbackStatus = (submissionId, record) => {
        const student = overview.students.find(student => student.latest_submission?.id === submissionId);
        if (!student) return;
        const draft = [record.draft_comment || null, record.draft_score ?? null, record.draft_max_points ?? null];
        const published = [record.comment || null, record.score ?? null, record.max_points ?? null];
        const hasDraft = Boolean(record.draft_comment) || record.draft_score != null;
        student.grading_status = record.returned_at && (JSON.stringify(draft) === JSON.stringify(published) || !hasDraft) ? "returned" : hasDraft ? "graded" : "ungraded";
        student.draft_score = record.draft_score; student.draft_max_points = record.draft_max_points;
        student.score = record.score; student.score_max_points = record.max_points;
        renderStatus();
      };
      gradingFilter.addEventListener("change", renderStatus);
      search.addEventListener("input", renderStatus);
      filter.addEventListener("change", renderStatus);
      renderStatus();
    } else {
      $(".submission-status-list", detail).replaceChildren(node("p", "form-error", results[1].reason?.message || "提出状況を取得できませんでした。"));
    }
  }
  await renderHistory();
}

function wireSubmissionForm(form, assignment, version) {
  let staged = [];
  const picker = form.elements.files;
  picker.addEventListener("change", () => {
    $(".selected-files", form).textContent = Array.from(picker.files).map(file => file.name).join(" / ");
  });
  form.addEventListener("submit", event => {
    event.preventDefault();
    const content = form.elements.content.value.trim();
    const selected = Array.from(picker.files);
    const reused = Array.from(form.querySelectorAll("input[name=reuse]:checked"), input => Number(input.value));
    const error = $(".form-error", form);
    if (!content && !selected.length && !reused.length && !staged.length) {
      error.textContent = "本文または添付ファイルを指定してください。";
      return;
    }
    if (selected.length + reused.length + staged.length > 10 || selected.some(file => file.size > 6 * 1024 * 1024)) {
      error.textContent = "添付は10件まで、1件6MiBまでです。";
      return;
    }
    const token = state.token;
    submitForm(form, async () => {
      if (selected.length) {
        const body = new FormData();
        selected.forEach(file => body.append("files", file));
        const uploaded = await api("/files/upload", { method: "POST", body });
        staged = staged.concat(uploaded);
        picker.value = "";
        $(".selected-files", form).textContent = "";
        $(".staged-files", form).textContent = staged.map(file => "✓ " + file.filename + "（アップロード済み）").join(" / ");
      }
      const result = await api("/assignments/" + assignment.id + "/submissions", {
        method: "POST", body: { content: content || null, file_ids: reused.concat(staged.map(file => file.id)) },
      });
      staged = [];
      form.reset();
      if (state.token !== token || version !== state.detailVersion) return;
      await selectAssignment(assignment);
      notice(result.is_late ? "提出しました。締切後の提出として記録されています。" : "提出しました。履歴から内容を確認できます。");
    }, error);
  });
}

async function confirmEmailFromLink() {
  const token = new URLSearchParams(window.location.hash.slice(1)).get("email-change");
  if (!token) return false;
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  $("#auth-submit").disabled = true;
  try {
    const result = await api("/auth/email-change/confirm", { method: "POST", body: { token } }, false);
    signOut(result.message);
    $("#auth-form").elements.email.value = result.email;
  } catch (error) {
    if (state.user) notice(error.message, true);
    else signOut(error.message);
  } finally {
    $("#auth-submit").disabled = false;
  }
  return true;
}

async function initializeSession() {
  captureInvitationLink();
  if (await confirmEmailFromLink()) return;
  if (!state.token) return;
  $("#auth-submit").disabled = true;
  try {
    await enterWorkspace();
  } catch (error) {
    signOut(error.message);
  } finally {
    $("#auth-submit").disabled = false;
  }
}

window.addEventListener("hashchange", async () => {
  if (captureInvitationLink() && state.user) {
    openJoinGroup(sessionStorage.getItem("supportter-invite"));
    $("#preview-invitation-form").requestSubmit();
  }
  await confirmEmailFromLink();
});

function openCreateGroup(parentId = null) {
  if (state.user?.user_type !== "teacher") return;
  const form = $("#create-group-form");
  form.reset();
  $(".form-error", form).textContent = "";
  const select = form.elements.parent_id;
  select.replaceChildren(new Option("なし", ""));
  const hierarchy = groupHierarchy();
  function addOption(group, depth = 0) {
    const path = hierarchy.pathTo(group).map(parent => parent.name || "グループ").join(" / ");
    select.add(new Option("　".repeat(depth) + path, String(group.id)));
    hierarchy.children.get(group.id).forEach(child => addOption(child, depth + 1));
  }
  hierarchy.roots.forEach(group => addOption(group));
  select.value = hierarchy.byId.has(parentId) ? String(parentId) : "";
  $("#create-group-title").textContent = select.value ? "子グループを作成" : "グループを作成";
  $("#create-group-dialog").showModal();
  form.elements.name.focus();
}

$("#create-child-group").addEventListener("click", () => {
  if (state.group) openCreateGroup(state.group.id);
});

$("#create-group-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const token = state.token;
  const body = { name: form.elements.name.value.trim(), parent_id: Number(form.elements.parent_id.value) || null };
  submitForm(form, async () => {
    const group = await api("/groups", { method: "POST", body });
    if (state.token !== token) return;
    $("#create-group-dialog").close();
    await loadGroups(group.id);
    notice("グループを作成しました。「メンバーを招待」から参加者を招待できます。");
  }, $(".form-error", form));
});

async function renderInvitationList(groupId, version) {
  const dialog = $("#group-invitations-dialog");
  const invitations = await api("/groups/" + groupId + "/invitations");
  if (!dialog.open || dialog.dataset.version !== version) return;
  const list = $("#group-invitation-list");
  list.replaceChildren();
  if (!invitations.length) list.append(node("p", "muted", "有効な招待はありません。"));
  invitations.forEach(invitation => {
    const row = node("div", "invitation-row");
    row.append(node("p", "", "招待 #" + invitation.id + " / " + invitation.subject_ids.length + "教科\n有効期限 " + displayDate(invitation.expires_at)));
    const revoke = node("button", "quiet-button", "無効化");
    revoke.type = "button";
    revoke.addEventListener("click", async () => {
      revoke.disabled = true;
      $("#invitation-management-error").textContent = "";
      try {
        await api("/groups/" + groupId + "/invitations/" + invitation.id, { method: "DELETE" });
        if (!dialog.open || dialog.dataset.version !== version) return;
        if ($("#created-invitation").dataset.invitationId === String(invitation.id)) {
          $("#created-invitation").hidden = true;
          $("#invitation-link").value = "";
        }
        await renderInvitationList(groupId, version);
      } catch (error) {
        if (dialog.open && dialog.dataset.version === version) $("#invitation-management-error").textContent = error.message;
      } finally {
        revoke.disabled = false;
      }
    });
    row.append(revoke);
    list.append(row);
  });
}

$("#manage-group-invitations").addEventListener("click", async () => {
  if (!state.group || state.user?.user_type !== "teacher") return;
  const group = state.group;
  const dialog = $("#group-invitations-dialog");
  const form = $("#group-invitation-form");
  const version = String(Number(dialog.dataset.version || 0) + 1);
  dialog.dataset.version = version;
  dialog.dataset.groupId = String(group.id);
  $("#invitation-group-name").textContent = group.name;
  form.reset();
  $(".form-error", form).textContent = "";
  $("#invitation-management-error").textContent = "";
  $("#created-invitation").hidden = true;
  $("#invitation-link").value = "";
  $("#invitation-copy-status").textContent = "";
  const options = $("#invitation-subject-options");
  options.replaceChildren(node("p", "muted", "教科を読み込んでいます…"));
  $("#group-invitation-list").replaceChildren();
  form.querySelector("button[type=submit]").disabled = true;
  dialog.showModal();
  try {
    const subjects = await api("/groups/" + group.id + "/subjects");
    if (!dialog.open || dialog.dataset.version !== version) return;
    options.replaceChildren();
    subjects.forEach(subject => {
      const label = node("label", "");
      const checkbox = node("input", "");
      checkbox.type = "checkbox";
      checkbox.name = "subject_ids";
      checkbox.value = String(subject.id);
      checkbox.checked = true;
      label.append(checkbox, node("span", "", subject.name || "教科"));
      options.append(label);
    });
    if (!subjects.length) options.append(node("p", "muted", "招待対象にできる教科がありません。グループへの参加のみになります。"));
    form.querySelector("button[type=submit]").disabled = false;
    await renderInvitationList(group.id, version);
  } catch (error) {
    if (dialog.open && dialog.dataset.version === version) $("#invitation-management-error").textContent = error.message;
  }
});

$("#group-invitations-dialog").addEventListener("close", () => {
  $("#invitation-link").value = "";
  $("#created-invitation").hidden = true;
});

$("#group-invitation-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const dialog = $("#group-invitations-dialog");
  const version = dialog.dataset.version;
  const groupId = Number(dialog.dataset.groupId);
  const body = {
    expires_in_days: Number(form.elements.expires_in_days.value),
    subject_ids: Array.from(form.querySelectorAll("input[name=subject_ids]:checked"), input => Number(input.value)),
  };
  submitForm(form, async () => {
    const result = await api("/groups/" + groupId + "/invitations", { method: "POST", body });
    if (!dialog.open || dialog.dataset.version !== version) return;
    const url = publicUiUrl();
    url.hash = "invite=" + encodeURIComponent(result.code);
    $("#invitation-link").value = url.href;
    $("#created-invitation").hidden = false;
    $("#created-invitation").dataset.invitationId = String(result.id);
    $("#invitation-link-expiry").textContent = "有効期限 " + displayDate(result.expires_at);
    $("#invitation-copy-status").textContent = "";
    try {
      await renderInvitationList(groupId, version);
    } catch (error) {
      if (dialog.open && dialog.dataset.version === version) $("#invitation-management-error").textContent = error.message;
    }
  }, $(".form-error", form));
});

$("#copy-invitation-link").addEventListener("click", async () => {
  const input = $("#invitation-link");
  const value = input.value;
  if (!value) return;
  try {
    await navigator.clipboard.writeText(value);
    $("#invitation-copy-status").textContent = "コピーしました。";
  } catch {
    input.focus();
    input.select();
    $("#invitation-copy-status").textContent = "リンクを選択しました。Ctrl+Cでコピーしてください。";
  }
});

function invitationCode(value) {
  const trimmed = value.trim();
  let code = trimmed;
  if (!/^[A-Za-z0-9_-]{20,128}$/.test(code)) {
    try {
      code = new URLSearchParams(new URL(trimmed).hash.slice(1)).get("invite") || "";
    } catch {
      code = "";
    }
  }
  if (!/^[A-Za-z0-9_-]{20,128}$/.test(code)) throw new Error("招待リンクまたは招待コードを確認してください。");
  return code;
}

function captureInvitationLink() {
  const raw = new URLSearchParams(window.location.hash.slice(1)).get("invite");
  if (!raw) {
    $("#invite-auth-note").hidden = !sessionStorage.getItem("supportter-invite");
    return false;
  }
  window.history.replaceState(null, "", window.location.pathname + window.location.search);
  try {
    sessionStorage.setItem("supportter-invite", invitationCode(raw));
    $("#invite-auth-note").hidden = false;
    return true;
  } catch (error) {
    sessionStorage.removeItem("supportter-invite");
    if (state.user) notice(error.message, true);
    else $("#auth-error").textContent = error.message;
    return false;
  }
}

function openJoinGroup(code = "") {
  const form = $("#preview-invitation-form");
  form.reset();
  form.elements.code.value = code;
  $(".form-error", form).textContent = "";
  $(".form-error", $("#join-group-form")).textContent = "";
  $("#join-group-form").hidden = true;
  delete $("#join-group-dialog").dataset.code;
  delete $("#join-group-dialog").dataset.previewCode;
  $("#join-group-dialog").showModal();
  form.elements.code.focus();
}

$("#join-group-dialog").addEventListener("close", () => {
  delete $("#join-group-dialog").dataset.code;
  delete $("#join-group-dialog").dataset.previewCode;
  $("#preview-invitation-form").reset();
  sessionStorage.removeItem("supportter-invite");
  $("#invite-auth-note").hidden = true;
});

$("#preview-invitation-form").elements.code.addEventListener("input", () => {
  $("#join-group-form").hidden = true;
  delete $("#join-group-dialog").dataset.code;
  delete $("#join-group-dialog").dataset.previewCode;
});

$("#preview-invitation-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const token = state.token;
  const dialog = $("#join-group-dialog");
  $("#join-group-form").hidden = true;
  delete dialog.dataset.code;
  submitForm(form, async () => {
    const code = invitationCode(form.elements.code.value);
    dialog.dataset.previewCode = code;
    const result = await api("/group-invitations/preview", { method: "POST", body: { code } });
    if (token !== state.token || !dialog.open || dialog.dataset.previewCode !== code) return;
    dialog.dataset.code = code;
    $("#join-group-name").textContent = result.group.name;
    const ancestors = result.ancestor_groups || [];
    $("#join-group-ancestors").hidden = !ancestors.length;
    $("#join-group-ancestors").textContent = ancestors.length
      ? "親グループにも自動で参加します：" + ancestors.map(group => group.name).join(" → ") + "。親グループの教科への参加は別途設定します。" : "";
    $("#join-group-subjects").textContent = result.subjects.length
      ? "参加する教科：" + result.subjects.map(subject => subject.name || "教科").join("、") : "グループへの参加のみです。";
    $("#join-group-expiry").textContent = "招待の有効期限 " + displayDate(result.expires_at);
    $("#join-group-form button[type=submit]").textContent = result.already_member ? "参加済みのグループに親・教科の所属を反映する" : "参加する";
    $(".form-error", $("#join-group-form")).textContent = "";
    $("#join-group-form").hidden = false;
  }, $(".form-error", form));
});

$("#join-group-form").addEventListener("submit", event => {
  event.preventDefault();
  const form = event.currentTarget;
  const token = state.token;
  const code = $("#join-group-dialog").dataset.code;
  if (!code) return;
  submitForm(form, async () => {
    const result = await api("/group-invitations/join", { method: "POST", body: { code } });
    if (token !== state.token) return;
    $("#join-group-dialog").close();
    await loadGroups(result.group.id);
    notice(result.already_member ? "参加済みのグループに親・教科の所属を反映しました。" : "グループに参加しました。");
  }, $(".form-error", form));
});



let groupSettings = null;
let groupSettingsVersion = 0;

function showGroupSettingsTab(name) {
  document.querySelectorAll("[data-group-tab]").forEach(button => {
    const active = button.dataset.groupTab === name;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    $("#group-panel-" + button.dataset.groupTab).hidden = !active;
  });
}

document.querySelectorAll("[data-group-tab]").forEach((button, index, buttons) => {
  button.addEventListener("click", () => showGroupSettingsTab(button.dataset.groupTab));
  button.addEventListener("keydown", event => {
    const direction = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!direction) return;
    event.preventDefault();
    const next = buttons[(index + direction + buttons.length) % buttons.length];
    showGroupSettingsTab(next.dataset.groupTab);
    next.focus();
  });
});

async function groupSettingsAction(action, errorTarget) {
  const dialog = $("#group-settings-dialog");
  if (dialog.dataset.busy) return;
  dialog.dataset.busy = "true";
  const controls = Array.from(dialog.querySelectorAll("button, input"));
  const disabled = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  errorTarget.textContent = "";
  $("#group-settings-status").textContent = "";
  try {
    await action();
  } catch (error) {
    if (dialog.open) errorTarget.textContent = error.message;
  } finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    delete dialog.dataset.busy;
    if (dialog.open && groupSettings) updateGroupDeleteButton();
  }
}

async function loadGroupSettings(groupId, version, token) {
  const result = await api("/groups/" + groupId + "/settings");
  if (token !== state.token || version !== groupSettingsVersion || !$("#group-settings-dialog").open) return;
  groupSettings = result;
  $("#group-settings-context").textContent = result.group.name;
  $("#rename-group-form").elements.name.value = result.group.name;
  $("#delete-group-form").reset();
  $("#delete-group-form").elements.confirm_name.placeholder = result.group.name;
  $("#group-delete-children").textContent = result.active_child_count
    ? "子グループが" + result.active_child_count + "件あります。先に子グループを削除してください。" : "";
  renderGroupSettingsMembers();
  updateGroupDeleteButton();
  $("#group-settings-content").hidden = false;
}

$("#open-group-settings").addEventListener("click", async () => {
  if (!state.group || state.user?.user_type !== "teacher") return;
  const dialog = $("#group-settings-dialog");
  const groupId = state.group.id;
  const token = state.token;
  const version = ++groupSettingsVersion;
  groupSettings = null;
  dialog.querySelectorAll(".form-error").forEach(target => { target.textContent = ""; });
  $("#group-settings-content").hidden = true;
  $("#group-settings-context").textContent = state.group.name;
  $("#group-settings-status").textContent = "設定を読み込んでいます…";
  $("#group-member-search").value = "";
  showGroupSettingsTab("general");
  dialog.showModal();
  try {
    await loadGroupSettings(groupId, version, token);
    if (version === groupSettingsVersion) $("#group-settings-status").textContent = "";
  } catch (error) {
    if (version === groupSettingsVersion && dialog.open) {
      $("#group-settings-status").textContent = "";
      $("#group-settings-error").textContent = error.message;
    }
  }
});

$("#group-settings-dialog").addEventListener("cancel", event => {
  if (event.currentTarget.dataset.busy) event.preventDefault();
});
$("#group-settings-dialog").addEventListener("close", () => {
  groupSettingsVersion++;
  groupSettings = null;
  $("#group-settings-members").replaceChildren();
  $("#delete-group-form").reset();
});

$("#rename-group-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!groupSettings) return;
  const form = event.currentTarget;
  const name = form.elements.name.value.trim();
  const groupId = groupSettings.group.id;
  const token = state.token;
  const version = groupSettingsVersion;
  groupSettingsAction(async () => {
    const result = await api("/groups/" + groupId, { method: "PATCH", body: { name } });
    if (token !== state.token || version !== groupSettingsVersion) return;
    groupSettings.group = result;
    state.groups = state.groups.map(group => group.id === result.id ? result : group);
    if (state.group?.id === result.id) {
      state.group = result;
      $("#group-name").textContent = result.name;
      if (!state.channel) $("#subject-name").textContent = result.name;
    }
    renderGroups();
    $("#group-settings-context").textContent = result.name;
    form.elements.name.value = result.name;
    $("#delete-group-form").reset();
    $("#delete-group-form").elements.confirm_name.placeholder = result.name;
    $("#group-settings-status").textContent = "グループ名を変更しました。";
  }, $(".form-error", form));
});

function renderGroupSettingsMembers() {
  const container = $("#group-settings-members");
  container.replaceChildren();
  if (!groupSettings) return;
  const { members, subjects, group } = groupSettings;
  const query = $("#group-member-search").value.trim().toLocaleLowerCase();
  const visible = members.filter(member => member.username.toLocaleLowerCase().includes(query));
  const teacherCount = members.filter(member => member.user_type === "teacher").length;
  $("#group-member-count").textContent = members.length + "人（教員 " + teacherCount + "人）";
  if (!visible.length) container.append(node("p", "muted", "該当するメンバーはいません。"));
  visible.forEach(member => {
    const row = node("article", "group-member-card");
    row.dataset.memberId = String(member.user_id);
    const header = node("div", "group-member-header");
    const name = member.username + (member.user_id === state.user.id ? "（あなた）" : "");
    const role = { teacher: "教員", student: "生徒" }[member.user_type] || "その他";
    header.append(node("strong", "", name), node("span", "badge", role));
    row.append(header, node("p", "muted", "参加日時 " + displayDate(member.joined_at)));
    const details = node("details", "group-member-subjects");
    details.append(node("summary", "", "所属教科（" + member.subject_ids.length + "件）を変更"));
    const form = node("form", "dialog-form");
    const checks = node("fieldset", "invitation-subjects");
    checks.append(node("legend", "", "所属する教科"));
    subjects.forEach(subject => {
      const label = node("label", "");
      const checkbox = node("input", "");
      checkbox.type = "checkbox";
      checkbox.name = "subject_ids";
      checkbox.value = String(subject.id);
      checkbox.checked = member.subject_ids.includes(subject.id);
      label.append(checkbox, node("span", "", subject.name || "教科"));
      checks.append(label);
    });
    if (!subjects.length) checks.append(node("p", "muted", "教科はありません。"));
    const error = node("p", "form-error");
    error.setAttribute("role", "alert");
    const save = node("button", "primary compact", "教科の所属を保存");
    save.type = "submit";
    form.append(checks, error, save);
    form.addEventListener("submit", event => {
      event.preventDefault();
      const subject_ids = Array.from(form.querySelectorAll("input:checked"), input => Number(input.value));
      const token = state.token;
      const version = groupSettingsVersion;
      groupSettingsAction(async () => {
        const updated = await api("/groups/" + group.id + "/members/" + member.user_id + "/subjects", { method: "PUT", body: { subject_ids } });
        if (token !== state.token || version !== groupSettingsVersion) return;
        groupSettings.members = groupSettings.members.map(item => item.user_id === updated.user_id ? updated : item);
        renderGroupSettingsMembers();
        if (updated.user_id === state.user.id && state.group?.id === group.id) await selectGroup(state.group);
        $("#group-settings-status").textContent = "教科の所属を変更しました。";
      }, error);
    });
    details.append(form);
    row.append(details);
    const lastTeacher = member.user_type === "teacher" && teacherCount === 1;
    const remove = node("button", "member-remove-button", member.user_id === state.user.id ? "自分の所属を解除" : "グループから所属解除");
    remove.type = "button";
    remove.disabled = lastTeacher;
    row.append(remove);
    if (lastTeacher) row.append(node("p", "muted", "最後の教員は所属解除できません。"));
    const confirmation = node("div", "member-remove-confirmation");
    confirmation.hidden = true;
    confirmation.append(node("p", "", name + "を、このグループと配下の教科から外します。アカウント・投稿・提出履歴は残ります。子グループの所属は変更しません。"));
    const confirmError = node("p", "form-error");
    confirmError.setAttribute("role", "alert");
    const execute = node("button", "danger-button compact", "所属解除する");
    execute.type = "button";
    const cancel = node("button", "quiet-button", "キャンセル");
    cancel.type = "button";
    cancel.addEventListener("click", () => { confirmation.hidden = true; remove.hidden = false; });
    remove.addEventListener("click", () => { confirmation.hidden = false; remove.hidden = true; });
    execute.addEventListener("click", () => {
      const token = state.token;
      const version = groupSettingsVersion;
      groupSettingsAction(async () => {
        await api("/groups/" + group.id + "/members/" + member.user_id, { method: "DELETE" });
        if (token !== state.token || version !== groupSettingsVersion) return;
        if (member.user_id === state.user.id) {
          $("#group-settings-dialog").close();
          await loadGroups();
          notice("グループの所属を解除しました。");
        } else {
          await loadGroupSettings(group.id, version, token);
          $("#group-settings-status").textContent = member.username + "の所属を解除しました。";
        }
      }, confirmError);
    });
    confirmation.append(confirmError, execute, cancel);
    row.append(confirmation);
    container.append(row);
  });
}

$("#group-member-search").addEventListener("input", renderGroupSettingsMembers);
$("#refresh-group-settings").addEventListener("click", () => {
  if (!groupSettings) return;
  const groupId = groupSettings.group.id;
  const version = groupSettingsVersion;
  const token = state.token;
  groupSettingsAction(() => loadGroupSettings(groupId, version, token), $("#group-settings-error"));
});

function updateGroupDeleteButton() {
  const form = $("#delete-group-form");
  form.querySelector("button[type=submit]").disabled = !groupSettings || Boolean(groupSettings.active_child_count)
    || form.elements.confirm_name.value !== groupSettings.group.name || !form.elements.acknowledged.checked;
}
$("#delete-group-form").addEventListener("input", updateGroupDeleteButton);
$("#delete-group-form").addEventListener("change", updateGroupDeleteButton);
$("#delete-group-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!groupSettings || $("#group-settings-dialog").dataset.busy) return;
  const form = event.currentTarget;
  updateGroupDeleteButton();
  if (form.querySelector("button[type=submit]").disabled) return;
  const group = groupSettings.group;
  const token = state.token;
  const version = groupSettingsVersion;
  const confirm_name = form.elements.confirm_name.value;
  groupSettingsAction(async () => {
    await api("/groups/" + group.id, { method: "DELETE", body: { confirm_name } });
    if (token !== state.token || version !== groupSettingsVersion) return;
    $("#group-settings-dialog").close();
    await loadGroups(group.parent_id);
    notice("グループを削除しました。");
  }, $(".form-error", form));
});



let subjectListVersion = 0;
let subjectCreateVersion = 0;
let subjectEditorVersion = 0;
let subjectCreateContext = null;
let subjectCreateRoster = null;
let subjectEditor = null;
let subjectEditRoster = null;

function subjectRoster(container, search, count, members, initialIds) {
  const selected = new Set(initialIds.filter(id => members.some(member => member.user_id === id)));
  function updateCount() {
    const teachers = members.filter(member => selected.has(member.user_id) && member.user_type === "teacher").length;
    const students = members.filter(member => selected.has(member.user_id) && member.user_type === "student").length;
    count.textContent = "担当教員 " + teachers + "人 / 受講生徒 " + students + "人";
  }
  function render() {
    container.replaceChildren();
    const query = search.value.trim().toLocaleLowerCase();
    for (const [role, label] of [["teacher", "担当教員"], ["student", "受講生徒"], ["other", "その他のメンバー"]]) {
      const entries = members.filter(member => (role === "other" ? !["teacher", "student"].includes(member.user_type) : member.user_type === role)
        && member.username.toLocaleLowerCase().includes(query));
      if (!entries.length) continue;
      const fieldset = node("fieldset", "");
      fieldset.append(node("legend", "", label));
      if (role === "student") {
        const selectAll = node("button", "quiet-button", "表示中の生徒を全選択");
        selectAll.type = "button";
        selectAll.addEventListener("click", () => { entries.forEach(member => selected.add(member.user_id)); render(); });
        const clear = node("button", "quiet-button", "表示中の生徒を全解除");
        clear.type = "button";
        clear.addEventListener("click", () => { entries.forEach(member => selected.delete(member.user_id)); render(); });
        fieldset.append(selectAll, clear);
      }
      entries.forEach(member => {
        const label = node("label", "");
        const checkbox = node("input", "");
        checkbox.type = "checkbox";
        checkbox.value = String(member.user_id);
        checkbox.checked = selected.has(member.user_id);
        checkbox.addEventListener("change", () => {
          if (checkbox.checked) selected.add(member.user_id);
          else selected.delete(member.user_id);
          updateCount();
        });
        label.append(checkbox, node("span", "", member.username + (member.user_id === state.user.id ? "（あなた）" : "")));
        fieldset.append(label);
      });
      container.append(fieldset);
    }
    if (!container.children.length) container.append(node("p", "muted", "該当するメンバーはいません。"));
    updateCount();
  }
  search.value = "";
  search.oninput = render;
  render();
  return { selected, hasTeacher: () => members.some(member => member.user_type === "teacher" && selected.has(member.user_id)) };
}

async function subjectAction(dialog, action, errorTarget) {
  if (dialog.dataset.busy) return;
  dialog.dataset.busy = "true";
  const controls = Array.from(dialog.querySelectorAll("button, input"));
  const disabled = controls.map(control => control.disabled);
  controls.forEach(control => { control.disabled = true; });
  errorTarget.textContent = "";
  try {
    await action();
  } catch (error) {
    if (dialog.open) errorTarget.textContent = error.message;
  } finally {
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    delete dialog.dataset.busy;
    if (dialog.id === "subject-settings-dialog" && dialog.open) updateSubjectDeleteButton();
  }
}

for (const id of ["subject-create-dialog", "subject-settings-dialog"]) {
  $("#" + id).addEventListener("cancel", event => {
    if (event.currentTarget.dataset.busy) event.preventDefault();
  });
}

$("#manage-subjects").addEventListener("click", async () => {
  if (!state.group || state.user?.user_type !== "teacher") return;
  const group = state.group;
  const token = state.token;
  const version = ++subjectListVersion;
  const dialog = $("#subject-list-dialog");
  $("#subject-list-group").textContent = group.name;
  $("#subject-list-error").textContent = "";
  const list = $("#managed-subject-list");
  list.replaceChildren(node("p", "loading", "教科を読み込んでいます…"));
  dialog.showModal();
  try {
    const subjects = await api("/groups/" + group.id + "/subjects/manage");
    if (token !== state.token || version !== subjectListVersion || !dialog.open) return;
    list.replaceChildren();
    if (!subjects.length) list.append(node("p", "muted", "教科はありません。作成ボタンから追加できます。"));
    subjects.forEach(subject => {
      const row = node("div", "managed-subject-row");
      row.append(node("strong", "", subject.name || "名前のない教科"));
      const settings = node("button", "quiet-button", "設定");
      settings.type = "button";
      settings.setAttribute("aria-label", (subject.name || "教科") + "の教科設定");
      settings.addEventListener("click", () => { dialog.close(); openSubjectSettings(subject); });
      row.append(settings);
      list.append(row);
    });
  } catch (error) {
    if (version === subjectListVersion && dialog.open) {
      list.replaceChildren();
      $("#subject-list-error").textContent = error.message;
    }
  }
});
$("#subject-list-dialog").addEventListener("close", () => { subjectListVersion++; });
$("#subject-list-create").addEventListener("click", () => { $("#subject-list-dialog").close(); openSubjectCreate(); });
$("#create-subject").addEventListener("click", () => openSubjectCreate());

async function openSubjectCreate() {
  if (!state.group || state.user?.user_type !== "teacher") return;
  const group = state.group;
  const token = state.token;
  const version = ++subjectCreateVersion;
  const dialog = $("#subject-create-dialog");
  const form = $("#subject-create-form");
  subjectCreateContext = group;
  subjectCreateRoster = null;
  form.reset();
  form.hidden = true;
  $(".form-error", form).textContent = "";
  $("#subject-create-load-error").textContent = "";
  $("#subject-create-group").textContent = group.name;
  $("#subject-create-status").textContent = "グループのメンバーを読み込んでいます…";
  dialog.showModal();
  try {
    const members = await api("/groups/" + group.id + "/members");
    if (token !== state.token || version !== subjectCreateVersion || !dialog.open) return;
    subjectCreateRoster = subjectRoster($("#subject-create-roster"), $("#subject-create-search"), $("#subject-create-count"), members, [state.user.id]);
    $("#subject-create-status").textContent = "";
    form.hidden = false;
    form.elements.name.focus();
  } catch (error) {
    if (version === subjectCreateVersion && dialog.open) {
      $("#subject-create-status").textContent = "";
      $("#subject-create-load-error").textContent = error.message;
    }
  }
}
$("#subject-create-dialog").addEventListener("close", () => {
  subjectCreateVersion++;
  subjectCreateContext = null;
  subjectCreateRoster = null;
  $("#subject-create-roster").replaceChildren();
});
$("#subject-create-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!subjectCreateContext || !subjectCreateRoster) return;
  const form = event.currentTarget;
  const error = $(".form-error", form);
  if (!subjectCreateRoster.hasTeacher()) { error.textContent = "担当教員を1人以上選んでください。"; return; }
  const group = subjectCreateContext;
  const token = state.token;
  const version = subjectCreateVersion;
  const body = { name: form.elements.name.value.trim(), user_ids: Array.from(subjectCreateRoster.selected) };
  subjectAction($("#subject-create-dialog"), async () => {
    const subject = await api("/groups/" + group.id + "/subjects", { method: "POST", body });
    if (token !== state.token || version !== subjectCreateVersion) return;
    $("#subject-create-dialog").close();
    if (state.group?.id === group.id) await selectGroup(state.group, null, subject.id);
    notice("教科を作成しました。参加者や設定は「教科を管理」から変更できます。");
  }, error);
});

function showSubjectTab(name) {
  document.querySelectorAll("[data-subject-tab]").forEach(button => {
    const active = button.dataset.subjectTab === name;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    $("#subject-panel-" + button.dataset.subjectTab).hidden = !active;
  });
}
document.querySelectorAll("[data-subject-tab]").forEach((button, index, buttons) => {
  button.addEventListener("click", () => showSubjectTab(button.dataset.subjectTab));
  button.addEventListener("keydown", event => {
    const direction = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!direction) return;
    event.preventDefault();
    const next = buttons[(index + direction + buttons.length) % buttons.length];
    showSubjectTab(next.dataset.subjectTab);
    next.focus();
  });
});

async function openSubjectSettings(subject) {
  if (state.user?.user_type !== "teacher") return;
  const token = state.token;
  const version = ++subjectEditorVersion;
  const dialog = $("#subject-settings-dialog");
  subjectEditor = null;
  subjectEditRoster = null;
  dialog.querySelectorAll(".form-error").forEach(element => { element.textContent = ""; });
  $("#subject-settings-context").textContent = subject.name || "教科";
  $("#subject-settings-status").textContent = "設定を読み込んでいます…";
  $("#subject-settings-content").hidden = true;
  showSubjectTab("general");
  dialog.showModal();
  try {
    const result = await api("/subjects/" + subject.id + "/settings");
    if (token !== state.token || version !== subjectEditorVersion || !dialog.open) return;
    subjectEditor = result;
    $("#subject-settings-context").textContent = result.group.name + " / " + (result.subject.name || "教科名未設定");
    $("#subject-rename-form").elements.name.value = result.subject.name || "";
    subjectEditRoster = subjectRoster($("#subject-members-roster"), $("#subject-members-search"), $("#subject-members-count"), result.group_members, result.member_ids);
    $("#subject-delete-form").reset();
    $("#subject-delete-form").elements.confirm_name.placeholder = result.subject.name || "先に教科名を設定してください";
    updateSubjectDeleteButton();
    $("#subject-settings-status").textContent = "";
    $("#subject-settings-content").hidden = false;
  } catch (error) {
    if (version === subjectEditorVersion && dialog.open) {
      $("#subject-settings-status").textContent = "";
      $("#subject-settings-error").textContent = error.message;
    }
  }
}
$("#subject-settings-dialog").addEventListener("close", () => {
  subjectEditorVersion++;
  subjectEditor = null;
  subjectEditRoster = null;
  $("#subject-members-roster").replaceChildren();
  $("#subject-delete-form").reset();
});

$("#subject-rename-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!subjectEditor) return;
  const form = event.currentTarget;
  const subject = subjectEditor.subject;
  const token = state.token;
  const version = subjectEditorVersion;
  const name = form.elements.name.value.trim();
  $("#subject-settings-status").textContent = "";
  subjectAction($("#subject-settings-dialog"), async () => {
    const updated = await api("/subjects/" + subject.id, { method: "PATCH", body: { name } });
    if (token !== state.token || version !== subjectEditorVersion) return;
    subjectEditor.subject = updated;
    form.elements.name.value = updated.name;
    $("#subject-settings-context").textContent = subjectEditor.group.name + " / " + updated.name;
    $("#subject-delete-form").reset();
    $("#subject-delete-form").elements.confirm_name.placeholder = updated.name;
    if (state.group?.id === subject.group_id) await selectGroup(state.group, state.channel?.id ?? null);
    $("#subject-settings-status").textContent = "教科名を変更しました。";
  }, $(".form-error", form));
});

$("#subject-members-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!subjectEditor || !subjectEditRoster) return;
  const form = event.currentTarget;
  const error = $(".form-error", form);
  if (!subjectEditRoster.hasTeacher()) { error.textContent = "担当教員を1人以上選んでください。"; return; }
  const subject = subjectEditor.subject;
  const token = state.token;
  const version = subjectEditorVersion;
  const user_ids = Array.from(subjectEditRoster.selected);
  $("#subject-settings-status").textContent = "";
  subjectAction($("#subject-settings-dialog"), async () => {
    const result = await api("/subjects/" + subject.id + "/members", { method: "PUT", body: { user_ids } });
    if (token !== state.token || version !== subjectEditorVersion) return;
    subjectEditor = result;
    subjectEditRoster = subjectRoster($("#subject-members-roster"), $("#subject-members-search"), $("#subject-members-count"), result.group_members, result.member_ids);
    if (state.group?.id === subject.group_id) await selectGroup(state.group, state.channel?.id ?? null);
    $("#subject-settings-status").textContent = "担当教員・受講生徒を保存しました。";
  }, error);
});

function updateSubjectDeleteButton() {
  const form = $("#subject-delete-form");
  form.querySelector("button[type=submit]").disabled = !subjectEditor || !subjectEditor.subject.name
    || form.elements.confirm_name.value !== subjectEditor.subject.name || !form.elements.acknowledged.checked;
}
$("#subject-delete-form").addEventListener("input", updateSubjectDeleteButton);
$("#subject-delete-form").addEventListener("change", updateSubjectDeleteButton);
$("#subject-delete-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!subjectEditor || $("#subject-settings-dialog").dataset.busy) return;
  updateSubjectDeleteButton();
  const form = event.currentTarget;
  if (form.querySelector("button[type=submit]").disabled) return;
  const subject = subjectEditor.subject;
  const token = state.token;
  const version = subjectEditorVersion;
  const confirm_name = form.elements.confirm_name.value;
  subjectAction($("#subject-settings-dialog"), async () => {
    await api("/subjects/" + subject.id, { method: "DELETE", body: { confirm_name } });
    if (token !== state.token || version !== subjectEditorVersion) return;
    $("#subject-settings-dialog").close();
    if (state.group?.id === subject.group_id) await selectGroup(state.group);
    notice("教科を削除しました。");
  }, $(".form-error", form));
});



let channelEditor = null;
let channelEditorVersion = 0;

function showChannelTab(name) {
  const buttons = [...document.querySelectorAll("[data-channel-tab]")];
  const target = buttons.find(button => button.dataset.channelTab === name);
  if (!target || target.hidden || $("#channel-settings-dialog").dataset.busy) return;
  buttons.forEach(button => {
    const active = !button.hidden && button.dataset.channelTab === name;
    button.setAttribute("aria-selected", String(active)); button.tabIndex = active ? 0 : -1;
    $("#channel-panel-" + button.dataset.channelTab).hidden = !active;
  });
  if (name === "members") window.supportterChannelMemberSettings?.show();
}
document.querySelectorAll("[data-channel-tab]").forEach(button => {
  button.addEventListener("click", () => showChannelTab(button.dataset.channelTab));
  button.addEventListener("keydown", event => {
    const direction = {ArrowLeft: -1, ArrowRight: 1}[event.key];
    if (!direction || $("#channel-settings-dialog").dataset.busy) return;
    const buttons = [...document.querySelectorAll("[data-channel-tab]")].filter(item => !item.hidden && !item.disabled);
    const index = buttons.indexOf(button); if (index < 0) return;
    event.preventDefault(); const next = buttons[(index + direction + buttons.length) % buttons.length];
    showChannelTab(next.dataset.channelTab); next.focus();
  });
});

async function openChannelSettings(item) {
  if (state.user?.user_type !== "teacher") return;
  const token = state.token;
  const version = ++channelEditorVersion;
  const dialog = $("#channel-settings-dialog");
  channelEditor = null;
  $("#channel-tab-members").hidden = true;
  window.supportterChannelMemberSettings?.prepare(null);
  dialog.querySelectorAll(".form-error").forEach(target => { target.textContent = ""; });
  $("#channel-settings-content").hidden = true;
  $("#channel-settings-context").textContent = item.subject.name || "教科";
  $("#channel-settings-status").textContent = "設定を読み込んでいます…";
  showChannelTab("general");
  dialog.showModal();
  try {
    const channel = await api("/channels/" + item.id + "/settings");
    if (token !== state.token || version !== channelEditorVersion || !dialog.open) return;
    channelEditor = { channel, item };
    $("#channel-tab-members").hidden = channel.channel_type !== "group";
    window.supportterChannelMemberSettings?.prepare(channel);
    $("#channel-settings-context").textContent = (item.subject.name || "教科") + " / " + channelTypeLabel(channel);
    $("#channel-rename-form").elements.name.value = channel.name || "";
    $("#channel-delete-form").reset();
    $("#channel-delete-form").elements.confirm_name.placeholder = channel.name || "先に名前を設定してください";
    updateChannelDeleteButton();
    $("#channel-settings-status").textContent = "";
    $("#channel-settings-content").hidden = false;
  } catch (error) {
    if (version === channelEditorVersion && dialog.open) {
      $("#channel-settings-status").textContent = "";
      $("#channel-settings-error").textContent = error.message;
    }
  }
}
$("#channel-settings-dialog").addEventListener("cancel", event => {
  if (event.currentTarget.dataset.busy) event.preventDefault();
});
$("#channel-settings-dialog").addEventListener("close", () => {
  channelEditorVersion++;
  channelEditor = null;
  $("#channel-delete-form").reset();
});

async function channelAction(action, errorTarget) {
  const dialog = $("#channel-settings-dialog");
  if (dialog.dataset.busy) return;
  $("#channel-settings-status").textContent = "";
  await subjectAction(dialog, action, errorTarget);
  if (dialog.open) updateChannelDeleteButton();
}

$("#channel-rename-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!channelEditor) return;
  const form = event.currentTarget;
  const { channel, item } = channelEditor;
  const token = state.token;
  const version = channelEditorVersion;
  const name = form.elements.name.value.trim();
  channelAction(async () => {
    const result = await api("/channels/" + channel.id, { method: "PATCH", body: { name } });
    if (token !== state.token || version !== channelEditorVersion) return;
    channelEditor.channel = result;
    Object.assign(item, result);
    const button = document.querySelector('.channel-button[data-channel-id="' + result.id + '"]');
    if (button) $(".channel-label", button).textContent = result.name;
    const settings = document.querySelector('[data-settings-channel-id="' + result.id + '"]');
    if (settings) settings.setAttribute("aria-label", result.name + "のチャネル設定");
    if (state.channel?.id === result.id) {
      Object.assign(state.channel, result);
      $("#channel-name").textContent = (channelSymbol(result) + " ") + result.name;
    }
    form.elements.name.value = result.name;
    $("#channel-delete-form").reset();
    $("#channel-delete-form").elements.confirm_name.placeholder = result.name;
    $("#channel-settings-status").textContent = "チャネル名を変更しました。";
  }, $(".form-error", form));
});

function updateChannelDeleteButton() {
  const form = $("#channel-delete-form");
  form.querySelector("button[type=submit]").disabled = !channelEditor || !channelEditor.channel.name
    || form.elements.confirm_name.value !== channelEditor.channel.name || !form.elements.acknowledged.checked;
}
$("#channel-delete-form").addEventListener("input", updateChannelDeleteButton);
$("#channel-delete-form").addEventListener("change", updateChannelDeleteButton);
$("#channel-delete-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!channelEditor || $("#channel-settings-dialog").dataset.busy) return;
  const form = event.currentTarget;
  updateChannelDeleteButton();
  if (form.querySelector("button[type=submit]").disabled) return;
  const { channel, item } = channelEditor;
  const token = state.token;
  const version = channelEditorVersion;
  const confirm_name = form.elements.confirm_name.value;
  channelAction(async () => {
    await api("/channels/" + channel.id, { method: "DELETE", body: { confirm_name } });
    if (token !== state.token || version !== channelEditorVersion) return;
    $("#channel-settings-dialog").close();
    const button = document.querySelector('.channel-button[data-channel-id="' + channel.id + '"]');
    const row = button?.closest(".channel-row");
    const channelList = row?.parentElement;
    row?.remove();
    if (channelList && !channelList.querySelector(".channel-row")) channelList.append(node("p", "muted", "チャンネルはまだありません。"));
    if (state.channel?.id === channel.id && state.group) await selectGroup(state.group, null, item.subject.id);
    notice("チャネルを削除しました。");
  }, $(".form-error", form));
});



let assignmentEditor = null;
let assignmentEditorVersion = 0;
function showAssignmentTab(name) {
  document.querySelectorAll("[data-assignment-tab]").forEach(button => {
    const active = button.dataset.assignmentTab === name;
    button.setAttribute("aria-selected", String(active));
    button.tabIndex = active ? 0 : -1;
    $("#assignment-panel-" + button.dataset.assignmentTab).hidden = !active;
  });
}
document.querySelectorAll("[data-assignment-tab]").forEach((button, index, buttons) => {
  button.addEventListener("click", () => showAssignmentTab(button.dataset.assignmentTab));
  button.addEventListener("keydown", event => {
    const direction = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!direction) return;
    event.preventDefault();
    const next = buttons[(index + direction + buttons.length) % buttons.length];
    showAssignmentTab(next.dataset.assignmentTab);
    next.focus();
  });
});
async function openAssignmentSettings(item) {
  if (state.user?.user_type !== "teacher") return;
  const token = state.token;
  const version = ++assignmentEditorVersion;
  const dialog = $("#assignment-settings-dialog");
  assignmentEditor = null;
  dialog.querySelectorAll(".form-error").forEach(target => { target.textContent = ""; });
  $("#assignment-settings-content").hidden = true;
  $("#assignment-settings-status").textContent = "課題を読み込んでいます…";
  showAssignmentTab("edit");
  dialog.showModal();
  try {
    const assignment = await api("/assignments/" + item.id);
    if (token !== state.token || version !== assignmentEditorVersion || !dialog.open) return;
    const form = $("#assignment-edit-form");
    form.elements.title.value = assignment.title || "";
    form.elements.description.value = assignment.description || "";
    form.elements.deadline.value = assignment.deadline?.slice(0, 19) || "";
    form.elements.max_points.value = assignment.max_points ?? "";
    assignmentEditor = { assignment, item, initialDeadlineInput: form.elements.deadline.value, initialMaxPointsInput: form.elements.max_points.value };
    $("#assignment-delete-form").reset();
    $("#assignment-delete-form").elements.confirm_title.placeholder = assignment.title || "先にタイトルを設定してください";
    updateAssignmentDeleteButton();
    $("#assignment-settings-status").textContent = "";
    $("#assignment-settings-content").hidden = false;
  } catch (error) {
    if (version === assignmentEditorVersion && dialog.open) {
      $("#assignment-settings-status").textContent = "";
      $("#assignment-settings-error").textContent = error.message;
    }
  }
}
$("#assignment-settings-dialog").addEventListener("cancel", event => { if (event.currentTarget.dataset.busy) event.preventDefault(); });
$("#assignment-settings-dialog").addEventListener("close", () => { assignmentEditorVersion++; assignmentEditor = null; $("#assignment-delete-form").reset(); });
async function assignmentAction(action, errorTarget) {
  const dialog = $("#assignment-settings-dialog");
  if (dialog.dataset.busy) return;
  await subjectAction(dialog, action, errorTarget);
  if (dialog.open) updateAssignmentDeleteButton();
}
$("#assignment-edit-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!assignmentEditor) return;
  const form = event.currentTarget;
  const { assignment, item, initialDeadlineInput, initialMaxPointsInput } = assignmentEditor;
  const token = state.token;
  const version = assignmentEditorVersion;
  const body = { title: form.elements.title.value.trim(), description: form.elements.description.value.trim() || null };
  if (form.elements.max_points.value !== initialMaxPointsInput) body.max_points = form.elements.max_points.value === "" ? null : Number(form.elements.max_points.value);
  if (form.elements.deadline.value !== initialDeadlineInput) body.deadline = form.elements.deadline.value || null;
  assignmentAction(async () => {
    const result = await api("/assignments/" + assignment.id, { method: "PATCH", body });
    if (token !== state.token || version !== assignmentEditorVersion) return;
    Object.assign(item, result);
    const row = document.querySelector('.assignment-row[data-assignment-id="' + result.id + '"]');
    if (row) {
      Object.assign(row.assignmentRecord, result);
      $("h3", row).textContent = result.title || "タイトル未設定";
      $(".description", row).textContent = result.description || "説明はありません。";
      $(".deadline", row).textContent = deadlineText(result);
      $(".deadline", row).classList.toggle("overdue", isOverdue(result));
    }
    $("#assignment-settings-dialog").close();
    if (state.assignment?.id === result.id) await selectAssignment(row?.assignmentRecord || item);
    notice("課題を変更しました。");
  }, $(".form-error", form));
});
function updateAssignmentDeleteButton() {
  const form = $("#assignment-delete-form");
  form.querySelector("button[type=submit]").disabled = !assignmentEditor || !assignmentEditor.assignment.title
    || form.elements.confirm_title.value !== assignmentEditor.assignment.title || !form.elements.acknowledged.checked;
}
$("#assignment-delete-form").addEventListener("input", updateAssignmentDeleteButton);
$("#assignment-delete-form").addEventListener("change", updateAssignmentDeleteButton);
$("#assignment-delete-form").addEventListener("submit", event => {
  event.preventDefault();
  if (!assignmentEditor || $("#assignment-settings-dialog").dataset.busy) return;
  updateAssignmentDeleteButton();
  const form = event.currentTarget;
  if (form.querySelector("button[type=submit]").disabled) return;
  const assignment = assignmentEditor.assignment;
  const token = state.token;
  const version = assignmentEditorVersion;
  const confirm_title = form.elements.confirm_title.value;
  assignmentAction(async () => {
    await api("/assignments/" + assignment.id, { method: "DELETE", body: { confirm_title } });
    if (token !== state.token || version !== assignmentEditorVersion) return;
    $("#assignment-settings-dialog").close();
    document.querySelector('.assignment-row[data-assignment-id="' + assignment.id + '"]')?.remove();
    if (state.assignment?.id === assignment.id) clearDetail();
    if (state.channel?.id === assignment.channel_id && !mainContent.querySelector(".assignment-row")) empty(mainContent, "課題はありません", "右上のボタンから作成できます。", "▤");
    notice("課題を削除しました。");
  }, $(".form-error", form));
});



async function openNotificationTarget(item) {
  const token = state.token;
  const viewVersion = state.viewVersion;
  const groups = await api("/groups");
  if (token !== state.token || viewVersion !== state.viewVersion) return;
  state.groups = groups;
  const group = groups.find(group => group.id === item.group_id);
  if (!group) throw new Error("対象のグループは現在利用できません。");
  await selectGroup(group, item.channel_id, null, item.post_id || null);
  if (token !== state.token || state.channel?.id !== item.channel_id) throw new Error("対象のチャネルは現在利用できません。");
  if (item.assignment_id) {
    const assignment = await api("/assignments/" + item.assignment_id);
    if (token === state.token && state.channel?.id === item.channel_id) {
      await selectAssignment(assignment);
      if (token !== state.token) return;
      if (item.submission_id) {
        const submission = detailPanel.querySelector('[data-submission-id="' + item.submission_id + '"]');
        submission?.scrollIntoView?.({ block: "center" });
        submission?.classList.add("notification-target");
      }
    }
  } else if (item.post_id) {
    const post = mainContent.querySelector('[data-post-id="' + item.post_id + '"]');
    if (!post) throw new Error("この投稿は現在利用できません。");
    if (!window.supportterLivePosts?.scrollToPost(item.post_id)) post.scrollIntoView?.({ block: "center" });
    post.classList.add("notification-target");
    setTimeout(() => post.classList.remove("notification-target"), 2500);
  }
}


if (window.supportterConfig?.siteMode === "static" && !window.supportterConfig.apiBaseUrl && window.supportterConfig.apiProxy !== "php") {
  $("#auth-error").textContent = "公開用APIの接続先が未設定です。画面配置の確認用です。";
  $("#auth-submit").disabled = true; $("#auth-toggle").disabled = true;
} else initializeSession();
