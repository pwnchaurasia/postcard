/* Postcard offline reading. Served at /sw.js (nginx: try_files /_sw.js), uploaded by `postcard server home`.
 *
 *  - Pages: network first, the cached copy when offline. A page that comes back 404/410 (unpublished,
 *    expired, rotated) is deleted from the cache too, so taking a link down also removes it from phones.
 *  - /_s/* and /<id>/a/*: content-hashed, never change: cache first.
 *  - Pages post {type: "precache", urls} to save a whole folder (or, from the index, everything).
 *    Those background fetches carry X-Postcard-Precache: 1 so `postcard stats` doesn't count them as views.
 */
const CACHE = "postcard-v1";
const IMMUTABLE = /^\/(_s|[A-Za-z0-9]{12}\/a)\/[^/]+$/;
const PAGE = /^\/[A-Za-z0-9_-]{6,64}(\/[^/]*)?\/?$/;
const ASSET_REF = /(?:src|href)="(\/(?:_s|[A-Za-z0-9]{12}\/a)\/[^"]+)"/g;
const CSS_REF = /url\("?([^")]+)"?\)/g;
const recent = new Map(); // url -> time of last precache, so reloads don't refetch everything

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (e) => e.waitUntil(self.clients.claim()));

const pageKey = (url) => new URL(url, self.location.origin).pathname.replace(/\/+$/, "") || "/";

async function savePage(cache, res, key) {
  if (res.ok) await cache.put(key, res.clone());
  else if (res.status === 404 || res.status === 410) await cache.delete(key);
}

async function cacheAssets(cache, html, base) {
  const refs = new Set();
  for (const m of html.matchAll(ASSET_REF)) refs.add(m[1]);
  for (const ref of refs) {
    if (await cache.match(ref)) continue;
    try {
      const res = await fetch(ref);
      if (!res.ok) continue;
      await cache.put(ref, res.clone());
      if (ref.endsWith(".css")) {  // fonts and images the stylesheet points at
        const css = await res.text();
        for (const m of css.matchAll(CSS_REF)) {
          if (/^(data:|https?:|#)/.test(m[1])) continue;
          const u = new URL(m[1], new URL(ref, base)).pathname;
          if (IMMUTABLE.test(u) && !(await cache.match(u))) {
            const r = await fetch(u).catch(() => null);
            if (r && r.ok) await cache.put(u, r);
          }
        }
      }
    } catch (_) { /* offline or gone: skip */ }
  }
}

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;

  if (IMMUTABLE.test(url.pathname)) {
    e.respondWith(caches.open(CACHE).then(async (cache) => {
      const hit = await cache.match(url.pathname);
      if (hit) return hit;
      const res = await fetch(req);
      if (res.ok) cache.put(url.pathname, res.clone());
      return res;
    }));
    return;
  }

  if (req.mode === "navigate" && PAGE.test(url.pathname)) {
    const key = pageKey(url.pathname);
    e.respondWith((async () => {
      const cache = await caches.open(CACHE);
      try {
        const res = await fetch(req);
        await savePage(cache, res, key);
        if (res.ok) res.clone().text().then((html) => cacheAssets(cache, html, url.href));
        return res;
      } catch (err) {
        const hit = await cache.match(key);
        if (hit) return hit;
        return new Response("<!doctype html><meta name=viewport content='width=device-width'><body style='font:16px system-ui;background:#161b22;color:#c9d1d9;padding:2em'>📮 You're offline and this page wasn't saved yet.",
          { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } });
      }
    })());
  }
});

self.addEventListener("message", (e) => {
  const msg = e.data || {};
  if (msg.type !== "precache" || !Array.isArray(msg.urls)) return;
  e.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    const now = Date.now();
    let n = 0;
    for (const raw of new Set(msg.urls)) {
      if (typeof raw !== "string" || !PAGE.test(raw)) continue;
      const key = pageKey(raw);
      if (!msg.force && now - (recent.get(key) || 0) < 3600e3) continue;
      recent.set(key, now);
      try {
        const res = await fetch(key, { credentials: "same-origin", headers: { "X-Postcard-Precache": "1" } });
        await savePage(cache, res, key);
        if (res.ok) { await cacheAssets(cache, await res.clone().text(), self.location.origin + key); n++; }
      } catch (_) { /* offline: keep what we have */ }
    }
    if (e.source) e.source.postMessage({ type: "precached", n, force: !!msg.force });
  })());
});
