"use strict";

(() => {
  const entrance = document.querySelector("#open-learning-progress");
  if (!entrance) return;
  let active = false, generation = 0, request = 0, view = 0, selected = "";
  let content, error, select, status;
  function leave() { active = false; generation++; request++; entrance.setAttribute("aria-pressed", "false"); }
  function stop() { leave(); selected = ""; }
  function button(text, action, className = "quiet-button") {
    const item = node("button", className, text); item.type = "button"; item.addEventListener("click", action); return item;
  }
  function openAssignment(item) {
    const token = state.token, gen = generation;
    return async event => {
      const target = event.currentTarget; if (!active || generation !== gen || target.disabled) return;
      target.disabled = true;
      try { await openNotificationTarget({ ...item, assignment_id: item.id }); }
      catch (failure) { if (token === state.token) notice(failure.message, true); }
      finally { if (target.isConnected && token === state.token) target.disabled = false; }
    };
  }
  function metric(label, value, detail) {
    const card = node("article", "progress-stat"); card.append(node("span", "muted", label), node("strong", "", value));
    if (detail) card.append(node("small", "muted", detail)); return card;
  }
  const rate = value => value == null ? "—" : value + "%";
  function render(data) {
    content.replaceChildren();
    const summary = data.summary, cards = node("div", "progress-stats");
    cards.append(metric("提出率", rate(summary.submission_rate), summary.submitted + " / " + summary.assignments + "課題"),
      metric("未提出", summary.unsubmitted + "件", "うち期限超過 " + summary.overdue + "件"),
      metric("締切後の提出", summary.late_submissions + "件", "各課題の最新提出で判定"),
      metric("平均得点率", rate(summary.average_score_rate), "点数返却済み " + summary.graded + "課題")); content.append(cards);
    content.append(node("p", "muted progress-note", "現在所属する教科の全期間を集計しています。再提出は最新の提出だけを使います。平均得点率は各課題の得点率の平均で、未提出・点数未返却の課題は含みません。"));
    if (!summary.assignments) content.append(node("p", "progress-empty muted", "所属する教科に課題はありません。"));
    const subjects = node("section", "progress-subjects"); subjects.append(node("h3", "", "教科別の学習状況"));
    data.subjects.filter(item => !selected || String(item.subject_id) === selected).forEach(item => {
      const card = node("article", "progress-subject");
      const heading = button((item.subject_name || "教科名未設定") + " / " + item.group_name, () => { selected = String(item.subject_id); select.value = selected; load(); }, "progress-subject-name");
      card.append(heading, node("p", "", "提出 " + item.submitted + " / " + item.assignments + "件（" + rate(item.submission_rate) + "）"));
      const meter = node("meter", "progress-meter"); meter.min = 0; meter.max = 100; meter.value = item.submission_rate ?? 0; meter.setAttribute("aria-label", "提出率 " + rate(item.submission_rate));
      card.append(meter, node("p", "muted", "未提出 " + item.unsubmitted + "件 / 期限超過 " + item.overdue + "件 / 締切後提出 " + item.late_submissions + "件"),
        node("p", "", "平均得点率 " + rate(item.average_score_rate) + "（点数返却済み " + item.graded + "課題）")); subjects.append(card);
    }); content.append(subjects);
    const scores = node("section", "progress-scores"); scores.append(node("h3", "", "返却された点数の推移"),
      node("p", "muted", "返却が古い順。最新30件を表示します（全" + data.scores_total + "件）。満点が異なる課題は得点率で比較できます。"));
    const scoreList = node("ol", "progress-score-list");
    data.scores.forEach(item => {
      const row = node("li", "progress-score-row");
      row.append(button(item.title || "タイトル未設定", openAssignment(item), "quiet-button progress-assignment-link"),
        node("small", "muted", (item.subject_name || "教科") + " / " + displayDate(item.returned_at)),
        node("strong", "", item.score + " / " + item.max_points + "点（" + item.score_rate + "%）"));
      const track = node("div", "progress-score-track"), bar = node("span", "progress-score-bar"); bar.style.width = item.score_rate + "%"; track.setAttribute("aria-hidden", "true"); track.append(bar); row.append(track); scoreList.append(row);
    }); scores.append(scoreList);
    if (!data.scores.length) scores.append(node("p", "muted", "点数が返却された最新提出はまだありません。未返却の点数や以前の提出の点数は表示しません。")); content.append(scores);
    const missing = node("section", "progress-missing"); missing.append(node("h3", "", "未提出の課題"), node("p", "muted", "締切が早い順に20件まで表示します。締切後も提出できます。"));
    data.unsubmitted.forEach(item => {
      const row = button(item.title || "タイトル未設定", openAssignment(item), "my-assignment-row progress-missing-row");
      row.append(node("small", "muted", item.group_name + " / " + (item.subject_name || "教科")), node("span", isOverdue(item) ? "overdue" : "deadline", deadlineText(item) + (isOverdue(item) ? " / 期限超過・提出可" : ""))); missing.append(row);
    });
    if (!data.unsubmitted.length) missing.append(node("p", "muted", summary.assignments ? "未提出の課題はありません。" : "課題が登録されるとここに表示します。"));
    if (data.unsubmitted_total > data.unsubmitted.length) missing.append(button("自分の課題一覧ですべて確認", () => window.supportterMyAssignments?.open()));
    content.append(missing); status.textContent = "集計時点: " + displayDate(data.as_of);
  }
  async function load() {
    if (!active) return;
    const gen = generation, req = ++request, token = state.token;
    const valid = () => active && generation === gen && request === req && token === state.token && view === state.viewVersion;
    error.textContent = ""; status.textContent = "学習状況を読み込んでいます…"; select.disabled = true; content.setAttribute("aria-busy", "true");
    content.replaceChildren();
    try {
      const data = await api("/me/learning-progress" + (selected ? "?subject_id=" + encodeURIComponent(selected) : ""));
      if (!valid()) return;
      select.replaceChildren(new Option("すべての教科", ""));
      data.subjects.forEach(item => select.add(new Option((item.subject_name || "教科名未設定") + " / " + item.group_name, String(item.subject_id)))); select.value = selected;
      render(data);
    } catch (failure) { if (valid()) { error.textContent = failure.message; status.textContent = "取得できませんでした。教科を選び直すか、更新ボタンから再試行してください。"; } }
    finally { if (valid()) { select.disabled = false; content.setAttribute("aria-busy", "false"); } }
  }
  async function open() {
    if (!state.user || state.user.user_type !== "student" || !state.token) return;
    window.supportterMobile?.showContent("progress");
    leave(); selected = ""; active = true; view = ++state.viewVersion;
    window.supportterLivePosts?.stop(); window.supportterLearningFeedback?.leave(); window.supportterSearch?.leave(); window.supportterMyAssignments?.leave();
    window.supportterPostFiles?.resetComposer(null); window.supportterImages?.clear(); state.channel = null; clearDetail(); notice("");
    entrance.setAttribute("aria-pressed", "true");
    document.querySelectorAll(".channel-button").forEach(item => { item.classList.remove("active"); item.setAttribute("aria-current", "false"); });
    ["#post-form", "#new-assignment", "#search-this-channel"].forEach(id => { document.querySelector(id).hidden = true; });
    document.querySelector("#subject-name").textContent = "学習状況"; document.querySelector("#channel-name").textContent = "自分の学習状況";
    const panel = node("section", "learning-progress"); panel.setAttribute("aria-label", "自分の学習状況");
    const tools = node("div", "progress-tools"), label = node("label", "", "教科"); select = node("select", "progress-subject-filter"); select.add(new Option("すべての教科", "")); label.append(select);
    tools.append(label, button("AIフィードバックを開く", () => window.supportterLearningFeedback?.open()), button("自分の課題を開く", () => window.supportterMyAssignments?.open()));
    status = node("p", "muted progress-status"); status.setAttribute("role", "status"); error = node("p", "form-error"); error.setAttribute("role", "alert"); content = node("div", "progress-content");
    panel.append(tools, status, error, content); mainContent.replaceChildren(panel); select.addEventListener("change", () => { selected = select.value; load(); }); await load();
  }
  entrance.addEventListener("click", open);
  window.supportterLearningProgress = { open, leave, stop, refresh: load, isActive: () => active };
})();
