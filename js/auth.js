/**
 * AnimeWall — JWT Authentication Manager
 * Handles login, registration, logout, session validation, and auth state events.
 *
 * Token storage: sessionStorage (cleared on tab close — no persistent JWT exposure)
 * User storage: sessionStorage (serialized JSON)
 * Guest favorites: localStorage (preserved across sessions, managed by app.js)
 *
 * Dispatches 'animewall:auth-changed' on login/logout/session-expiry.
 * Listens for 'animewall:session-expired' from api.js.
 */

/* eslint-disable no-unused-vars */
const AnimeWallAuth = (function () {
  'use strict';

  const TOKEN_KEY = 'animewall_token';
  const USER_KEY = 'animewall_user';

  // In-memory cache (faster than reading sessionStorage repeatedly)
  let _token = null;
  let _user = null;

  // ========================================================================
  // Storage helpers
  // ========================================================================
  function _saveSession(token, user) {
    _token = token;
    _user = user;
    try {
      sessionStorage.setItem(TOKEN_KEY, token);
      sessionStorage.setItem(USER_KEY, JSON.stringify(user));
    } catch (_e) { /* private browsing fallback: in-memory only */ }
  }

  function _clearSession() {
    _token = null;
    _user = null;
    try {
      sessionStorage.removeItem(TOKEN_KEY);
      sessionStorage.removeItem(USER_KEY);
    } catch (_e) { /* ignore */ }
  }

  function _loadSession() {
    try {
      _token = sessionStorage.getItem(TOKEN_KEY) || null;
      const raw = sessionStorage.getItem(USER_KEY);
      _user = raw ? JSON.parse(raw) : null;
    } catch (_e) {
      _token = null;
      _user = null;
    }
  }

  // ========================================================================
  // Auth state event dispatcher
  // ========================================================================
  function _dispatchAuthChanged() {
    window.dispatchEvent(new CustomEvent('animewall:auth-changed', {
      detail: { loggedIn: isLoggedIn(), user: getUser() },
    }));
  }

  // ========================================================================
  // Public API
  // ========================================================================

  /** @returns {string|null} Current JWT access token */
  function getToken() {
    return _token;
  }

  /** @returns {{ id, username, email, role }|null} Authenticated user object */
  function getUser() {
    return _user;
  }

  /** @returns {boolean} Whether a user is currently authenticated */
  function isLoggedIn() {
    return !!_token && !!_user;
  }

  /**
   * Register a new account.
   * @param {{ username: string, email: string, password: string }} payload
   * @returns {Promise<{ user, token }>}
   */
  async function register({ username, email, password }) {
    const data = await AnimeWallAPI.auth.register({ username, email, password });
    // data = { access_token, token_type, expires_in, user: { id, username, email, role } }
    _saveSession(data.access_token, data.user);
    _dispatchAuthChanged();
    return { user: data.user, token: data.access_token };
  }

  /**
   * Log in with email + password.
   * @param {{ email: string, password: string }} payload
   * @returns {Promise<{ user, token }>}
   */
  async function login({ email, password }) {
    const data = await AnimeWallAPI.auth.login({ email, password });
    _saveSession(data.access_token, data.user);
    _dispatchAuthChanged();
    return { user: data.user, token: data.access_token };
  }

  /**
   * Log out: invalidate session on server and clear local state.
   */
  async function logout() {
    try {
      if (isLoggedIn()) {
        await AnimeWallAPI.auth.logout();
      }
    } catch (_e) {
      // Server may already have invalidated; proceed with local cleanup
    }
    _clearSession();
    _dispatchAuthChanged();
  }

  /**
   * Validate the stored token by calling GET /auth/me.
   * If the token is invalid or expired, the session is cleared silently.
   * @returns {Promise<boolean>} Whether the session is still valid
   */
  async function validateSession() {
    if (!_token) return false;
    try {
      const user = await AnimeWallAPI.auth.me();
      _user = user;
      try {
        sessionStorage.setItem(USER_KEY, JSON.stringify(user));
      } catch (_e) { /* ignore */ }
      return true;
    } catch (err) {
      // 401 is handled by api.js which clears the token and fires session-expired
      _clearSession();
      return false;
    }
  }

  /**
   * Register a callback for auth state changes.
   * @param {function({ loggedIn: boolean, user: object|null }): void} callback
   */
  function onAuthChange(callback) {
    window.addEventListener('animewall:auth-changed', function (e) {
      callback(e.detail);
    });
  }

  // ========================================================================
  // Initialization
  // ========================================================================

  // Load any existing session from sessionStorage
  _loadSession();

  // Listen for session-expired events from api.js (fires on 401)
  window.addEventListener('animewall:session-expired', function () {
    _clearSession();
    _dispatchAuthChanged();
  });

  // On page load, validate the existing session in the background (non-blocking)
  if (_token) {
    // Fire-and-forget validation
    validateSession().catch(function () { /* already handled */ });
  }

  // ========================================================================
  // Public interface
  // ========================================================================
  return {
    getToken: getToken,
    getUser: getUser,
    isLoggedIn: isLoggedIn,
    register: register,
    login: login,
    logout: logout,
    validateSession: validateSession,
    onAuthChange: onAuthChange,
  };

})();
