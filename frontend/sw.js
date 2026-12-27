/* Service worker: keeps the app shell and your trips available offline.
 * Static files and trip data are network-first, so online users always get the latest
 * version; the cached copy is only used when the network fails. Other API calls
 * (search, hotels, flights...) are never cached. */
const VERSION = "v1";
const SHELL = `shell-${VERSION}`;
const DATA = "trips-data";  // cleared by the page on sign-out
const SHELL_FILES = ["/", "/index.html", "/styles.css", "/app.js", "/trips.js", "/manifest.json",
  "/icons/icon-192.png", "/icons/icon-512.png"];
const CDN_FILES = ["https://unpkg.com/leaflet@1.9.4/dist/leaflet.css", "https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL);
    await cache.addAll(SHELL_FILES);
    await Promise.allSettled(CDN_FILES.map((url) => cache.add(url)));  // nice to have
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keep = [SHELL, DATA];
    for (const key of await caches.keys()) if (!keep.includes(key)) await caches.delete(key);
    await self.clients.claim();
  })());
});

function isTripData(url) {
  return url.origin === location.origin && (url.pathname === "/api/auth/me" || /^\/api\/trips(\/\d+)?$/.test(url.pathname));
}

async function networkFirst(request, cacheName) {
  try {
    const response = await fetch(request);
    if (response.ok) (await caches.open(cacheName)).put(request, response.clone());
    return response;
  } catch (err) {
    const cached = await caches.match(request);
    if (cached) return cached;
    if (request.mode === "navigate") return caches.match("/");
    throw err;
  }
}

self.addEventListener("fetch", (event) => {
  const { request } = event;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (isTripData(url)) return event.respondWith(networkFirst(request, DATA));
  if (url.origin === location.origin && !url.pathname.startsWith("/api/")) return event.respondWith(networkFirst(request, SHELL));
  if (CDN_FILES.includes(request.url)) event.respondWith(networkFirst(request, SHELL));
});
