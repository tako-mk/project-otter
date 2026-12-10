"use strict";

(() => {
  const dialog = document.querySelector("#channel-settings-dialog");
  const form = document.querySelector("#channel-settings-members-form");
  if (!dialog || !form) return;
  const search = document.querySelector("#channel-settings-member-search"), list = document.querySelector("#channel-settings-member-list");
  const status = document.querySelector("#channel-settings-member-status"), count = document.querySelector("#channel-settings-member-count");
  const stale = document.querySelector("#channel-settings-inactive-members"), error = form.querySelector(".form-error");
  const reload = document.querySelector("#reload-channel-members"), save = form.querySelector("button[type=submit]");
  let channel = null, data = null, busy = false, version = 0;
  const selected = new Set();
  function controls() {
    const locked = busy || Boolean(dialog.dataset.busy);
    save.disabled = locked || !data; reload.disabled = locked; search.disabled = locked || !data;
    list.querySelectorAll("input").forEach(input => { input.disabled = locked || input.dataset.automatic === "true"; });
  }
  function render() {
    list.replaceChildren();
    if (!data) { count.textContent = ""; stale.hidden = true; controls(); return; }
    const query = search.value.trim().toLocaleLowerCase();
    const candidates = [...data.candidates].sort((a,b) => Number(b.automatic)-Number(a.automatic) || a.username.localeCompare(b.username) || a.user_id-b.user_id);
    candidates.filter(member => member.username.toLocaleLowerCase().includes(query)).forEach(member => {
      const label = node("label", "channel-member-option"), input = node("input", ""); input.type = "checkbox";
      input.dataset.memberId = String(member.user_id); input.dataset.automatic = String(member.automatic);
      input.checked = member.automatic || selected.has(member.user_id);
      const text = node("span", "", member.username); text.append(node("small", "muted", member.automatic ? "教員・自動参加" : "生徒"));
      label.append(input, text); list.append(label);
      input.addEventListener("change", () => {
        if (input.checked && selected.size >= 100) { input.checked = false; error.textContent = "選択できる参加メンバーは100人までです。"; return; }
        if (input.checked) selected.add(member.user_id); else selected.delete(member.user_id);
        error.textContent = ""; status.textContent = ""; updateCount(); controls();
      });
    });
    if (!list.children.length) list.append(node("p", "muted", "条件に合うメンバーはいません。"));
    const eligible = new Set(data.candidates.map(member => member.user_id));
    const inactive = data.member_ids.filter(id => !eligible.has(id)).length;
    stale.hidden = !inactive; stale.textContent = inactive ? "現在クラス・教科に参加していない記録が" + inactive + "件あります。保存時に参加メンバーから解除します。" : "";
    updateCount(); controls();
  }
  function updateCount() { count.textContent = "選択メンバー " + selected.size + "人 / 教員 " + data.candidates.filter(member => member.automatic).length + "人が自動参加"; }
  function apply(result) {
    if (result.channel_id !== channel.id) throw new Error("取得したチャネルが異なります。画面を開き直してください。");
    data = result; selected.clear();
    const eligible = new Set(result.candidates.filter(member => !member.automatic).map(member => member.user_id));
    result.member_ids.forEach(id => { if (eligible.has(id)) selected.add(id); }); render();
  }
  function prepare(next) {
    version++; channel = next; data = null; busy = false; selected.clear(); search.value = "";
    status.textContent = ""; error.textContent = ""; render();
  }
  async function load() {
    if (!channel || channel.channel_type !== "group" || busy || dialog.dataset.busy || !dialog.open) return;
    busy = true; controls(); error.textContent = ""; status.textContent = "参加メンバーを読み込んでいます…";
    const gen = version, token = state.token, id = channel.id;
    const valid = () => dialog.open && version === gen && token === state.token && channel?.id === id;
    try { const result = await api("/channels/" + id + "/members"); if (valid()) { apply(result); status.textContent = ""; } }
    catch (failure) { if (valid()) { error.textContent = failure.message; status.textContent = data ? "現在の選択は保持しています。" : "参加メンバーを取得できませんでした。"; } }
    finally { if (valid()) { busy = false; controls(); } }
  }
  form.addEventListener("submit", async event => {
    event.preventDefault(); if (!channel || !data || busy || dialog.dataset.busy) return;
    const gen = version, token = state.token, id = channel.id;
    const valid = () => dialog.open && version === gen && token === state.token && channel?.id === id;
    const payload = {member_ids: [...selected], expected_member_ids: [...data.member_ids]};
    busy = true; controls(); error.textContent = ""; status.textContent = "メンバーを保存しています…";
    await channelAction(async () => {
      const result = await api("/channels/" + id + "/members", {method: "PUT", body: payload});
      if (!valid()) return; apply(result); status.textContent = "参加メンバーを更新しました。";
    }, error);
    if (valid()) { busy = false; if (error.textContent) status.textContent = "選択は保持しています。確認して再試行してください。"; controls(); }
  });
  reload.addEventListener("click", load); search.addEventListener("input", render);
  dialog.addEventListener("close", () => prepare(null));
  window.supportterChannelMemberSettings = {prepare, show: () => { if (!data) load(); }};
})();
