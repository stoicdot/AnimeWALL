/**
 * AnimeWall — Example Production Runtime Configuration Template
 *
 * Copy or generate js/config.js during deployment with your real values:
 *   - Split frontend/backend origins: "https://api.YOUR_DOMAIN.example/api"
 *   - Same-origin reverse proxy: "/api"
 */
window.ANIMEWALL_ENV = 'production';
window.ANIMEWALL_API_BASE_URL = 'https://api.YOUR_DOMAIN.example/api';
// Keep true while verified live catalog < beta threshold; set false after `audit_catalog --fail-if-not-ready` passes:
window.ANIMEWALL_SHOW_DEMO_SHOWCASE = true;
