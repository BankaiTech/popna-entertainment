// Website (frontsite) pages made by scripts/build-site.mjs. Used by:
//  - vite.config.ts: the app's service worker must never answer these with the app (navigateFallbackDenylist)
//  - scripts/build-site.mjs: the build fails if a page is added without being listed here
export const FRONTSITE_LANGS = ['ta', 'hi', 'te', 'kn', 'ml'];
export const FRONTSITE_SECTIONS = ['pricing', 'features', 'tour', 'services', 'terms', 'privacy', 'refund-policy', 'delete-account'];
export const FRONTSITE_FILES = ['sitemap.xml', 'robots.txt'];
export const frontsitePatterns = () => [
  /^\/$/,
  new RegExp(`^\\/(${FRONTSITE_LANGS.join('|')})(\\/|$)`),
  new RegExp(`^\\/(${FRONTSITE_SECTIONS.join('|')})(\\/|$)`),
  new RegExp(`^\\/(${FRONTSITE_FILES.map((f) => f.replace('.', '\\.')).join('|')})$`),
  /^\/site\//,
];
