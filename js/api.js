/**
 * AnimeWall — Reusable Frontend API Client
 * All backend communication flows through this module.
 *
 * Backend: FastAPI at API_BASE_URL (default http://127.0.0.1:8000/api)
 * Auth: Bearer JWT via sessionStorage
 * Error shape: { error: { code, message, details, request_id } }
 */

/* eslint-disable no-unused-vars */
const AnimeWallAPI = (function () {
  'use strict';

  // ========================================================================
  // Environment-Driven Configuration & URL Normalization
  // ========================================================================
  const DEV_DEFAULT_API_BASE_URL = 'http://127.0.0.1:8000/api';
  const _LOCAL_HOSTNAMES = new Set(['localhost', '127.0.0.1', '[::1]', '::1']);
  const _PLACEHOLDER_MARKERS = ['REPLACE_WITH', 'YOUR_DOMAIN', 'YOUR_API', 'YOUR_APP_DOMAIN', 'YOUR_API_DOMAIN'];

  function _isLocalHost(hostname, protocol) {
    const cleanHost = String(hostname || '').trim().toLowerCase();
    const cleanProto = String(protocol || '').trim().toLowerCase();
    return cleanProto === 'file:' || _LOCAL_HOSTNAMES.has(cleanHost);
  }

  function _containsPlaceholder(value) {
    const upper = String(value || '').toUpperCase();
    return _PLACEHOLDER_MARKERS.some((marker) => upper.includes(marker));
  }

  function normalizeApiBaseUrl(rawUrl, options = {}) {
    const trimmed = String(rawUrl || '').trim();
    if (!trimmed) {
      throw new Error('ANIMEWALL_API_BASE_URL cannot be empty.');
    }
    if (_containsPlaceholder(trimmed)) {
      throw new Error('ANIMEWALL_API_BASE_URL contains an unreplaced placeholder value.');
    }

    const isProduction = Boolean(options.isProduction);
    const originHint = options.origin || (typeof window !== 'undefined' && window.location ? window.location.origin : '');

    // Relative same-origin path (e.g. "/api" or "/api/")
    if (trimmed.startsWith('/')) {
      if (trimmed.startsWith('//')) {
        throw new Error('Relative ANIMEWALL_API_BASE_URL cannot start with "//".');
      }
      if (isProduction && originHint && originHint.startsWith('http://')) {
        throw new Error('Production frontend over plain HTTP cannot use same-origin API base URL; configure HTTPS.');
      }
      let cleanRel = trimmed.replace(/\/+$/, '') || '/api';
      cleanRel = cleanRel.replace(/(?:\/api)+$/, '/api');
      return cleanRel;
    }

    let parsed;
    try {
      parsed = new URL(trimmed);
    } catch (_e) {
      throw new Error(`Invalid ANIMEWALL_API_BASE_URL: "${trimmed}".`);
    }

    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
      throw new Error('ANIMEWALL_API_BASE_URL must use https://, http:// (dev only), or a relative /api path.');
    }
    if (parsed.username || parsed.password || parsed.search || parsed.hash) {
      throw new Error('ANIMEWALL_API_BASE_URL must not contain credentials, query strings, or hash fragments.');
    }
    if (isProduction) {
      if (parsed.protocol !== 'https:') {
        throw new Error('Production ANIMEWALL_API_BASE_URL must use https://.');
      }
      if (_isLocalHost(parsed.hostname, parsed.protocol) || parsed.hostname === '0.0.0.0') {
        throw new Error('Production ANIMEWALL_API_BASE_URL cannot point to localhost or loopback hosts.');
      }
    }

    let cleanPath = parsed.pathname.replace(/\/+$/, '');
    cleanPath = cleanPath.replace(/(?:\/api)+$/, '/api');
    if (!cleanPath) {
      cleanPath = '/api';
    }
    return `${parsed.origin}${cleanPath}`;
  }

  function _readMetaConfiguredUrl() {
    if (typeof document === 'undefined') return '';
    const meta = document.querySelector('meta[name="animewall-api-base-url"]');
    return meta && typeof meta.content === 'string' ? meta.content.trim() : '';
  }

  function resolveApiConfig(options = {}) {
    const loc = (typeof window !== 'undefined' && window.location) ? window.location : {};
    const hostname = options.hostname !== undefined ? options.hostname : (loc.hostname || '');
    const protocol = options.protocol !== undefined ? options.protocol : (loc.protocol || '');
    const origin = options.origin !== undefined ? options.origin : (loc.origin || '');
    const explicitEnv = options.env !== undefined
      ? String(options.env).trim().toLowerCase()
      : (typeof window !== 'undefined' && window.ANIMEWALL_ENV ? String(window.ANIMEWALL_ENV).trim().toLowerCase() : '');

    const isLocal = _isLocalHost(hostname, protocol);
    const isProduction = explicitEnv === 'production' || (hostname !== '' && !isLocal);

    const winConfigured = (typeof window !== 'undefined')
      ? (window.ANIMEWALL_API_BASE_URL || (window.ANIMEWALL_CONFIG && window.ANIMEWALL_CONFIG.apiBaseUrl) || '')
      : '';
    const rawCandidate = options.configuredUrl !== undefined
      ? String(options.configuredUrl || '').trim()
      : (String(winConfigured || '').trim() || (options.metaUrl !== undefined ? String(options.metaUrl || '').trim() : _readMetaConfiguredUrl()));

    if (!rawCandidate) {
      if (isProduction) {
        return {
          apiBaseUrl: null,
          isProduction: true,
          configError: 'Production API configuration error: ANIMEWALL_API_BASE_URL is missing. Set js/config.js or <meta name="animewall-api-base-url">.',
        };
      }
      return {
        apiBaseUrl: DEV_DEFAULT_API_BASE_URL,
        isProduction: false,
        configError: null,
      };
    }

    try {
      const normalized = normalizeApiBaseUrl(rawCandidate, { isProduction, origin });
      return {
        apiBaseUrl: normalized,
        isProduction,
        configError: null,
      };
    } catch (err) {
      return {
        apiBaseUrl: null,
        isProduction,
        configError: `API configuration error: ${err && err.message ? err.message : 'Invalid ANIMEWALL_API_BASE_URL.'}`,
      };
    }
  }

  function buildRequestUrl(baseUrl, path) {
    if (!baseUrl) {
      throw new ApiError(0, 'API_CONFIG_ERROR', 'API base URL is not configured.', null, null);
    }
    const cleanBase = String(baseUrl).replace(/\/+$/, '');
    const rawPath = String(path || '');
    const cleanPath = rawPath.startsWith('/') ? rawPath : `/${rawPath}`;

    if (/\/api$/i.test(cleanBase) && (cleanPath === '/api' || cleanPath.startsWith('/api/'))) {
      return `${cleanBase}${cleanPath.slice(4)}`;
    }
    return `${cleanBase}${cleanPath}`;
  }

  const _resolvedConfig = resolveApiConfig();
  const API_BASE_URL = _resolvedConfig.apiBaseUrl;
  const API_CONFIG_ERROR = _resolvedConfig.configError;
  if (API_CONFIG_ERROR && typeof console !== 'undefined' && typeof console.error === 'function') {
    console.error('[AnimeWallAPI]', API_CONFIG_ERROR);
  }

  // ========================================================================
  // Structured API Error
  // ========================================================================
  class ApiError extends Error {
    constructor(status, code, message, details, requestId) {
      super(message);
      this.name = 'ApiError';
      this.status = status;
      this.code = code || `HTTP_${status}`;
      this.details = details || null;
      this.requestId = requestId || null;
    }
  }

  // ========================================================================
  // Cookie Session & CSRF Helpers (no browser-stored JWTs)
  // ========================================================================
  let _csrfTokenMemory = null;
  let _refreshPromise = null;

  function _readCookie(name) {
    if (typeof document === 'undefined' || !document.cookie) return null;
    const prefix = `${name}=`;
    const parts = document.cookie.split(';');
    for (let i = 0; i < parts.length; i += 1) {
      const part = parts[i].trim();
      if (part.startsWith(prefix)) {
        const raw = part.slice(prefix.length);
        try {
          return decodeURIComponent(raw);
        } catch (_e) {
          return raw;
        }
      }
    }
    return null;
  }

  function _getCsrfToken() {
    return _readCookie('aw_csrf') || _csrfTokenMemory;
  }

  function _setCsrfToken(token) {
    _csrfTokenMemory = (typeof token === 'string' && token.trim()) ? token.trim() : null;
  }

  function _clearCsrfToken() {
    _csrfTokenMemory = null;
  }

  function hasCsrfCookie() {
    return Boolean(_getCsrfToken());
  }

  function _scrubLegacyTokenStorage() {
    try { sessionStorage.removeItem('animewall_token'); } catch (_e) { /* ignore */ }
    try { localStorage.removeItem('animewall_token'); } catch (_e) { /* ignore */ }
  }

  _scrubLegacyTokenStorage();

  // ========================================================================
  // Core request wrapper
  // ========================================================================
  /**
   * @param {'GET'|'POST'|'PUT'|'PATCH'|'DELETE'} method
   * @param {string} path   - Relative path starting with "/" (e.g. "/wallpapers")
   * @param {object} [options]
   * @param {object} [options.body]   - JSON body for POST/PUT/PATCH
   * @param {object} [options.params] - Query parameters (values are coerced to string; null/undefined keys omitted)
   * @param {boolean} [options.auth]  - Attach Authorization header when true
   * @returns {Promise<any>} Parsed JSON response
   */
  async function request(method, path, options = {}) {
    if (API_CONFIG_ERROR || !API_BASE_URL) {
      throw new ApiError(
        0,
        'API_CONFIG_ERROR',
        API_CONFIG_ERROR || 'Production API base URL is not configured.',
        null,
        null
      );
    }

    const { body, params, auth } = options;

    // Build URL with query params without duplicating "/api"
    let url = buildRequestUrl(API_BASE_URL, path);
    if (params && typeof params === 'object') {
      const qs = new URLSearchParams();
      for (const [key, value] of Object.entries(params)) {
        if (value !== null && value !== undefined && value !== '') {
          qs.append(key, String(value));
        }
      }
      const qsStr = qs.toString();
      if (qsStr) {
        url += `?${qsStr}`;
      }
    }

    // Build headers (FormData must let fetch set multipart boundary)
    const isFormData = (typeof FormData !== 'undefined') && (body instanceof FormData);
    const headers = {};
    if (body !== undefined && !isFormData) {
      headers['Content-Type'] = 'application/json';
    }
    const upperMethod = String(method || 'GET').toUpperCase();
    const isUnsafeMethod = upperMethod !== 'GET' && upperMethod !== 'HEAD' && upperMethod !== 'OPTIONS';
    if (isUnsafeMethod) {
      const csrfToken = _getCsrfToken();
      if (csrfToken) {
        headers['X-CSRF-Token'] = csrfToken;
      }
    }

    // Build fetch options with timeout safety and cookie credentials
    const timeoutMs = typeof options.timeoutMs === 'number' ? options.timeoutMs : 15000;
    const controller = (timeoutMs > 0 && typeof AbortController !== 'undefined') ? new AbortController() : null;
    const fetchOpts = { method: upperMethod, headers, credentials: 'include' };
    if (body !== undefined) {
      fetchOpts.body = isFormData ? body : JSON.stringify(body);
    }
    if (controller) {
      fetchOpts.signal = controller.signal;
    }

    // Execute
    let response;
    let timeoutId = null;
    try {
      if (controller) {
        timeoutId = setTimeout(() => controller.abort(), timeoutMs);
      }
      response = await fetch(url, fetchOpts);
    } catch (networkError) {
      if (networkError && networkError.name === 'AbortError') {
        throw new ApiError(0, 'TIMEOUT_ERROR', 'Request timed out. Please try again.', null, null);
      }
      throw new ApiError(0, 'NETWORK_ERROR', 'Network request failed. Please check your connection.', null, null);
    } finally {
      if (timeoutId !== null) {
        clearTimeout(timeoutId);
      }
    }

    // Handle 204 No Content
    if (response.status === 204) {
      return null;
    }

    // Parse JSON
    let data;
    try {
      data = await response.json();
    } catch (_e) {
      if (response.ok) return null;
      throw new ApiError(response.status, `HTTP_${response.status}`, `Request failed with status ${response.status}.`, null, null);
    }

    // Success
    if (response.ok) {
      return data;
    }

    // Error response from backend: { error: { code, message, details, request_id } }
    const errPayload = data && data.error ? data.error : {};
    const apiErr = new ApiError(
      response.status,
      errPayload.code || `HTTP_${response.status}`,
      errPayload.message || `Request failed with status ${response.status}.`,
      errPayload.details || null,
      errPayload.request_id || null
    );

    // Handle 401 — attempt single transparent cookie refresh on auth calls before expiring.
    // Never wipe an active session when MFA code/challenge verification fails on /auth/mfa/*.
    const _mfaVerificationErrorCodes = new Set([
      'INVALID_MFA_CODE',
      'MFA_CODE_REPLAYED',
      'INVALID_RECOVERY_CODE',
      'INVALID_MFA_CHALLENGE',
    ]);
    const isMfaVerificationError = _mfaVerificationErrorCodes.has(apiErr.code);
    const isAuthLifecyclePath = path === '/auth/login' ||
      path === '/auth/register' ||
      path === '/auth/refresh' ||
      path === '/auth/mfa/enroll/begin' ||
      path === '/auth/mfa/enroll/verify' ||
      path === '/auth/mfa/verify';

    if (
      response.status === 401 &&
      options.auth &&
      !isAuthLifecyclePath &&
      !isMfaVerificationError &&
      !options._retriedRefresh
    ) {
      try {
        await auth.refresh();
        return await request(method, path, Object.assign({}, options, { _retriedRefresh: true }));
      } catch (_refreshErr) {
        // Fall through to session expiration cleanup below
      }
    }

    const isStatelessChallengeOrFactor401 = isMfaVerificationError ||
      path === '/auth/login' ||
      path === '/auth/register' ||
      (path.startsWith('/auth/mfa/') && !options.auth);

    if (response.status === 401 && !isStatelessChallengeOrFactor401) {
      _clearCsrfToken();
      _scrubLegacyTokenStorage();
      try { sessionStorage.removeItem('animewall_user'); } catch (_e) { /* ignore */ }
      window.dispatchEvent(new CustomEvent('animewall:session-expired', { detail: { code: apiErr.code, message: apiErr.message } }));
    }

    throw apiErr;
  }

  // ========================================================================
  // Resource helpers — thin wrappers that return parsed data
  // ========================================================================

  // --- Categories -----------------------------------------------------------
  const categories = {
    /** GET /categories → { data: CategoryRead[] } */
    list: async function () {
      const res = await request('GET', '/categories');
      return res.data;
    },

    /** GET /categories/{slug} → CategoryRead */
    getBySlug: async function (slug) {
      return await request('GET', `/categories/${encodeURIComponent(slug)}`);
    },
  };

  // --- Wallpapers -----------------------------------------------------------
  const wallpapers = {
    /**
     * GET /wallpapers
     * @param {object} params — { page, page_size, category, category_id, search, q,
     *   anime, resolution, orientation, collection, featured, sort, limit, offset }
     * @returns {{ data, total, page, page_size, pages, has_next, has_previous }}
     */
    list: async function (params = {}) {
      return await request('GET', '/wallpapers', { params });
    },

    /** GET /wallpapers/{publicId} → { data: WallpaperRead } */
    get: async function (publicId) {
      const res = await request('GET', `/wallpapers/${encodeURIComponent(publicId)}`);
      return res.data;
    },

    /** GET /wallpapers/{publicId}/related → { data: WallpaperRead[], ... } */
    related: async function (publicId, limit = 8) {
      const res = await request('GET', `/wallpapers/${encodeURIComponent(publicId)}/related`, { params: { limit } });
      return res.data;
    },

    /** GET /wallpapers/filters → { data: { anime: [], resolution: [], ... } } */
    filters: async function () {
      const res = await request('GET', '/wallpapers/filters');
      return res.data;
    },

    /** POST /wallpapers/{publicId}/views → 202 { data: { public_id, view_recorded } } */
    recordView: async function (publicId) {
      return await request('POST', `/wallpapers/${encodeURIComponent(publicId)}/views`);
    },

    /**
     * POST /wallpapers/{publicId}/downloads?variant=...
     * @param {string} publicId
     * @param {'original'|'2k'|'1080p'|'mobile'} variant
     * @returns {{ data: { download_url, variant, expires_in } }}
     */
    requestDownload: async function (publicId, variant = 'original') {
      const res = await request('POST', `/wallpapers/${encodeURIComponent(publicId)}/downloads`, {
        params: { variant },
        auth: true,
      });
      return res.data;
    },
  };

  // --- Collections ----------------------------------------------------------
  const collections = {
    /** GET /collections → { data: CollectionRead[] } */
    list: async function () {
      const res = await request('GET', '/collections');
      return res.data;
    },

    /** GET /collections/{slug} → { data: CollectionRead (with wallpapers[]) } */
    get: async function (slug) {
      const res = await request('GET', `/collections/${encodeURIComponent(slug)}`);
      return res.data;
    },
  };

  // --- Auth -----------------------------------------------------------------
  const auth = {
    /**
     * POST /auth/register
     * Body: { username, email, password }
     * Sets HttpOnly cookies aw_access, aw_refresh and readable aw_csrf.
     */
    register: async function ({ username, email, password }) {
      const res = await request('POST', '/auth/register', {
        body: { username, email, password },
      });
      if (res && res.data && res.data.csrf_token) {
        _setCsrfToken(res.data.csrf_token);
      }
      return res.data;
    },

    /**
     * POST /auth/login
     * Body: { email, password }
     * Sets HttpOnly cookies aw_access, aw_refresh and readable aw_csrf.
     */
    login: async function ({ email, password }) {
      const res = await request('POST', '/auth/login', {
        body: { email, password },
      });
      if (res && res.data && res.data.csrf_token) {
        _setCsrfToken(res.data.csrf_token);
      }
      return res.data;
    },

    /**
     * POST /auth/refresh → rotates refresh session and updates CSRF token.
     */
    refresh: async function () {
      if (_refreshPromise) {
        return await _refreshPromise;
      }
      _refreshPromise = (async function () {
        try {
          const res = await request('POST', '/auth/refresh', { _retriedRefresh: true });
          if (res && res.data && res.data.csrf_token) {
            _setCsrfToken(res.data.csrf_token);
          }
          return res.data;
        } finally {
          _refreshPromise = null;
        }
      })();
      return await _refreshPromise;
    },

    /** GET /auth/me → { data: AuthUser } */
    me: async function () {
      const res = await request('GET', '/auth/me', { auth: true });
      return res.data;
    },

    /** POST /auth/logout → { data: { logged_out: true } } */
    logout: async function () {
      try {
        const res = await request('POST', '/auth/logout', { auth: true });
        return res.data;
      } finally {
        _clearCsrfToken();
      }
    },

    /** POST /auth/mfa/enroll/begin → { data: { secret, otpauth_uri, issuer, digits, period_seconds } } */
    beginMfaEnrollment: async function ({ challengeToken } = {}) {
      const hasChallenge = Boolean(challengeToken);
      const res = await request('POST', '/auth/mfa/enroll/begin', {
        body: hasChallenge ? { challenge_token: challengeToken } : {},
        auth: !hasChallenge,
      });
      return res.data;
    },

    /** POST /auth/mfa/enroll/verify → { data: AuthTokenData (cookie session + one-time recovery_codes) } */
    verifyMfaEnrollment: async function ({ challengeToken, otpCode } = {}) {
      const hasChallenge = Boolean(challengeToken);
      const body = { otp_code: String(otpCode || '').trim() };
      if (hasChallenge) {
        body.challenge_token = challengeToken;
      }
      const res = await request('POST', '/auth/mfa/enroll/verify', {
        body,
        auth: !hasChallenge,
      });
      if (res && res.data && res.data.csrf_token) {
        _setCsrfToken(res.data.csrf_token);
      }
      return res.data;
    },

    /** POST /auth/mfa/verify → { data: AuthTokenData (cookie session) } */
    verifyMfa: async function ({ challengeToken, otpCode, recoveryCode } = {}) {
      const hasChallenge = Boolean(challengeToken);
      const body = {};
      if (hasChallenge) {
        body.challenge_token = challengeToken;
      }
      if (otpCode && String(otpCode).trim()) {
        body.otp_code = String(otpCode).trim();
      } else if (recoveryCode && String(recoveryCode).trim()) {
        body.recovery_code = String(recoveryCode).trim();
      }
      const res = await request('POST', '/auth/mfa/verify', {
        body,
        auth: !hasChallenge,
      });
      if (res && res.data && res.data.csrf_token) {
        _setCsrfToken(res.data.csrf_token);
      }
      return res.data;
    },

    /** POST /auth/mfa/step-up → { data: { step_up_verified, mfa_verified_at, step_up_expires_in } } */
    stepUpMfa: async function ({ otpCode, recoveryCode } = {}) {
      const body = {};
      if (otpCode && String(otpCode).trim()) {
        body.otp_code = String(otpCode).trim();
      } else if (recoveryCode && String(recoveryCode).trim()) {
        body.recovery_code = String(recoveryCode).trim();
      }
      const res = await request('POST', '/auth/mfa/step-up', {
        body,
        auth: true,
      });
      return res.data;
    },

    /** POST /auth/mfa/recovery-codes/regenerate → { data: AuthTokenData (new recovery_codes) } */
    regenerateRecoveryCodes: async function () {
      const res = await request('POST', '/auth/mfa/recovery-codes/regenerate', {
        auth: true,
      });
      if (res && res.data && res.data.csrf_token) {
        _setCsrfToken(res.data.csrf_token);
      }
      return res.data;
    },
  };

  // --- Admin (existing endpoints; step-up handled cleanly via callers) -------
  const admin = {
    /** GET /admin/permissions/registry → effective permissions + allowlist */
    getPermissionRegistry: async function () {
      const res = await request('GET', '/admin/permissions/registry', { auth: true });
      return res.data;
    },

    /** GET /admin/dashboard → dashboard metrics */
    dashboard: async function () {
      const res = await request('GET', '/admin/dashboard', { auth: true });
      return res.data;
    },

    /** GET /admin/submissions → submission queue */
    listSubmissions: async function (params = {}) {
      return await request('GET', '/admin/submissions', { params, auth: true });
    },

    /** PATCH /admin/submissions/{publicId} → approve/reject submission */
    moderateSubmission: async function (publicId, payload) {
      const res = await request('PATCH', `/admin/submissions/${encodeURIComponent(publicId)}`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },

    /** GET /admin/wallpapers/{publicId}/rights → inspect wallpaper rights */
    getWallpaperRights: async function (publicId) {
      const res = await request('GET', `/admin/wallpapers/${encodeURIComponent(publicId)}/rights`, { auth: true });
      return res.data;
    },

    /** POST /admin/rights/cleanup-expired → deactivate expired rights wallpapers */
    cleanupExpiredRights: async function () {
      const res = await request('POST', '/admin/rights/cleanup-expired', { auth: true });
      return res.data;
    },

    /** PATCH /admin/wallpapers/{publicId} → update metadata/publish/featured */
    patchWallpaper: async function (publicId, payload) {
      const res = await request('PATCH', `/admin/wallpapers/${encodeURIComponent(publicId)}`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },

    /** DELETE /admin/wallpapers/{publicId} → soft-delete wallpaper */
    deleteWallpaper: async function (publicId) {
      const res = await request('DELETE', `/admin/wallpapers/${encodeURIComponent(publicId)}`, { auth: true });
      return res.data;
    },

    /** POST /admin/categories → create category */
    createCategory: async function (payload) {
      const res = await request('POST', '/admin/categories', { body: payload, auth: true });
      return res.data;
    },

    /** PATCH /admin/categories/{slug} → update category */
    patchCategory: async function (slug, payload) {
      const res = await request('PATCH', `/admin/categories/${encodeURIComponent(slug)}`, { body: payload, auth: true });
      return res.data;
    },

    /** DELETE /admin/categories/{slug} → deactivate category */
    deactivateCategory: async function (slug) {
      const res = await request('DELETE', `/admin/categories/${encodeURIComponent(slug)}`, { auth: true });
      return res.data;
    },

    /** POST /admin/collections → create collection */
    createCollection: async function (payload) {
      const res = await request('POST', '/admin/collections', { body: payload, auth: true });
      return res.data;
    },

    /** PATCH /admin/collections/{slug} → update collection */
    patchCollection: async function (slug, payload) {
      const res = await request('PATCH', `/admin/collections/${encodeURIComponent(slug)}`, { body: payload, auth: true });
      return res.data;
    },

    /** DELETE /admin/collections/{slug} → deactivate collection */
    deactivateCollection: async function (slug) {
      const res = await request('DELETE', `/admin/collections/${encodeURIComponent(slug)}`, { auth: true });
      return res.data;
    },

    /** POST /admin/collections/{slug}/wallpapers → attach wallpaper */
    addCollectionWallpaper: async function (slug, payload) {
      const res = await request('POST', `/admin/collections/${encodeURIComponent(slug)}/wallpapers`, { body: payload, auth: true });
      return res.data;
    },

    /** DELETE /admin/collections/{slug}/wallpapers/{publicId} → detach wallpaper */
    removeCollectionWallpaper: async function (slug, publicId) {
      const res = await request('DELETE', `/admin/collections/${encodeURIComponent(slug)}/wallpapers/${encodeURIComponent(publicId)}`, { auth: true });
      return res.data;
    },

    /** GET /admin/audit-logs → paginated persistent audit log records */
    listAuditLogs: async function (params = {}) {
      const res = await request('GET', '/admin/audit-logs', { params, auth: true });
      return res.data;
    },

    /** GET /admin/users → AdminUserListResponse */
    listUsers: async function (params = {}) {
      return await request('GET', '/admin/users', { params, auth: true });
    },

    /** GET /admin/users/{userId}/permissions → Owner inspection of role & allow/deny overrides */
    getUserPermissions: async function (userId) {
      const res = await request('GET', `/admin/users/${encodeURIComponent(userId)}/permissions`, { auth: true });
      return res.data;
    },

    /** PUT /admin/users/{userId}/permissions → Owner grant/deny update (step-up MFA required) */
    updateUserPermissions: async function (userId, payload) {
      const res = await request('PUT', `/admin/users/${encodeURIComponent(userId)}/permissions`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },

    /** PATCH /admin/users/{userId} → MessageResponse (may require step-up MFA) */
    updateUser: async function (userId, payload) {
      const res = await request('PATCH', `/admin/users/${encodeURIComponent(userId)}`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },

    /** POST /admin/users/{userId}/mfa/reset → MessageResponse (Owner + step-up MFA required) */
    resetUserMfa: async function (userId, payload = {}) {
      const res = await request('POST', `/admin/users/${encodeURIComponent(userId)}/mfa/reset`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },

    /** PATCH /admin/rights/{rightsId}/review → MessageResponse */
    reviewRights: async function (rightsId, payload) {
      const res = await request('PATCH', `/admin/rights/${encodeURIComponent(rightsId)}/review`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },

    /** GET /admin/submissions/{publicId} → artwork governance detail & audit history */
    getSubmissionDetail: async function (publicId) {
      const res = await request('GET', `/admin/submissions/${encodeURIComponent(publicId)}`, { auth: true });
      return res.data;
    },

    /** POST /admin/wallpapers/{publicId}/rights → attach new rights record */
    addRightsRecord: async function (publicId, payload) {
      const res = await request('POST', `/admin/wallpapers/${encodeURIComponent(publicId)}/rights`, {
        body: payload,
        auth: true,
      });
      return res.data;
    },
  };

  // --- Favorites ------------------------------------------------------------
  const favorites = {
    /** GET /favorites → { data: FavoriteRead[], total } (auth required) */
    list: async function () {
      const res = await request('GET', '/favorites', { auth: true });
      return res;
    },

    /** POST /favorites/{publicId} → { data: { public_id, favorited: true } } */
    add: async function (publicId) {
      const res = await request('POST', `/favorites/${encodeURIComponent(publicId)}`, { auth: true });
      return res.data;
    },

    /** DELETE /favorites/{publicId} → { data: { public_id, favorited: false } } */
    remove: async function (publicId) {
      const res = await request('DELETE', `/favorites/${encodeURIComponent(publicId)}`, { auth: true });
      return res.data;
    },
  };

  // --- Submissions ----------------------------------------------------------
  const submissions = {
    /** POST /submissions → multipart artwork + rights submission */
    create: async function (formData) {
      return await request('POST', '/submissions', {
        body: formData,
        auth: true,
        timeoutMs: 60000,
      });
    },

    /** GET /submissions/me → current user's submitted wallpapers */
    mySubmissions: async function () {
      const res = await request('GET', '/submissions/me', { auth: true });
      return res;
    },
  };

  // --- Newsletter -----------------------------------------------------------
  const newsletter = {
    /**
     * POST /newsletter
     * Body: { email, consent }
     * Response 202: { data: { status, message } }
     */
    subscribe: async function ({ email, consent }) {
      const res = await request('POST', '/newsletter', {
        body: { email, consent },
      });
      return res.data;
    },
  };

  // ========================================================================
  // Public API
  // ========================================================================
  return {
    API_BASE_URL,
    ApiError,
    isConfigured: function () { return Boolean(API_BASE_URL && !API_CONFIG_ERROR); },
    getConfigError: function () { return API_CONFIG_ERROR; },
    resolveApiConfig,
    normalizeApiBaseUrl,
    buildRequestUrl,
    hasCsrfCookie,
    request,
    categories,
    wallpapers,
    collections,
    auth,
    admin,
    submissions,
    favorites,
    newsletter,
  };

})();
