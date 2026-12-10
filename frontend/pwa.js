"use strict";

(() => {
  const buttons = [document.querySelector("#install-app"), document.querySelector("#install-from-login")];
  const dialog = document.querySelector("#pwa-install-dialog"), message = document.querySelector("#pwa-install-message");
  const display = window.matchMedia?.("(display-mode: standalone)");
  let prompt = null;
  const standalone = () => Boolean(display?.matches || navigator.standalone);
  const secure = () => window.isSecureContext === true;
  function visibility() { buttons.forEach(button => { button.hidden = standalone(); }); }
  async function install() {
    if (prompt) {
      const pending = prompt; prompt = null;
      try { await pending.prompt(); await pending.userChoice; return; }
      catch { /* Fall back to browser-specific instructions. */ }
    }
    message.textContent = !secure()
      ? "ホーム画面への追加にはHTTPSでのアクセスが必要です。管理者が用意したHTTPSのURLから開いてください。スマートフォンからPCのHTTPアドレスを開いた場合はPWAとして登録できません。"
      : /iPad|iPhone|iPod/.test(navigator.userAgent) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
        ? "Safariで開き、共有メニューから「ホーム画面に追加」を選んでください。追加したsupportterのアイコンから起動できます。"
        : "ブラウザーのメニューから「アプリをインストール」または「ホーム画面に追加」を選んでください。表示されない場合は、Chrome・Edgeなど対応ブラウザーで開いてください。";
    if (!dialog.open) dialog.showModal();
  }
  buttons.forEach(button => button.addEventListener("click", install));
  document.querySelector("#close-pwa-install").addEventListener("click", () => dialog.close());
  window.addEventListener("beforeinstallprompt", event => { event.preventDefault(); prompt = event; visibility(); });
  window.addEventListener("appinstalled", () => { prompt = null; buttons.forEach(button => { button.hidden = true; }); if (dialog.open) dialog.close(); });
  display?.addEventListener?.("change", visibility);
  const network = document.querySelector("#pwa-network-status");
  function connectivity() { network.hidden = navigator.onLine !== false; }
  window.addEventListener("online", connectivity); window.addEventListener("offline", connectivity); connectivity(); visibility();
  if (secure() && "serviceWorker" in navigator) {
    window.addEventListener("load", () => { navigator.serviceWorker.register(window.supportterConfig?.siteMode === "static" ? new URL("sw.js", document.baseURI).href : "/ui/sw.js", {scope: window.supportterConfig?.siteMode === "static" ? new URL("./", document.baseURI).href : "/ui", updateViaCache: "none"}).catch(() => { /* The online app remains usable when registration is blocked. */ }); });
  }
})();
