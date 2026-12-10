"use strict";

(() => {
  let composer = null;
  function createPicker(form, initialFiles, current) {
    let attached = [...initialFiles], pending = [], busy = false;
    const element = node("div", "post-file-picker");
    const label = node("label", "post-file-label", "＋ ファイルを添付");
    const input = node("input", "post-file-input"); input.type = "file"; input.multiple = true;
    label.append(input);
    const list = node("div", "post-selected-files");
    const error = node("p", "form-error"); error.setAttribute("role", "alert");
    element.append(label, node("small", "muted", "10件まで / 1件6MiBまで"), list, error);
    const listeners = [];
    const listen = (type, handler) => { form.addEventListener(type, handler); listeners.push([type, handler]); };
    const locked = () => busy || Boolean(form.dataset.busy || form.closest(".post")?.dataset.busy);
    function render() {
      list.replaceChildren(); input.disabled = locked();
      [...attached.map(file => ({ file, uploaded: true })), ...pending.map(file => ({ file, uploaded: false }))].forEach(({file, uploaded}) => {
        const row = node("div", "post-selected-file");
        const remove = node("button", "quiet-button", "解除"); remove.type = "button"; remove.disabled = locked();
        remove.setAttribute("aria-label", (file.filename || file.name || "ファイル") + "を添付から解除");
        remove.addEventListener("click", () => { if (locked()) return; if (uploaded) attached = attached.filter(item => item !== file); else pending = pending.filter(item => item !== file); render(); });
        if (window.supportterImages?.candidate(file)) {
          row.classList.add("has-image");
          if (!uploaded) row.append(window.supportterImages.local(file));
          else {
            const img = node("img", "selected-image-preview"); img.alt = file.filename || "画像";
            const status = node("small", "muted", "読み込み中…"); row.append(img, status);
            window.supportterImages.remote(file, img, status);
          }
        }
        row.append(node("span", "", file.filename || file.name || "ファイル"), remove); list.append(row);
      });
    }
    function addSelected(selected) {
      if (locked() || !current()) return;
      if (attached.length + pending.length + selected.length > 10 || selected.some(file => file.size > 6 * 1024 * 1024)) {
        error.textContent = "添付は10件まで、1件6MiBまでです。"; return;
      }
      pending.push(...selected); error.textContent = ""; render();
    }
    input.addEventListener("change", () => { const selected = [...input.files]; input.value = ""; addSelected(selected); });
    listen("dragover", event => {
      if ([...(event.dataTransfer?.types || [])].includes("Files")) { event.preventDefault(); if (!locked()) form.classList.add("file-drag-over"); }
    });
    listen("dragleave", event => { if (!form.contains(event.relatedTarget)) form.classList.remove("file-drag-over"); });
    listen("drop", event => {
      const files = [...(event.dataTransfer?.files || [])]; if (!files.length) return;
      event.preventDefault(); form.classList.remove("file-drag-over"); addSelected(files);
    });
    listen("paste", event => {
      const files = [...(event.clipboardData?.items || [])].filter(item => item.kind === "file").map(item => item.getAsFile()).filter(file => file && /^image\//.test(file.type));
      if (files.length) { event.preventDefault(); addSelected(files); }
    });
    function reset(files = []) { attached = [...files]; pending = []; input.value = ""; error.textContent = ""; render(); }
    async function upload() {
      if (!current()) throw new Error("表示が変わりました。投稿先を確認してください。");
      if (pending.length) {
        busy = true; render();
        const token = state.token, batch = [...pending];
        try {
          const body = new FormData(); batch.forEach(file => body.append("files", file));
          const uploaded = await api("/files/upload", { method: "POST", body });
          if (token !== state.token || !current()) throw new Error("表示が変わりました。投稿先を確認してください。");
          attached.push(...uploaded); pending = pending.filter(file => !batch.includes(file));
        } finally { busy = false; if (current()) render(); }
      }
      if (!current()) throw new Error("表示が変わりました。投稿先を確認してください。");
      return attached.map(file => file.id);
    }
    render();
    return { element, upload, reset, dispose: () => { listeners.forEach(([type, handler]) => form.removeEventListener(type, handler)); element.remove(); form.classList.remove("file-drag-over"); }, refresh: () => { if (current()) render(); }, hasFiles: () => Boolean(attached.length + pending.length) };
  }
  function resetComposer(channelId) {
    composer?.dispose(); composer = null;
    if (channelId == null) return;
    const form = document.querySelector("#post-form"), token = state.token, version = state.viewVersion;
    composer = createPicker(form, [], () => token === state.token && version === state.viewVersion && state.channel?.id === channelId);
    form.insertBefore(composer.element, form.querySelector(".composer-footer"));
  }
  window.supportterPostFiles = { createPicker, resetComposer, composer: () => composer, stop: () => resetComposer(null) };
})();
