"use strict";

(() => {
  const workspace = document.querySelector("#workspace");
  if (!workspace) return;
  const media = window.matchMedia?.("(max-width: 800px)");
  const q = selector => document.querySelector(selector);
  const menu = q("#mobile-menu-toggle"), menuNav = q("#mobile-open-menu"), backdrop = q("#mobile-menu-backdrop");
  const panels = [q("#group-panel"), q("#subject-panel")];
  let lastChannel = null, current = "channel", previousFocus = null;
  const small = () => media ? media.matches : window.innerWidth <= 800;
  function updateActive() {
    const routes = {channel: "#mobile-open-channel", assignments: "#mobile-open-assignments", progress: "#mobile-open-progress"};
    Object.values(routes).forEach(id => q(id).removeAttribute("aria-current"));
    if (routes[current]) q(routes[current]).setAttribute("aria-current", "page");
    else if (current === "feedback") q("#mobile-open-progress").setAttribute("aria-current", "page");
  }
  function setOpen(open, restore = true) {
    open = Boolean(open && small() && !workspace.hidden);
    const wasOpen = workspace.classList.contains("mobile-menu-open");
    workspace.classList.toggle("mobile-menu-open", open); backdrop.hidden = !open;
    [menu, menuNav].forEach(button => button.setAttribute("aria-expanded", String(open)));
    menu.setAttribute("aria-label", open ? "グループ・教科一覧を閉じる" : "グループ・教科一覧を開く");
    q(".main-panel").inert = open; q("#detail-panel").inert = open;
    panels.forEach(panel => { panel.inert = small() && !open; });
    if (open && !wasOpen) { previousFocus = document.activeElement; q("#mobile-menu-close").focus({preventScroll: true}); }
    if (!open && wasOpen && restore && previousFocus?.isConnected && !workspace.hidden) previousFocus.focus({preventScroll: true});
  }
  function showContent(kind = "channel") { current = kind; setOpen(false, false); updateActive(); }
  function channelSelected(channel) { lastChannel = channel; current = "channel"; updateActive(); }
  function account(user) {
    ["#mobile-open-assignments", "#mobile-open-progress"].forEach(id => { q(id).hidden = user?.user_type !== "student"; });
  }
  function reset() { setOpen(false, false); lastChannel = null; current = "channel"; account(null); updateActive(); }
  [menu, menuNav].forEach(button => button.addEventListener("click", () => setOpen(!workspace.classList.contains("mobile-menu-open"))));
  [backdrop, q("#mobile-menu-close")].forEach(button => button.addEventListener("click", () => setOpen(false)));
  q("#mobile-open-channel").addEventListener("click", () => {
    if (lastChannel && (window.supportterLearningProgress?.isActive() || window.supportterLearningFeedback?.isActive() || window.supportterMyAssignments?.isActive() || window.supportterSearch?.isActive())) {
      showContent(); selectChannel(lastChannel);
    } else { showContent(); if (!lastChannel) setOpen(true); }
  });
  q("#mobile-open-assignments").addEventListener("click", () => { if (!q("#mobile-open-assignments").hidden) window.supportterMyAssignments?.open(); });
  q("#mobile-open-progress").addEventListener("click", () => { if (!q("#mobile-open-progress").hidden) window.supportterLearningProgress?.open(); });
  q("#mobile-open-notifications").addEventListener("click", () => { setOpen(false, false); q("#open-notifications").click(); });
  document.addEventListener("click", event => {
    if (small() && event.target.closest(".channel-button")) setOpen(false, false);
  });
  document.addEventListener("keydown", event => {
    if (!small() || !workspace.classList.contains("mobile-menu-open")) return;
    if (event.key === "Escape") { event.preventDefault(); setOpen(false); return; }
    if (event.key !== "Tab") return;
    const targets = panels.flatMap(panel => [...panel.querySelectorAll("button:not([disabled]):not([hidden]), input:not([disabled]), a[href], select:not([disabled])")]).filter(item => !item.closest("[hidden]") && item.getClientRects().length);
    const index = targets.indexOf(document.activeElement);
    if (targets.length && ((event.shiftKey && index <= 0) || (!event.shiftKey && (index === -1 || index === targets.length - 1)))) {
      event.preventDefault(); targets[event.shiftKey ? targets.length - 1 : 0].focus();
    }
  });
  function layout() {
    if (!small()) setOpen(false, false);
    panels.forEach(panel => { panel.inert = small() && !workspace.classList.contains("mobile-menu-open"); });
    const viewport = window.visualViewport;
    workspace.style.setProperty("--app-height", Math.round(viewport?.height || window.innerHeight) + "px");
    const focused = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || "");
    workspace.classList.toggle("mobile-keyboard-open", small() && focused && Boolean(viewport && window.innerHeight - viewport.height > 120));
    q("#post-input-hint").textContent = small() ? "Enterで改行 / 送信ボタンで送信" : "Shift+Enterで改行 / Enterで送信";
    q("#post-content").setAttribute("enterkeyhint", small() ? "enter" : "send");
  }
  window.addEventListener("resize", layout); media?.addEventListener?.("change", layout);
  window.visualViewport?.addEventListener("resize", layout);
  document.addEventListener("focusin", layout); document.addEventListener("focusout", () => window.setTimeout(layout, 0));
  const unread = q("#notification-unread-count");
  new MutationObserver(() => { q("#mobile-unread-indicator").hidden = unread.hidden; }).observe(unread, {attributes: true, childList: true, characterData: true, subtree: true});
  new MutationObserver(() => {
    document.body.classList.toggle("mobile-workspace", !workspace.hidden);
    if (workspace.hidden) setOpen(false, false);
  }).observe(workspace, {attributes: true, attributeFilter: ["hidden"]});
  window.supportterMobile = {small, showContent, channelSelected, account, reset, closeMenu: () => setOpen(false, false)};
  layout(); updateActive();
})();
