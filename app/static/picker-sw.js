"use strict";
const CACHE = "pickplot-picker-v5";
const ASSETS = ["/static/picker.css", "/static/picker-offline.html", "/static/picker-icon.svg",
    "/static/picker-icon-192.png", "/static/picker-icon-512.png", "/static/picker.webmanifest", "/static/picker.js", "/static/picker-sync.js"];
self.addEventListener("install", (event) => {
    event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(ASSETS)));
});
self.addEventListener("activate", (event) => {
    event.waitUntil(caches.keys().then((keys) => Promise.all(keys
        .filter((key) => key.startsWith("pickplot-picker-") && key !== CACHE)
        .map((key) => caches.delete(key)))).then(() => self.clients.claim()));
});
self.addEventListener("fetch", (event) => {
    const url = new URL(event.request.url);
    if (event.request.method !== "GET" || url.origin !== self.location.origin) return;
    if (event.request.mode === "navigate" && url.pathname === "/picker") {
        event.respondWith(fetch(event.request).catch(async () =>
            (await caches.open(CACHE)).match("/static/picker-offline.html")));
    } else if (ASSETS.includes(url.pathname)) {
        event.respondWith((async () =>
            (await (await caches.open(CACHE)).match(event.request)) || fetch(event.request))());
    }
});
