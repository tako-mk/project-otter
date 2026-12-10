"use strict";

(() => {
  const content = document.querySelector("#main-content"), banner = document.querySelector("#new-posts-banner"), status = document.querySelector("#post-live-status");
  const historyControls = document.querySelector("#post-history-controls"), olderButton = document.querySelector("#load-older-posts"), newerButton = document.querySelector("#load-newer-posts"), historyStatus = document.querySelector("#post-history-status");
  let session = null, timer = null, pending = null, observer = null;
  function valid(s) { return session === s && s.token === state.token && s.viewVersion === state.viewVersion && state.channel?.id === s.channelId; }
  const editing = () => Boolean(content.querySelector(".post[data-busy], .post-edit-form:not([hidden]), .post-delete-confirmation:not([hidden])"));
  const atBottom = () => content.scrollHeight - content.clientHeight - content.scrollTop <= 60;
  const canRead = () => Boolean(session && valid(session) && !document.hidden && session.tail && !session.historyBusy && atBottom() && !editing() && !document.querySelector("dialog[open]"));
  function anchor() {
    const top = content.getBoundingClientRect().top;
    return { top: content.scrollTop, items: [...content.querySelectorAll(".post")].filter(item => item.getBoundingClientRect().bottom > top).slice(0, 3).map(item => ({ item, offset: item.getBoundingClientRect().top - top })) };
  }
  function restore(value) {
    const found = value?.items.find(entry => entry.item.isConnected);
    if (found) content.scrollTop += found.item.getBoundingClientRect().top - content.getBoundingClientRect().top - found.offset;
    else if (value) content.scrollTop = value.top;
  }
  function updateBanner(s) {
    banner.hidden = s.tail && !s.newIds.size && (s.following || atBottom());
    banner.textContent = s.tail && s.newIds.size ? "新しい投稿 " + s.newIds.size + "件 ↓" : "最新の投稿へ戻る ↓";
  }
  function updateHistory(s) {
    historyControls.hidden = !(s.hasOlder || s.hasNewer || s.historyBusy || historyStatus.textContent);
    olderButton.hidden = !s.hasOlder; newerButton.hidden = !s.hasNewer;
    olderButton.disabled = newerButton.disabled = Boolean(s.historyBusy || s.windowBusy);
  }
  function resized() {
    const s = session; if (!s || !valid(s)) return;
    if (s.tail && s.following && !editing()) content.scrollTop = content.scrollHeight;
    else restore(s.anchor);
  }
  function observe(s) {
    const list = content.querySelector(".posts");
    if (list === s.observed) return;
    observer?.disconnect(); s.observed = list;
    if (list && window.ResizeObserver) { observer = new ResizeObserver(resized); observer.observe(list); }
  }
  function apply(s, data, forceBottom = false) {
    const follow = s.tail && (forceBottom || ((s.following || atBottom()) && !editing()));
    const before = anchor();
    const existing = new Set([...content.querySelectorAll(".post")].map(item => Number(item.dataset.postId)));
    const visible = data.posts.filter(post => existing.has(post.id) || ((s.oldest === null || post.id >= s.oldest) && (s.tail || post.id <= s.newest)));
    visible.forEach(post => { if (!existing.has(post.id) && !follow && (s.newest === null || post.id > s.newest)) s.newIds.add(post.id); });
    renderPosts(visible, true);
    if (visible.length) {
      s.oldest = Math.min(s.oldest ?? Infinity, ...visible.map(post => post.id));
      s.newest = Math.max(s.newest ?? 0, ...visible.map(post => post.id));
    }
    data.deleted_ids.forEach(id => { content.querySelector('[data-post-id="' + id + '"]')?.applyRemote?.(null); s.newIds.delete(id); });
    if (follow) { s.newIds.clear(); s.following = true; } else s.following = false;
    updateBanner(s);
    if (follow) content.scrollTop = content.scrollHeight;
    else restore(before);
    s.anchor = anchor(); observe(s);
  }
  function stop() {
    session = null; pending = null;
    if (timer !== null) window.clearTimeout(timer); timer = null;
    observer?.disconnect(); observer = null;
    banner.hidden = true; banner.disabled = false; status.hidden = true; historyControls.hidden = true; historyStatus.textContent = ""; content.classList.remove("live-posts");
  }
  function schedule(s, delay = 5000) {
    if (timer !== null) window.clearTimeout(timer); timer = null;
    if (valid(s) && !document.hidden) timer = window.setTimeout(() => { timer = null; refresh(); }, delay);
  }
  function start(channel, cursor, snapshot = {}) {
    stop();
    const ids = [...content.querySelectorAll(".post")].map(item => Number(item.dataset.postId));
    session = { channel, oldest: snapshot.oldest_id ?? (ids.length ? Math.min(...ids) : null), newest: snapshot.newest_id ?? (ids.length ? Math.max(...ids) : null), hasOlder: Boolean(snapshot.has_older), hasNewer: Boolean(snapshot.has_newer), tail: !snapshot.has_newer, historyBusy: false, historyRevision: 0, windowBusy: false, channelId: channel.id, token: state.token, viewVersion: state.viewVersion, cursor, newIds: new Set(), following: true, anchor: anchor(), failures: 0, lastReadId: 0, observed: null };
    content.classList.add("live-posts"); status.hidden = false; status.textContent = "自動更新中";
    session.following = session.tail;
    updateHistory(session); updateBanner(session);
    if (session.tail) content.scrollTop = content.scrollHeight;
    session.anchor = anchor(); observe(session); schedule(session);
  }
  function restrictedAccessLost(s, failure) {
    if (s.channel.channel_type !== "group" || ![403, 404].includes(failure.status)) return false;
    stop(); window.supportterGroupChannelAccessLost?.(s.channelId);
    status.hidden = false; status.textContent = failure.message; return true;
  }
  async function refresh() {
    const s = session;
    if (!s || !valid(s) || document.hidden) return;
    if (pending) return pending;
    if (timer !== null) window.clearTimeout(timer); timer = null;
    let more = false;
    const work = (async () => {
      try {
        const readState = await window.supportterNotifications?.beforeChannel(s.channelId);
        if (!valid(s)) return;
        for (let batch = 0; batch < 5; batch++) {
          const revision = s.historyRevision;
          const data = await api("/channels/" + s.channelId + "/posts/sync?after=" + s.cursor);
          if (!valid(s)) return;
          apply(s, data);
          if (revision !== s.historyRevision) { s.cursor = Math.min(s.cursor, data.cursor); more = true; break; }
          s.cursor = data.cursor; more = data.has_more;
          if (!more) break;
        }
        s.failures = 0; status.textContent = "自動更新中";
        if (!more && canRead() && readState?.through_id > s.lastReadId) {
          const read = await window.supportterNotifications?.afterChannel(s.channelId, readState);
          if (valid(s) && read) s.lastReadId = readState.through_id;
        }
      } catch (failure) {
        if (!valid(s)) return;
        if (restrictedAccessLost(s, failure)) return;
        if ([403, 404, 409].includes(failure.status)) {
          stop(); status.hidden = false; status.textContent = failure.message;
          return;
        }
        s.failures++; status.textContent = "自動更新を再試行しています。入力内容は保持しています。";
      } finally {
        if (valid(s)) { pending = null; schedule(s, more ? 100 : Math.min(60000, 5000 * (2 ** Math.min(s.failures, 4)))); }
      }
    })();
    pending = work; return work;
  }
  async function loadHistory(direction) {
    const s = session;
    if (!s || !valid(s) || s.historyBusy || s.windowBusy) return;
    const older = direction === "older";
    if (older ? !s.hasOlder || s.oldest === null : !s.hasNewer || s.newest === null) return;
    s.historyBusy = true; historyStatus.textContent = older ? "過去の投稿を読み込んでいます…" : "新しい側の投稿を読み込んでいます…"; updateHistory(s);
    try {
      const params = new URLSearchParams({ [older ? "before_id" : "after_id"]: String(older ? s.oldest : s.newest), limit: "50" });
      const page = await api("/channels/" + s.channelId + "/posts/history?" + params);
      if (!valid(s)) return;
      const before = anchor();
      renderPosts(page.posts, true);
      if (page.oldest_id != null) s.oldest = Math.min(s.oldest ?? Infinity, page.oldest_id);
      if (page.newest_id != null) s.newest = Math.max(s.newest ?? 0, page.newest_id);
      if (older) s.hasOlder = Boolean(page.has_older);
      else { s.hasNewer = Boolean(page.has_newer); s.tail = !s.hasNewer; }
      s.cursor = Math.min(s.cursor, page.cursor); s.historyRevision++; s.following = false;
      historyStatus.textContent = ""; updateHistory(s); updateBanner(s); restore(before); s.anchor = anchor(); observe(s);
    } catch (failure) {
      if (valid(s)) { if (restrictedAccessLost(s, failure)) return; historyStatus.textContent = failure.message + " 読み込みボタンから再試行できます。"; updateHistory(s); }
    } finally {
      if (valid(s)) { s.historyBusy = false; updateHistory(s); refresh(); }
    }
  }
  async function latest() {
    const s = session; if (!s || !valid(s) || s.windowBusy) return;
    if (editing()) { historyStatus.textContent = "編集中の投稿があります。保存またはキャンセルしてから最新の投稿へ戻ってください。"; updateHistory(s); return; }
    historyStatus.textContent = ""; s.windowBusy = true; banner.disabled = true; updateHistory(s);
    try {
      const readState = await window.supportterNotifications?.beforeChannel(s.channelId);
      if (!valid(s)) return;
      const page = await api("/channels/" + s.channelId + "/posts/sync");
      if (!valid(s)) return;
      renderPosts(page.posts); start(s.channel, page.cursor, page);
      if (canRead()) await window.supportterNotifications?.afterChannel(s.channelId, readState);
    } catch (failure) { if (valid(s)) { if (restrictedAccessLost(s, failure)) return; historyStatus.textContent = failure.message; updateHistory(s); } }
    finally { if (valid(s)) { s.windowBusy = false; banner.disabled = false; updateHistory(s); } }
  }
  function scrollToPost(id) {
    const s = session, post = content.querySelector('[data-post-id="' + id + '"]');
    if (!s || !valid(s) || !post) return false;
    const rect = post.getBoundingClientRect();
    content.scrollTop += rect.top - content.getBoundingClientRect().top - Math.max(0, (content.clientHeight - rect.height) / 2);
    s.following = s.tail && atBottom() && !editing(); s.anchor = anchor();
    return true;
  }
  olderButton.addEventListener("click", () => loadHistory("older"));
  newerButton.addEventListener("click", () => loadHistory("newer"));
  content.addEventListener("scroll", () => {
    const s = session; if (!s || !valid(s)) return;
    const previously = s.following; s.following = s.tail && atBottom() && !editing(); s.anchor = anchor(); updateBanner(s);
    if (content.scrollTop <= 80 && s.hasOlder) loadHistory("older");
    else if (atBottom() && s.hasNewer) loadHistory("newer");
    if (s.following) { const unread = s.newIds.size; s.newIds.clear(); updateBanner(s); if (!previously || unread) refresh(); }
  }, { passive: true });
  content.addEventListener("load", resized, true);
  banner.addEventListener("click", () => {
    const s = session; if (!s || !valid(s)) return;
    if (!s.tail) { latest(); return; }
    s.following = true; s.newIds.clear(); updateBanner(s); content.scrollTop = content.scrollHeight; s.anchor = anchor(); refresh();
  });
  document.addEventListener("visibilitychange", () => {
    const s = session; if (!s || !valid(s)) return;
    if (document.hidden) { if (timer !== null) window.clearTimeout(timer); timer = null; }
    else refresh();
  });
  window.addEventListener("pagehide", stop);
  window.supportterLivePosts = { start, stop, refresh, canRead, scrollToPost, loadOlder: () => loadHistory("older"), loadNewer: () => loadHistory("newer"), isActive: () => Boolean(session && valid(session)),
    async acceptLocal(post) {
      let s = session; if (!s || !valid(s)) return;
      if (!s.tail) { await latest(); s = session; }
      if (s && valid(s) && s.tail) { apply(s, { posts: [post], deleted_ids: [] }, true); refresh(); }
      else if (s && valid(s)) notice("投稿は送信しました。「最新の投稿へ戻る」から確認できます。");
    },
  };
})();
