/**
 * AnimeWall — Cookie Session Authentication Manager
 * Handles login, registration, logout, session validation, and auth state events.
 *
 * Authentication credentials:
 *   Managed strictly via server-issued HttpOnly cookies (aw_access, aw_refresh)
 *   plus session-bound CSRF token (aw_csrf + X-CSRF-Token).
 *   Zero JWTs or refresh tokens are stored in sessionStorage or localStorage.
 *
 * Non-sensitive display cache:
 *   Public user profile { id, username, email, role } cached in sessionStorage
 *   for responsive UI paint and re-verified against GET /api/auth/me on load.
 */

/* eslint-disable no-unused-vars */
const AnimeWallAuth = (function () {
  'use strict';

  const USER_KEY = 'animewall_user';
  const STAFF_ROLES = new Set(['owner', 'admin', 'sub_admin', 'support']);

  let _user = null;
  let _validationStatus = 'none';
  let _lastValidationError = null;
  let _validationPromise = null;
  let _lastValidationAttemptAt = 0;

  function _scrubLegacyJwtStorage() {
    try { sessionStorage.removeItem('animewall_token'); } catch (_e) { /* ignore */ }
    try { localStorage.removeItem('animewall_token'); } catch (_e) { /* ignore */ }
    const forbiddenMfaKeys = [
      'animewall_mfa_secret',
      'animewall_mfa_challenge',
      'animewall_recovery_codes',
      'animewall_otpauth_uri',
    ];
    forbiddenMfaKeys.forEach(function (k) {
      try { sessionStorage.removeItem(k); } catch (_e) { /* ignore */ }
      try { localStorage.removeItem(k); } catch (_e) { /* ignore */ }
    });
  }

  function _sanitizePublicUser(user) {
    if (!user || typeof user !== 'object') return null;
    return {
      id: user.id,
      username: user.username,
      email: user.email,
      role: user.role,
      mfa_enabled: Boolean(user.mfa_enabled),
    };
  }

  function _saveSession(user) {
    _scrubLegacyJwtStorage();
    _user = _sanitizePublicUser(user);
    try {
      if (_user) {
        sessionStorage.setItem(USER_KEY, JSON.stringify(_user));
      } else {
        sessionStorage.removeItem(USER_KEY);
      }
    } catch (_e) { /* private browsing fallback: in-memory only */ }
  }

  function _clearSession() {
    _user = null;
    _scrubLegacyJwtStorage();
    try {
      sessionStorage.removeItem(USER_KEY);
    } catch (_e) { /* ignore */ }
  }

  function _loadSession() {
    _scrubLegacyJwtStorage();
    try {
      const raw = sessionStorage.getItem(USER_KEY);
      _user = raw ? JSON.parse(raw) : null;
    } catch (_e) {
      _user = null;
    }
  }

  function _dispatchAuthChanged() {
    window.dispatchEvent(new CustomEvent('animewall:auth-changed', {
      detail: { loggedIn: isLoggedIn(), user: getUser() },
    }));
  }

  /** @returns {null} Browser authentication relies strictly on HttpOnly cookies */
  function getToken() {
    return null;
  }

  /** @returns {{ id, username, email, role }|null} Authenticated user object */
  function getUser() {
    return _user;
  }

  /** @returns {boolean} Whether an authenticated user profile is active */
  function isLoggedIn() {
    return !!_user;
  }

  /** @returns {boolean} Whether a cached profile or active CSRF session cookie exists */
  function hasSessionHint() {
    const hasCookieHint = typeof AnimeWallAPI !== 'undefined' &&
      typeof AnimeWallAPI.hasCsrfCookie === 'function' &&
      AnimeWallAPI.hasCsrfCookie();
    return Boolean(_user || hasCookieHint);
  }

  async function register({ username, email, password }) {
    const data = await AnimeWallAPI.auth.register({ username, email, password });
    _saveSession(data.user);
    _validationStatus = 'valid';
    _lastValidationError = null;
    _dispatchAuthChanged();
    return { user: _user };
  }

  async function login({ email, password }) {
    const data = await AnimeWallAPI.auth.login({ email, password });
    if (data && (data.token_type === 'mfa_required' || data.mfa_required)) {
      _clearSession();
      _validationStatus = 'none';
      _lastValidationError = null;
      return {
        mfaRequired: true,
        mfaStatus: data.mfa_status || 'verify',
        challengeToken: data.challenge_token || null,
        expiresIn: data.expires_in || 300,
        user: _sanitizePublicUser(data.user),
      };
    }
    _saveSession(data.user);
    _validationStatus = 'valid';
    _lastValidationError = null;
    _dispatchAuthChanged();
    return { mfaRequired: false, user: _user };
  }

  async function beginMfaEnrollment({ challengeToken } = {}) {
    return await AnimeWallAPI.auth.beginMfaEnrollment({ challengeToken });
  }

  async function verifyMfaEnrollment({ challengeToken, otpCode } = {}) {
    const data = await AnimeWallAPI.auth.verifyMfaEnrollment({ challengeToken, otpCode });
    if (data && data.user) {
      _saveSession(data.user);
      _validationStatus = 'valid';
      _lastValidationError = null;
      _dispatchAuthChanged();
    }
    return {
      user: _user || _sanitizePublicUser(data && data.user),
      mfaVerified: Boolean(data && data.mfa_verified),
      recoveryCodes: (data && Array.isArray(data.recovery_codes)) ? data.recovery_codes.slice() : [],
    };
  }

  async function verifyMfaLogin({ challengeToken, otpCode, recoveryCode } = {}) {
    const data = await AnimeWallAPI.auth.verifyMfa({ challengeToken, otpCode, recoveryCode });
    if (data && data.user) {
      _saveSession(data.user);
      _validationStatus = 'valid';
      _lastValidationError = null;
      _dispatchAuthChanged();
    }
    return {
      user: _user || _sanitizePublicUser(data && data.user),
      mfaVerified: Boolean(data && data.mfa_verified),
    };
  }

  async function stepUpMfa({ otpCode, recoveryCode } = {}) {
    return await AnimeWallAPI.auth.stepUpMfa({ otpCode, recoveryCode });
  }

  async function regenerateRecoveryCodes() {
    const data = await AnimeWallAPI.auth.regenerateRecoveryCodes();
    if (data && data.user) {
      _saveSession(data.user);
      _dispatchAuthChanged();
    }
    return {
      user: _user || _sanitizePublicUser(data && data.user),
      recoveryCodes: (data && Array.isArray(data.recovery_codes)) ? data.recovery_codes.slice() : [],
    };
  }

  function isStaffUser(user) {
    const target = user || _user;
    return Boolean(target && typeof target.role === 'string' && STAFF_ROLES.has(target.role));
  }

  async function logout() {
    try {
      if (hasSessionHint()) {
        await AnimeWallAPI.auth.logout();
      }
    } catch (_e) {
      // Server session may already be invalidated; proceed with local UI cleanup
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

  async function validateSession(options) {
    const force = !!(options && options.force);
    if (!force && !hasSessionHint()) {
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
        _saveSession(user);
        _validationStatus = 'valid';
        _lastValidationError = null;
        _dispatchValidationStateEvent('valid', null);
        return true;
      } catch (err) {
        if (err && (err.status === 401 || (err.status === 403 && err.code === 'MFA_REQUIRED'))) {
          _clearSession();
          _validationStatus = 'invalid';
          _lastValidationError = err;
          return false;
        }

        if (_isTransientValidationError(err)) {
          _validationStatus = 'unavailable';
          _lastValidationError = err;
          _dispatchValidationStateEvent('unavailable', err);
          return false;
        }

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

  function onAuthChange(callback) {
    window.addEventListener('animewall:auth-changed', function (e) {
      callback(e.detail);
    });
  }

  _loadSession();

  window.addEventListener('animewall:session-expired', function () {
    _clearSession();
    _validationStatus = 'invalid';
    _validationPromise = null;
    _dispatchAuthChanged();
  });

  window.addEventListener('online', function () {
    if (hasSessionHint() && _validationStatus === 'unavailable') {
      validateSession({ force: true }).catch(function () { /* handled internally */ });
    }
  });

  if (hasSessionHint()) {
    validateSession({ force: true }).catch(function () { /* already handled */ });
  }

  return {
    getToken: getToken,
    getUser: getUser,
    isLoggedIn: isLoggedIn,
    hasSessionHint: hasSessionHint,
    register: register,
    login: login,
    logout: logout,
    beginMfaEnrollment: beginMfaEnrollment,
    verifyMfaEnrollment: verifyMfaEnrollment,
    verifyMfaLogin: verifyMfaLogin,
    stepUpMfa: stepUpMfa,
    regenerateRecoveryCodes: regenerateRecoveryCodes,
    isStaffUser: isStaffUser,
    validateSession: validateSession,
    retryValidation: retryValidation,
    getValidationStatus: getValidationStatus,
    isValidationUnavailable: isValidationUnavailable,
    getValidationError: getValidationError,
    getLastValidationAttemptAt: getLastValidationAttemptAt,
    onAuthChange: onAuthChange,
  };

})();
