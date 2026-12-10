
const CACHE_NAME = "dis-mobile-v4";

const APP_FILES = [
    "/mobile/",
    "/mobile/index.html",
    "/mobile/style.css",
    "/mobile/app.js",
    "/mobile/manifest.json",
    "/mobile/icon-192.png",
    "/mobile/icon-512.png"
];

self.addEventListener("install", event => {
    event.waitUntil(
        caches.open(CACHE_NAME).then(cache => cache.addAll(APP_FILES))
    );
    self.skipWaiting();
});

self.addEventListener("activate", event => {
    event.waitUntil(
        caches.keys().then(keys =>
            Promise.all(
                keys
                    .filter(key =>
                        key.startsWith("dis-mobile-") &&
                        key !== CACHE_NAME
                    )
                    .map(key => caches.delete(key))
            )
        )
    );

    self.clients.claim();
});

self.addEventListener("fetch", event => {
    const request = event.request;
    const url = new URL(request.url);

    if (
        request.method !== "GET" ||
        url.origin !== self.location.origin ||
        url.pathname.startsWith("/auth/") ||
        url.pathname.startsWith("/inventory") ||
        url.pathname.startsWith("/orders") ||
        url.pathname.startsWith("/sales") ||
        url.pathname.startsWith("/receiving") ||
        url.pathname.startsWith("/customers") ||
        url.pathname.startsWith("/suppliers") ||
        url.pathname.startsWith("/reports") ||
        url.pathname.startsWith("/dashboard/")
    ) {
        return;
    }

    if (url.pathname.startsWith("/mobile/")) {
        event.respondWith(
            caches.match(request).then(cached =>
                cached || fetch(request)
            )
        );
    }
});
