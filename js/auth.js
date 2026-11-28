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

  // Session validation state ('none' | 'validating' | 'valid' | 'unavailable' | 'invalid')
  let _validationStatus = 'none';
  let _lastValidationError = null;
  let _validationPromise = null;
  let _lastValidationAttemptAt = 0;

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
    _validationStatus = 'valid';
    _lastValidationError = null;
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
    _validationStatus = 'valid';
    _lastValidationError = null;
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
    _validationStatus = 'none';
    _lastValidationError = null;
    _validationPromise = null;
    _dispatchAuthChanged();
  }

  function _isTransientValidationError(err) {
    if (!err) return true;
    if (err.status === 401) return false;
    return !err.status || err.status === 0 || err.status === 408 || err.status >= 500 ||
      err.code === 'NETWORK_ERROR' || err.code === 'TIMEOUT_ERROR' || err.name === 'AbortError';
  }

  function _dispatchValidationStateEvent(status, error) {
    window.dispatchEvent(new CustomEvent('animewall:auth-validation', {
      detail: {
        status: status,
        unavailable: status === 'unavailable',
        loggedIn: isLoggedIn(),
        error: error || null,
      },
    }));
  }

  /**
   * Validate the stored token by calling GET /auth/me (deduplicated).
   * - Clears session ONLY on explicit HTTP 401 from backend.
   * - On network error, timeout, or HTTP 5xx, preserves token & user and marks
   *   validation temporarily unavailable so callers can safely retry.
   * @param {{ force?: boolean }} [options]
   * @returns {Promise<boolean>} Whether the backend confirmed the session is valid
   */
  async function validateSession(options) {
    const force = !!(options && options.force);
    if (!_token) {
      _validationStatus = 'none';
      _lastValidationError = null;
      return false;
    }

    if (_validationPromise) {
      return _validationPromise;
    }

    if (!force && (_validationStatus === 'valid' || _validationStatus === 'unavailable')) {
      return _validationStatus === 'valid';
    }

    _validationStatus = 'validating';
    _lastValidationAttemptAt = Date.now();

    _validationPromise = (async function () {
      try {
        const user = await AnimeWallAPI.auth.me();
        _user = user;
        _validationStatus = 'valid';
        _lastValidationError = null;
        try {
          sessionStorage.setItem(USER_KEY, JSON.stringify(user));
        } catch (_e) { /* ignore */ }
        _dispatchValidationStateEvent('valid', null);
        return true;
      } catch (err) {
        if (err && err.status === 401) {
          // 401 is also handled by api.js which clears sessionStorage & fires session-expired
          _clearSession();
          _validationStatus = 'invalid';
          _lastValidationError = err;
          return false;
        }

        if (_isTransientValidationError(err)) {
          // Preserve token and user data across transient network/timeout/5xx failures
          _validationStatus = 'unavailable';
          _lastValidationError = err;
          _dispatchValidationStateEvent('unavailable', err);
          return false;
        }

        // Preserve local credentials cleanly on other non-401 unexpected responses
        _validationStatus = 'unavailable';
        _lastValidationError = err;
        _dispatchValidationStateEvent('unavailable', err);
        return false;
      } finally {
        _validationPromise = null;
      }
    })();

    return _validationPromise;
  }

  /**
   * Safely retry session validation against GET /auth/me.
   * @returns {Promise<boolean>}
   */
  async function retryValidation() {
    return await validateSession({ force: true });
  }

  function getValidationStatus() {
    return _validationStatus;
  }

  function isValidationUnavailable() {
    return _validationStatus === 'unavailable';
  }

  function getValidationError() {
    return _lastValidationError;
  }

  function getLastValidationAttemptAt() {
    return _lastValidationAttemptAt;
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

  // Listen for session-expired events from api.js (fires strictly on HTTP 401)
  window.addEventListener('animewall:session-expired', function () {
    _clearSession();
    _validationStatus = 'invalid';
    _validationPromise = null;
    _dispatchAuthChanged();
  });

  // Automatically re-validate a temporarily unavailable session when connectivity returns
  window.addEventListener('online', function () {
    if (_token && _validationStatus === 'unavailable') {
      validateSession({ force: true }).catch(function () { /* handled internally */ });
    }
  });

  // On page load, kick off one deduplicated background validation (non-blocking)
  if (_token) {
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
    retryValidation: retryValidation,
    getValidationStatus: getValidationStatus,
    isValidationUnavailable: isValidationUnavailable,
    getValidationError: getValidationError,
    getLastValidationAttemptAt: getLastValidationAttemptAt,
    onAuthChange: onAuthChange,
  };

})();
