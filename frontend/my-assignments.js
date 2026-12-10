"use strict";

(() => {
  const entrance = document.querySelector("#open-my-assignments");
  if (!entrance) return;
  let active = false, generation = 0, requestVersion = 0, viewVersion = 0;
  let filters = { status: "all", sort: "deadline", q: "" }, offset = 0;
  let list, summary, error, count, previous, next, search, status, sort, form;
  const limit = 30;
  function leave() {
    active = false; generation++; requestVersion++;
    entrance.setAttribute("aria-pressed", "false");
  }
  function stop() { leave(); filters = { status: "all", sort: "deadline", q: "" }; offset = 0; }
  function controls(busy, total = 0) {
    form.querySelectorAll("input, select, button").forEach(element => { element.disabled = busy; });
    previous.disabled = busy || offset === 0;
    next.disabled = busy || offset + limit >= total;
    list.setAttribute("aria-busy", String(busy));
  }
  async function load() {
    if (!active) return;
    const token = state.token, gen = generation, request = ++requestVersion;
    const valid = () => active && generation === gen && request === requestVersion && state.token === token && state.viewVersion === viewVersion;
    controls(true); error.textContent = ""; count.textContent = "";
    list.replaceChildren(node("p", "loading", "課題を読み込んでいます…"));
    try {
      const query = new URLSearchParams({ ...filters, limit: String(limit), offset: String(offset) });
      const data = await api("/me/assignments?" + query);
      if (!valid()) return;
      if (data.total > 0 && offset >= data.total) {
        offset = Math.floor((data.total - 1) / limit) * limit;
        await load(); return;
      }
      summary.textContent = "全教科 " + data.summary.total + "件 / 未提出 " + data.summary.not_submitted + "件 / 提出済み " + data.summary.submitted + "件 / 返却済み " + data.summary.returned + "件";
      count.textContent = data.total ? (offset + 1) + "〜" + (offset + data.items.length) + "件 / " + data.total + "件" : "0件";
      list.replaceChildren();
      const labels = { not_submitted: "未提出", submitted: "提出済み", returned: "返却済み" };
      data.items.forEach(item => {
        const button = node("button", "my-assignment-row");
        button.type = "button"; button.dataset.myAssignmentId = String(item.id);
        const heading = node("div", "my-assignment-heading");
        heading.append(node("strong", "", item.title || "タイトル未設定"), node("span", "badge " + item.status, labels[item.status]));
        const location = node("span", "my-assignment-location", [item.group_name, item.subject_name, item.channel_name].filter(Boolean).join(" / "));
        const due = node("span", "deadline", deadlineText(item));
        if (item.status === "not_submitted" && isOverdue(item)) { due.classList.add("overdue"); due.append(" / 期限超過・提出可"); }
        button.append(heading, location, due);
        if (item.submitted_at) button.append(node("small", "muted", "最新提出 " + displayDate(item.submitted_at) + (item.is_late ? " / 締切後提出" : "")));
        if (item.returned_at) button.append(node("small", "my-assignment-returned", "返却 " + displayDate(item.returned_at) + (item.score == null ? "" : " / " + item.score + " / " + item.score_max_points + "点")));
        button.addEventListener("click", async () => {
          if (button.disabled || !valid()) return;
          button.disabled = true;
          try {
            await openNotificationTarget({ ...item, assignment_id: item.id });
          } catch (failure) { if (token === state.token) notice(failure.message, true); }
          finally { if (button.isConnected && token === state.token) button.disabled = false; }
        });
        list.append(button);
      });
      if (!data.items.length) list.append(node("p", "my-assignment-empty muted", data.summary.total ? "条件に合う課題はありません。" : "所属する教科に課題はありません。"));
      controls(false, data.total);
    } catch (failure) {
      if (valid()) {
        error.textContent = failure.message; list.replaceChildren(); controls(false);
      }
    }
  }
  async function open() {
    if (!state.user || state.user.user_type !== "student" || !state.token) return;
    window.supportterMobile?.showContent("assignments");
    window.supportterLivePosts?.stop();
    window.supportterLearningProgress?.leave();
    window.supportterLearningFeedback?.leave();
    window.supportterSearch?.leave();
    document.querySelector("#search-this-channel").hidden = true;
    leave(); active = true; viewVersion = ++state.viewVersion;
    entrance.setAttribute("aria-pressed", "true");
    state.channel = null;
    window.supportterPostFiles?.resetComposer(null);
    window.supportterImages?.clear();
    clearDetail(); notice("");
    document.querySelectorAll(".channel-button").forEach(button => { button.classList.remove("active"); button.setAttribute("aria-current", "false"); });
    document.querySelector("#post-form").hidden = true;
    document.querySelector("#new-assignment").hidden = true;
    document.querySelector("#subject-name").textContent = "すべての教科";
    document.querySelector("#channel-name").textContent = "自分の課題";
    const container = node("section", "my-assignments");
    container.setAttribute("aria-label", "自分の課題一覧");
    summary = node("p", "my-assignments-summary muted"); summary.setAttribute("role", "status");
    form = node("form", "my-assignment-tools");
    const searchLabel = node("label", "", "課題・グループ・教科を検索");
    search = node("input", "my-assignment-search"); search.type = "search"; search.maxLength = 200; search.value = filters.q;
    searchLabel.append(search);
    const statusLabel = node("label", "", "状況");
    status = node("select", "my-assignment-status");
    [["all", "すべて"], ["not_submitted", "未提出"], ["submitted", "提出済み"], ["returned", "返却済み"]].forEach(([value, label]) => status.add(new Option(label, value)));
    status.value = filters.status; statusLabel.append(status);
    const sortLabel = node("label", "", "並び順");
    sort = node("select", "my-assignment-sort"); sort.add(new Option("締切が早い順", "deadline")); sort.add(new Option("新しい順", "newest")); sort.value = filters.sort; sortLabel.append(sort);
    const submit = node("button", "quiet-button", "検索"); submit.type = "submit";
    form.append(searchLabel, statusLabel, sortLabel, submit);
    function applyFilters(event) {
      event.preventDefault(); filters = { q: search.value.trim(), status: status.value, sort: sort.value }; offset = 0; load();
    }
    form.addEventListener("submit", applyFilters); status.addEventListener("change", applyFilters); sort.addEventListener("change", applyFilters);
    error = node("p", "form-error my-assignments-error"); error.setAttribute("role", "alert");
    list = node("div", "my-assignment-list");
    const pagination = node("div", "my-assignment-pagination");
    count = node("span", "muted"); previous = node("button", "quiet-button my-assignments-previous", "前へ"); next = node("button", "quiet-button my-assignments-next", "次へ");
    previous.type = next.type = "button";
    previous.addEventListener("click", () => { offset = Math.max(0, offset - limit); load(); });
    next.addEventListener("click", () => { offset += limit; load(); });
    pagination.append(count, previous, next);
    container.append(summary, form, error, list, pagination);
    mainContent.replaceChildren(container);
    await load();
  }
  entrance.addEventListener("click", open);
  window.supportterMyAssignments = { open, leave, stop, refresh: load, isActive: () => active };
})();
