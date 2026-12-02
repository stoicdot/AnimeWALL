/**
 * AnimeWall — Runtime Frontend Configuration
 *
 * Development (localhost / 127.0.0.1):
 *   Leave ANIMEWALL_API_BASE_URL unset/empty here so js/api.js resolves to the local development API.
 *   Keep ANIMEWALL_SHOW_DEMO_SHOWCASE enabled (true) while verified non-test live catalog < beta threshold.
 *
 * Production:
 *   Set window.ANIMEWALL_API_BASE_URL (or <meta name="animewall-api-base-url">) at deploy time
 *   to your HTTPS API origin (e.g. "https://api.YOUR_DOMAIN.example/api" or same-origin "/api").
 *   Do NOT deploy production without setting this value — js/api.js will fail clearly rather than
 *   falling back to localhost.
 *
 *   Set window.ANIMEWALL_SHOW_DEMO_SHOWCASE = false ONLY after real verified non-test content passes
 *   `python -m app.scripts.audit_catalog --fail-if-not-ready`.
 */
(function (global) {
  'use strict';

  var existing = global.ANIMEWALL_CONFIG || {};
  var showDemoShowcase = typeof global.ANIMEWALL_SHOW_DEMO_SHOWCASE === 'boolean'
    ? global.ANIMEWALL_SHOW_DEMO_SHOWCASE
    : (typeof existing.showDemoShowcase === 'boolean' ? existing.showDemoShowcase : true);

  global.ANIMEWALL_CONFIG = {
    apiBaseUrl: typeof global.ANIMEWALL_API_BASE_URL === 'string'
      ? global.ANIMEWALL_API_BASE_URL
      : (typeof existing.apiBaseUrl === 'string' ? existing.apiBaseUrl : ''),
    env: typeof global.ANIMEWALL_ENV === 'string'
      ? global.ANIMEWALL_ENV
      : (typeof existing.env === 'string' ? existing.env : ''),
    showDemoShowcase: showDemoShowcase,
  };

  if (global.ANIMEWALL_CONFIG.apiBaseUrl && !global.ANIMEWALL_API_BASE_URL) {
    global.ANIMEWALL_API_BASE_URL = global.ANIMEWALL_CONFIG.apiBaseUrl;
  }
  if (typeof global.ANIMEWALL_SHOW_DEMO_SHOWCASE !== 'boolean') {
    global.ANIMEWALL_SHOW_DEMO_SHOWCASE = showDemoShowcase;
  }
})(typeof window !== 'undefined' ? window : globalThis);
