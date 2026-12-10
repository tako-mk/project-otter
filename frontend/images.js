"use strict";

(() => {
  const entries = new Set();
  const formats = new Set(["image/png", "image/jpeg", "image/gif", "image/webp"]);
  const candidate = file => file.type ? formats.has(file.type) || (file.type === "application/octet-stream" && /\.(png|jpe?g|gif|webp)$/i.test(file.name || file.filename || "")) : /\.(png|jpe?g|gif|webp)$/i.test(file.filename || file.name || "");
  function dispose(entry) {
    if (!entries.delete(entry)) return;
    entry.controller?.abort();
    if (entry.url) URL.revokeObjectURL(entry.url);
    entry.img.removeAttribute("src");
  }
  function track(img) { const entry = { img, url: null, controller: null }; entries.add(entry); return entry; }
  function local(file) {
    const img = document.createElement("img"); img.alt = file.name; img.className = "selected-image-preview";
    const entry = track(img); entry.url = URL.createObjectURL(file); img.src = entry.url;
    return img;
  }
  async function remote(file, img, status) {
    const token = state.token, entry = track(img); entry.controller = new AbortController();
    const valid = () => entries.has(entry) && token === state.token && img.isConnected;
    img.onerror = () => { if (valid()) { status.textContent = "画像を表示できません。もう一度開いてください。"; status.hidden = false; dispose(entry); } };
    try {
      const response = await fetch(apiUrl("/files/" + file.id + "/preview"), { headers: { [window.supportterConfig?.apiProxy === "php" ? "X-Supportter-Authorization" : "Authorization"]: "Bearer " + token }, signal: entry.controller.signal, cache: "no-store" });
      if (!valid()) { dispose(entry); return; }
      if (!response.ok) {
        if (response.status === 401 && token === state.token) signOut("セッションが切れました。もう一度ログインしてください。");
        const data = await response.json().catch(() => ({})); throw new Error(data.detail || "画像を取得できませんでした。");
      }
      const blob = await response.blob();
      if (!valid()) { dispose(entry); return; }
      if (!formats.has(blob.type)) throw new Error("このファイルは画像プレビューに対応していません。");
      entry.url = URL.createObjectURL(blob); img.src = entry.url; status.hidden = true;
    } catch (failure) {
      if (valid() && failure.name !== "AbortError") { status.textContent = failure.message; status.hidden = false; }
      dispose(entry);
    }
  }
  const dialog = document.createElement("dialog"); dialog.className = "image-viewer"; dialog.id = "image-viewer"; dialog.setAttribute("aria-label", "添付画像の拡大表示");
  const header = document.createElement("div"); header.className = "image-viewer-header";
  const title = document.createElement("span"); title.className = "image-viewer-title";
  function button(text, label) { const item = document.createElement("button"); item.type = "button"; item.className = "quiet-button"; item.textContent = text; if (label) item.setAttribute("aria-label", label); return item; }
  const download = button("ダウンロード"), close = button("×", "画像を閉じる"), previous = button("←", "前の画像"), next = button("→", "次の画像");
  header.append(title, download, close);
  const body = document.createElement("div"); body.className = "image-viewer-body";
  const caption = document.createElement("p"); caption.className = "image-viewer-status"; caption.setAttribute("role", "status");
  const retry = button("もう一度読み込む"); retry.classList.add("image-viewer-retry");
  dialog.append(header, body, caption, previous, next, retry); document.body.append(dialog);
  let gallery = [], index = 0;
  function clearViewer() { body.querySelectorAll("img").forEach(img => { for (const entry of entries) if (entry.img === img) dispose(entry); }); body.replaceChildren(); }
  function show(file, files = [file], selectedIndex = 0) {
    clearViewer(); gallery = files; index = selectedIndex; title.textContent = file.filename || "画像";
    caption.textContent = "画像を読み込んでいます…"; caption.hidden = false;
    const img = document.createElement("img"); img.alt = file.filename || "添付画像"; body.append(img);
    previous.disabled = index === 0; next.disabled = index >= gallery.length - 1;
    if (!dialog.open) dialog.showModal();
    remote(file, img, caption);
  }
  close.addEventListener("click", () => dialog.close());
  dialog.addEventListener("close", () => { clearViewer(); gallery = []; });
  dialog.addEventListener("click", event => { if (event.target === dialog) dialog.close(); });
  previous.addEventListener("click", () => { if (index > 0) show(gallery[index - 1], gallery, index - 1); });
  next.addEventListener("click", () => { if (index < gallery.length - 1) show(gallery[index + 1], gallery, index + 1); });
  dialog.addEventListener("keydown", event => {
    if (event.key === "ArrowLeft" && index > 0) { event.preventDefault(); show(gallery[index - 1], gallery, index - 1); }
    if (event.key === "ArrowRight" && index < gallery.length - 1) { event.preventDefault(); show(gallery[index + 1], gallery, index + 1); }
  });
  retry.addEventListener("click", () => { if (gallery[index]) show(gallery[index], gallery, index); });
  download.addEventListener("click", () => { if (gallery[index]) downloadFile(gallery[index], download); });
  function render(container, files) {
    container.replaceChildren(); const pictures = files.filter(candidate);
    const grid = document.createElement("div"); grid.className = "post-image-grid"; grid.dataset.count = String(pictures.length);
    pictures.forEach((file, i) => {
      const tile = document.createElement("div"); tile.className = "post-image-tile";
      const open = button("", (file.filename || "画像") + "を拡大"); open.className = "post-image-open";
      const img = document.createElement("img"); img.alt = file.filename || "添付画像"; img.decoding = "async";
      const status = document.createElement("span"); status.className = "image-preview-status"; status.textContent = "画像を読み込んでいます…";
      open.append(img, status); open.addEventListener("click", () => show(file, pictures, i));
      const save = button("↓ " + (file.filename || "画像")); save.className = "file-link image-file-download"; save.addEventListener("click", () => downloadFile(file, save));
      tile.append(open, save); grid.append(tile);
      remote(file, img, status);
    });
    if (pictures.length) container.append(grid);
    files.filter(file => !candidate(file)).forEach(file => { const save = button("↓ " + (file.filename || "ファイル")); save.className = "file-link"; save.addEventListener("click", () => downloadFile(file, save)); container.append(save); });
  }
  function clear() {
    if (dialog.open) dialog.close();
    for (const entry of [...entries]) dispose(entry);
  }
  new MutationObserver(() => { for (const entry of [...entries]) if (!entry.img.isConnected) dispose(entry); }).observe(document.body, { childList: true, subtree: true });
  window.addEventListener("pagehide", clear);
  window.supportterImages = { candidate, local, remote, render, clear };
})();
