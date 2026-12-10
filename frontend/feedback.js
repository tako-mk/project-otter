"use strict";

window.supportterFeedback = {
  async mount(section, submission, current, onUpdate) {
    const token = state.token;
    const teacher = state.user.user_type === "teacher";
    const valid = () => token === state.token && current() && section.isConnected;
    const box = node("section", "submission-feedback");
    box.setAttribute("aria-label", "提出へのフィードバック");
    const heading = node("div", "feedback-heading");
    const title = node("strong", "", "フィードバック");
    const reload = node("button", "quiet-button feedback-reload", "更新");
    reload.type = "button";
    heading.append(title, reload);
    const published = node("div", "feedback-published");
    const message = node("p", "feedback-message muted");
    message.setAttribute("role", "status");
    const error = node("p", "form-error");
    error.setAttribute("role", "alert");
    box.append(heading, published);
    let record = null, busy = false, loaded = false, input, scoreInput, save, send;
    if (teacher) {
      const label = node("label", "feedback-label", "教員用コメント（下書き）");
      input = node("textarea", "feedback-comment");
      input.rows = 4; input.maxLength = 10000;
      input.placeholder = "提出内容へのコメントを入力";
      label.append(input);
      const scoreLabel = node("label", "feedback-score-label", "点数（下書き・省略可）");
      scoreInput = node("input", "feedback-score");
      scoreInput.type = "number"; scoreInput.min = "0"; scoreInput.step = "1";
      scoreLabel.append(scoreInput);
      box.append(scoreLabel);
      scoreInput.addEventListener("input", controls);
      const actions = node("div", "feedback-actions");
      save = node("button", "quiet-button feedback-save", "下書きを保存");
      send = node("button", "primary compact feedback-return", "返却する");
      save.type = send.type = "button";
      actions.append(save, send);
      box.append(label, node("p", "muted feedback-help", "下書きは生徒に表示されません。保存後に返却すると生徒へ公開・通知します。"), actions);
      input.addEventListener("input", controls);
      save.addEventListener("click", () => mutate(false));
      send.addEventListener("click", () => mutate(true));
    }
    box.append(message, error);
    section.append(box);
    function scoreValue() { return scoreInput?.value === "" ? null : Number(scoreInput?.value); }
    function dirty() {
      return input.value.trim() !== (record?.draft_comment || "") || scoreValue() !== (record?.draft_score ?? null)
        || (scoreValue() !== null && record?.draft_max_points !== record?.assignment_max_points);
    }
    function controls() {
      reload.disabled = busy;
      if (!teacher) return;
      input.disabled = busy || !loaded;
      const comment = input.value.trim();
      scoreInput.disabled = busy || !loaded || record?.assignment_max_points == null;
      const changed = dirty();
      save.disabled = busy || !loaded || !changed;
      send.disabled = busy || !loaded || changed || (!comment && scoreValue() === null) || (record?.returned_at && record.comment === (comment || null) && (record.score ?? null) === scoreValue() && (scoreValue() === null || record.max_points === record.assignment_max_points));
      send.textContent = record?.returned_at ? "再返却する" : "返却する";
    }
    function render() {
      published.replaceChildren();
      if (record.returned_at) {
        published.append(node("p", "feedback-returned-meta", "返却済み / " + (record.reviewer_username || "教員") + " / " + displayDate(record.returned_at)), node("p", "feedback-text", record.comment || "（コメントなし）"));
      } else published.append(node("p", "muted", teacher ? "まだ返却していません。" : "フィードバックはまだ返却されていません。"));
      if (record.returned_at && record.score != null) published.append(node("p", "feedback-points", record.score + " / " + record.max_points + " 点"));
      if (teacher) {
        input.value = record.draft_comment || "";
        scoreInput.value = record.draft_score ?? "";
        scoreInput.max = record.assignment_max_points ?? "";
        scoreInput.placeholder = record.assignment_max_points == null ? "点数評価なし" : "0〜" + record.assignment_max_points + "点";
      }
      onUpdate?.(record);
      controls();
    }
    async function load() {
      if (busy) return;
      busy = true; error.textContent = ""; message.textContent = "読み込んでいます…"; controls();
      try {
        const data = await api("/submissions/" + submission.id + "/feedback" + (teacher ? "/draft" : ""));
        if (!valid()) return;
        record = data; loaded = true; render(); message.textContent = "";
        if (!teacher && record.notification_through_id && valid()) {
          await api("/submissions/" + submission.id + "/feedback/read", { method: "POST", body: { through_id: record.notification_through_id } });
          if (valid()) window.supportterNotifications?.refresh();
        }
      } catch (failure) {
        if (valid()) { error.textContent = failure.message; message.textContent = ""; }
      } finally { if (valid()) { busy = false; controls(); } }
    }
    async function mutate(returning) {
      if (busy || !loaded) return;
      const comment = input.value.trim();
      const score = scoreValue();
      if (scoreInput.validity.badInput || (score !== null && (!Number.isInteger(score) || score < 0 || record.assignment_max_points == null || score > record.assignment_max_points))) {
        error.textContent = "点数は0点から満点までの整数で入力してください。";
        return;
      }
      if (returning && ((!comment && score === null) || dirty())) return;
      busy = true; error.textContent = ""; message.textContent = ""; controls();
      try {
        const data = await api("/submissions/" + submission.id + "/feedback/" + (returning ? "return" : "draft"), {
          method: returning ? "POST" : "PUT", body: returning ? { version: record.version } : { version: record.version, comment: comment || null, score, max_points: record.assignment_max_points ?? null },
        });
        if (!valid()) return;
        record = data; render(); message.textContent = returning ? "生徒に返却し、通知しました。" : "下書きを保存しました。";
      } catch (failure) { if (valid()) error.textContent = failure.message; }
      finally { if (valid()) { busy = false; controls(); } }
    }
    reload.addEventListener("click", () => {
      if (teacher && loaded && dirty() && !window.confirm("未保存のコメントを破棄して読み直しますか？")) return;
      load();
    });
    controls();
    await load();
  },
};
