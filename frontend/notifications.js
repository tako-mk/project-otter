"use strict";

(() => {
  const bell = document.querySelector("#open-notifications");
  const dialog = document.querySelector("#notifications-dialog");
  if (!bell || !dialog) return;
  const badge = document.querySelector("#notification-unread-count");
  const list = document.querySelector("#notifications-list");
  const status = document.querySelector("#notifications-status");
  const error = document.querySelector("#notifications-error");
  const unreadOnly = document.querySelector("#notifications-unread-only");
  const refresh = document.querySelector("#refresh-notifications");
  const readAll = document.querySelector("#read-all-notifications");
  const more = document.querySelector("#more-notifications");
  let generation = 0, userId = null, timer = null, pendingSummary = null;
  let summary = { unread_count: 0, latest_id: 0, channels: [] };
  let items = [], nextBeforeId = null, listVersion = 0, listBusy = false, readBusy = false, navigationBusy = false;
  const active = gen => generation === gen && userId !== null;

  function decorateChannels() {
    const counts = new Map(summary.channels.map(channel => [channel.channel_id, channel.unread_count]));
    document.querySelectorAll(".channel-button[data-channel-id]").forEach(button => {
      const count = counts.get(Number(button.dataset.channelId)) || 0;
      let countBadge = button.querySelector(".channel-unread-badge");
      if (!countBadge && count) { countBadge = document.createElement("span"); countBadge.className = "channel-unread-badge"; countBadge.setAttribute("aria-hidden", "true"); button.append(countBadge); }
      if (countBadge) { countBadge.hidden = !count; countBadge.textContent = count > 99 ? "99+" : String(count); }
      button.classList.toggle("has-unread", count > 0);
      const label = button.querySelector(".channel-label")?.textContent || "チャネル";
      button.setAttribute("aria-label", label + (count ? "（未読" + count + "件）" : ""));
    });
  }
  function controls() {
    more.disabled = refresh.disabled = unreadOnly.disabled = listBusy || readBusy || navigationBusy;
    readAll.disabled = listBusy || readBusy || navigationBusy || !summary.unread_count;
  }
  function applySummary() {
    badge.hidden = !summary.unread_count;
    badge.textContent = summary.unread_count > 99 ? "99+" : String(summary.unread_count);
    bell.setAttribute("aria-label", "通知（未読" + summary.unread_count + "件）");
    bell.title = "通知";
    status.textContent = "未読 " + summary.unread_count + "件";
    decorateChannels();
    controls();
  }
  async function refreshSummary(force = false) {
    if (userId === null) return null;
    const gen = generation;
    if (pendingSummary) {
      if (!force) return pendingSummary;
      await pendingSummary;
      return active(gen) ? refreshSummary() : null;
    }
    const request = (async () => {
      try {
        const data = await api("/notifications/summary");
        if (!active(gen)) return null;
        summary = data;
        applySummary();
        return data;
      } catch (failure) {
        if (active(gen)) {
          bell.title = "通知を取得できません。通知一覧から更新してください。";
          if (dialog.open) error.textContent = failure.message;
        }
        return null;
      } finally {
        if (active(gen)) pendingSummary = null;
      }
    })();
    pendingSummary = request;
    return request;
  }
  function renderItems() {
    list.replaceChildren();
    const labels = { post_created: "新しい投稿", assignment_created: "課題が追加されました", deadline_changed: "課題の締切が変更されました", feedback_returned: "フィードバックが返却されました" };
    items.forEach(item => {
      const button = node("button", "notification-item" + (item.read_at ? "" : " is-unread"));
      button.type = "button";
      button.dataset.notificationId = String(item.id);
      button.append(node("span", "notification-kind", labels[item.kind]), node("strong", "", item.title));
      button.append(node("span", "notification-location", [item.group_name, item.subject_name, item.channel_name].filter(Boolean).join(" / ")));
      button.append(node("small", "", (item.actor_username || "不明なユーザー") + " / " + displayDate(item.created_at) + (item.read_at ? " / 既読" : " / 未読")));
      button.addEventListener("click", async () => {
        if (navigationBusy || userId === null) return;
        const gen = generation;
        navigationBusy = true;
        controls();
        dialog.close();
        try {
          await openNotificationTarget(item);
          if (!active(gen)) return;
          await api("/notifications/" + item.id + "/read", { method: "PATCH" });
          if (active(gen)) await refreshSummary(true);
        } catch (failure) {
          if (active(gen)) notice(failure.message, true);
        } finally {
          if (active(gen)) { navigationBusy = false; controls(); }
        }
      });
      list.append(button);
    });
    if (!items.length) list.append(node("p", "muted", unreadOnly.checked ? "未読の通知はありません。" : "通知はありません。"));
    more.hidden = !nextBeforeId;
  }
  async function loadPage(append = false) {
    if (userId === null || listBusy) return;
    const gen = generation, version = ++listVersion;
    listBusy = true;
    controls();
    error.textContent = "";
    if (!append) { items = []; nextBeforeId = null; more.hidden = true; list.replaceChildren(node("p", "loading", "通知を読み込んでいます…")); }
    let path = "/notifications?limit=30&unread_only=" + unreadOnly.checked;
    if (append && nextBeforeId) path += "&before_id=" + nextBeforeId;
    try {
      const data = await api(path);
      if (!active(gen) || version !== listVersion || !dialog.open) return;
      const existing = new Set(items.map(item => item.id));
      items = append ? items.concat(data.items.filter(item => !existing.has(item.id))) : data.items;
      nextBeforeId = data.next_before_id;
      renderItems();
    } catch (failure) {
      if (active(gen) && version === listVersion && dialog.open) { error.textContent = failure.message; if (!append) list.replaceChildren(); }
    } finally {
      if (active(gen) && version === listVersion) { listBusy = false; controls(); }
    }
  }
  function stop() {
    generation++;
    userId = null;
    if (timer !== null) window.clearInterval(timer);
    timer = null;
    pendingSummary = null;
    listVersion++;
    listBusy = readBusy = navigationBusy = false;
    summary = { unread_count: 0, latest_id: 0, channels: [] };
    items = []; nextBeforeId = null;
    if (dialog.open) dialog.close();
    list.replaceChildren(); badge.hidden = true; badge.textContent = "";
    bell.setAttribute("aria-label", "通知");
    more.hidden = true;
  }
  function start() {
    if (!state.user || !state.token) return;
    if (userId === state.user.id && timer !== null) return;
    stop();
    userId = state.user.id;
    refreshSummary();
    timer = window.setInterval(() => { if (!document.hidden) refreshSummary(); }, 30000);
  }
  bell.addEventListener("click", () => {
    if (userId === null) return;
    error.textContent = "";
    dialog.showModal();
    refreshSummary(true);
    loadPage();
  });
  refresh.addEventListener("click", () => { refreshSummary(true); loadPage(); });
  more.addEventListener("click", () => loadPage(true));
  unreadOnly.addEventListener("change", () => loadPage());
  readAll.addEventListener("click", async () => {
    if (readBusy || !summary.latest_id || userId === null) return;
    const gen = generation, through_id = summary.latest_id;
    readBusy = true; controls(); error.textContent = "";
    try {
      await api("/notifications/read", { method: "POST", body: { through_id } });
      if (!active(gen)) return;
      await refreshSummary(true);
      if (dialog.open && active(gen)) await loadPage();
    } catch (failure) {
      if (active(gen) && dialog.open) error.textContent = failure.message;
    } finally {
      if (active(gen)) { readBusy = false; controls(); }
    }
  });
  dialog.addEventListener("close", () => { listVersion++; listBusy = false; controls(); });
  document.addEventListener("visibilitychange", () => { if (userId !== null && !document.hidden) refreshSummary(true); });
  window.addEventListener("pagehide", stop);
  window.supportterNotifications = {
    start, stop, refresh: () => refreshSummary(true), decorateChannels,
    async beforeChannel(channelId) {
      if (userId === null) return null;
      const gen = generation;
      try {
        const data = await api("/channels/" + channelId + "/read-state");
        return active(gen) ? { through_id: data.latest_id, generation: gen } : null;
      } catch { return null; }
    },
    async afterChannel(channelId, cursor) {
      if (!cursor || !active(cursor.generation) || !cursor.through_id) return false;
      try {
        await api("/channels/" + channelId + "/read", { method: "POST", body: { through_id: cursor.through_id } });
        if (active(cursor.generation)) await refreshSummary(true);
        return active(cursor.generation);
      } catch (failure) {
        if (active(cursor.generation) && dialog.open) error.textContent = failure.message;
        return false;
      }
    },
  };
})();
