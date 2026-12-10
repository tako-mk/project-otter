"use strict";

(() => {
  const form = document.querySelector("#group-search-form"), input = document.querySelector("#group-search-query");
  const contextButton = document.querySelector("#search-this-channel"), suggestions = document.querySelector("#search-channel-options");
  if (!form || !input || !contextButton) return;
  let group = null, active = false, generation = 0, requestVersion = 0, viewVersion = 0, offset = 0;
  let list, error, count, previous, next, scope, submittedQuery = "";
  const remembered = new Map();
  const limit = 30;
  function leave() { active = false; generation++; requestVersion++; form.removeAttribute("aria-busy"); form.querySelector("button").disabled = false; }
  function setGroup(value) {
    leave(); group = value;
    form.hidden = !group; input.value = group ? remembered.get(group.id) || "" : "";
    suggestions.replaceChildren();
    document.querySelector("#group-search-label").textContent = group ? group.name + " 内を検索" : "クラス内を検索";
  }
  function stop() { remembered.clear(); setGroup(null); contextButton.hidden = true; }
  async function options() {
    if (!group) return [];
    const token = state.token, id = group.id;
    const data = await api("/groups/" + id + "/search/channels");
    if (token !== state.token || group?.id !== id) return [];
    suggestions.replaceChildren();
    data.forEach(channel => { const option = node("option", ""); option.value = channel.query_token; option.label = [channel.subject_name, channel.name].filter(Boolean).join(" / "); suggestions.append(option); });
    return data;
  }
  input.addEventListener("focus", () => { options().catch(() => {}); });
  input.addEventListener("input", () => { if (group) remembered.set(group.id, input.value); });
  async function load() {
    if (!active || !group) return;
    const id = group.id, token = state.token, gen = generation, version = ++requestVersion;
    const valid = () => active && generation === gen && requestVersion === version && state.token === token && state.viewVersion === viewVersion && group?.id === id;
    form.setAttribute("aria-busy", "true"); form.querySelector("button").disabled = true;
    previous.disabled = next.disabled = true;
    error.textContent = ""; list.replaceChildren(node("p", "loading", "検索しています…"));
    try {
      const params = new URLSearchParams({ q: submittedQuery, offset: String(offset), limit: String(limit) });
      const data = await api("/groups/" + id + "/search?" + params);
      if (!valid()) return;
      if (data.total > 0 && offset >= data.total) { offset = Math.floor((data.total - 1) / limit) * limit; await load(); return; }
      scope.textContent = group.name + (data.channel ? " / " + [data.channel.subject_name, data.channel.name].filter(Boolean).join(" / ") : " / すべてのチャネル") + (data.keywords.length ? " / " + data.keywords.join(" ") : "");
      count.textContent = data.total ? (offset + 1) + "〜" + (offset + data.items.length) + "件 / " + data.total + "件" : "0件";
      list.replaceChildren();
      data.items.forEach(item => {
        const row = node("button", "post-search-result"); row.type = "button"; row.dataset.searchPostId = String(item.post_id);
        const heading = node("div", "post-search-heading");
        heading.append(node("strong", "", item.username || "不明なユーザー"), node("time", "", displayDate(item.created_at)));
        row.append(node("span", "search-location", [item.subject_name, item.channel_name].filter(Boolean).join(" / ")), heading,
          node("p", "search-excerpt", item.content_excerpt || "（ファイルのみの投稿）"));
        item.files.forEach(file => row.append(node("small", "search-file-name", "添付: " + (file.filename || "ファイル"))));
        row.append(node("span", "search-jump", "投稿へ移動 →"));
        row.addEventListener("click", async () => {
          if (!valid() || row.disabled) return;
          row.disabled = true;
          try { await openNotificationTarget(item); }
          catch (failure) { if (token === state.token) notice(failure.message, true); }
          finally { if (row.isConnected) row.disabled = false; }
        });
        list.append(row);
      });
      if (!data.items.length) list.append(node("p", "search-empty muted", "一致する投稿・添付ファイルはありません。"));
      previous.disabled = offset === 0; next.disabled = offset + limit >= data.total;
    } catch (failure) {
      if (valid()) { error.textContent = failure.message; list.replaceChildren(); count.textContent = ""; }
    } finally {
      if (valid()) { form.removeAttribute("aria-busy"); form.querySelector("button").disabled = false; }
    }
  }
  async function open() {
    if (!group || !state.token) return;
    window.supportterMobile?.showContent("search");
    window.supportterLivePosts?.stop();
    window.supportterLearningProgress?.leave();
    window.supportterLearningFeedback?.leave();
    leave(); active = true; offset = 0; submittedQuery = input.value.trim(); remembered.set(group.id, input.value);
    viewVersion = ++state.viewVersion;
    window.supportterMyAssignments?.leave(); window.supportterPostFiles?.resetComposer(null); window.supportterImages?.clear();
    state.channel = null; clearDetail(); notice("");
    document.querySelector("#post-form").hidden = true; document.querySelector("#new-assignment").hidden = true; contextButton.hidden = true;
    document.querySelector("#subject-name").textContent = group.name + " / クラス内検索";
    document.querySelector("#channel-name").textContent = "検索結果";
    document.querySelectorAll(".channel-button").forEach(button => { button.classList.remove("active"); button.setAttribute("aria-current", "false"); });
    const panel = node("section", "post-search"); panel.setAttribute("aria-label", "クラス内の投稿検索結果");
    scope = node("p", "search-scope muted", group.name); error = node("p", "form-error search-error"); error.setAttribute("role", "alert");
    list = node("div", "post-search-results");
    const pagination = node("div", "search-pagination");
    count = node("span", "muted"); count.setAttribute("role", "status");
    previous = node("button", "quiet-button search-previous", "前へ"); next = node("button", "quiet-button search-next", "次へ"); previous.type = next.type = "button";
    previous.addEventListener("click", () => { offset = Math.max(0, offset - limit); load(); });
    next.addEventListener("click", () => { offset += limit; load(); });
    pagination.append(count, previous, next);
    panel.append(scope, node("p", "muted search-help", "channel:チャネル名 で絞り込み。スペースを含む名前は引用符で囲みます。フィルターを外すとクラス全体を検索します。"), error, list, pagination);
    mainContent.replaceChildren(panel);
    await load();
  }
  form.addEventListener("submit", event => { event.preventDefault(); open(); });
  contextButton.addEventListener("click", async () => {
    const channel = state.channel, token = state.token, id = group?.id, version = state.viewVersion;
    if (!channel || !group || contextButton.disabled) return;
    contextButton.disabled = true;
    try {
      const choices = await options();
      if (token !== state.token || group?.id !== id || state.viewVersion !== version) return;
      const selected = choices.find(choice => choice.id === channel.id);
      if (!selected) throw new Error("このチャネルは現在検索できません。");
      input.value = selected.query_token + " "; remembered.set(id, input.value);
      await open(); input.focus(); input.setSelectionRange(input.value.length, input.value.length);
    } catch (failure) { if (token === state.token) notice(failure.message, true); }
    finally { contextButton.disabled = false; }
  });
  window.supportterSearch = { setGroup, leave, stop, isActive: () => active, refresh: load };
})();
