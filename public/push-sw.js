// Phone / browser notifications for LCO Desk (loaded into the app's service worker; see vite.config.ts).
// The server sends {title, body, url, tag}. Tapping the notification opens that page of the app.
self.addEventListener('push', (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch (e) { d = { body: event.data ? event.data.text() : '' }; }
  event.waitUntil(self.registration.showNotification(d.title || 'LCO Desk', {
    body: d.body || '',
    icon: '/lcodesk-icon-192.png',
    badge: '/lcodesk-icon-192.png',
    tag: d.tag || undefined,
    data: { url: d.url || '/admin/dashboard' },
  }));
});

self.addEventListener('notificationclick', (event) => {
  event.notification.close();
  const url = new URL((event.notification.data && event.notification.data.url) || '/', self.location.origin);
  if (url.origin !== self.location.origin) return; // only our own pages
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then((list) => {
    for (const c of list) {
      if (new URL(c.url).origin === url.origin && 'focus' in c) {
        return c.focus().then((w) => (w && 'navigate' in w ? w.navigate(url.href) : w));
      }
    }
    return self.clients.openWindow(url.href);
  }));
});
