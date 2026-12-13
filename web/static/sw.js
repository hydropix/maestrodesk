'use strict';
/* Maestro — service worker: shows Web Push notifications (reminders of pending decisions).
   No offline cache. On iPhone, every push must show a notification (otherwise iOS
   removes the subscription): one is always shown. */
self.addEventListener('push', (e) => {
  let d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { body: e.data.text() }; }
  e.waitUntil(self.registration.showNotification(d.title || 'Maestro', {
    body: d.body || '', tag: d.tag || undefined, renotify: !!d.tag, icon: '/icon-192.png', badge: '/icon-192.png',
    lang: d.lang || '', data: { url: d.url || '/' },
  }));
});
self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = new URL(e.notification.data?.url || '/', self.location.origin).href;
  e.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((ws) => {
    for (const w of ws) if (new URL(w.url).origin === self.location.origin && 'focus' in w) return w.focus().then((f) => f.navigate ? f.navigate(url) : f);
    return self.clients.openWindow(url);
  }));
});
