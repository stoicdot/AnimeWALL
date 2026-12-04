/**
 * AnimeWall — Reusable Permission-Aware Dashboard Controller
 * Implements role-scoped workspaces for Owner, Admin, Sub-admin, Support, and User
 * using existing /api/admin, /api/auth/me, /api/favorites, and /api/submissions/me APIs.
 *
 * Security note:
 *   All UI permission checks are strictly UX hints built from server-returned effective
 *   permissions (/api/auth/me). Backend FastAPI RBAC dependencies enforce every endpoint.
 */

/* eslint-disable no-unused-vars */
const AnimeWallDashboard = (function () {
  'use strict';

  const _state = {
    activeModule: null,
    user: null,
    subStatusFilter: 'pending',
    userSearch: '',
    userPage: 1,
    auditActionFilter: '',
    auditPage: 1,
    permEditTarget: null,
    permControls: {},
    renderSeq: 0,
  };

  function _el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function _dom(id) {
    return document.getElementById(id);
  }

  function _toast(msg, type) {
    if (typeof window !== 'undefined' && window.AnimeApp && typeof window.AnimeApp.showToast === 'function') {
      window.AnimeApp.showToast(msg, type || 'info');
    }
  }

  function _withStepUp(fn, description) {
    if (typeof window !== 'undefined' && window.AnimeApp && typeof window.AnimeApp.withStepUpMfa === 'function') {
      return window.AnimeApp.withStepUpMfa(fn, { description: description });
    }
    return fn();
  }

  function _permSet(user) {
    if (!user || !Array.isArray(user.permissions)) return new Set();
    return new Set(user.permissions);
  }

  function _showBanner(msg) {
    const banner = _dom('dashboard-alert-banner');
    if (!banner) return;
    if (msg) {
      banner.textContent = msg;
      banner.style.display = 'block';
    } else {
      banner.textContent = '';
      banner.style.display = 'none';
    }
  }

  function _formatApiError(err, fallback) {
    if (!err) return fallback || 'Request failed.';
    if (err.code === 'STEP_UP_CANCELLED') return null;
    if (err.status === 403) return err.message || 'Access denied by server RBAC policy (403).';
    if (err.status === 429) return err.message || 'Too many requests (429). Please wait and try again.';
    return err.message || fallback || 'Operation failed.';
  }

  function _getModuleCatalog(user) {
    const perms = _permSet(user);
    const modules = [];

    if (perms.has('dashboard:metrics.read')) {
      modules.push({ id: 'overview', label: 'Overview', render: _renderOverview });
    }
    if (
      perms.has('submissions:read') ||
      perms.has('submissions:moderate') ||
      perms.has('wallpapers:rights.read') ||
      perms.has('rights:manage')
    ) {
      modules.push({ id: 'submissions', label: 'Submissions & Rights', render: _renderSubmissions });
    }
    if (
      perms.has('wallpapers:edit') ||
      perms.has('wallpapers:delete') ||
      perms.has('categories:manage') ||
      perms.has('collections:manage')
    ) {
      modules.push({ id: 'catalog', label: 'Catalog & Collections', render: _renderCatalog });
    }
    if (
      perms.has('users:read') ||
      perms.has('users:roles.manage') ||
      perms.has('sub_admins:permissions.manage') ||
      perms.has('mfa:reset')
    ) {
      modules.push({ id: 'users', label: 'Users & Governance', render: _renderUsers });
    }
    if (perms.has('audit:logs.read')) {
      modules.push({ id: 'audit-logs', label: 'Audit Logs', render: _renderAuditLogs });
    }

    // Account profile/favorites/downloads/security is always permitted for logged-in accounts
    modules.push({ id: 'account', label: 'Account & Activity', render: _renderAccount });
    return modules;
  }

  function normalizeRequestedModule(rawSegment) {
    const seg = String(rawSegment || '').trim().toLowerCase();
    const map = {
      overview: 'overview',
      'workspace-overview': 'overview',
      submissions: 'submissions',
      'workspace-submissions': 'submissions',
      'workspace-moderate': 'submissions',
      'workspace-rights': 'submissions',
      'workspace-rights-read': 'submissions',
      catalog: 'catalog',
      'workspace-catalog': 'catalog',
      users: 'users',
      'workspace-users': 'users',
      'workspace-governance': 'users',
      'audit-logs': 'audit-logs',
      'workspace-audit-logs': 'audit-logs',
      account: 'account',
    };
    return map[seg] || seg || null;
  }

  function _roleMeta(user) {
    const role = (user && user.role) || 'user';
    const meta = {
      owner: {
        badge: 'Owner Governance',
        kanji: '主権 — OWNER DASHBOARD',
        title: 'Owner Command Dashboard',
        subtitle: 'Full platform governance, role assignment, sub-admin delegation, MFA resets, audit logs, and curation.',
      },
      admin: {
        badge: 'Admin Operations',
        kanji: '運営 — ADMIN DASHBOARD',
        title: 'Administrator Operations Dashboard',
        subtitle: 'Submission moderation, wallpaper publishing, categories, collections, and operational oversight.',
      },
      sub_admin: {
        badge: 'Sub-Admin Scoped',
        kanji: '委任 — SUB-ADMIN DASHBOARD',
        title: 'Sub-Admin Workspace',
        subtitle: 'Custom workspace dynamically scoped to permissions granted by an Owner.',
      },
      support: {
        badge: 'Support Desk',
        kanji: '支援 — SUPPORT DASHBOARD',
        title: 'Support Desk Dashboard',
        subtitle: 'Restricted read-only support diagnostics for user lookups, submission statuses, and rights checks.',
      },
      user: {
        badge: 'Curator Account',
        kanji: '個人 — USER DASHBOARD',
        title: 'My Account Dashboard',
        subtitle: 'Your profile summary, saved favorites, artwork submissions, and account security.',
      },
    };
    return meta[role] || meta.user;
  }

  function wipe() {
    _state.activeModule = null;
    _state.user = null;
    _state.permEditTarget = null;
    _state.permControls = {};
    const host = _dom('dashboard-module-host');
    const tabs = _dom('dashboard-tabs-bar');
    if (host) host.textContent = '';
    if (tabs) tabs.textContent = '';
    _showBanner(null);
    _closePermissionModal();
  }

  async function open(requestedModule, options) {
    const forceRefresh = Boolean(options && options.force);
    _showBanner(null);

    if (typeof AnimeWallAuth === 'undefined' || !AnimeWallAuth.hasSessionHint()) {
      wipe();
      return { allowed: false, reason: 'unauthenticated' };
    }

    // Re-verify fresh user & server-returned permissions from GET /api/auth/me
    const valid = await AnimeWallAuth.validateSession({ force: forceRefresh });
    const user = AnimeWallAuth.getUser();
    if (!valid || !user) {
      wipe();
      return { allowed: false, reason: 'unauthenticated' };
    }

    _state.user = user;
    const modules = _getModuleCatalog(user);
    const meta = _roleMeta(user);

    const badgeEl = _dom('dashboard-role-badge');
    const kanjiEl = _dom('dashboard-kanji-tag');
    const titleEl = _dom('dashboard-title');
    const subEl = _dom('dashboard-subtitle');
    if (badgeEl) badgeEl.textContent = meta.badge;
    if (kanjiEl) kanjiEl.textContent = meta.kanji;
    if (titleEl) titleEl.textContent = meta.title;
    if (subEl) subEl.textContent = meta.subtitle;

    const normalized = normalizeRequestedModule(requestedModule);
    const permittedIds = new Set(modules.map(function (m) { return m.id; }));

    let targetId = normalized;
    if (targetId && !permittedIds.has(targetId)) {
      _showBanner(`Access restricted: your '${user.role}' permissions do not grant access to '${targetId}'.`);
      targetId = null;
    }
    if (!targetId) {
      targetId = user.role === 'user' ? 'account' : (modules[0] ? modules[0].id : 'account');
    }

    _renderTabs(modules, targetId);
    await _activateModule(modules, targetId);
    return { allowed: true, activeModule: targetId };
  }

  function _renderTabs(modules, activeId) {
    const bar = _dom('dashboard-tabs-bar');
    if (!bar) return;
    bar.textContent = '';
    modules.forEach(function (mod) {
      const btn = _el('button', 'dashboard-tab-btn' + (mod.id === activeId ? ' active' : ''), mod.label);
      btn.type = 'button';
      btn.setAttribute('role', 'tab');
      btn.setAttribute('data-dashboard-tab', mod.id);
      btn.setAttribute('aria-selected', mod.id === activeId ? 'true' : 'false');
      btn.addEventListener('click', function () {
        const nextHash = `#dashboard/${mod.id}`;
        if (window.location.hash !== nextHash) {
          history.pushState(null, '', nextHash);
        }
        open(mod.id);
      });
      bar.appendChild(btn);
    });
  }

  async function _activateModule(modules, moduleId) {
    _state.activeModule = moduleId;
    const seq = ++_state.renderSeq;
    const host = _dom('dashboard-module-host');
    if (!host) return;
    host.textContent = '';
    const loading = _el('div', 'dashboard-card', 'Loading module...');
    host.appendChild(loading);

    const mod = modules.find(function (m) { return m.id === moduleId; }) || modules[0];
    if (!mod) return;

    try {
      await mod.render(host, _state.user, _permSet(_state.user), function () { return seq !== _state.renderSeq; });
    } catch (err) {
      if (seq !== _state.renderSeq) return;
      host.textContent = '';
      const msg = _formatApiError(err, 'Failed to load dashboard module.');
      if (msg) {
        const errBox = _el('div', 'dashboard-card');
        errBox.appendChild(_el('p', 'auth-error-banner', msg));
        host.appendChild(errBox);
      }
    }
  }

  // ------------------------------------------------------------------------
  // Module 1: Overview (Owner, Admin, Support, Granted Sub-Admin)
  // ------------------------------------------------------------------------
  async function _renderOverview(host, user, perms, isStale) {
    const data = await AnimeWallAPI.admin.dashboard();
    if (isStale()) return;
    host.textContent = '';

    const grid = _el('div', 'dashboard-metrics-grid');
    const stats = [
      ['Total Users', data.total_users],
      ['Active Wallpapers', data.total_wallpapers],
      ['Total Downloads', data.total_downloads],
      ['Pending Submissions', data.pending_submissions],
      ['Pending Newsletter', data.pending_newsletter_requests],
    ];
    stats.forEach(function (pair) {
      const card = _el('div', 'dashboard-stat-card');
      card.appendChild(_el('span', 'dashboard-stat-label', pair[0]));
      card.appendChild(_el('span', 'dashboard-stat-value', pair[1]));
      grid.appendChild(card);
    });
    host.appendChild(grid);

    const scopeCard = _el('div', 'dashboard-card');
    const hdr = _el('div', 'dashboard-card-header');
    hdr.appendChild(_el('h2', 'dashboard-card-title', 'Effective Server Permissions'));
    hdr.appendChild(_el('span', 'dashboard-badge is-accent', user.role));
    scopeCard.appendChild(hdr);

    const permWrap = _el('div', 'dashboard-actions-cell');
    const permList = Array.from(perms).sort();
    if (permList.length === 0) {
      permWrap.appendChild(_el('span', 'auth-field-hint', 'No delegated permissions granted.'));
    } else {
      permList.forEach(function (p) {
        permWrap.appendChild(_el('span', 'dashboard-badge', p));
      });
    }
    scopeCard.appendChild(permWrap);
    host.appendChild(scopeCard);
  }

  // ------------------------------------------------------------------------
  // Module 2: Users, Role Management, Sub-Admin Delegation & MFA Reset
  // ------------------------------------------------------------------------
  async function _renderUsers(host, actor, perms, isStale) {
    const res = await AnimeWallAPI.admin.listUsers({
      search: _state.userSearch || undefined,
      page: _state.userPage,
      page_size: 20,
    });
    if (isStale()) return;
    host.textContent = '';

    const card = _el('div', 'dashboard-card');
    const hdr = _el('div', 'dashboard-card-header');
    hdr.appendChild(_el('h2', 'dashboard-card-title', 'User Accounts & Governance'));
    hdr.appendChild(_el('span', 'dashboard-badge', `Total: ${res.total || 0}`));
    card.appendChild(hdr);

    const toolbar = _el('div', 'dashboard-toolbar');
    const searchInput = _el('input', 'dashboard-input');
    searchInput.type = 'search';
    searchInput.id = 'dashboard-users-search';
    searchInput.placeholder = 'Search username or email...';
    searchInput.value = _state.userSearch;
    const searchBtn = _el('button', 'dashboard-mini-btn is-primary', 'Search');
    searchBtn.type = 'button';
    searchBtn.addEventListener('click', function () {
      _state.userSearch = searchInput.value.trim();
      _state.userPage = 1;
      open('users');
    });
    searchInput.addEventListener('keydown', function (e) {
      if (e.key === 'Enter') {
        e.preventDefault();
        searchBtn.click();
      }
    });
    toolbar.appendChild(searchInput);
    toolbar.appendChild(searchBtn);
    card.appendChild(toolbar);

    const wrap = _el('div', 'dashboard-table-wrap');
    const table = _el('table', 'dashboard-table');
    const thead = _el('thead');
    const headRow = _el('tr');
    ['User', 'Email', 'Role', 'Status', 'Actions'].forEach(function (col) {
      headRow.appendChild(_el('th', '', col));
    });
    thead.appendChild(headRow);
    table.appendChild(thead);

    const tbody = _el('tbody');
    const rows = Array.isArray(res.data) ? res.data : [];
    const canManageRoles = perms.has('users:roles.manage');
    const canManageStatus = perms.has('users:status.manage');
    const canManagePerms = perms.has('sub_admins:permissions.manage');
    const canResetMfa = perms.has('mfa:reset');

    if (rows.length === 0) {
      const tr = _el('tr');
      const td = _el('td', '', 'No matching user accounts found.');
      td.colSpan = 5;
      tr.appendChild(td);
      tbody.appendChild(tr);
    } else {
      rows.forEach(function (row) {
        const tr = _el('tr');
        tr.setAttribute('data-user-row', row.username);
        tr.appendChild(_el('td', '', row.username));
        tr.appendChild(_el('td', '', row.email));
        tr.appendChild(_el('td')).appendChild(_el('span', 'dashboard-badge' + (row.role === 'owner' ? ' is-accent' : ''), row.role));
        tr.appendChild(_el('td')).appendChild(_el('span', 'dashboard-badge', row.is_active ? 'Active' : 'Suspended'));

        const actTd = _el('td');
        const actCell = _el('div', 'dashboard-actions-cell');
        const isSelf = row.id === actor.id;

        if (canManageRoles && !isSelf) {
          const roleSelect = _el('select', 'dashboard-input');
          roleSelect.style.height = '30px';
          roleSelect.setAttribute('aria-label', `Role for ${row.username}`);
          ['user', 'support', 'sub_admin', 'admin', 'owner'].forEach(function (r) {
            const opt = _el('option', '', r);
            opt.value = r;
            if (r === row.role) opt.selected = true;
            roleSelect.appendChild(opt);
          });
          const applyRoleBtn = _el('button', 'dashboard-mini-btn', 'Apply Role');
          applyRoleBtn.type = 'button';
          applyRoleBtn.addEventListener('click', async function () {
            const nextRole = roleSelect.value;
            if (nextRole === row.role) return;
            try {
              await _withStepUp(function () {
                return AnimeWallAPI.admin.updateUser(row.id, {
                  role: nextRole,
                  reason: `Owner updated role from dashboard (${row.role} -> ${nextRole})`,
                });
              }, `Verify identity to change ${row.username} role to ${nextRole}.`);
              _toast(`Updated ${row.username} to ${nextRole}.`, 'success');
              open('users');
            } catch (err) {
              const msg = _formatApiError(err, 'Could not update user role.');
              if (msg) _toast(msg, 'error');
            }
          });
          actCell.appendChild(roleSelect);
          actCell.appendChild(applyRoleBtn);
        }

        const adminAllowedTarget = actor.role === 'owner' || row.role === 'user';
        if (canManageStatus && !isSelf && adminAllowedTarget) {
          const toggleBtn = _el('button', 'dashboard-mini-btn', row.is_active ? 'Suspend' : 'Reactivate');
          toggleBtn.type = 'button';
          toggleBtn.addEventListener('click', async function () {
            try {
              await _withStepUp(function () {
                return AnimeWallAPI.admin.updateUser(row.id, {
                  is_active: !row.is_active,
                  reason: row.is_active ? 'Account suspended via dashboard' : 'Account reactivated via dashboard',
                });
              }, `Verify identity to ${row.is_active ? 'suspend' : 'reactivate'} ${row.username}.`);
              _toast(`${row.username} ${row.is_active ? 'suspended' : 'reactivated'}.`, 'success');
              open('users');
            } catch (err) {
              const msg = _formatApiError(err, 'Could not update user status.');
              if (msg) _toast(msg, 'error');
            }
          });
          actCell.appendChild(toggleBtn);
        }

        if (canManagePerms && row.role === 'sub_admin' && !isSelf) {
          const permBtn = _el('button', 'dashboard-mini-btn is-primary', 'Edit Permissions');
          permBtn.type = 'button';
          permBtn.addEventListener('click', function () {
            _openPermissionEditor(row);
          });
          actCell.appendChild(permBtn);
        }

        if (canResetMfa && !isSelf && row.role !== 'user') {
          const resetBtn = _el('button', 'dashboard-mini-btn', 'Reset MFA');
          resetBtn.type = 'button';
          resetBtn.addEventListener('click', async function () {
            try {
              await _withStepUp(function () {
                return AnimeWallAPI.admin.resetUserMfa(row.id, {
                  reason: 'Owner emergency MFA reset from dashboard',
                });
              }, `Confirm your identity to reset MFA and revoke all sessions for ${row.username}.`);
              _toast(`MFA reset and sessions revoked for ${row.username}.`, 'success');
            } catch (err) {
              const msg = _formatApiError(err, 'Could not reset MFA.');
              if (msg) _toast(msg, 'error');
            }
          });
          actCell.appendChild(resetBtn);
        }

        if (actCell.children.length === 0) {
          actCell.appendChild(_el('span', 'auth-field-hint', isSelf ? 'Current Account' : 'Read-Only'));
        }
        actTd.appendChild(actCell);
        tr.appendChild(actTd);
        tbody.appendChild(tr);
      });
    }

    table.appendChild(tbody);
    wrap.appendChild(table);
    card.appendChild(wrap);
    host.appendChild(card);
  }

  async function _openPermissionEditor(targetUser) {
    const modal = _dom('rbac-perm-modal');
    const summaryEl = _dom('rbac-perm-target-summary');
    const listEl = _dom('rbac-perm-list');
    const errEl = _dom('rbac-perm-error-banner');
    const reasonEl = _dom('rbac-perm-reason');
    if (!modal || !listEl) return;

    _state.permEditTarget = targetUser;
    _state.permControls = {};
    if (errEl) {
      errEl.textContent = '';
      errEl.style.display = 'none';
    }
    if (reasonEl) reasonEl.value = '';
    if (summaryEl) summaryEl.textContent = `Loading effective permissions for ${targetUser.username}...`;
    listEl.textContent = '';
    modal.classList.add('open');
    modal.setAttribute('aria-hidden', 'false');

    try {
      const data = await AnimeWallAPI.admin.getUserPermissions(targetUser.id);
      if (summaryEl) {
        summaryEl.textContent = `Configure Sub-Admin permissions for ${targetUser.username} (${targetUser.email}). Saving revokes existing Sub-Admin sessions.`;
      }
      const allowSet = new Set(data.allow || []);
      const denySet = new Set(data.deny || []);
      const registry = Array.isArray(data.registry) ? data.registry : [];

      registry.forEach(function (spec) {
        if (!spec.sub_admin_grantable) return;
        const row = _el('div', 'dashboard-perm-row');
        const info = _el('div', 'dashboard-perm-info');
        info.appendChild(_el('span', 'dashboard-perm-key', spec.key));
        info.appendChild(_el('span', 'dashboard-perm-desc', spec.description || ''));

        const sel = _el('select', 'dashboard-input');
        sel.style.height = '32px';
        sel.setAttribute('data-perm-select', spec.key);
        [
          ['unset', 'Unset'],
          ['allow', 'Allow'],
          ['deny', 'Explicit Deny'],
        ].forEach(function (optPair) {
          const opt = _el('option', '', optPair[1]);
          opt.value = optPair[0];
          if (denySet.has(spec.key) && optPair[0] === 'deny') opt.selected = true;
          else if (allowSet.has(spec.key) && optPair[0] === 'allow') opt.selected = true;
          else if (!denySet.has(spec.key) && !allowSet.has(spec.key) && optPair[0] === 'unset') opt.selected = true;
          sel.appendChild(opt);
        });

        _state.permControls[spec.key] = sel;
        row.appendChild(info);
        row.appendChild(sel);
        listEl.appendChild(row);
      });
    } catch (err) {
      if (errEl) {
        errEl.textContent = _formatApiError(err, 'Failed to load permissions.');
        errEl.style.display = 'block';
      }
    }
  }

  function _closePermissionModal() {
    const modal = _dom('rbac-perm-modal');
    if (modal) {
      modal.classList.remove('open');
      modal.setAttribute('aria-hidden', 'true');
    }
    _state.permEditTarget = null;
    _state.permControls = {};
  }

  async function _savePermissionEditor() {
    const target = _state.permEditTarget;
    if (!target) return;
    const errEl = _dom('rbac-perm-error-banner');
    const reasonEl = _dom('rbac-perm-reason');
    if (errEl) {
      errEl.textContent = '';
      errEl.style.display = 'none';
    }

    const allow = [];
    const deny = [];
    Object.keys(_state.permControls).forEach(function (permKey) {
      const val = _state.permControls[permKey].value;
      if (val === 'allow') allow.push(permKey);
      else if (val === 'deny') deny.push(permKey);
    });

    const reason = reasonEl ? reasonEl.value.trim() : '';
    try {
      await _withStepUp(function () {
        return AnimeWallAPI.admin.updateUserPermissions(target.id, {
          allow: allow,
          deny: deny,
          reason: reason || 'Updated from Owner dashboard',
        });
      }, `Verify identity to save delegated permissions for ${target.username}.`);
      _closePermissionModal();
      _toast(`Saved permissions for ${target.username}. Active Sub-Admin sessions revoked.`, 'success');
      open('users');
    } catch (err) {
      const msg = _formatApiError(err, 'Failed to save permission overrides.');
      if (msg && errEl) {
        errEl.textContent = msg;
        errEl.style.display = 'block';
      }
    }
  }

  // ------------------------------------------------------------------------
  // Module 3: Submissions & Rights Moderation
  // ------------------------------------------------------------------------
  async function _renderSubmissions(host, _actor, perms, isStale) {
    const canReadSubs = perms.has('submissions:read') || perms.has('submissions:moderate');
    const canModerate = perms.has('submissions:moderate');
    const canReadRights = perms.has('wallpapers:rights.read') || perms.has('rights:manage');
    const canManageRights = perms.has('rights:manage');

    const card = _el('div', 'dashboard-card');
    const hdr = _el('div', 'dashboard-card-header');
    hdr.appendChild(_el('h2', 'dashboard-card-title', 'Submissions & Rights Queue'));

    if (canManageRights) {
      const cleanupBtn = _el('button', 'dashboard-mini-btn', 'Cleanup Expired Rights');
      cleanupBtn.type = 'button';
      cleanupBtn.addEventListener('click', async function () {
        try {
          const out = await AnimeWallAPI.admin.cleanupExpiredRights();
          _toast(`Expired cleanup finished (${out.deactivated_count || 0} deactivated).`, 'success');
          open('submissions');
        } catch (err) {
          _toast(_formatApiError(err, 'Cleanup failed.'), 'error');
        }
      });
      hdr.appendChild(cleanupBtn);
    }
    card.appendChild(hdr);

    if (!canReadSubs) {
      card.appendChild(_el('p', 'auth-field-hint', 'Rights-only scope active. Select a wallpaper in Catalog/Gallery to review rights.'));
      host.textContent = '';
      host.appendChild(card);
      return;
    }

    const toolbar = _el('div', 'dashboard-toolbar');
    const statusSel = _el('select', 'dashboard-input');
    ['pending', 'approved', 'rejected', 'all'].forEach(function (st) {
      const opt = _el('option', '', `Status: ${st}`);
      opt.value = st;
      if (st === _state.subStatusFilter) opt.selected = true;
      statusSel.appendChild(opt);
    });
    statusSel.addEventListener('change', function () {
      _state.subStatusFilter = statusSel.value;
      open('submissions');
    });
    toolbar.appendChild(statusSel);
    card.appendChild(toolbar);

    const res = await AnimeWallAPI.admin.listSubmissions({
      submission_status: _state.subStatusFilter,
      page_size: 20,
    });
    if (isStale()) return;
    host.textContent = '';

    const items = Array.isArray(res.data) ? res.data : [];
    if (items.length === 0) {
      card.appendChild(_el('p', 'auth-field-hint', `No submissions in '${_state.subStatusFilter}' state.`));
      host.appendChild(card);
      return;
    }

    const wrap = _el('div', 'dashboard-table-wrap');
    const table = _el('table', 'dashboard-table');
    const thead = _el('thead');
    const hrow = _el('tr');
    ['Artwork', 'Anime / Artist', 'Status', 'Actions'].forEach(function (c) {
      hrow.appendChild(_el('th', '', c));
    });
    thead.appendChild(hrow);
    table.appendChild(thead);

    const tbody = _el('tbody');
    items.forEach(function (entry) {
      const wp = entry.wallpaper || {};
      const tr = _el('tr');

      const titleTd = _el('td');
      titleTd.appendChild(_el('div', '', wp.title || wp.public_id));
      titleTd.appendChild(_el('div', 'auth-field-hint', wp.public_id || ''));
      const rightsContainer = _el('div', '');
      titleTd.appendChild(rightsContainer);
      tr.appendChild(titleTd);

      tr.appendChild(_el('td', '', `${wp.anime_name || '—'} · ${wp.artist_name || 'Unknown'}`));
      tr.appendChild(_el('td')).appendChild(_el('span', 'dashboard-badge' + (entry.submission_status === 'pending' ? ' is-accent' : ''), entry.submission_status));

      const actTd = _el('td');
      const actCell = _el('div', 'dashboard-actions-cell');

      if (canReadRights && wp.public_id) {
        const inspectBtn = _el('button', 'dashboard-mini-btn', 'Inspect Rights');
        inspectBtn.type = 'button';
        inspectBtn.addEventListener('click', async function () {
          try {
            const rdata = await AnimeWallAPI.admin.getWallpaperRights(wp.public_id);
            rightsContainer.textContent = '';
            const box = _el('div', 'dashboard-rights-drawer');
            const recs = Array.isArray(rdata.rights_records) ? rdata.rights_records : [];
            if (recs.length === 0) {
              box.textContent = 'No rights records attached.';
            } else {
              recs.forEach(function (rec) {
                const line = _el('div', '', `${rec.rights_type} · ${rec.license_name} · status=${rec.status} · display=${rec.public_display_allowed} · downloads=${rec.downloads_allowed}`);
                box.appendChild(line);
                if (canManageRights) {
                  const rBtns = _el('div', 'dashboard-actions-cell');
                  rBtns.style.marginTop = '0.35rem';
                  ['verified', 'rejected', 'revoked'].forEach(function (nextStatus) {
                    const rb = _el('button', 'dashboard-mini-btn', `Set ${nextStatus}`);
                    rb.type = 'button';
                    rb.addEventListener('click', async function () {
                      try {
                        await AnimeWallAPI.admin.reviewRights(rec.id, {
                          status: nextStatus,
                          public_display_allowed: nextStatus === 'verified',
                          review_notes: `Reviewed in dashboard (${nextStatus})`,
                        });
                        _toast(`Rights record set to ${nextStatus}.`, 'success');
                        open('submissions');
                      } catch (err) {
                        _toast(_formatApiError(err, 'Rights update failed.'), 'error');
                      }
                    });
                    rBtns.appendChild(rb);
                  });
                  box.appendChild(rBtns);
                }
              });
            }
            rightsContainer.appendChild(box);
          } catch (err) {
            _toast(_formatApiError(err, 'Could not load rights.'), 'error');
          }
        });
        actCell.appendChild(inspectBtn);
      }

      if (canModerate && entry.submission_status === 'pending' && wp.public_id) {
        const approveBtn = _el('button', 'dashboard-mini-btn is-primary', 'Approve');
        approveBtn.type = 'button';
        approveBtn.addEventListener('click', async function () {
          try {
            await AnimeWallAPI.admin.moderateSubmission(wp.public_id, { action: 'approve', reviewer_note: 'Approved via dashboard' });
            _toast(`Approved ${wp.public_id}.`, 'success');
            open('submissions');
          } catch (err) {
            _toast(_formatApiError(err, 'Approval failed.'), 'error');
          }
        });
        const rejectBtn = _el('button', 'dashboard-mini-btn', 'Reject');
        rejectBtn.type = 'button';
        rejectBtn.addEventListener('click', async function () {
          try {
            await AnimeWallAPI.admin.moderateSubmission(wp.public_id, { action: 'reject', reviewer_note: 'Rejected via dashboard' });
            _toast(`Rejected ${wp.public_id}.`, 'info');
            open('submissions');
          } catch (err) {
            _toast(_formatApiError(err, 'Rejection failed.'), 'error');
          }
        });
        actCell.appendChild(approveBtn);
        actCell.appendChild(rejectBtn);
      }

      if (actCell.children.length === 0) {
        actCell.appendChild(_el('span', 'auth-field-hint', 'Read-Only'));
      }
      actTd.appendChild(actCell);
      tr.appendChild(actTd);
      tbody.appendChild(tr);
    });

    table.appendChild(tbody);
    wrap.appendChild(table);
    card.appendChild(wrap);
    host.appendChild(card);
  }

  // ------------------------------------------------------------------------
  // Module 4: Wallpapers, Categories & Collections Management
  // ------------------------------------------------------------------------
  async function _renderCatalog(host, _actor, perms, isStale) {
    const canEditWp = perms.has('wallpapers:edit');
    const canDelWp = perms.has('wallpapers:delete');
    const canCat = perms.has('categories:manage');
    const canColl = perms.has('collections:manage');

    const [wpRes, cats, colls] = await Promise.all([
      (canEditWp || canDelWp) ? AnimeWallAPI.wallpapers.list({ page_size: 12, sort: 'latest' }) : Promise.resolve({ data: [] }),
      canCat ? AnimeWallAPI.categories.list() : Promise.resolve([]),
      canColl ? AnimeWallAPI.collections.list() : Promise.resolve([]),
    ]);
    if (isStale()) return;
    host.textContent = '';

    if (canEditWp || canDelWp) {
      const wpCard = _el('div', 'dashboard-card');
      wpCard.appendChild(_el('div', 'dashboard-card-header')).appendChild(_el('h2', 'dashboard-card-title', 'Published Wallpapers'));
      const list = Array.isArray(wpRes.data) ? wpRes.data : [];
      const wrap = _el('div', 'dashboard-table-wrap');
      const table = _el('table', 'dashboard-table');
      const thead = _el('thead');
      const hr = _el('tr');
      ['Wallpaper', 'Category', 'Featured', 'Actions'].forEach(function (c) { hr.appendChild(_el('th', '', c)); });
      thead.appendChild(hr);
      table.appendChild(thead);
      const tbody = _el('tbody');

      list.forEach(function (wp) {
        const tr = _el('tr');
        tr.appendChild(_el('td', '', `${wp.title} (${wp.public_id})`));
        tr.appendChild(_el('td', '', wp.category_name || wp.category_slug || '—'));
        tr.appendChild(_el('td', '', wp.is_featured ? 'Featured' : 'Standard'));
        const actTd = _el('td');
        const cell = _el('div', 'dashboard-actions-cell');
        if (canEditWp) {
          const featBtn = _el('button', 'dashboard-mini-btn', wp.is_featured ? 'Unfeature' : 'Feature');
          featBtn.type = 'button';
          featBtn.addEventListener('click', async function () {
            try {
              await AnimeWallAPI.admin.patchWallpaper(wp.public_id, { is_featured: !wp.is_featured });
              _toast(`Updated featured flag on ${wp.public_id}.`, 'success');
              open('catalog');
            } catch (err) {
              _toast(_formatApiError(err, 'Wallpaper update failed.'), 'error');
            }
          });
          cell.appendChild(featBtn);
        }
        if (canDelWp) {
          const delBtn = _el('button', 'dashboard-mini-btn', 'Soft Delete');
          delBtn.type = 'button';
          delBtn.addEventListener('click', async function () {
            try {
              await AnimeWallAPI.admin.deleteWallpaper(wp.public_id);
              _toast(`Soft-deleted ${wp.public_id}.`, 'info');
              open('catalog');
            } catch (err) {
              _toast(_formatApiError(err, 'Delete failed.'), 'error');
            }
          });
          cell.appendChild(delBtn);
        }
        actTd.appendChild(cell);
        tr.appendChild(actTd);
        tbody.appendChild(tr);
      });

      table.appendChild(tbody);
      wrap.appendChild(table);
      wpCard.appendChild(wrap);
      host.appendChild(wpCard);
    }

    if (canCat) {
      const catCard = _el('div', 'dashboard-card');
      catCard.appendChild(_el('div', 'dashboard-card-header')).appendChild(_el('h2', 'dashboard-card-title', 'Categories Management'));
      const formRow = _el('div', 'dashboard-toolbar');
      const slugIn = _el('input', 'dashboard-input'); slugIn.placeholder = 'slug (e.g. twilight)';
      const nameIn = _el('input', 'dashboard-input'); nameIn.placeholder = 'Name';
      const kanjiIn = _el('input', 'dashboard-input'); kanjiIn.placeholder = 'Kanji (optional)';
      const addBtn = _el('button', 'dashboard-mini-btn is-primary', 'Create Category');
      addBtn.type = 'button';
      addBtn.addEventListener('click', async function () {
        if (!slugIn.value.trim() || !nameIn.value.trim()) return;
        try {
          await AnimeWallAPI.admin.createCategory({
            slug: slugIn.value.trim(),
            name: nameIn.value.trim(),
            kanji: kanjiIn.value.trim() || null,
          });
          _toast('Category created.', 'success');
          open('catalog');
        } catch (err) {
          _toast(_formatApiError(err, 'Could not create category.'), 'error');
        }
      });
      [slugIn, nameIn, kanjiIn, addBtn].forEach(function (n) { formRow.appendChild(n); });
      catCard.appendChild(formRow);

      const catChips = _el('div', 'dashboard-actions-cell');
      (Array.isArray(cats) ? cats : []).forEach(function (cat) {
        catChips.appendChild(_el('span', 'dashboard-badge', `${cat.name} (${cat.slug})`));
      });
      catCard.appendChild(catChips);
      host.appendChild(catCard);
    }

    if (canColl) {
      const collCard = _el('div', 'dashboard-card');
      collCard.appendChild(_el('div', 'dashboard-card-header')).appendChild(_el('h2', 'dashboard-card-title', 'Collections Management'));
      const formRow = _el('div', 'dashboard-toolbar');
      const slugIn = _el('input', 'dashboard-input'); slugIn.placeholder = 'slug (e.g. autumn-mist)';
      const titleIn = _el('input', 'dashboard-input'); titleIn.placeholder = 'Collection title';
      const addBtn = _el('button', 'dashboard-mini-btn is-primary', 'Create Collection');
      addBtn.type = 'button';
      addBtn.addEventListener('click', async function () {
        if (!slugIn.value.trim() || !titleIn.value.trim()) return;
        try {
          await AnimeWallAPI.admin.createCollection({
            slug: slugIn.value.trim(),
            title: titleIn.value.trim(),
          });
          _toast('Collection created.', 'success');
          open('catalog');
        } catch (err) {
          _toast(_formatApiError(err, 'Could not create collection.'), 'error');
        }
      });
      [slugIn, titleIn, addBtn].forEach(function (n) { formRow.appendChild(n); });
      collCard.appendChild(formRow);

      const chips = _el('div', 'dashboard-actions-cell');
      (Array.isArray(colls) ? colls : []).forEach(function (coll) {
        chips.appendChild(_el('span', 'dashboard-badge', `${coll.title} (${coll.slug})`));
      });
      collCard.appendChild(chips);
      host.appendChild(collCard);
    }
  }

  // ------------------------------------------------------------------------
  // Module 5: Persistent Security & RBAC Audit Logs
  // ------------------------------------------------------------------------
  async function _renderAuditLogs(host, _actor, _perms, isStale) {
    const res = await AnimeWallAPI.admin.listAuditLogs({
      action: _state.auditActionFilter || undefined,
      page: _state.auditPage,
      page_size: 25,
    });
    if (isStale()) return;
    host.textContent = '';

    const card = _el('div', 'dashboard-card');
    const hdr = _el('div', 'dashboard-card-header');
    hdr.appendChild(_el('h2', 'dashboard-card-title', 'Security & RBAC Audit Logs'));
    hdr.appendChild(_el('span', 'dashboard-badge', `Total: ${res.total || 0}`));
    card.appendChild(hdr);

    const toolbar = _el('div', 'dashboard-toolbar');
    const filterSel = _el('select', 'dashboard-input');
    [
      ['', 'All Actions'],
      ['rbac.access_denied', 'rbac.access_denied'],
      ['rbac.permissions_updated', 'rbac.permissions_updated'],
      ['user.role_changed', 'user.role_changed'],
      ['user.deactivated', 'user.deactivated'],
      ['mfa.enrolled', 'mfa.enrolled'],
      ['mfa.reset', 'mfa.reset'],
    ].forEach(function (pair) {
      const opt = _el('option', '', pair[1]);
      opt.value = pair[0];
      if (pair[0] === _state.auditActionFilter) opt.selected = true;
      filterSel.appendChild(opt);
    });
    filterSel.addEventListener('change', function () {
      _state.auditActionFilter = filterSel.value;
      _state.auditPage = 1;
      open('audit-logs');
    });
    toolbar.appendChild(filterSel);
    card.appendChild(toolbar);

    const wrap = _el('div', 'dashboard-table-wrap');
    const table = _el('table', 'dashboard-table');
    const thead = _el('thead');
    const hr = _el('tr');
    ['Time', 'Action', 'Actor Role', 'Reason', 'State Change'].forEach(function (c) { hr.appendChild(_el('th', '', c)); });
    thead.appendChild(hr);
    table.appendChild(thead);

    const tbody = _el('tbody');
    const items = Array.isArray(res.items) ? res.items : [];
    if (items.length === 0) {
      const tr = _el('tr');
      const td = _el('td', '', 'No audit records matched.');
      td.colSpan = 5;
      tr.appendChild(td);
      tbody.appendChild(tr);
    } else {
      items.forEach(function (log) {
        const tr = _el('tr');
        tr.appendChild(_el('td', '', (log.created_at || '').slice(0, 19).replace('T', ' ')));
        tr.appendChild(_el('td')).appendChild(_el('span', 'dashboard-badge' + (log.action === 'rbac.access_denied' ? ' is-accent' : ''), log.action));
        tr.appendChild(_el('td', '', log.actor_role || '—'));
        tr.appendChild(_el('td', '', log.reason || '—'));
        tr.appendChild(_el('td', '', `${JSON.stringify(log.before_state || {})} -> ${JSON.stringify(log.after_state || {})}`));
        tbody.appendChild(tr);
      });
    }

    table.appendChild(tbody);
    wrap.appendChild(table);
    card.appendChild(wrap);
    host.appendChild(card);
  }

  // ------------------------------------------------------------------------
  // Module 6: User Profile, Favorites, Submissions & Security Settings
  // ------------------------------------------------------------------------
  async function _renderAccount(host, user, _perms, isStale) {
    const [favRes, subRes] = await Promise.all([
      AnimeWallAPI.favorites.list().catch(function () { return { total: 0, data: [] }; }),
      AnimeWallAPI.submissions.mySubmissions().catch(function () { return { total: 0, data: [] }; }),
    ]);
    if (isStale()) return;
    host.textContent = '';

    const favCount = (favRes && typeof favRes.total === 'number')
      ? favRes.total
      : (favRes && Array.isArray(favRes.data) ? favRes.data.length : 0);
    const subItems = (subRes && Array.isArray(subRes.data)) ? subRes.data : [];

    const grid = _el('div', 'dashboard-metrics-grid');
    [
      ['Account Role', user.role],
      ['MFA Protection', user.mfa_enabled ? 'Enabled' : 'Not Enrolled'],
      ['Saved Favorites', favCount],
      ['My Submissions', subItems.length],
    ].forEach(function (pair) {
      const card = _el('div', 'dashboard-stat-card');
      card.appendChild(_el('span', 'dashboard-stat-label', pair[0]));
      card.appendChild(_el('span', 'dashboard-stat-value', pair[1]));
      grid.appendChild(card);
    });
    host.appendChild(grid);

    const profileCard = _el('div', 'dashboard-card');
    const hdr = _el('div', 'dashboard-card-header');
    hdr.appendChild(_el('h2', 'dashboard-card-title', 'Account & Security Settings'));
    hdr.appendChild(_el('span', 'dashboard-badge is-accent', user.username));
    profileCard.appendChild(hdr);

    const info = _el('p', 'mfa-description', `Signed in as ${user.username} (${user.email}). Use your favorites library for cloud-synced wallpapers and downloads.`);
    profileCard.appendChild(info);

    const btnRow = _el('div', 'dashboard-actions-cell');
    btnRow.style.marginTop = '1rem';
    const favLink = _el('a', 'btn-primary', 'View Favorites & Downloads');
    favLink.href = '#favorites';
    const expLink = _el('a', 'btn-secondary', 'Explore Gallery');
    expLink.href = '#explore';
    btnRow.appendChild(favLink);
    btnRow.appendChild(expLink);

    if (user.mfa_enabled || (typeof AnimeWallAuth.isStaffUser === 'function' && AnimeWallAuth.isStaffUser(user))) {
      const mfaBtn = _el('button', 'btn-secondary', 'Manage Security & MFA');
      mfaBtn.type = 'button';
      mfaBtn.addEventListener('click', function () {
        if (window.AnimeApp && typeof window.AnimeApp.openSecurityModal === 'function') {
          window.AnimeApp.openSecurityModal();
        }
      });
      btnRow.appendChild(mfaBtn);
    }

    profileCard.appendChild(btnRow);
    host.appendChild(profileCard);
  }

  function setupListeners() {
    const refreshBtn = _dom('dashboard-refresh-btn');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', function () {
        open(_state.activeModule, { force: true });
      });
    }
    const closeBtn = _dom('rbac-perm-close-btn');
    const cancelBtn = _dom('rbac-perm-cancel-btn');
    const saveBtn = _dom('rbac-perm-save-btn');
    const modal = _dom('rbac-perm-modal');
    if (closeBtn) closeBtn.addEventListener('click', _closePermissionModal);
    if (cancelBtn) cancelBtn.addEventListener('click', _closePermissionModal);
    if (saveBtn) saveBtn.addEventListener('click', _savePermissionEditor);
    if (modal) {
      modal.addEventListener('click', function (e) {
        if (e.target === modal) _closePermissionModal();
      });
    }
  }

  return {
    open: open,
    wipe: wipe,
    normalizeRequestedModule: normalizeRequestedModule,
    setupListeners: setupListeners,
  };
})();
