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
  // Configuration — change API_BASE_URL for production deployment
  // ========================================================================
  const API_BASE_URL =
    (window.ANIMEWALL_API_BASE_URL) ||
    'http://127.0.0.1:8000/api';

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
  // Token accessor (reads from sessionStorage via auth.js)
  // ========================================================================
  function _getToken() {
    try {
      return sessionStorage.getItem('animewall_token');
    } catch (_e) {
      return null;
    }
  }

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
    const { body, params, auth } = options;

    // Build URL with query params
    let url = `${API_BASE_URL}${path}`;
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

    // Build headers
    const headers = {};
    if (body !== undefined) {
      headers['Content-Type'] = 'application/json';
    }
    if (auth) {
      const token = _getToken();
      if (token) {
        headers['Authorization'] = `Bearer ${token}`;
      }
    }

    // Build fetch options with timeout safety
    const timeoutMs = typeof options.timeoutMs === 'number' ? options.timeoutMs : 15000;
    const controller = (timeoutMs > 0 && typeof AbortController !== 'undefined') ? new AbortController() : null;
    const fetchOpts = { method, headers };
    if (body !== undefined) {
      fetchOpts.body = JSON.stringify(body);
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

    // Handle 401 — session expired / invalid token
    if (response.status === 401) {
      try {
        sessionStorage.removeItem('animewall_token');
        sessionStorage.removeItem('animewall_user');
      } catch (_e) { /* ignore */ }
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
     * Response: { data: { access_token, token_type, expires_in, user } }
     */
    register: async function ({ username, email, password }) {
      const res = await request('POST', '/auth/register', {
        body: { username, email, password },
      });
      return res.data;
    },

    /**
     * POST /auth/login
     * Body: { email, password }
     * Response: { data: { access_token, token_type, expires_in, user } }
     */
    login: async function ({ email, password }) {
      const res = await request('POST', '/auth/login', {
        body: { email, password },
      });
      return res.data;
    },

    /** GET /auth/me → { data: AuthUser } */
    me: async function () {
      const res = await request('GET', '/auth/me', { auth: true });
      return res.data;
    },

    /** POST /auth/logout → { data: { logged_out: true } } */
    logout: async function () {
      const res = await request('POST', '/auth/logout', { auth: true });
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
    request,
    categories,
    wallpapers,
    collections,
    auth,
    favorites,
    newsletter,
  };

})();
