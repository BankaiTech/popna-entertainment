// Google Analytics (GA4) for the public website only: never loaded inside the operator or customer app.
// The measurement ID comes from the page (<html data-ga="G-...">), set by scripts/build-site.mjs.
(function () {
  'use strict';
  var id = document.documentElement.getAttribute('data-ga');
  if (!id) return;
  window.dataLayer = window.dataLayer || [];
  function gtag() { window.dataLayer.push(arguments); }
  window.gtag = gtag;
  gtag('js', new Date());
  gtag('config', id);

  // Events worth importing into Google Ads as conversions (GA4 → Admin → Key events).
  document.addEventListener('click', function (e) {
    var a = e.target && e.target.closest ? e.target.closest('a') : null;
    if (!a) return;
    var href = a.getAttribute('href') || '';
    if (href.indexOf('/login?signup=1') === 0) gtag('event', 'sign_up_click', { link_text: (a.textContent || '').trim().slice(0, 60) });
    else if (href.indexOf('tel:') === 0) gtag('event', 'generate_lead', { method: 'phone' });
    else if (href.indexOf('https://wa.me/') === 0) gtag('event', 'generate_lead', { method: 'whatsapp' });
    else if (href.indexOf('mailto:') === 0) gtag('event', 'generate_lead', { method: 'email' });
    else if (/\/tour\/$/.test(href)) gtag('event', 'tour_click');
  }, true);
})();
