"use strict";

(() => {
  const workspace = document.querySelector("#workspace");
  if (!workspace) return;
  const storageKey = "supportter-panel-widths-v1";
  const limits = { groups: [120, 360], subjects: [140, 420], detail: [240, 640] };
  const handles = Array.from(workspace.querySelectorAll("[data-panel-resizer]"));
  let preferences = {};
  let widths = {};
  let dragging = null;
  const clamp = (value, min, max) => Math.min(max, Math.max(min, Math.round(value)));

  try {
    const stored = JSON.parse(localStorage.getItem(storageKey) || "{}");
    for (const key of Object.keys(limits)) {
      if (typeof stored?.[key] === "number" && Number.isFinite(stored[key])) preferences[key] = clamp(stored[key], ...limits[key]);
    }
  } catch { /* Resizing remains available when storage is blocked or invalid. */ }

  function viewportWidth() {
    return workspace.clientWidth || workspace.getBoundingClientRect().width || window.innerWidth;
  }
  function defaults(width) {
    if (width <= 800) return { groups: 110, subjects: 120, detail: 0 };
    if (width <= 1000) return { groups: 180, subjects: 185, detail: 0 };
    if (width <= 1150) return { groups: 180, subjects: 190, detail: 300 };
    if (width >= 1600) return { groups: 220, subjects: 240, detail: 390 };
    return { groups: 200, subjects: 220, detail: 350 };
  }
  function visibleKeys(width) {
    return width > 1000 ? ["groups", "subjects", "detail"] : ["groups", "subjects"];
  }
  function mainMinimum(width) {
    return width > 1000 ? 280 : 240;
  }
  function applyLayout() {
    const width = viewportWidth();
    const base = defaults(width);
    const visible = visibleKeys(width);
    widths = { ...base };
    if (width > 800) {
      visible.forEach(key => { widths[key] = clamp(preferences[key] ?? base[key], ...limits[key]); });
      let excess = visible.reduce((sum, key) => sum + widths[key], 0) + mainMinimum(width) - width;
      for (const key of [...visible].reverse()) {
        if (excess <= 0) break;
        const reduction = Math.min(excess, widths[key] - limits[key][0]);
        widths[key] -= reduction;
        excess -= reduction;
      }
    }
    for (const key of Object.keys(limits)) workspace.style.setProperty("--panel-" + key + "-width", widths[key] + "px");
    handles.forEach(handle => {
      const key = handle.dataset.panelResizer;
      const hidden = width <= 800 || !visible.includes(key);
      const min = hidden ? widths[key] : limits[key][0];
      const max = hidden ? widths[key] : availableMaximum(key, widths, width);
      handle.setAttribute("aria-valuemin", String(min));
      handle.setAttribute("aria-valuemax", String(max));
      handle.setAttribute("aria-valuenow", String(widths[key]));
      handle.setAttribute("aria-valuetext", widths[key] + "ピクセル");
      handle.tabIndex = hidden ? -1 : 0;
    });
  }
  function availableMaximum(key, current, width) {
    const others = visibleKeys(width).filter(item => item !== key).reduce((sum, item) => sum + current[item], 0);
    return Math.max(limits[key][0], Math.min(limits[key][1], width - mainMinimum(width) - others));
  }
  function remember() {
    try { localStorage.setItem(storageKey, JSON.stringify(preferences)); } catch { /* Current widths are still usable. */ }
  }
  function setWidth(key, value, baseline = widths) {
    const width = viewportWidth();
    if (width <= 800 || !visibleKeys(width).includes(key)) return;
    for (const visible of visibleKeys(width)) preferences[visible] = baseline[visible];
    preferences[key] = clamp(value, limits[key][0], availableMaximum(key, baseline, width));
    applyLayout();
  }
  function finishDrag(save) {
    if (!dragging) return;
    const previous = dragging;
    dragging = null;
    if (save) remember();
    else { preferences = previous.preferences; applyLayout(); }
    previous.handle.classList.remove("is-dragging");
    document.body.classList.remove("is-resizing-panels");
    if (previous.handle.hasPointerCapture?.(previous.pointerId)) previous.handle.releasePointerCapture(previous.pointerId);
  }

  handles.forEach(handle => {
    const key = handle.dataset.panelResizer;
    handle.addEventListener("pointerdown", event => {
      const width = viewportWidth();
      if (event.button !== 0 || event.isPrimary === false || width <= 800 || !visibleKeys(width).includes(key)) return;
      event.preventDefault();
      finishDrag(false);
      handle.focus({ preventScroll: true });
      dragging = { key, handle, pointerId: event.pointerId, startX: event.clientX, widths: { ...widths }, preferences: { ...preferences } };
      handle.classList.add("is-dragging");
      document.body.classList.add("is-resizing-panels");
      handle.setPointerCapture?.(event.pointerId);
    });
    handle.addEventListener("lostpointercapture", () => finishDrag(false));
    handle.addEventListener("dblclick", () => {
      finishDrag(false);
      setWidth(key, defaults(viewportWidth())[key]);
      remember();
    });
    handle.addEventListener("keydown", event => {
      if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
      event.preventDefault();
      const step = event.shiftKey ? 40 : 10;
      const direction = key === "detail" ? -1 : 1;
      const value = event.key === "Home" ? limits[key][0] : event.key === "End" ? availableMaximum(key, widths, viewportWidth())
        : widths[key] + (event.key === "ArrowRight" ? step : -step) * direction;
      setWidth(key, value);
      remember();
    });
  });
  window.addEventListener("pointermove", event => {
    if (!dragging || event.pointerId !== dragging.pointerId) return;
    const direction = dragging.key === "detail" ? -1 : 1;
    setWidth(dragging.key, dragging.widths[dragging.key] + (event.clientX - dragging.startX) * direction, dragging.widths);
  });
  window.addEventListener("pointerup", event => {
    if (dragging && event.pointerId === dragging.pointerId) finishDrag(true);
  });
  window.addEventListener("pointercancel", event => {
    if (dragging && event.pointerId === dragging.pointerId) finishDrag(false);
  });
  window.addEventListener("keydown", event => {
    if (dragging && event.key === "Escape") { event.preventDefault(); finishDrag(false); }
  });
  window.addEventListener("blur", () => finishDrag(false));
  window.addEventListener("resize", () => { finishDrag(false); applyLayout(); });
  applyLayout();
})();
