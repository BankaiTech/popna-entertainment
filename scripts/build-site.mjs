// Builds the public frontsite (lcodesk.in/, /ta/, /pricing/, /features/...) as plain HTML after `vite build`.
// Why static: search engines and link previews read the full text at once; pages are fast and need no app code.
//
//   node scripts/build-site.mjs        (run by `npm run build`)
//
// Text: site/i18n/<lang>.json (English is the fallback for any missing text).
// Prices: read from backend/config/settings.py, the same numbers the server charges.
// Every text is HTML-escaped; pages carry a strict Content-Security-Policy (no inline scripts).
import crypto from 'node:crypto';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { frontsitePatterns } from './frontsite-paths.mjs';
import { loadEnv } from 'vite';

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DIST = path.join(ROOT, 'dist');
const SITE = path.join(ROOT, 'site');
const BASE = 'https://lcodesk.in';
const LANGS = ['en', 'ta', 'hi', 'te', 'kn', 'ml'];
const HREFLANG = { en: 'en-IN', ta: 'ta-IN', hi: 'hi-IN', te: 'te-IN', kn: 'kn-IN', ml: 'ml-IN' };
const CONTACT = { phone: '+918072787387', phoneShown: '+91 80727 87387', whatsapp: '918072787387', email: 'bankai.tech12@gmail.com' };
const PLAN_NAMES = ['Starter', 'Growth', 'Pro'];
// "We build it for you" services (site/i18n services.*). Starting prices in rupees; change them here only.
const SERVICE_PRICES = {
  build: [14999, 29999, 89999],                // Website, Website + payments, Complete package (one-time, basic cloud set up)
  support: { cloud: 999, aws: 1999 },          // "With support" per month: bill alerts + bug fixes (cloud bill is the client's)
  cloudBill: { cloud: [500, 1000], aws: [1500, 3000] },  // what the client pays the cloud company, roughly, per month
  hourly: 500,                                 // fixes / changes without a support plan
};
// The API the website's request form posts to (same as the app's). Read like Vite does: .env files + VITE_* env vars.
const SITE_API = (() => {
  const env = loadEnv(process.env.BUILD_MODE || 'production', ROOT, 'VITE_');
  return (env.VITE_API_BASE_URL || '/api').replace(/\/+$/, '');
})();
const SITE_API_ORIGIN = /^https?:\/\//.test(SITE_API) ? new URL(SITE_API).origin : '';
const waLink = (msg) => `https://wa.me/${CONTACT.whatsapp}?text=${encodeURIComponent(msg)}`;
const TODAY = new Date().toISOString().slice(0, 10);
// Google Analytics 4 for the website pages (not the app). Empty = no analytics tag at all.
const GA_ID = 'G-VM6KCEX9PL';

if (!fs.existsSync(path.join(DIST, 'app.html'))) {
  console.error('dist/app.html is missing: run `vite build` first.');
  process.exit(1);
}

// ---------- prices (single source: backend settings) ----------
function readPrices() {
  const src = fs.readFileSync(path.join(ROOT, 'backend', 'config', 'settings.py'), 'utf8');
  // Only the real list (not the example in the comment above it).
  const block = src.slice(src.indexOf('PRICE_TIERS = ['), src.indexOf('PRICE_PER_100_ABOVE_TOP ='));
  const tiers = [...block.matchAll(/\{"max":\s*(\d+),\s*"sms":\s*(\d+),\s*"prices":\s*\{"1":\s*(\d+),\s*"3":\s*(\d+),\s*"6":\s*(\d+),\s*"12":\s*(\d+)\}\}/g)]
    .map((m) => ({ customers: +m[1], sms: +m[2], prices: { 1: +m[3], 3: +m[4], 6: +m[5], 12: +m[6] } }));
  const per100 = +(src.match(/PRICE_PER_100_ABOVE_TOP\s*=\s*Decimal\(env\("PRICE_PER_100_ABOVE_TOP",\s*"(\d+)"\)\)/) || [])[1];
  const multLine = (src.match(/PRICE_MONTH_MULTIPLIERS\s*=\s*\{([^}]*)\}/) || [])[1] || '';
  const mult = Object.fromEntries([...multLine.matchAll(/(\d+):\s*Decimal\("([\d.]+)"\)/g)].map((m) => [m[1], +m[2]]));
  const rate = +(fs.readFileSync(path.join(ROOT, 'backend', 'orgs', 'models.py'), 'utf8')
    .match(/sms_rate = models\.DecimalField\([^)]*default=Decimal\("([\d.]+)"\)/) || [])[1];
  if (tiers.length !== 3 || !per100 || !mult['12'] || !rate) throw new Error('Could not read prices from backend settings');
  return { tiers, per100, mult: { 1: mult['1'], 3: mult['3'], 6: mult['6'], 12: mult['12'] }, rate };
}
const PRICES = readPrices();

// ---------- text ----------
const EN = JSON.parse(fs.readFileSync(path.join(SITE, 'i18n', 'en.json'), 'utf8'));
const TEXT = Object.fromEntries(LANGS.map((l) => {
  const file = path.join(SITE, 'i18n', `${l}.json`);
  return [l, l === 'en' ? EN : deepMerge(EN, JSON.parse(fs.readFileSync(file, 'utf8')))];
}));
function deepMerge(base, over) {
  if (Array.isArray(base)) return Array.isArray(over) && over.length === base.length ? over.map((v, i) => deepMerge(base[i], v)) : base;
  if (base && typeof base === 'object') {
    const out = { ...base };
    for (const k of Object.keys(base)) if (over && k in over) out[k] = deepMerge(base[k], over[k]);
    return out;
  }
  return typeof over === typeof base ? over : base;
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const fill = (s, vars = {}) => String(s).replace(/\{(\w+)\}/g, (m, k) => (k in vars ? vars[k] : m));
const inr = (n) => `₹${Math.round(n).toLocaleString('en-IN')}`;
const num = (n) => n.toLocaleString('en-IN');
const jsonLd = (obj) => `<script type="application/ld+json">${JSON.stringify(obj).replace(/</g, '\\u003c')}</script>`;

// ---------- pages ----------
const FEATURES = ['cable', 'broadband', 'collection', 'sms'];
const PAGES = [
  { id: 'home', path: '' },
  { id: 'pricing', path: 'pricing/' },
  { id: 'tour', path: 'tour/' },
  { id: 'services', path: 'services/' },
  ...FEATURES.map((f) => ({ id: `feature:${f}`, path: `features/${EN.features[f].slug}/` })),
];
const LEGAL = [
  { id: 'terms', path: 'terms/', file: 'terms.html' },
  { id: 'privacy', path: 'privacy/', file: 'privacy.html' },
  { id: 'refund', path: 'refund-policy/', file: 'refund.html' },
  { id: 'delete-account', path: 'delete-account/', file: 'delete-account.html' },
];
const signupSize = (n) => (n <= 500 ? 'under_500' : n <= 2000 ? '500_2000' : n <= 5000 ? '2000_5000' : 'over_5000');
const url = (lang, p) => `${lang === 'en' ? '' : `/${lang}`}/${p}`;

// ---------- assets (cache-busted by content hash) ----------
const ASSET = {};
function copyAsset(name) {
  const data = fs.readFileSync(path.join(SITE, 'assets', name));
  fs.mkdirSync(path.dirname(path.join(DIST, 'site', name)), { recursive: true });
  fs.writeFileSync(path.join(DIST, 'site', name), data);
  ASSET[name] = `/site/${name}?v=${crypto.createHash('sha256').update(data).digest('hex').slice(0, 10)}`;
}
['site.css', 'site.js', 'analytics.js', 'og.png'].forEach(copyAsset);
// App screenshots (sample data only), site/assets/shots/*.webp. kind: desk = 1200x750, mob = 600x1298, doc = 641x640.
const SHOTS = { dashboard: 'desk', customers: 'desk', cash: 'desk', complaints: 'desk', cutoff: 'desk',
  'dashboard-hi': 'desk', 'collect-te': 'mob', collect: 'mob', pay: 'mob', receipt: 'mob', 'customer-app': 'mob',
  'receipt-te': 'doc' };
const SIZE = { desk: [1200, 750], mob: [600, 1298], doc: [641, 640] };
for (const name of Object.keys(SHOTS)) copyAsset(`shots/${name}.webp`);
const img = (name, alt, { cls = '', eager = false } = {}) => {
  const [w, h] = SIZE[SHOTS[name]];
  return `<img class="shot ${SHOTS[name]}${cls ? ` ${cls}` : ''}" src="${ASSET[`shots/${name}.webp`]}" width="${w}" height="${h}" alt="${esc(alt)}"${eager ? ' fetchpriority="high"' : ' loading="lazy"'} decoding="async">`;
};
// The tour, in order: [screenshot, index into TEXT.tour.steps]
const TOUR = ['dashboard', 'customers', 'collect-te', 'pay', 'receipt', 'receipt-te', 'cash', 'cutoff', 'complaints',
  'customer-app', 'dashboard-hi'];
ASSET['logo'] = '/lcodesk-icon-192.png';

// ---------- layout ----------
// Google Analytics hosts (developers.google.com/tag-platform/security/guides/csp), only when GA_ID is set.
const GA_SRC = GA_ID ? ' https://www.googletagmanager.com' : '';
const GA_IMG = GA_ID ? ' https://*.google-analytics.com https://*.googletagmanager.com https://*.g.doubleclick.net https://www.google.com https://www.google.co.in' : '';
const GA_CONNECT = GA_ID ? ' https://*.google-analytics.com https://*.analytics.google.com https://*.googletagmanager.com https://*.g.doubleclick.net https://www.google.com' : '';
const CSP = `default-src 'self'; script-src 'self'${GA_SRC}; style-src 'self'; img-src 'self' data:${GA_IMG}; font-src 'self'; `
  + `connect-src 'self'${SITE_API_ORIGIN ? ` ${SITE_API_ORIGIN}` : ''}${GA_CONNECT}; base-uri 'self'; form-action 'self'; object-src 'none'; upgrade-insecure-requests`;

function layout({ lang, page, title, description, body, ld = [], alternates = true, crumbs = null }) {
  const t = TEXT[lang].common;
  const self = `${BASE}${url(lang, page.path)}`;
  const alt = alternates
    ? [...LANGS.map((l) => `<link rel="alternate" hreflang="${HREFLANG[l]}" href="${BASE}${url(l, page.path)}">`),
      `<link rel="alternate" hreflang="x-default" href="${BASE}${url('en', page.path)}">`].join('\n')
    : '';
  const langMenu = LANGS.map((l) => `<li><a href="${alternates ? url(l, page.path) : url(l, '')}" hreflang="${l}" lang="${l}" data-lang="${l}"${l === lang ? ' aria-current="true"' : ''}>${esc(TEXT[l].lang_name)}</a></li>`).join('');
  const suggest = lang === 'en' ? `<div class="lang-suggest" id="lang-suggest" hidden>${LANGS.filter((l) => l !== 'en').map((l) => `<a href="${url(l, page.path)}" data-lang="${l}" data-suggest="${l}" lang="${l}" hidden>${esc(fill(TEXT[l].common.view_in_lang, { lang: TEXT[l].lang_name }))} →</a>`).join('')}</div>` : '';
  const crumbsLd = crumbs ? [{
    '@context': 'https://schema.org', '@type': 'BreadcrumbList',
    itemListElement: crumbs.map(([name, href], i) => ({ '@type': 'ListItem', position: i + 1, name, item: `${BASE}${href}` })),
  }] : [];
  const footFeatures = FEATURES.map((f) => `<li><a href="${url(lang, `features/${EN.features[f].slug}/`)}">${esc(TEXT[lang].features[f].h1)}</a></li>`).join('');
  return `<!doctype html>
<html lang="${lang}"${GA_ID ? ` data-ga="${GA_ID}"` : ''}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="${CSP}">
<meta name="referrer" content="strict-origin-when-cross-origin">
<meta name="application-name" content="LCO Desk">
<meta name="apple-mobile-web-app-title" content="LCO Desk">
<title>${esc(title)}</title>
<meta name="description" content="${esc(description)}">
<link rel="canonical" href="${self}">
${alt}
<meta property="og:type" content="website">
<meta property="og:site_name" content="LCO Desk">
<meta property="og:title" content="${esc(title)}">
<meta property="og:description" content="${esc(description)}">
<meta property="og:url" content="${self}">
<meta property="og:image" content="${BASE}/site/og.png">
<meta property="og:locale" content="${HREFLANG[lang].replace('-', '_')}">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#6d28d9">
<meta name="color-scheme" content="light">
<link rel="icon" type="image/png" sizes="32x32" href="/favicon-32.png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="stylesheet" href="${ASSET['site.css']}">
<script src="${ASSET['site.js']}" defer></script>
${GA_ID ? `<script src="https://www.googletagmanager.com/gtag/js?id=${GA_ID}" async></script>
<script src="${ASSET['analytics.js']}" defer></script>` : ''}
${[...ld, ...crumbsLd].map(jsonLd).join('\n')}
</head>
<body>
<a class="skip" href="#main">${esc(t.skip)}</a>
<header class="top">
  <div class="wrap bar">
    <a class="brand" href="${url(lang, '')}" aria-label="LCO Desk"><img src="${ASSET.logo}" width="32" height="32" alt=""><span>LCO Desk</span></a>
    <a class="btn primary mobile-cta" href="/login?signup=1" data-signup>${esc(t.get_started)}</a>
    <button class="menu-btn" type="button" aria-expanded="false" aria-controls="nav">${esc(t.menu)}</button>
    <nav id="nav" class="nav" aria-label="${esc(t.menu)}">
      <a href="${url(lang, '')}#features">${esc(t.nav_features)}</a>
      <a href="${url(lang, 'tour/')}">${esc(t.nav_tour)}</a>
      <a href="${url(lang, 'pricing/')}">${esc(t.nav_pricing)}</a>
      <a href="${url(lang, 'services/')}">${esc(t.nav_services)}</a>
      <a href="#contact">${esc(t.nav_contact)}</a>
      <details class="lang"><summary>${esc(TEXT[lang].lang_name)}</summary><ul aria-label="${esc(t.language)}">${langMenu}</ul></details>
      <a class="btn ghost" href="/login" data-login data-open-label="${esc(t.open_app)}">${esc(t.login)}</a>
      <a class="btn primary" href="/login?signup=1" data-signup>${esc(t.get_started)}</a>
    </nav>
  </div>
  ${suggest}
</header>
<main id="main">
${body}
</main>
<footer class="foot" id="contact">
  <div class="wrap cols">
    <div>
      <p class="brand"><img src="${ASSET.logo}" width="28" height="28" alt=""><span>LCO Desk</span></p>
      <p class="muted">${esc(t.brand_tag)}</p>
      <p class="muted">${esc(t.made_in)}</p>
    </div>
    <div><h2>${esc(t.footer_product)}</h2><ul>
      <li><a href="${url(lang, 'tour/')}">${esc(t.nav_tour)}</a></li>
      <li><a href="${url(lang, 'pricing/')}">${esc(t.nav_pricing)}</a></li>
      <li><a href="${url(lang, 'services/')}">${esc(t.nav_services)}</a></li>
      <li><a href="/login">${esc(t.login)}</a></li>
      <li><a href="/login?signup=1">${esc(t.get_started)}</a></li>
      <li><a href="/customer/login">${esc(t.customer_login)}</a></li>
    </ul></div>
    <div><h2>${esc(t.nav_features)}</h2><ul>${footFeatures}</ul></div>
    <div><h2>${esc(t.nav_contact)}</h2><ul>
      <li><a href="tel:${CONTACT.phone}">${esc(CONTACT.phoneShown)}</a></li>
      <li><a href="https://wa.me/${CONTACT.whatsapp}" rel="noopener noreferrer" target="_blank">WhatsApp ↗</a></li>
      <li><a href="mailto:${CONTACT.email}">${esc(CONTACT.email)}</a></li>
    </ul>
    <h2>${esc(t.footer_legal)}</h2><ul>
      <li><a href="/terms/">${esc(t.terms)}</a></li>
      <li><a href="/privacy/">${esc(t.privacy)}</a></li>
      <li><a href="/refund-policy/">${esc(t.refund)}</a></li>
      <li><a href="/delete-account/">${esc(t.delete_account)}</a></li>
    </ul></div>
  </div>
  <p class="wrap muted small serves">${esc(t.serves)}</p>
  <div class="wrap langs">${LANGS.map((l) => `<a href="${alternates ? url(l, page.path) : url(l, '')}" lang="${l}" data-lang="${l}">${esc(TEXT[l].lang_name)}</a>`).join(' · ')}</div>
  <p class="wrap muted small">© ${new Date().getFullYear()} LCO Desk (lcodesk.in). ${esc(t.rights)}</p>
</footer>
</body>
</html>
`;
}

// ---------- building blocks ----------
// States we serve, for search engines (alphabetical; every state is equal).
const AREA_LD = [{ '@type': 'Country', name: 'India' }, ...["Andhra Pradesh", "Assam", "Bihar", "Chhattisgarh", "Delhi", "Goa", "Gujarat", "Haryana", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Odisha", "Puducherry", "Punjab", "Rajasthan", "Tamil Nadu", "Telangana", "Uttar Pradesh", "Uttarakhand", "West Bengal"].map((name) => ({ '@type': 'State', name }))];
// Other ways people type our name. Tells Google "lcodesk" is a brand, not a typo of something else.
const BRAND_ALT = ['lcodesk', 'LCODesk', 'lcodesk.in', 'LCO Desk India'];
// Google's site name comes from WebSite data on the home page.
const SITE_LD = { '@context': 'https://schema.org', '@type': 'WebSite', name: 'LCO Desk', alternateName: BRAND_ALT, url: `${BASE}/` };
const ORG_LD = {
  '@context': 'https://schema.org', '@type': 'Organization', name: 'LCO Desk', alternateName: BRAND_ALT, url: BASE, logo: `${BASE}/lcodesk-icon-512.png`,
  email: CONTACT.email, telephone: CONTACT.phone, areaServed: 'IN',
  contactPoint: [{ '@type': 'ContactPoint', telephone: CONTACT.phone, email: CONTACT.email, contactType: 'sales',
    areaServed: 'IN', availableLanguage: ['English', 'Tamil', 'Hindi', 'Telugu', 'Kannada', 'Malayalam'] }],
};
const appLd = (lang) => ({
  '@context': 'https://schema.org', '@type': 'SoftwareApplication', name: 'LCO Desk', alternateName: BRAND_ALT, areaServed: AREA_LD,
  applicationCategory: 'BusinessApplication', operatingSystem: 'Web, Android, iOS',
  description: TEXT[lang].home.description, url: `${BASE}${url(lang, '')}`, inLanguage: HREFLANG[lang],
  offers: { '@type': 'AggregateOffer', priceCurrency: 'INR', lowPrice: PRICES.tiers[0].prices[1],
    highPrice: PRICES.tiers[PRICES.tiers.length - 1].prices[1], offerCount: PRICES.tiers.length },
});
const faqLd = (faq) => ({
  '@context': 'https://schema.org', '@type': 'FAQPage',
  mainEntity: faq.map(([q, a]) => ({ '@type': 'Question', name: q, acceptedAnswer: { '@type': 'Answer', text: a } })),
});
const faqBlock = (title, faq) => `<section class="wrap faq"><h2>${esc(title)}</h2>${faq.map(([q, a]) => `<details><summary>${esc(q)}</summary><p>${esc(a)}</p></details>`).join('')}</section>`;
const cta = (lang) => {
  const t = TEXT[lang].common;
  return `<section class="cta"><div class="wrap">
  <h2>${esc(t.cta_title)}</h2><p>${esc(t.cta_text)}</p>
  <p class="actions"><a class="btn primary big" href="/login?signup=1">${esc(t.get_started)}</a>
  <a class="btn ghost big" href="tel:${CONTACT.phone}">${esc(t.call_us)}: ${esc(CONTACT.phoneShown)}</a></p>
  <p class="small muted">${esc(t.email_us)}: <a href="mailto:${CONTACT.email}">${esc(CONTACT.email)}</a></p>
</div></section>`;
};
function planCards(lang, { months = 1, withButtons = true } = {}) {
  const t = TEXT[lang];
  return `<div class="plans">${PRICES.tiers.map((tier, i) => {
    const total = tier.prices[months];
    const save = tier.prices[1] * months - total;
    const data = Object.entries(tier.prices).map(([m, p]) => `data-p${m}="${p}"`).join(' ');
    return `<article class="plan${i === 1 ? ' popular' : ''}" ${data} data-one="${tier.prices[1]}" data-customers="${tier.customers}">
    ${i === 1 ? `<span class="badge">${esc(t.common.most_popular)}</span>` : ''}
    <h3>${esc(PLAN_NAMES[i])}</h3>
    <p class="muted">${esc(fill(t.common.up_to, { n: num(tier.customers) }))}</p>
    <p class="price"><span data-per-month>${inr(total / months)}</span> <small>${esc(t.common.per_month)}</small></p>
    <p class="muted small" data-billed data-billed-monthly="${esc(t.pricing.billed_monthly)}" data-billed-every="${esc(t.pricing.billed_every)}" data-save-label="${esc(t.pricing.you_save)}">${months === 1 ? esc(t.pricing.billed_monthly) : esc(fill(t.pricing.billed_every, { total: inr(total), n: months }))}${save > 0 ? ` · ${esc(fill(t.pricing.you_save, { amount: inr(save) }))}` : ''}</p>
    <ul class="ticks">
      <li><strong>${esc(fill(t.common.sms_included, { n: num(tier.sms) }))}</strong></li>
      <li>${esc(t.pricing.all_staff)}</li>
      <li>${esc(t.common.every_feature)}</li>
    </ul>
    ${withButtons ? `<a class="btn ${i === 1 ? 'primary' : 'ghost'}" href="/login?signup=1&amp;size=${signupSize(tier.customers)}" data-signup>${esc(t.common.get_started)}</a>
    <a class="btn primary" href="/renew" data-renew hidden>${esc(t.pricing.renew)}</a>` : ''}
  </article>`;
  }).join('')}</div>`;
}

// ---------- page bodies ----------
// Icons for the "different" cards, in the same order as home.diff (lucide-style, stroke = currentColor).
const svg = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
const DIFF_ICONS = [
  svg('<path d="m5 8 6 6"/><path d="m4 14 6-6 2-3"/><path d="M2 5h12"/><path d="M7 2h1"/><path d="m22 22-5-10-5 10"/><path d="M14 18h6"/>'),
  svg('<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>'),
  svg('<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z"/><path d="m9 11 2 2 4-4"/>'),
  svg('<path d="M12 20h.01"/><path d="M8.5 16.43a5 5 0 0 1 7 0"/><path d="M5 12.86a10 10 0 0 1 5.17-2.69"/><path d="M19 12.86a10 10 0 0 0-2-1.52"/><path d="M2 8.82a15 15 0 0 1 4.18-2.64"/><path d="M22 8.82a15 15 0 0 0-11.29-3.76"/><path d="m2 2 20 20"/>'),
  svg('<rect x="3" y="3" width="5" height="5" rx="1"/><rect x="16" y="3" width="5" height="5" rx="1"/><rect x="3" y="16" width="5" height="5" rx="1"/><path d="M21 16h-3a2 2 0 0 0-2 2v3"/><path d="M12 7v3a2 2 0 0 1-2 2H7"/><path d="M16 12h1"/><path d="M12 16v.01"/><path d="M12 21v-1"/>'),
  svg('<path d="M19 7V4a1 1 0 0 0-1-1H5a2 2 0 0 0 0 4h15a1 1 0 0 1 1 1v4h-3a2 2 0 0 0 0 4h3a1 1 0 0 0 1-1v-2a1 1 0 0 0-1-1"/><path d="M3 5v14a2 2 0 0 0 2 2h15a1 1 0 0 0 1-1v-4"/>'),
  svg('<path d="M20 10c0 5-5.54 10.19-7.4 11.8a1 1 0 0 1-1.2 0C9.54 20.19 4 15 4 10a8 8 0 0 1 16 0"/><circle cx="12" cy="10" r="3"/>'),
  svg('<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>'),
];
function homeBody(lang) {
  const t = TEXT[lang];
  const h = t.home;
  const featLink = (f) => url(lang, `features/${EN.features[f].slug}/`);
  return `
<section class="hero"><div class="wrap hero-grid">
  <div>
  <h1>${esc(h.hero_title)}</h1>
  <p class="lead">${esc(h.hero_text)}</p>
  <p class="actions"><a class="btn primary big" href="/login?signup=1" data-signup>${esc(t.common.get_started)}</a>
  <a class="btn ghost big" href="${url(lang, 'tour/')}">${esc(t.common.take_tour)} →</a></p>
  <p class="small muted">${esc(h.hero_note)}</p>
  </div>
  <div class="hero-shots" aria-hidden="true">
    ${img('dashboard', '', { eager: true })}
    ${img('receipt', '', { cls: 'phone', eager: true })}
  </div>
</div></section>
<section class="wrap unique" id="features"><h2>${esc(h.diff_title)}</h2><p class="lead">${esc(h.diff_lead)}</p><div class="cards">
  ${h.diff.map(([a, d], i) => `<article class="card"><span class="ico" aria-hidden="true">${DIFF_ICONS[i] || ''}</span><h3>${esc(a)}</h3><p>${esc(d)}</p></article>`).join('')}
</div></section>
<section class="trust"><div class="wrap"><p>✓ ${esc(h.trust)}</p></div></section>
<section class="wrap showcase" id="screens"><h2>${esc(h.showcase_title)}</h2><p class="lead">${esc(h.showcase_text)}</p>
  ${h.show.map(([a, b], i) => {
    const pics = [['dashboard'], ['collect', 'receipt'], ['cash'], ['customer-app']][i] || [];
    return `<div class="show-row${i % 2 ? ' flip' : ''}"><div class="show-text"><h3>${esc(a)}</h3><p>${esc(b)}</p></div>
    <div class="show-pics${pics.length > 1 ? ' pair' : ''}">${pics.map((n) => img(n, a, { cls: SHOTS[n] === 'mob' ? 'phone' : '' })).join('')}</div></div>`;
  }).join('')}
  <p class="center"><a class="btn primary big" href="${url(lang, 'tour/')}">${esc(t.common.take_tour)} →</a>
  <span class="small muted block">${esc(fill(h.tour_note, { n: TOUR.length }))}</span></p>
</section>
<section class="langs-sec"><div class="wrap"><h2>${esc(h.lang_title)}</h2><p class="lead">${esc(h.lang_text)}</p>
  <div class="lang-pics">
    <figure>${img('collect-te', h.lang_cap_te, { cls: 'phone' })}<figcaption>${esc(h.lang_cap_te)}</figcaption></figure>
    <figure class="wide">${img('dashboard-hi', h.lang_cap_hi)}<figcaption>${esc(h.lang_cap_hi)}</figcaption></figure>
  </div>
</div></section>
<section class="wrap messages" id="messages"><h2>${esc(h.msg_title)}</h2>
  <div class="msg-grid">
    <div class="cards">
      ${h.msg.map(([a, badge, b], i) => `<article class="card"><p class="badge-line"><span class="pill ${i === 0 ? 'now' : 'soon'}">${esc(badge)}</span></p><h3>${esc(a)}</h3><p>${esc(b)}</p></article>`).join('')}
    </div>
    <figure class="doc-fig">${img('receipt-te', h.msg_cap)}<figcaption>${esc(h.msg_cap)}</figcaption></figure>
  </div>
</section>
<section class="wrap steps"><h2>${esc(h.how_title)}</h2><ol>
  <li><h3>${esc(h.how_1_t)}</h3><p>${esc(h.how_1_d)}</p></li>
  <li><h3>${esc(h.how_2_t)}</h3><p>${esc(h.how_2_d)}</p></li>
  <li><h3>${esc(h.how_3_t)}</h3><p>${esc(h.how_3_d)}</p></li>
</ol></section>
<section class="setup"><div class="wrap"><h2>${esc(h.setup_title)}</h2><div class="cards three">
  ${h.setup.map(([a, b]) => `<article class="card"><h3>${esc(a)}</h3><p>${esc(b)}</p></article>`).join('')}
</div><p class="small muted">${esc(t.common.tc_apply)} <a href="${featLink('sms')}">${esc(h.learn_more)} →</a></p></div></section>
<section class="wrap two"><h2>${esc(h.for_title)}</h2><div class="cards two">
  <article class="card"><h3>${esc(h.for_cable_t)}</h3><p>${esc(h.for_cable_d)}</p><a href="${featLink('cable')}">${esc(h.learn_more)} →</a></article>
  <article class="card"><h3>${esc(h.for_bb_t)}</h3><p>${esc(h.for_bb_d)}</p><a href="${featLink('broadband')}">${esc(h.learn_more)} →</a></article>
  <article class="card"><h3>${esc(t.features.collection.h1)}</h3><p>${esc(t.features.collection.lead)}</p><a href="${featLink('collection')}">${esc(h.learn_more)} →</a></article>
  <article class="card"><h3>${esc(t.features.sms.h1)}</h3><p>${esc(t.features.sms.lead)}</p><a href="${featLink('sms')}">${esc(h.learn_more)} →</a></article>
</div></section>
<section class="wrap"><div class="svc-teaser">
  <div><h2>${esc(h.svc_title)}</h2><p>${esc(fill(h.svc_text, { price: inr(SERVICE_PRICES.build[0]) }))}</p></div>
  <a class="btn primary big" href="${url(lang, 'services/')}">${esc(h.svc_link)} →</a>
</div></section>
<section class="wrap"><h2>${esc(h.pricing_title)}</h2><p class="lead">${esc(h.pricing_text)}</p>
${planCards(lang)}
<p><a class="btn ghost" href="${url(lang, 'pricing/')}">${esc(t.common.see_pricing)} →</a></p></section>
${faqBlock(h.faq_title, h.faq)}
${cta(lang)}`;
}

function pricingBody(lang) {
  const t = TEXT[lang];
  const p = t.pricing;
  const top = PRICES.tiers[PRICES.tiers.length - 1];
  const data = { tiers: PRICES.tiers, per100: PRICES.per100, mult: PRICES.mult,
    labels: { plans: PLAN_NAMES, enterprise: p.enterprise, upTo: t.common.up_to, perMonth: t.common.per_month } };
  return `
<section class="hero small-hero"><div class="wrap">
  <h1>${esc(p.h1)}</h1><p class="lead">${esc(p.lead)}</p>
  <div class="period" role="group" aria-label="${esc(p.monthly)}">
    ${[1, 3, 6, 12].map((m) => `<button type="button" data-months="${m}"${m === 1 ? ' aria-pressed="true"' : ' aria-pressed="false"'}>${esc(m === 1 ? p.monthly : fill(p.months, { n: m }))}${m === 12 ? ` <em>${esc(p.pay_10_get_2)}</em>` : ''}</button>`).join('')}
  </div>
</div></section>
<section class="wrap" id="plans">${planCards(lang)}</section>
<section class="wrap enterprise">
  <div><h2>${esc(p.enterprise)}</h2><p class="muted">${esc(fill(p.more_than, { n: num(top.customers) }))}</p>
  <p class="price">${esc(fill(p.enterprise_price, { base: inr(top.prices[1]), extra: inr(PRICES.per100) }))} <small>${esc(t.common.per_month)}</small></p>
  <p class="muted">${esc(p.enterprise_sms)}</p></div>
  <div class="calc"><label for="calc-n">${esc(p.calc_label)}</label>
    <input id="calc-n" type="number" inputmode="numeric" min="0" max="999999" value="1500">
    <dl><dt>${esc(p.calc_plan)}</dt><dd data-calc="plan">-</dd>
    <dt>${esc(p.calc_total)}</dt><dd data-calc="total">-</dd>
    <dt>${esc(p.calc_per_month)}</dt><dd data-calc="month">-</dd>
    <dt>${esc(fill(t.common.sms_included, { n: '' }).trim())}</dt><dd data-calc="sms">-</dd></dl>
  </div>
</section>
<p class="wrap small muted">${esc(fill(p.extra_sms, { rate: PRICES.rate.toFixed(2) }))} ${esc(p.gateway_extra)}</p>
<script type="application/json" id="price-data">${JSON.stringify(data).replace(/</g, '\\u003c')}</script>
${faqBlock(t.home.faq_title, p.faq)}
${cta(lang)}`;
}

function tourBody(lang) {
  const t = TEXT[lang];
  const tr = t.tour;
  const n = TOUR.length;
  return `
<nav class="wrap crumbs" aria-label="Breadcrumb"><a href="${url(lang, '')}">${esc(t.common.home)}</a> › <span>${esc(t.common.nav_tour)}</span></nav>
<section class="hero small-hero"><div class="wrap">
  <h1>${esc(tr.h1)}</h1><p class="lead">${esc(tr.lead)}</p>
  <ol class="tour-index">${TOUR.map((_, i) => `<li><a href="#step-${i + 1}">${esc(tr.steps[i][0])}</a></li>`).join('')}</ol>
</div></section>
<section class="wrap tour">
  ${TOUR.map((name, i) => `<article class="tour-step ${SHOTS[name]}" id="step-${i + 1}">
    <div class="tour-text"><p class="step-no">${esc(fill(tr.step_label, { n: i + 1, total: n }))}</p>
      <h2>${esc(tr.steps[i][0])}</h2><p>${esc(tr.steps[i][1])}</p>
      <p class="tour-nav">${i > 0 ? `<a href="#step-${i}">← ${esc(tr.prev)}</a>` : ''}${i < n - 1 ? `<a href="#step-${i + 2}">${esc(tr.next)} →</a>` : ''}</p></div>
    <a class="tour-pic" href="${ASSET[`shots/${name}.webp`]}" target="_blank" rel="noopener">${img(name, tr.steps[i][0], { cls: SHOTS[name] === 'mob' ? 'phone' : '', eager: i === 0 })}</a>
  </article>`).join('')}
  <p class="small muted center">${esc(tr.sample_note)}</p>
</section>
<section class="cta"><div class="wrap">
  <h2>${esc(tr.end_title)}</h2><p>${esc(tr.end_text)}</p>
  <p class="actions"><a class="btn primary big" href="/login?signup=1" data-signup>${esc(t.common.get_started)}</a>
  <a class="btn ghost big" href="https://wa.me/${CONTACT.whatsapp}?text=${encodeURIComponent(tr.wa_text)}" rel="noopener noreferrer" target="_blank">${esc(tr.whatsapp_demo)} ↗</a></p>
  <p class="small muted">${esc(t.common.call_us)}: <a href="tel:${CONTACT.phone}">${esc(CONTACT.phoneShown)}</a></p>
</div></section>`;
}

function featureBody(lang, f) {
  const t = TEXT[lang];
  const ft = t.features[f];
  return `
<nav class="wrap crumbs" aria-label="Breadcrumb"><a href="${url(lang, '')}">${esc(t.common.home)}</a> › <span>${esc(t.common.breadcrumb_features)}</span></nav>
<section class="hero small-hero"><div class="wrap">
  <h1>${esc(ft.h1)}</h1><p class="lead">${esc(ft.lead)}</p>
  <p class="actions"><a class="btn primary big" href="/login?signup=1" data-signup>${esc(t.common.get_started)}</a>
  <a class="btn ghost big" href="${url(lang, 'pricing/')}">${esc(t.common.see_pricing)}</a></p>
</div></section>
<section class="wrap"><div class="cards three">
  ${ft.points.map(([a, b]) => `<article class="card"><h2 class="h3">${esc(a)}</h2><p>${esc(b)}</p></article>`).join('')}
</div>${ft.note ? `<p class="small muted note">${esc(ft.note)}</p>` : ''}</section>
${cta(lang)}`;
}

const SVC_ICONS = [
  svg('<circle cx="12" cy="12" r="10"/><path d="M2 12h20"/><path d="M12 2a15 15 0 0 1 0 20 15 15 0 0 1 0-20"/>'),
  svg('<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8"/><path d="M12 17v4"/>'),
  svg('<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M2 10h20"/><path d="M6 15h4"/>'),
  svg('<rect x="6" y="2" width="12" height="20" rx="2"/><path d="M11 18h2"/>'),
  svg('<path d="M17.5 19a4.5 4.5 0 1 0-1.4-8.78A7 7 0 1 0 6 18.5"/><path d="M6 19h11.5"/>'),
  svg('<circle cx="7.5" cy="15.5" r="5.5"/><path d="m21 2-9.6 9.6"/><path d="m15.5 7.5 3 3L22 7l-3-3"/>'),
];
function servicesBody(lang) {
  const t = TEXT[lang];
  const sv = t.services;
  const wa = waLink(sv.wa_msg);
  const hostCard = (key, name, note) => `<article class="host">
    <h3>${esc(name)}</h3><p class="muted small">${esc(note)}</p>
    <div class="host-row bill"><span>${esc(sv.cloud_bill)}</span><strong>${esc(fill(sv.approx, { range: `${inr(SERVICE_PRICES.cloudBill[key][0])}–${inr(SERVICE_PRICES.cloudBill[key][1]).slice(1)}` }))}</strong></div>
    <div class="host-row"><span>${esc(sv.row_without)}</span><strong class="free">${esc(sv.without_value)}</strong></div>
    <div class="host-row best"><span>${esc(sv.row_with)}</span><strong>${inr(SERVICE_PRICES.support[key])} <small>${esc(sv.per_month)}</small></strong></div>
  </article>`;
  const f = sv.form;
  const opts = (name, keys) => keys.map((k) => `<option value="${k}">${esc(f[`${name}_${k}`])}</option>`).join('');
  const quoteDialog = `<dialog class="quote-dlg" id="quote-dlg" aria-labelledby="quote-title">
  <form class="quote-form" id="quote-form" novalidate data-api="${esc(SITE_API)}" data-lang="${lang}"
    data-required="${esc(f.required)}" data-mobile-bad="${esc(f.mobile_bad)}" data-error="${esc(f.error)}" data-sending="${esc(f.sending)}" data-send="${esc(f.send)}">
    <div class="quote-head"><h2 id="quote-title">${esc(f.title)}</h2>
      <button type="button" class="quote-x" data-quote-close aria-label="${esc(f.close)}">×</button></div>
    <div class="quote-body" data-quote-fields>
      <p class="muted small">${esc(f.lead)}</p>
      <fieldset class="q-type"><legend>${esc(f.type)}</legend>
        ${['revamp', 'new', 'app'].map((k, i) => `<label><input type="radio" name="website_type" value="${k}"${i === 0 ? ' checked' : ''}> ${esc(f[`type_${k}`])}</label>`).join('')}
      </fieldset>
      <div class="q-grid">
        <label>${esc(f.name)} *<input name="name" autocomplete="name" maxlength="100" required></label>
        <label>${esc(f.mobile)} *<input name="mobile" type="tel" inputmode="numeric" autocomplete="tel" maxlength="15" required></label>
        <label>${esc(f.business)} *<input name="business_name" autocomplete="organization" maxlength="150" required></label>
        <label>${esc(f.city)} *<input name="city" autocomplete="address-level2" maxlength="100" required></label>
        <label>${esc(f.email)}<input name="email" type="email" autocomplete="email" maxlength="254"></label>
        <label>${esc(f.url)}<input name="site_url" inputmode="url" placeholder="www.example.com" maxlength="300"></label>
      </div>
      <fieldset class="q-needs"><legend>${esc(f.needs)}</legend>
        ${['design', 'mobile', 'payments', 'app', 'pages', 'seo', 'language'].map((k) => `<label><input type="checkbox" name="needs" value="${k}"> ${esc(f[`need_${k}`])}</label>`).join('')}
      </fieldset>
      <div class="q-grid">
        <label>${esc(f.budget)}<select name="budget"><option value=""></option>${opts('budget', ['under_15k', '15k_30k', '30k_75k', 'over_75k', 'not_sure'])}</select></label>
        <label>${esc(f.timeline)}<select name="timeline"><option value=""></option>${opts('timeline', ['asap', 'month', 'quarter', 'exploring'])}</select></label>
      </div>
      <label class="q-msg">${esc(f.message)}<textarea name="message" rows="3" maxlength="1000"></textarea></label>
      <label class="q-trap" aria-hidden="true">Website<input name="website" tabindex="-1" autocomplete="off"></label>
      <p class="q-err" role="alert" aria-live="polite" data-quote-error></p>
      <div class="q-actions"><button type="button" class="btn ghost" data-quote-close>${esc(f.close)}</button>
        <button type="submit" class="btn primary">${esc(f.send)}</button></div>
    </div>
    <div class="quote-done" data-quote-done hidden>
      <p class="done-ico" aria-hidden="true">✓</p><h3>${esc(f.done_title)}</h3><p>${esc(f.done)}</p>
      <p><button type="button" class="btn primary" data-quote-close>${esc(f.close)}</button></p>
    </div>
  </form>
</dialog>`;
  return `
<section class="hero small-hero"><div class="wrap">
  <h1>${esc(sv.h1)}</h1><p class="lead">${esc(sv.lead)}</p>
  <p class="actions"><a class="btn primary big" href="${wa}" target="_blank" rel="noopener">${esc(sv.cta_btn)}</a>
  <a class="btn ghost big" href="tel:${CONTACT.phone}">${esc(t.common.call_us)}: ${esc(CONTACT.phoneShown)}</a></p>
</div></section>
<section class="wrap unique"><h2>${esc(sv.what_title)}</h2><div class="cards">
  ${sv.what.map(([a, d], i) => `<article class="card"><span class="ico" aria-hidden="true">${SVC_ICONS[i] || ''}</span><h3>${esc(a)}</h3><p>${esc(d)}</p></article>`).join('')}
</div></section>
<section class="wrap"><h2>${esc(sv.packages_title)}</h2><div class="plans">
  ${sv.packages.map((pk, i) => `<article class="plan${i === 1 ? ' popular' : ''}">${i === 1 ? `<span class="badge">${esc(sv.popular)}</span>` : ''}
    <h3>${esc(pk.name)}</h3><p class="muted">${esc(pk.for)}</p>
    <p class="price">${inr(SERVICE_PRICES.build[i])} <small>${esc(sv.one_time)}</small></p>
    <ul class="ticks">${[...pk.items, sv.basic_cloud_item].map((x) => `<li>${esc(x)}</li>`).join('')}</ul>
    <a class="btn ${i === 1 ? 'primary' : 'ghost'}" href="${waLink(`${sv.wa_msg} (${pk.name})`)}" target="_blank" rel="noopener">${esc(sv.cta_btn)}</a>
  </article>`).join('')}
</div></section>
<section class="wrap"><h2>${esc(sv.hosting_title)}</h2><p class="lead">${esc(sv.hosting_lead)}</p>
  <div class="hosts">${hostCard('cloud', sv.col_cloud, sv.col_cloud_note)}${hostCard('aws', sv.col_aws, sv.col_aws_note)}</div>
  <dl class="host-def">
    <dt>${esc(sv.row_without)}</dt><dd>${esc(fill(sv.def_without, { rate: inr(SERVICE_PRICES.hourly) }))}</dd>
    <dt>${esc(sv.row_with)}</dt><dd>${esc(sv.def_with)}</dd>
  </dl>
  <div class="secure-note"><h3>${esc(sv.secure_title)}</h3><p>${esc(sv.secure_text)}</p></div>
  <ul class="small muted notes">${sv.notes.map((n) => `<li>${esc(n)}</li>`).join('')}</ul>
</section>
<section class="wrap"><div class="svc-teaser revamp">
  <div><h2>${esc(sv.revamp_title)}</h2><p>${esc(sv.revamp_text)}</p></div>
  <button type="button" class="btn primary big" data-quote="revamp">${esc(sv.revamp_btn)}</button>
</div></section>
${faqBlock(sv.faq_title, sv.faq)}
${quoteDialog}
<section class="cta"><div class="wrap">
  <h2>${esc(sv.cta_title)}</h2><p>${esc(sv.cta_text)}</p>
  <p class="actions"><a class="btn primary big" href="${wa}" target="_blank" rel="noopener">${esc(sv.cta_btn)}</a>
  <a class="btn ghost big" href="tel:${CONTACT.phone}">${esc(t.common.call_us)}: ${esc(CONTACT.phoneShown)}</a></p>
  <p class="small muted">${esc(t.common.email_us)}: <a href="mailto:${CONTACT.email}">${esc(CONTACT.email)}</a></p>
</div></section>`;
}
const serviceLd = (lang) => ({
  '@context': 'https://schema.org', '@type': 'Service', name: TEXT[lang].services.h1, serviceType: 'Website, mobile app and payment gateway development',
  provider: { '@type': 'Organization', name: 'LCO Desk', url: BASE }, areaServed: AREA_LD,
  offers: TEXT[lang].services.packages.map((pk, i) => ({ '@type': 'Offer', name: pk.name, price: SERVICE_PRICES.build[i], priceCurrency: 'INR' })),
});

// ---------- write ----------
function write(rel, html) {
  const file = path.join(DIST, rel, 'index.html');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.writeFileSync(file, html);
}
const urls = [];
for (const lang of LANGS) {
  const t = TEXT[lang];
  for (const page of PAGES) {
    let html;
    if (page.id === 'home') {
      html = layout({ lang, page, title: t.home.title, description: t.home.description, body: homeBody(lang),
        ld: [...(lang === 'en' ? [SITE_LD] : []), ORG_LD, appLd(lang), faqLd(t.home.faq)] });
    } else if (page.id === 'tour') {
      html = layout({ lang, page, title: t.tour.title, description: t.tour.description, body: tourBody(lang),
        crumbs: [[t.common.home, url(lang, '')], [t.common.nav_tour, url(lang, page.path)]] });
    } else if (page.id === 'services') {
      html = layout({ lang, page, title: t.services.title, description: t.services.description, body: servicesBody(lang),
        ld: [serviceLd(lang), faqLd(t.services.faq)], crumbs: [[t.common.home, url(lang, '')], [t.common.nav_services, url(lang, page.path)]] });
    } else if (page.id === 'pricing') {
      html = layout({ lang, page, title: t.pricing.title, description: t.pricing.description, body: pricingBody(lang),
        ld: [appLd(lang), faqLd(t.pricing.faq)], crumbs: [[t.common.home, url(lang, '')], [t.common.nav_pricing, url(lang, page.path)]] });
    } else {
      const f = page.id.split(':')[1];
      html = layout({ lang, page, title: t.features[f].title, description: t.features[f].description, body: featureBody(lang, f),
        crumbs: [[t.common.home, url(lang, '')], [t.features[f].h1, url(lang, page.path)]] });
    }
    write(url(lang, page.path), html);
    urls.push(page);
  }
}
// Legal pages: English only (linked from every language).
for (const page of LEGAL) {
  const raw = fs.readFileSync(path.join(SITE, 'legal', page.file), 'utf8');
  const title = raw.match(/<h1>([^<]+)<\/h1>/)[1];
  write(url('en', page.path), layout({ lang: 'en', page, title: `${title} – LCO Desk`, description: `${title} for LCO Desk, the billing and collection app for cable TV and broadband operators.`,
    body: `<article class="wrap legal">${raw}</article>`, alternates: false }));
}

// Every website page must be on the service worker's "always from the network" list, or people who
// have the app installed get the app instead of the page (vite.config.ts navigateFallbackDenylist).
{
  const pats = frontsitePatterns();
  const missing = [...PAGES, ...LEGAL].flatMap((pg) => LANGS.map((l) => url(l, pg.path))).filter((u) => !pats.some((re) => re.test(u)));
  if (missing.length) {
    console.error(`These website pages are not in scripts/frontsite-paths.mjs: ${[...new Set(missing)].join(', ')}`);
    process.exit(1);
  }
}
// sitemap + robots
const sm = [`<?xml version="1.0" encoding="UTF-8"?>`,
  `<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml">`];
for (const page of PAGES) {
  for (const lang of LANGS) {
    sm.push(`<url><loc>${BASE}${url(lang, page.path)}</loc><lastmod>${TODAY}</lastmod>`
      + LANGS.map((l) => `<xhtml:link rel="alternate" hreflang="${HREFLANG[l]}" href="${BASE}${url(l, page.path)}"/>`).join('')
      + `<xhtml:link rel="alternate" hreflang="x-default" href="${BASE}${url('en', page.path)}"/></url>`);
  }
}
for (const page of LEGAL) sm.push(`<url><loc>${BASE}${url('en', page.path)}</loc><lastmod>${TODAY}</lastmod></url>`);
sm.push('</urlset>');
fs.writeFileSync(path.join(DIST, 'sitemap.xml'), sm.join('\n'));
fs.writeFileSync(path.join(DIST, 'robots.txt'), [
  'User-agent: *', 'Allow: /',
  ...['/admin', '/superadmin', '/customer', '/login', '/renew', '/r/', '/p/', '/o/', '/app.html', '/api/', '/support-view'].map((p) => `Disallow: ${p}`),
  '', `Sitemap: ${BASE}/sitemap.xml`, '',
].join('\n'));

// App entry pages as real files, so they answer 200 instead of S3's "not found" fallback (status 404 with the app
// inside). Browsers don't mind; Play Store / PWABuilder checks and the Android app's start page (/login) do.
for (const route of ['login', 'customer/login', 'support-view']) {
  const file = path.join(DIST, route, 'index.html');
  fs.mkdirSync(path.dirname(file), { recursive: true });
  fs.copyFileSync(path.join(DIST, 'app.html'), file);
}

console.log(`Frontsite: ${PAGES.length * LANGS.length + LEGAL.length} pages in ${LANGS.length} languages, sitemap and robots.txt written.`);
