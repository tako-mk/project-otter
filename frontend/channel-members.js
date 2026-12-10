"use strict";

(() => {
  const dialog = document.querySelector("#channel-dialog"), form = document.querySelector("#channel-form");
  if (!dialog || !form) return;
  const type = form.elements.channel_type, picker = document.querySelector("#channel-member-picker");
  const list = document.querySelector("#channel-member-list"), search = document.querySelector("#channel-member-search");
  const status = document.querySelector("#channel-member-status"), error = document.querySelector("#channel-member-error"), retry = document.querySelector("#retry-channel-members");
  const submit = form.querySelector("button[type=submit]"), selected = new Set();
  let subject = null, groupId = null, members = null, busy = false, version = 0;
  function controls() { submit.disabled = Boolean(form.dataset.busy) || (type.value === "group" && (busy || !members || selected.size === 0)); }
  function render() {
    list.replaceChildren();
    const query = search.value.trim().toLocaleLowerCase();
    (members || []).filter(member => member.username.toLocaleLowerCase().includes(query)).forEach(member => {
      const automatic = member.user_type === "teacher" && member.subject_ids.includes(subject.id);
      const label = node("label", "channel-member-option"), input = node("input", ""); input.type = "checkbox";
      input.checked = automatic || selected.has(member.user_id); input.disabled = automatic || busy;
      input.dataset.memberId = String(member.user_id);
      const text = node("span", "", member.username), detail = node("small", "muted", automatic ? "教員・自動参加" : member.subject_ids.includes(subject.id) ? (member.user_type === "teacher" ? "教員" : "生徒") : "この教科には未参加");
      text.append(detail); label.append(input, text); list.append(label);
      input.addEventListener("change", () => {
        if (input.checked && selected.size >= 100) { input.checked = false; error.textContent = "選択できる参加メンバーは100人までです。"; return; }
        if (input.checked) selected.add(member.user_id); else selected.delete(member.user_id);
        status.textContent = "参加メンバー " + selected.size + "人を選択（教員の自動参加を除く）"; error.textContent = ""; controls();
      });
    });
    if (members && !list.children.length) list.append(node("p", "muted", "条件に合うメンバーはいません。"));
    if (members) status.textContent = "参加メンバー " + selected.size + "人を選択（教員の自動参加を除く）";
    controls();
  }
  async function load() {
    if (!subject || !dialog.open || busy) return;
    busy = true; error.textContent = ""; retry.hidden = true; status.textContent = "クラスのメンバーを読み込んでいます…"; controls();
    const gen = version, token = state.token, currentSubject = subject.id;
    const valid = () => gen === version && token === state.token && dialog.open && state.dialogSubject?.id === currentSubject && state.group?.id === groupId;
    try {
      const result = await api("/groups/" + groupId + "/members");
      if (!valid()) return;
      members = result.filter(member => ["student", "teacher"].includes(member.user_type) && member.subject_ids.includes(subject.id)); render();
    } catch (failure) {
      if (valid()) { members = null; error.textContent = failure.message; status.textContent = "参加メンバーを読み込めませんでした。"; retry.hidden = false; }
    } finally { if (valid()) { busy = false; render(); } }
  }
  function showType() { picker.hidden = type.value !== "group"; controls(); if (!picker.hidden && !members && !busy) load(); }
  function prepare(nextSubject, nextGroupId) {
    version++; subject = nextSubject; groupId = nextGroupId; members = null; busy = false; selected.clear();
    search.value = ""; list.replaceChildren(); error.textContent = ""; status.textContent = ""; retry.hidden = true; picker.hidden = true; controls();
  }
  function payload() {
    if (type.value !== "group") return {};
    if (!members || busy || selected.size === 0) throw new Error("参加メンバーを1人以上選択してください。");
    if (subject?.id !== state.dialogSubject?.id || groupId !== state.group?.id) throw new Error("作成先の教科が変わりました。画面を開き直してください。");
    return {member_ids: [...selected]};
  }
  type.addEventListener("change", showType); search.addEventListener("input", render); retry.addEventListener("click", load);
  dialog.addEventListener("close", () => { version++; subject = null; groupId = null; members = null; busy = false; selected.clear(); list.replaceChildren(); });
  window.supportterChannelMembers = {prepare, payload};
})();
