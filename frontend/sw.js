"use strict";
// Only this public, self-contained offline page is cached. Never cache learning data or API responses.
const ROOT = new URL("./", self.location.href);
const PREFIX = "supportter-pwa-" + encodeURIComponent(ROOT.pathname) + "-";
const CACHE = PREFIX + "v2";
const OFFLINE = new URL("assets/offline.html", ROOT).href;
self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE).then(cache => cache.add(new Request(OFFLINE, {cache: "reload"}))).then(() => self.skipWaiting()));
});
self.addEventListener("activate", event => {
  event.waitUntil(caches.keys().then(keys => Promise.all(keys.filter(key => key.startsWith(PREFIX) && key !== CACHE).map(key => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", event => {
  const request = event.request, url = new URL(request.url);
  if (request.method !== "GET" || request.mode !== "navigate" || url.origin !== self.location.origin || ![ROOT.pathname, ROOT.pathname.slice(0, -1), ROOT.pathname + "index.html"].includes(url.pathname)) return;
  event.respondWith(fetch(request).catch(async () => (await caches.match(OFFLINE)) || new Response("インターネットへの接続を確認してください。", {status: 503, headers: {"Content-Type": "text/plain; charset=utf-8"}})));
});
