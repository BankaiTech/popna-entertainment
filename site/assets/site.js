// Frontsite: mobile menu, remember language for the app, logged-in buttons, pricing period and calculator.
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var store = { get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
                set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) { /* private mode */ } } };

  // Installed app (home-screen PWA, Android app, iPhone home screen): only the login is allowed there.
  // The login page itself sends a logged-in user on to their dashboard.
  var installed = false;
  try {
    installed = ['standalone', 'fullscreen', 'minimal-ui'].some(function (m) { return window.matchMedia('(display-mode: ' + m + ')').matches; })
      || window.navigator.standalone === true || document.referrer.indexOf('android-app://') === 0
      || sessionStorage.getItem('lcodesk_installed') === '1';
  } catch (e) { /* old browser: treat as a normal tab */ }
  if (installed) {
    location.replace(store.get('customer_auth') === 'true' ? '/customer/login' : '/login');
    return;
  }

  // Mobile menu
  var btn = $('.menu-btn'), nav = $('#nav');
  if (btn && nav) btn.addEventListener('click', function () {
    var open = nav.classList.toggle('open');
    btn.setAttribute('aria-expanded', open ? 'true' : 'false');
  });

  // Language: remember the choice so the app opens in the same language.
  $$('a[data-lang]').forEach(function (a) {
    a.addEventListener('click', function () { store.set('language', a.getAttribute('data-lang')); });
  });
  var lang = document.documentElement.lang || 'en';
  if (lang !== 'en') store.set('language', lang);
  // English page, phone set to an Indian language, no choice made yet: offer that language.
  var sug = $('#lang-suggest');
  if (sug && !store.get('language')) {
    var want = (navigator.languages || [navigator.language || '']).map(function (l) { return String(l).slice(0, 2); });
    for (var i = 0; i < want.length; i++) {
      var link = $('a[data-suggest="' + want[i] + '"]', sug);
      if (link) { link.hidden = false; sug.hidden = false; break; }
    }
  }

  // Logged in to the app (staff): "Open app" instead of "Log in"; Renew on plans instead of Get started.
  var staff = null;
  try {
    var a = JSON.parse(store.get('auth-storage') || 'null');
    if (a && a.isAuthenticated === true && a.role && a.role !== 'customer') staff = a.role;
  } catch (e) { /* not logged in */ }
  if (staff) {
    var home = staff === 'superadmin' ? '/superadmin/dashboard' : '/admin/dashboard';
    $$('[data-login]').forEach(function (el) { el.textContent = el.getAttribute('data-open-label'); el.setAttribute('href', home); });
    $$('[data-signup]').forEach(function (el) { el.hidden = true; });
    if (staff === 'admin') $$('[data-renew]').forEach(function (el) { el.hidden = false; });
  }

  // Pricing: billing period
  var fmt = function (n) { return '₹' + Math.round(n).toLocaleString('en-IN'); };
  var fill = function (s, v) { return String(s).replace(/\{(\w+)\}/g, function (m, k) { return k in v ? v[k] : m; }); };
  var months = 1;
  function showPeriod() {
    $$('.plan[data-p1]').forEach(function (card) {
      var total = Number(card.getAttribute('data-p' + months)), one = Number(card.getAttribute('data-one'));
      var save = one * months - total;
      $('[data-per-month]', card).textContent = fmt(total / months);
      var b = $('[data-billed]', card);
      var txt = months === 1 ? b.getAttribute('data-billed-monthly') : fill(b.getAttribute('data-billed-every'), { total: fmt(total), n: months });
      if (save > 0) txt += ' · ' + fill(b.getAttribute('data-save-label'), { amount: fmt(save) });
      b.textContent = txt;
    });
    $$('.period button').forEach(function (x) { x.setAttribute('aria-pressed', Number(x.getAttribute('data-months')) === months ? 'true' : 'false'); });
    calc();
  }
  $$('.period button').forEach(function (x) {
    x.addEventListener('click', function () { months = Number(x.getAttribute('data-months')) || 1; showPeriod(); });
  });

  // Pricing: calculator (same rules as the server)
  var dataEl = $('#price-data'), input = $('#calc-n'), P = null;
  try { P = dataEl ? JSON.parse(dataEl.textContent) : null; } catch (e) { P = null; }
  function calc() {
    if (!P || !input) return;
    var n = Math.max(0, Math.min(999999, Math.floor(Number(input.value) || 0)));
    var tier = null, i;
    for (i = 0; i < P.tiers.length; i++) { if (n <= P.tiers[i].customers) { tier = P.tiers[i]; break; } }
    var name, covers, total;
    if (tier) {
      name = P.labels.plans[i]; covers = tier.customers; total = tier.prices[months];
    } else {
      var top = P.tiers[P.tiers.length - 1], extra = Math.ceil((n - top.customers) / 100);
      var monthly = top.prices[1] + P.per100 * extra;
      name = P.labels.enterprise; covers = top.customers + extra * 100; total = Math.round(monthly * P.mult[months]);
    }
    var set = function (k, v) { var el = $('[data-calc="' + k + '"]'); if (el) el.textContent = v; };
    set('plan', name + ' · ' + fill(P.labels.upTo, { n: covers.toLocaleString('en-IN') }));
    set('total', fmt(total));
    set('month', fmt(total / months));
    set('sms', (tier ? tier.sms : covers).toLocaleString('en-IN'));
  }
  if (input) input.addEventListener('input', calc);
  if ($('.period')) showPeriod();

  // Services page: "Request a quote" pop-up -> POST /api/signup-requests (kind=website). Shown in Superadmin.
  var dlg = $('#quote-dlg');
  var qf = $('#quote-form');
  if (dlg && qf && typeof dlg.showModal === 'function') {
    var errBox = $('[data-quote-error]', qf);
    var fields = $('[data-quote-fields]', qf);
    var done = $('[data-quote-done]', qf);
    var submitBtn = $('button[type=submit]', qf);
    var showErr = function (msg) { errBox.textContent = msg || ''; };
    $$('[data-quote]').forEach(function (b) {
      b.addEventListener('click', function () {
        var type = b.getAttribute('data-quote');
        var radio = $('input[name=website_type][value="' + type + '"]', qf);
        if (radio) radio.checked = true;
        fields.hidden = false; done.hidden = true; showErr('');
        dlg.showModal();
        var first = $('input[name=name]', qf);
        if (first) first.focus();
      });
    });
    $$('[data-quote-close]', qf).forEach(function (b) { b.addEventListener('click', function () { dlg.close(); }); });
    dlg.addEventListener('click', function (e) { if (e.target === dlg) dlg.close(); });  // click on the dark backdrop
    qf.addEventListener('input', function () { showErr(''); });
    qf.addEventListener('submit', function (e) {
      e.preventDefault();
      var v = function (n) { var el = qf.elements[n]; return el ? String(el.value || '').trim() : ''; };
      if (!v('name') || !v('mobile') || !v('business_name') || !v('city')) return showErr(qf.getAttribute('data-required'));
      var digits = v('mobile').replace(/\D/g, '').slice(-10);
      if (!/^[6-9]\d{9}$/.test(digits)) return showErr(qf.getAttribute('data-mobile-bad'));
      var typeEl = $('input[name=website_type]:checked', qf);
      var body = {
        kind: 'website', website_type: typeEl ? typeEl.value : 'revamp',
        name: v('name'), mobile: digits, business_name: v('business_name'), city: v('city'), email: v('email'),
        site_url: v('site_url'), budget: v('budget'), timeline: v('timeline'), message: v('message'),
        needs: $$('input[name=needs]:checked', qf).map(function (c) { return c.value; }),
        language: qf.getAttribute('data-lang') || 'en', website: v('website'),
      };
      submitBtn.disabled = true; submitBtn.textContent = qf.getAttribute('data-sending');
      fetch(qf.getAttribute('data-api') + '/signup-requests', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      }).then(function (r) {
        if (r.status === 201) {
          fields.hidden = true; done.hidden = false; qf.reset();
          if (window.gtag) window.gtag('event', 'generate_lead', { method: 'quote_form' });
          return;
        }
        return r.json().catch(function () { return {}; }).then(function (j) {
          var first = j && typeof j === 'object' ? Object.keys(j).map(function (k) { return [].concat(j[k])[0]; }).filter(function (x) { return typeof x === 'string'; })[0] : '';
          showErr(r.status === 400 && first ? first : qf.getAttribute('data-error'));
        });
      }).catch(function () { showErr(qf.getAttribute('data-error')); })
        .then(function () { submitBtn.disabled = false; submitBtn.textContent = qf.getAttribute('data-send'); });
    });
  }
})();
