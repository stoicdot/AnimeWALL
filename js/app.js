/**
 * AnimeWall — Core Frontend Application Logic
 * Japanese Minimalist & Editorial Wallpaper Platform
 */

(function () {
  'use strict';

  // Showcase Configuration Flag: set false to hide all demo previews once live catalog is populated
  const SHOW_DEMO_SHOWCASE = (typeof window !== 'undefined' && window.ANIMEWALL_SHOW_DEMO_SHOWCASE !== undefined)
    ? Boolean(window.ANIMEWALL_SHOW_DEMO_SHOWCASE)
    : true;

  // State Management
  const AppState = {
    currentView: 'home',
    currentWallpaperId: null,
    searchQuery: '',
    selectedCategory: 'all',
    selectedCategoryLabel: '',
    selectedAnime: 'All Anime',
    selectedResolution: 'All Resolutions',
    selectedOrientation: 'All',
    selectedSort: 'popular',
    // Phase 5 Dual-Mode Favorites State (Guest localStorage vs Logged-in /api/favorites)
    guestFavorites: new Set(),
    serverFavorites: new Set(),
    favoritesLoadedFromServer: false,
    favoritesLoading: false,
    favoritesError: null,
    favoritesRequestSeq: 0,
    favoritesSyncPromise: null,
    favoriteMutationInFlight: new Set(),
    sessionValidationPromise: null,
    lastSyncedUserId: null,
    batchDownloading: false,
    // Command Palette Live Search State
    commandSearchTimer: null,
    commandRequestSeq: 0,
    commandLastQuery: null,
    commandItems: [],
    commandSelectedIndex: -1,
    theme: 'light',
    activeModalIndex: -1,
    // Phase 2 Live API Cache & Request Deduplication
    liveWallpapersMap: new Map(),
    liveCategories: null,
    categoriesPromise: null,
    categoriesError: null,
    liveCollections: null,
    collectionsPromise: null,
    liveTotalWallpapers: null,
    homeSectionPromises: {
      featured: null,
      trending: null,
      latest: null
    },
    homeSectionLoaded: {
      featured: false,
      trending: false,
      latest: false,
      categories: false,
      collections: false
    },
    heroWallpaperSet: false,
    heroFromFeatured: false,
    // Phase 3 Explore Live API State
    explorePage: 1,
    explorePageSize: 12,
    exploreHasNext: false,
    exploreTotal: 0,
    exploreLiveItems: [],
    exploreCollectionSlug: '',
    exploreLoading: false,
    exploreLoadingMore: false,
    exploreViewLoaded: false,
    exploreLastQueryKey: '',
    exploreRequestSeq: 0,
    exploreSearchTimer: null,
    lastExecutedSearch: '',
    liveFilterOptions: null,
    filterOptionsPromise: null,
    filterOptionsLoaded: false,
    // Phase 4 Collection Detail & Modal Async State
    currentCollectionSlug: '',
    collectionDetailSeq: 0,
    modalRequestSeq: 0,
    relatedRequestSeq: 0,
    lastTrackedViewKey: '',
    modalWallpaperObj: null,
    lastHashHandled: ''
  };

  // DOM Elements Cache
  const DOM = {
    // Header & Nav
    navLinks: document.querySelectorAll('.nav-link, .mobile-nav-link'),
    mobileDrawer: document.getElementById('mobile-drawer'),
    mobileToggleBtn: document.getElementById('mobile-toggle-btn'),
    navFavCount: document.getElementById('nav-fav-count'),
    themeToggleBtn: document.getElementById('theme-toggle-btn'),
    themeSunIcon: document.getElementById('theme-sun-icon'),
    themeMoonIcon: document.getElementById('theme-moon-icon'),
    searchOpenBtn: document.getElementById('search-open-btn'),
    userProfileBtn: document.getElementById('user-profile-btn'),

    // Auth Modal
    authModal: document.getElementById('auth-modal'),
    authModalTitle: document.getElementById('auth-modal-title'),
    authModalCloseBtn: document.getElementById('auth-modal-close-btn'),
    authTabs: document.getElementById('auth-tabs'),
    authTabLogin: document.getElementById('auth-tab-login'),
    authTabRegister: document.getElementById('auth-tab-register'),
    authLoginForm: document.getElementById('auth-login-form'),
    authRegisterForm: document.getElementById('auth-register-form'),
    authMfaVerifyForm: document.getElementById('auth-mfa-verify-form'),
    authMfaEnrollForm: document.getElementById('auth-mfa-enroll-form'),
    authMfaRecoveryView: document.getElementById('auth-mfa-recovery-view'),
    authMfaStepupForm: document.getElementById('auth-mfa-stepup-form'),
    authMfaSecurityPanel: document.getElementById('auth-mfa-security-panel'),
    loginEmail: document.getElementById('login-email'),
    loginPassword: document.getElementById('login-password'),
    loginEmailError: document.getElementById('login-email-error'),
    loginPasswordError: document.getElementById('login-password-error'),
    loginErrorBanner: document.getElementById('login-error-banner'),
    loginSubmitBtn: document.getElementById('login-submit-btn'),
    registerUsername: document.getElementById('register-username'),
    registerEmail: document.getElementById('register-email'),
    registerPassword: document.getElementById('register-password'),
    registerUsernameError: document.getElementById('register-username-error'),
    registerEmailError: document.getElementById('register-email-error'),
    registerPasswordError: document.getElementById('register-password-error'),
    registerErrorBanner: document.getElementById('register-error-banner'),
    registerSubmitBtn: document.getElementById('register-submit-btn'),
    authSwitchToRegister: document.getElementById('auth-switch-to-register'),
    authSwitchToLogin: document.getElementById('auth-switch-to-login'),

    // MFA Elements
    mfaVerifyRolePill: document.getElementById('mfa-verify-role-pill'),
    mfaVerifyDescription: document.getElementById('mfa-verify-description'),
    mfaVerifyOtpGroup: document.getElementById('mfa-verify-otp-group'),
    mfaVerifyOtpInput: document.getElementById('mfa-verify-otp-input'),
    mfaVerifyCodeError: document.getElementById('mfa-verify-code-error'),
    mfaVerifyRecoveryGroup: document.getElementById('mfa-verify-recovery-group'),
    mfaVerifyRecoveryInput: document.getElementById('mfa-verify-recovery-input'),
    mfaVerifyRecoveryError: document.getElementById('mfa-verify-recovery-error'),
    mfaVerifyErrorBanner: document.getElementById('mfa-verify-error-banner'),
    mfaVerifySubmitBtn: document.getElementById('mfa-verify-submit-btn'),
    mfaToggleRecoveryBtn: document.getElementById('mfa-toggle-recovery-btn'),
    mfaVerifyBackBtn: document.getElementById('mfa-verify-back-btn'),

    mfaEnrollRolePill: document.getElementById('mfa-enroll-role-pill'),
    mfaQrContainer: document.getElementById('mfa-qr-container'),
    mfaManualSecret: document.getElementById('mfa-manual-secret'),
    mfaCopySecretBtn: document.getElementById('mfa-copy-secret-btn'),
    mfaCopyUriBtn: document.getElementById('mfa-copy-uri-btn'),
    mfaEnrollOtpInput: document.getElementById('mfa-enroll-otp-input'),
    mfaEnrollOtpError: document.getElementById('mfa-enroll-otp-error'),
    mfaEnrollErrorBanner: document.getElementById('mfa-enroll-error-banner'),
    mfaEnrollSubmitBtn: document.getElementById('mfa-enroll-submit-btn'),
    mfaEnrollBackBtn: document.getElementById('mfa-enroll-back-btn'),

    mfaRecoveryCodesGrid: document.getElementById('mfa-recovery-codes-grid'),
    mfaCopyRecoveryBtn: document.getElementById('mfa-copy-recovery-btn'),
    mfaDownloadRecoveryBtn: document.getElementById('mfa-download-recovery-btn'),
    mfaRecoveryAckCheckbox: document.getElementById('mfa-recovery-ack-checkbox'),
    mfaRecoveryDoneBtn: document.getElementById('mfa-recovery-done-btn'),

    mfaStepupDescription: document.getElementById('mfa-stepup-description'),
    mfaStepupOtpGroup: document.getElementById('mfa-stepup-otp-group'),
    mfaStepupOtpInput: document.getElementById('mfa-stepup-otp-input'),
    mfaStepupOtpError: document.getElementById('mfa-stepup-otp-error'),
    mfaStepupRecoveryGroup: document.getElementById('mfa-stepup-recovery-group'),
    mfaStepupRecoveryInput: document.getElementById('mfa-stepup-recovery-input'),
    mfaStepupRecoveryError: document.getElementById('mfa-stepup-recovery-error'),
    mfaStepupErrorBanner: document.getElementById('mfa-stepup-error-banner'),
    mfaStepupSubmitBtn: document.getElementById('mfa-stepup-submit-btn'),
    mfaStepupToggleBtn: document.getElementById('mfa-stepup-toggle-btn'),
    mfaStepupCancelBtn: document.getElementById('mfa-stepup-cancel-btn'),

    mfaSecurityBadge: document.getElementById('mfa-security-badge'),
    mfaSecurityErrorBanner: document.getElementById('mfa-security-error-banner'),
    mfaRegenerateCodesBtn: document.getElementById('mfa-regenerate-codes-btn'),
    mfaSecurityCloseBtn: document.getElementById('mfa-security-close-btn'),

    // User Dropdown
    userDropdown: document.getElementById('user-dropdown'),
    userDropdownAvatar: document.getElementById('user-dropdown-avatar'),
    userDropdownName: document.getElementById('user-dropdown-name'),
    userDropdownEmail: document.getElementById('user-dropdown-email'),
    userDropdownRoleBadge: document.getElementById('user-dropdown-role-badge'),
    userDropdownWorkspaceNav: document.getElementById('user-dropdown-workspace-nav'),
    userDropdownDashboard: document.getElementById('user-dropdown-dashboard'),
    userDropdownDashboardLabel: document.getElementById('user-dropdown-dashboard-label'),
    userDropdownFavorites: document.getElementById('user-dropdown-favorites'),
    userDropdownSecurity: document.getElementById('user-dropdown-security'),
    userDropdownLogout: document.getElementById('user-dropdown-logout'),

    // Views
    views: {
      home: document.getElementById('home-view'),
      explore: document.getElementById('explore-view'),
      categories: document.getElementById('categories-view'),
      collections: document.getElementById('collections-view'),
      'collection-detail': document.getElementById('collection-detail-view'),
      favorites: document.getElementById('favorites-view'),
      about: document.getElementById('about-view'),
      dashboard: document.getElementById('dashboard-view')
    },

    // Homepage Containers
    homeHeroImg: document.getElementById('home-hero-img'),
    homeHeroPlaceholder: document.getElementById('home-hero-placeholder'),
    homeHeroAttribution: document.getElementById('home-hero-attribution'),
    statWallpapersCount: document.getElementById('stat-wallpapers-count'),
    statCategoriesCount: document.getElementById('stat-categories-count'),
    homeFeaturedGallery: document.getElementById('home-featured-gallery'),
    homeCategoriesGrid: document.getElementById('home-categories-grid'),
    homeTrendingGrid: document.getElementById('home-trending-grid'),
    homeCollectionsGrid: document.getElementById('home-collections-grid'),
    homeLatestGallery: document.getElementById('home-latest-gallery'),

    // Explore Page Elements
    exploreSearchInput: document.getElementById('explore-search-input'),
    exploreSearchClear: document.getElementById('explore-search-clear'),
    exploreCategoryPills: document.getElementById('explore-category-pills'),
    filterAnimeSelect: document.getElementById('filter-anime-select'),
    filterResolutionSelect: document.getElementById('filter-resolution-select'),
    filterOrientationSelect: document.getElementById('filter-orientation-select'),
    filterSortSelect: document.getElementById('filter-sort-select'),
    activeFiltersBar: document.getElementById('active-filters-bar'),
    activeTagsList: document.getElementById('active-tags-list'),
    activeResultsCounter: document.getElementById('active-results-counter'),
    clearAllFiltersBtn: document.getElementById('clear-all-filters-btn'),
    exploreMasonryGallery: document.getElementById('explore-masonry-gallery'),
    exploreEmptyState: document.getElementById('explore-empty-state'),
    explorePaginationWrap: document.getElementById('explore-pagination-wrap'),
    exploreLoadMoreBtn: document.getElementById('explore-load-more-btn'),

    // Full Categories & Collections
    fullCategoriesGrid: document.getElementById('full-categories-grid'),
    fullCollectionsGrid: document.getElementById('full-collections-grid'),

    // Collection Detail View
    collectionBackBtn: document.getElementById('collection-back-btn'),
    collectionDetailBreadcrumb: document.getElementById('collection-detail-breadcrumb'),
    collectionDetailHero: document.getElementById('collection-detail-hero'),
    collectionDetailCoverImg: document.getElementById('collection-detail-cover-img'),
    collectionDetailCoverFallback: document.getElementById('collection-detail-cover-fallback'),
    collectionDetailKanjiStamp: document.getElementById('collection-detail-kanji-stamp'),
    collectionDetailDemoBadge: document.getElementById('collection-detail-demo-badge'),
    collectionDetailKanjiLabel: document.getElementById('collection-detail-kanji-label'),
    collectionDetailCount: document.getElementById('collection-detail-count'),
    collectionDetailTitle: document.getElementById('collection-detail-title'),
    collectionDetailSubtitle: document.getElementById('collection-detail-subtitle'),
    collectionDetailDesc: document.getElementById('collection-detail-desc'),
    collectionDetailNoteBox: document.getElementById('collection-detail-note-box'),
    collectionDetailNote: document.getElementById('collection-detail-note'),
    collectionDetailDemoNotice: document.getElementById('collection-detail-demo-notice'),
    collectionDetailState: document.getElementById('collection-detail-state'),
    collectionDetailGallery: document.getElementById('collection-detail-gallery'),

    // Favorites Page
    favoritesMasonryGallery: document.getElementById('favorites-masonry-gallery'),
    favoritesEmptyState: document.getElementById('favorites-empty-state'),
    favoritesStatePanel: document.getElementById('favorites-state-panel'),
    favSyncBanner: document.getElementById('fav-sync-banner'),
    favSyncBannerDesc: document.getElementById('fav-sync-banner-desc'),
    favLoginSyncBtn: document.getElementById('fav-login-sync-btn'),
    favStatusSubtitle: document.getElementById('fav-status-subtitle'),
    favDownloadAllBtn: document.getElementById('fav-download-all-btn'),
    favClearAllBtn: document.getElementById('fav-clear-all-btn'),
    navFavBtn: document.getElementById('nav-fav-btn'),

    // Wallpaper Details Modal
    modal: document.getElementById('wallpaper-detail-modal'),
    modalCloseBtn: document.getElementById('modal-close-btn'),
    modalStatePanel: document.getElementById('modal-state-panel'),
    modalDetailGrid: document.getElementById('modal-detail-grid'),
    modalRelatedSection: document.querySelector('#wallpaper-detail-modal .modal-related-section'),
    modalBreadcrumbCategory: document.getElementById('modal-breadcrumb-category'),
    modalBreadcrumbTitle: document.getElementById('modal-breadcrumb-title'),
    modalPreviewImg: document.getElementById('modal-preview-img'),
    modalZoomBtn: document.getElementById('modal-zoom-btn'),
    modalCategoryBadge: document.getElementById('modal-category-badge'),
    modalKanjiStamp: document.getElementById('modal-kanji-stamp'),
    modalWallpaperTitle: document.getElementById('modal-wallpaper-title'),
    modalAnimeTitle: document.getElementById('modal-anime-title'),
    modalDescText: document.getElementById('modal-desc-text'),
    modalSpecRes: document.getElementById('modal-spec-res'),
    modalSpecRatio: document.getElementById('modal-spec-ratio'),
    modalSpecArtist: document.getElementById('modal-spec-artist'),
    modalSpecFormat: document.getElementById('modal-spec-format'),
    modalLicenseBox: document.getElementById('modal-license-box'),
    modalLicenseValue: document.getElementById('modal-license-value'),
    modalAttributionText: document.getElementById('modal-attribution-text'),
    modalLicenseLink: document.getElementById('modal-license-link'),
    modalPaletteSwatches: document.getElementById('modal-palette-swatches'),
    modalDownloadResSelect: document.getElementById('modal-download-res-select'),
    modalDownloadBtn: document.getElementById('modal-download-btn'),
    modalFavToggleBtn: document.getElementById('modal-fav-toggle-btn'),
    modalFavText: document.getElementById('modal-fav-text'),
    modalShareBtn: document.getElementById('modal-share-btn'),
    modalRelatedGrid: document.getElementById('modal-related-grid'),

    // Command Palette Modal
    commandPaletteModal: document.getElementById('command-palette-modal'),
    commandPaletteInput: document.getElementById('command-palette-input'),
    commandResultsList: document.getElementById('command-results-list'),

    // Toast Container
    toastContainer: document.getElementById('toast-container')
  };

  // ========================================================================
  // Initialization & Storage Sync
  // ========================================================================
  function isUserLoggedIn() {
    return typeof AnimeWallAuth !== 'undefined' && AnimeWallAuth.isLoggedIn();
  }

  function isDemoWallpaperId(id) {
    if (!id || typeof WALLPAPERS_DATA === 'undefined' || !Array.isArray(WALLPAPERS_DATA)) {
      return false;
    }
    return WALLPAPERS_DATA.some((w) => w.id === id) && !AppState.liveWallpapersMap.has(id);
  }

  function getActiveFavoritesSet() {
    return isUserLoggedIn() ? AppState.serverFavorites : AppState.guestFavorites;
  }

  function isWallpaperFavorited(id) {
    if (!id || isDemoWallpaperId(id)) return false;
    return getActiveFavoritesSet().has(id);
  }

  function initApp() {
    loadStoredPreferences();
    setupDropdownFilters();
    renderCategoryPills();
    setupEventListeners();
    setupAuthEventListeners();

    if (typeof AnimeWallAPI !== 'undefined' && typeof AnimeWallAPI.getConfigError === 'function' && AnimeWallAPI.getConfigError()) {
      showToast(AnimeWallAPI.getConfigError(), 'error');
    }

    if (typeof AnimeWallAuth !== 'undefined' && typeof AnimeWallAuth.hasSessionHint === 'function' && AnimeWallAuth.hasSessionHint()) {
      updateNavAuthState();
      AppState.sessionValidationPromise = AnimeWallAuth.validateSession()
        .then(function (valid) {
          updateNavAuthState();
          if (valid && isUserLoggedIn()) {
            return syncFavoritesOnAuth({ migrateGuest: true, silent: true });
          }
          if (typeof AnimeWallAuth.isValidationUnavailable === 'function' &&
            AnimeWallAuth.isValidationUnavailable() &&
            isUserLoggedIn()) {
            // Preserve local authenticated session when backend is temporarily unreachable;
            // keep guest localStorage untouched and defer /api/favorites until Retry or recovery.
            AppState.favoritesError = (typeof AnimeWallAuth.getValidationError === 'function' && AnimeWallAuth.getValidationError()) ||
              new Error('Session validation unavailable. Server may be temporarily offline.');
            updateNavFavoritesBadge();
            syncAllFavoriteButtons();
            return null;
          }
          AppState.serverFavorites.clear();
          AppState.favoritesLoadedFromServer = false;
          AppState.lastSyncedUserId = null;
          updateNavFavoritesBadge();
          syncAllFavoriteButtons();
          return null;
        })
        .catch(function () {
          updateNavAuthState();
          return null;
        })
        .finally(function () {
          AppState.sessionValidationPromise = null;
        });
    } else {
      updateNavAuthState();
      updateNavFavoritesBadge();
    }

    handleRoute();
  }

  function loadStoredPreferences() {
    // Guest Favorites only (never stores Demo Preview IDs or authenticated server favorites)
    try {
      const savedFavs = localStorage.getItem('animewall_favorites');
      if (savedFavs) {
        const parsed = JSON.parse(savedFavs);
        const demoIds = new Set(
          typeof WALLPAPERS_DATA !== 'undefined' && Array.isArray(WALLPAPERS_DATA)
            ? WALLPAPERS_DATA.map((w) => w.id)
            : []
        );
        AppState.guestFavorites = new Set(
          (Array.isArray(parsed) ? parsed : []).filter((id) => typeof id === 'string' && id.trim() && !demoIds.has(id))
        );
      }
    } catch (e) {
      console.warn('LocalStorage not accessible', e);
    }
    updateNavFavoritesBadge();

    // Theme
    try {
      const savedTheme = localStorage.getItem('animewall_theme') || 'light';
      setTheme(savedTheme);
    } catch (e) {
      setTheme('light');
    }
  }

  function saveStoredPreferences() {
    // Persist strictly guest favorites to localStorage
    try {
      localStorage.setItem('animewall_favorites', JSON.stringify([...AppState.guestFavorites]));
    } catch (e) {}
  }

  // ========================================================================
  // Theme Toggle (Light & Sumi Ink Dark)
  // ========================================================================
  function setTheme(theme) {
    AppState.theme = theme;
    document.documentElement.setAttribute('data-theme', theme);
    try {
      localStorage.setItem('animewall_theme', theme);
    } catch (e) {}

    if (theme === 'dark') {
      DOM.themeSunIcon.style.display = 'none';
      DOM.themeMoonIcon.style.display = 'block';
      DOM.themeToggleBtn.setAttribute('title', 'Switch to Washi Light Theme');
    } else {
      DOM.themeSunIcon.style.display = 'block';
      DOM.themeMoonIcon.style.display = 'none';
      DOM.themeToggleBtn.setAttribute('title', 'Switch to Sumi Night Theme');
    }
  }

  function toggleTheme() {
    const nextTheme = AppState.theme === 'light' ? 'dark' : 'light';
    setTheme(nextTheme);
    showToast(nextTheme === 'dark' ? 'Sumi Night Theme enabled' : 'Washi Light Theme enabled', 'info');
  }

  // ========================================================================
  // Routing Engine (SPA Hash Router + Explore Query Sync)
  // ========================================================================
  const ALLOWED_SORT_MODES = ['popular', 'latest', 'trending', 'likes', 'downloads'];
  const ALLOWED_ORIENTATIONS = ['landscape', 'portrait', 'ultrawide'];

  function sanitizeSlug(val) {
    if (typeof val !== 'string') return '';
    const trimmed = val.trim();
    return /^[a-zA-Z0-9_-]{1,100}$/.test(trimmed) ? trimmed : '';
  }

  function applyExploreParamsToState(queryString) {
    const params = new URLSearchParams(queryString || '');

    const rawCat = params.get('category');
    const safeCat = rawCat ? sanitizeSlug(rawCat) : 'all';
    AppState.selectedCategory = safeCat || 'all';
    AppState.selectedCategoryLabel = AppState.selectedCategory === 'all' ? '' : resolveCategoryDisplayName(AppState.selectedCategory);

    const rawSearch = (params.get('search') || params.get('q') || '').trim().slice(0, 120);
    AppState.searchQuery = rawSearch;
    AppState.lastExecutedSearch = rawSearch;

    const rawAnime = (params.get('anime') || '').trim().slice(0, 120);
    AppState.selectedAnime = (!rawAnime || rawAnime.toLowerCase() === 'all' || rawAnime === 'All Anime') ? 'All Anime' : rawAnime;

    const rawRes = (params.get('resolution') || '').trim().slice(0, 80);
    AppState.selectedResolution = (!rawRes || rawRes.toLowerCase() === 'all' || rawRes === 'All Resolutions') ? 'All Resolutions' : rawRes;

    const rawOrient = (params.get('orientation') || '').trim().toLowerCase();
    AppState.selectedOrientation = ALLOWED_ORIENTATIONS.includes(rawOrient) ? rawOrient : 'All';

    const rawSort = (params.get('sort') || '').trim().toLowerCase();
    AppState.selectedSort = ALLOWED_SORT_MODES.includes(rawSort) ? rawSort : 'popular';

    const rawColl = sanitizeSlug(params.get('collection') || '');
    AppState.exploreCollectionSlug = rawColl || '';

    syncExploreControlsFromState();
  }

  function syncExploreControlsFromState() {
    if (DOM.exploreSearchInput) {
      DOM.exploreSearchInput.value = AppState.searchQuery;
    }
    if (DOM.exploreSearchClear) {
      DOM.exploreSearchClear.style.display = AppState.searchQuery ? 'flex' : 'none';
    }
    if (DOM.filterAnimeSelect) {
      ensureSelectOption(DOM.filterAnimeSelect, AppState.selectedAnime);
      DOM.filterAnimeSelect.value = AppState.selectedAnime;
    }
    if (DOM.filterResolutionSelect) {
      ensureSelectOption(DOM.filterResolutionSelect, AppState.selectedResolution);
      DOM.filterResolutionSelect.value = AppState.selectedResolution;
    }
    if (DOM.filterOrientationSelect) {
      DOM.filterOrientationSelect.value = AppState.selectedOrientation;
    }
    if (DOM.filterSortSelect) {
      DOM.filterSortSelect.value = AppState.selectedSort;
    }
  }

  function ensureSelectOption(selectEl, value) {
    if (!selectEl || !value) return;
    const exists = Array.from(selectEl.options).some((opt) => opt.value === value);
    if (!exists) {
      const opt = document.createElement('option');
      opt.value = value;
      opt.textContent = value;
      selectEl.appendChild(opt);
    }
  }

  function getExploreTargetHash() {
    const params = new URLSearchParams();
    if (AppState.selectedCategory && AppState.selectedCategory !== 'all') {
      params.set('category', AppState.selectedCategory);
    }
    if (AppState.exploreCollectionSlug) {
      params.set('collection', AppState.exploreCollectionSlug);
    }
    if (AppState.searchQuery && AppState.searchQuery.trim()) {
      params.set('search', AppState.searchQuery.trim().slice(0, 120));
    }
    if (AppState.selectedAnime && AppState.selectedAnime !== 'All Anime') {
      params.set('anime', AppState.selectedAnime);
    }
    if (AppState.selectedResolution && AppState.selectedResolution !== 'All Resolutions') {
      params.set('resolution', AppState.selectedResolution);
    }
    if (AppState.selectedOrientation && AppState.selectedOrientation !== 'All') {
      params.set('orientation', AppState.selectedOrientation);
    }
    if (AppState.selectedSort && AppState.selectedSort !== 'popular') {
      params.set('sort', AppState.selectedSort);
    }
    const qs = params.toString();
    return qs ? `#explore?${qs}` : '#explore';
  }

  function syncExploreUrlHash(options) {
    if (AppState.currentView !== 'explore') return;
    const replace = options && options.replace;
    const targetHash = getExploreTargetHash();
    if (window.location.hash !== targetHash) {
      AppState.lastHashHandled = targetHash;
      if (replace) {
        history.replaceState(null, '', targetHash);
      } else {
        history.pushState(null, '', targetHash);
      }
    }
  }

  function handleRoute() {
    const rawHash = window.location.hash || '#home';
    AppState.lastHashHandled = rawHash;
    const hash = rawHash.slice(1) || 'home';
    const [routePath, queryString = ''] = hash.split('?');

    if (routePath.startsWith('wallpaper/')) {
      const wallpaperId = routePath.replace('wallpaper/', '');
      if (!AppState.homeSectionLoaded.latest) {
        loadHomepageData();
      }
      openWallpaperModal(wallpaperId);
      return;
    }

    if (routePath.startsWith('category/')) {
      const catId = routePath.replace('category/', '');
      quickFilterCategory(catId);
      return;
    }

    if (routePath.startsWith('collection/')) {
      const collSlug = sanitizeSlug(routePath.replace('collection/', ''));
      if (!collSlug) {
        switchView('collections');
        return;
      }
      openCollectionDetail(collSlug, { fromRoute: true });
      return;
    }

    if (routePath === 'explore') {
      applyExploreParamsToState(queryString);
      switchView('explore');
      syncExploreUrlHash({ replace: true });
      return;
    }

    if (routePath === 'dashboard' || routePath.startsWith('dashboard/') || routePath.startsWith('workspace-')) {
      const requestedModule = routePath === 'dashboard'
        ? null
        : (routePath.startsWith('dashboard/') ? routePath.slice('dashboard/'.length) : routePath);
      switchView('dashboard', { dashboardModule: requestedModule });
      return;
    }

    // Standard view routing
    const validViews = ['home', 'explore', 'categories', 'collections', 'favorites', 'about'];
    const targetView = validViews.includes(routePath) ? routePath : 'home';
    switchView(targetView);
  }

  function onRouteChange() {
    const currentHash = window.location.hash || '#home';
    if (currentHash === AppState.lastHashHandled) return;
    handleRoute();
  }

  function switchView(viewName, options) {
    const skipExploreFetch = options && options.skipExploreFetch;
    AppState.currentView = viewName;

    // Toggle active view sections
    Object.keys(DOM.views).forEach((key) => {
      if (DOM.views[key]) {
        if (key === viewName) {
          DOM.views[key].classList.add('active');
        } else {
          DOM.views[key].classList.remove('active');
        }
      }
    });

    // Update active navbar indicator
    const navTarget = viewName === 'collection-detail' ? 'collections' : viewName;
    DOM.navLinks.forEach((link) => {
      const linkView = link.getAttribute('data-view');
      if (linkView === navTarget) {
        link.classList.add('active');
      } else {
        link.classList.remove('active');
      }
    });

    // Close mobile drawer if open
    DOM.mobileDrawer.classList.remove('open');

    // Close detail modal if open
    closeModal(false);

    // Lazy-ensure view data without duplicate API calls
    if (viewName === 'home') {
      loadHomepageData();
    } else if (viewName === 'explore') {
      loadCategoriesData();
      loadExploreFilterOptions();
      renderCategoryPills();
      if (!skipExploreFetch) {
        fetchExploreWallpapers({ page: 1, append: false });
      }
    } else if (viewName === 'categories') {
      loadCategoriesData();
    } else if (viewName === 'collections') {
      loadHomeCollections();
    } else if (viewName === 'favorites') {
      loadAndRenderFavoritesView();
    } else if (viewName === 'dashboard') {
      if (typeof AnimeWallDashboard !== 'undefined') {
        AnimeWallDashboard.open(options && options.dashboardModule, { force: true }).then((result) => {
          if (!result || !result.allowed) {
            AppState.lastHashHandled = '#home';
            history.replaceState(null, '', '#home');
            switchView('home');
            openAuthModal('login');
          }
        });
      }
    }

    // Scroll to top
    window.scrollTo({ top: 0, behavior: 'smooth' });
  }

  // ========================================================================
  // Safe Data Normalization & UI State Helpers (Phase 2)
  // ========================================================================
  function isSafeUrl(url) {
    if (typeof url !== 'string' || !url.trim()) return false;
    const trimmed = url.trim();
    return trimmed.startsWith('https://') || trimmed.startsWith('http://') || (trimmed.startsWith('/') && !trimmed.startsWith('//'));
  }

  function isValidHexColor(hex) {
    return typeof hex === 'string' && /^#([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$/.test(hex.trim());
  }

  function formatBytes(bytes) {
    if (typeof bytes !== 'number' || !isFinite(bytes) || bytes <= 0) return '';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  }

  function normalizeWallpaper(raw) {
    if (!raw) return null;
    const isDemo = !!raw._isDemoPreview && !raw.public_id;
    const canonicalId = raw.public_id || raw.id;
    if (!canonicalId) return null;

    const assetList = Array.isArray(raw.assets) ? raw.assets : [];
    const primaryAsset = assetList.find((a) => a && a.variant === 'original') || (assetList.length > 0 ? assetList[0] : null);
    const format = isDemo
      ? 'Visual Preview Only'
      : (raw.format || (primaryAsset && primaryAsset.content_type ? primaryAsset.content_type.split('/').pop().toUpperCase() : 'WEBP'));
    const sizeBytes = primaryAsset && typeof primaryAsset.size_bytes === 'number' ? primaryAsset.size_bytes : null;
    const fileSize = isDemo ? '' : (raw.fileSize || (sizeBytes !== null ? formatBytes(sizeBytes) : ''));

    const normalized = {
      id: canonicalId,
      public_id: raw.public_id || canonicalId,
      uuid: raw.id || null,
      title: raw.title || 'Untitled Artwork',
      anime: isDemo ? 'Demo Visual Preview' : (raw.anime_name || raw.anime || 'Original Artwork'),
      artist: isDemo ? 'Unverified Demo Asset (Placeholder)' : (raw.artist_name || raw.artist || 'Unknown Artist'),
      category: raw.category_name || raw.category || 'Uncategorized',
      categorySlug: raw.category_slug || '',
      image: raw.image_url || raw.preview_url || raw.image || '',
      thumb: raw.thumbnail_url || raw.preview_url || raw.image_url || raw.thumb || raw.image || '',
      resolution: raw.resolution_label || raw.resolution || (raw.width && raw.height ? `${raw.width}x${raw.height}` : ''),
      aspectRatio: raw.aspect_ratio || raw.aspectRatio || '',
      orientation: raw.orientation || '',
      featured: typeof raw.is_featured === 'boolean' ? raw.is_featured : !!raw.featured,
      downloads: typeof raw.download_count === 'number' ? raw.download_count : (raw.downloads || 0),
      likes: typeof raw.favorite_count === 'number' ? raw.favorite_count : (raw.likes || 0),
      views: typeof raw.view_count === 'number' ? raw.view_count : (raw.views || 0),
      tags: Array.isArray(raw.tags) ? raw.tags : [],
      colors: Array.isArray(raw.colors) ? raw.colors : [],
      description: raw.description || '',
      kanji: raw.kanji || '',
      licenseName: isDemo ? '' : (raw.license_name || raw.licenseName || ''),
      licenseUrl: isDemo ? '' : (raw.license_url || raw.licenseUrl || ''),
      attributionText: isDemo ? '' : (raw.attribution_text || raw.attributionText || ''),
      sourceUrl: isDemo ? '' : (raw.source_url || raw.sourceUrl || ''),
      format: format,
      fileSize: fileSize,
      assets: isDemo ? [] : (Array.isArray(raw.assets) ? raw.assets : []),
      rank: raw.rank || 999,
      _isLive: !isDemo && !!raw.public_id,
      _isDemoPreview: isDemo
    };

    if (normalized._isLive) {
      AppState.liveWallpapersMap.set(normalized.id, normalized);
    }
    return normalized;
  }

  function normalizeWallpapersList(list) {
    if (!Array.isArray(list)) return [];
    return list.map(normalizeWallpaper).filter(Boolean);
  }

  function getDemoWallpapers(predicate) {
    if (!SHOW_DEMO_SHOWCASE || typeof WALLPAPERS_DATA === 'undefined' || !Array.isArray(WALLPAPERS_DATA)) {
      return [];
    }
    const filtered = typeof predicate === 'function' ? WALLPAPERS_DATA.filter(predicate) : WALLPAPERS_DATA;
    return filtered.map((item) => normalizeWallpaper(Object.assign({}, item, { _isDemoPreview: true }))).filter(Boolean);
  }

  function mergeLiveAndDemoWallpapers(liveItems, demoPredicate, targetCount) {
    const live = Array.isArray(liveItems) ? liveItems.slice() : [];
    if (!SHOW_DEMO_SHOWCASE || (typeof targetCount === 'number' && live.length >= targetCount)) {
      return live;
    }

    const seenIds = new Set(live.map((w) => w.id));
    const seenTitles = new Set(live.map((w) => (w.title || '').toLowerCase().trim()));
    const demos = getDemoWallpapers(demoPredicate).filter((d) => {
      const titleKey = (d.title || '').toLowerCase().trim();
      return !seenIds.has(d.id) && !seenTitles.has(titleKey);
    });

    if (typeof targetCount === 'number') {
      return live.concat(demos.slice(0, Math.max(0, targetCount - live.length)));
    }
    return live.concat(demos);
  }

  function findWallpaperById(id) {
    if (!id) return null;
    if (AppState.liveWallpapersMap.has(id)) {
      return AppState.liveWallpapersMap.get(id);
    }
    if (SHOW_DEMO_SHOWCASE && typeof WALLPAPERS_DATA !== 'undefined' && Array.isArray(WALLPAPERS_DATA)) {
      const raw = WALLPAPERS_DATA.find((w) => w.id === id);
      if (raw) {
        return normalizeWallpaper(Object.assign({}, raw, { _isDemoPreview: true }));
      }
    }
    return null;
  }

  function createSvgElement(viewBox, paths, extraAttrs) {
    const svgNS = 'http://www.w3.org/2000/svg';
    const svg = document.createElementNS(svgNS, 'svg');
    svg.setAttribute('viewBox', viewBox);
    svg.setAttribute('fill', extraAttrs && extraAttrs.fill ? extraAttrs.fill : 'none');
    svg.setAttribute('stroke', 'currentColor');
    svg.setAttribute('stroke-width', extraAttrs && extraAttrs.strokeWidth ? extraAttrs.strokeWidth : '2');
    if (extraAttrs && extraAttrs.style) {
      svg.setAttribute('style', extraAttrs.style);
    }
    paths.forEach((spec) => {
      const node = document.createElementNS(svgNS, spec.tag);
      Object.keys(spec.attrs).forEach((k) => node.setAttribute(k, spec.attrs[k]));
      svg.appendChild(node);
    });
    return svg;
  }

  function createMediaFallbackNode(kanjiText, className) {
    const fallback = document.createElement('div');
    fallback.className = className || 'media-img-fallback';
    fallback.setAttribute('aria-hidden', 'true');
    fallback.textContent = kanjiText || '壁';
    return fallback;
  }

  function applyHeroWallpaper(wallpaper, isFeatured) {
    if (!wallpaper || !DOM.homeHeroImg || !DOM.homeHeroAttribution) return;
    if (AppState.heroFromFeatured && !isFeatured) return;

    const imgUrl = wallpaper.image || wallpaper.thumb;
    if (!isSafeUrl(imgUrl)) return;

    AppState.heroWallpaperSet = true;
    if (isFeatured) AppState.heroFromFeatured = true;

    DOM.homeHeroImg.onload = function () {
      DOM.homeHeroImg.style.display = 'block';
      if (DOM.homeHeroPlaceholder) DOM.homeHeroPlaceholder.style.display = 'none';
    };
    DOM.homeHeroImg.onerror = function () {
      DOM.homeHeroImg.style.display = 'none';
      if (DOM.homeHeroPlaceholder) DOM.homeHeroPlaceholder.style.display = 'flex';
    };
    DOM.homeHeroImg.src = imgUrl;
    DOM.homeHeroImg.alt = `${wallpaper.title} — ${wallpaper.anime}`;

    const resSuffix = wallpaper.resolution ? ` — ${wallpaper.resolution}` : '';
    DOM.homeHeroAttribution.textContent = `Curated: ${wallpaper.title}${resSuffix}`;
  }

  function applyHeroFallback(labelText) {
    if (AppState.heroWallpaperSet) return;
    if (DOM.homeHeroImg) DOM.homeHeroImg.style.display = 'none';
    if (DOM.homeHeroPlaceholder) DOM.homeHeroPlaceholder.style.display = 'flex';
    if (DOM.homeHeroAttribution) {
      DOM.homeHeroAttribution.textContent = labelText || 'AnimeWall — Curated Anime Aesthetic Gallery';
    }
  }

  // ========================================================================
  // Loading, Empty & Error State Renderers
  // ========================================================================
  function renderSectionSkeletons(container, type, count) {
    if (!container) return;
    container.textContent = '';
    const frag = document.createDocumentFragment();

    for (let i = 0; i < count; i++) {
      if (type === 'categories') {
        const card = document.createElement('div');
        card.className = 'category-card skeleton-card skeleton-category-card';
        const content = document.createElement('div');
        content.className = 'category-content';
        content.style.width = '100%';
        const l1 = document.createElement('div');
        l1.className = 'skeleton-loading skeleton-line skeleton-line-sm';
        l1.style.marginBottom = '0.625rem';
        const l2 = document.createElement('div');
        l2.className = 'skeleton-loading skeleton-line skeleton-line-lg';
        l2.style.marginBottom = '0.5rem';
        const l3 = document.createElement('div');
        l3.className = 'skeleton-loading skeleton-line skeleton-line-md';
        content.append(l1, l2, l3);
        card.appendChild(content);
        frag.appendChild(card);
      } else if (type === 'trending') {
        const card = document.createElement('div');
        card.className = 'trending-card skeleton-card';
        const media = document.createElement('div');
        media.className = 'trending-media skeleton-loading';
        const info = document.createElement('div');
        info.className = 'wallpaper-info';
        const l1 = document.createElement('div');
        l1.className = 'skeleton-loading skeleton-line skeleton-line-sm';
        const l2 = document.createElement('div');
        l2.className = 'skeleton-loading skeleton-line skeleton-line-lg';
        const l3 = document.createElement('div');
        l3.className = 'skeleton-loading skeleton-line skeleton-line-md';
        info.append(l1, l2, l3);
        card.append(media, info);
        frag.appendChild(card);
      } else if (type === 'collections') {
        const card = document.createElement('div');
        card.className = 'collection-card skeleton-card';
        const media = document.createElement('div');
        media.className = 'collection-media skeleton-loading';
        const body = document.createElement('div');
        body.className = 'collection-body';
        const l1 = document.createElement('div');
        l1.className = 'skeleton-loading skeleton-line skeleton-line-lg';
        l1.style.marginBottom = '0.5rem';
        const l2 = document.createElement('div');
        l2.className = 'skeleton-loading skeleton-line skeleton-line-md';
        l2.style.marginBottom = '0.75rem';
        const l3 = document.createElement('div');
        l3.className = 'skeleton-loading skeleton-line';
        body.append(l1, l2, l3);
        card.append(media, body);
        frag.appendChild(card);
      } else {
        const card = document.createElement('article');
        card.className = 'wallpaper-card skeleton-card';
        const media = document.createElement('div');
        media.className = 'skeleton-media skeleton-loading';
        const info = document.createElement('div');
        info.className = 'wallpaper-info';
        const l1 = document.createElement('div');
        l1.className = 'skeleton-loading skeleton-line skeleton-line-sm';
        const l2 = document.createElement('div');
        l2.className = 'skeleton-loading skeleton-line skeleton-line-lg';
        const l3 = document.createElement('div');
        l3.className = 'skeleton-loading skeleton-line skeleton-line-md';
        info.append(l1, l2, l3);
        card.append(media, info);
        frag.appendChild(card);
      }
    }

    container.appendChild(frag);
  }

  function renderSectionEmpty(container, options) {
    if (!container) return;
    container.textContent = '';
    const card = document.createElement('div');
    card.className = 'api-state-card';

    const mark = document.createElement('div');
    mark.className = 'api-state-kanji';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = options.kanji || '空';

    const title = document.createElement('h3');
    title.className = 'api-state-title';
    title.textContent = options.title || 'Nothing Here Yet';

    const desc = document.createElement('p');
    desc.className = 'api-state-desc';
    desc.textContent = options.message || 'No items available in this section right now.';

    card.append(mark, title, desc);

    if (options.actionLabel && typeof options.onAction === 'function') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn-secondary api-state-action';
      btn.textContent = options.actionLabel;
      btn.addEventListener('click', options.onAction);
      card.appendChild(btn);
    }

    container.appendChild(card);
  }

  function renderSectionError(container, options) {
    if (!container) return;
    container.textContent = '';
    const card = document.createElement('div');
    card.className = 'api-state-card api-state-error';

    const mark = document.createElement('div');
    mark.className = 'api-state-kanji';
    mark.setAttribute('aria-hidden', 'true');
    mark.textContent = '印';

    const title = document.createElement('h3');
    title.className = 'api-state-title';
    title.textContent = options.title || 'Unable to Load Content';

    const desc = document.createElement('p');
    desc.className = 'api-state-desc';
    desc.textContent = options.message || 'Could not reach the AnimeWall server. Please check your connection and try again.';

    card.append(mark, title, desc);

    if (typeof options.onRetry === 'function') {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'btn-secondary api-state-action';
      btn.textContent = 'Retry';
      btn.addEventListener('click', options.onRetry);
      card.appendChild(btn);
    }

    container.appendChild(card);
  }

  // ========================================================================
  // Safe Card Element Builders (Japanese Minimalist Cards)
  // ========================================================================
  function createWallpaperCardElement(wallpaper) {
    const isDemo = !!wallpaper._isDemoPreview;
    const isFav = !isDemo && isWallpaperFavorited(wallpaper.id);
    const article = document.createElement('article');
    article.className = `wallpaper-card${isDemo ? ' is-demo-preview' : ''}`;
    article.dataset.id = wallpaper.id;
    article.addEventListener('click', function () {
      openWallpaperModal(wallpaper.id);
    });

    const mediaWrap = document.createElement('div');
    mediaWrap.className = 'wallpaper-media-wrap';

    const imgUrl = wallpaper.thumb || wallpaper.image;
    if (isSafeUrl(imgUrl)) {
      const img = document.createElement('img');
      img.src = imgUrl;
      img.alt = isDemo ? `${wallpaper.title} (Demo Preview)` : `${wallpaper.title} — ${wallpaper.anime}`;
      img.className = 'wallpaper-img';
      img.loading = 'lazy';
      img.addEventListener('error', function () {
        if (img.parentNode) {
          img.replaceWith(createMediaFallbackNode('画'));
        }
      }, { once: true });
      mediaWrap.appendChild(img);
    } else {
      mediaWrap.appendChild(createMediaFallbackNode('画'));
    }

    if (!isDemo) {
      const actions = document.createElement('div');
      actions.className = 'card-floating-actions';
      actions.addEventListener('click', function (e) { e.stopPropagation(); });

      const favBtn = document.createElement('button');
      favBtn.type = 'button';
      favBtn.className = `card-action-btn favorite-btn${isFav ? ' active' : ''}`;
      favBtn.dataset.favId = wallpaper.id;
      favBtn.title = isFav ? 'Remove from Favorites' : 'Save to Favorites';
      favBtn.setAttribute('aria-label', favBtn.title);
      favBtn.appendChild(createSvgElement('0 0 24 24', [
        { tag: 'path', attrs: { d: 'M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z' } }
      ], { fill: isFav ? 'currentColor' : 'none' }));
      favBtn.addEventListener('click', function (e) {
        toggleFavorite(wallpaper.id, e);
      });
      actions.appendChild(favBtn);
      mediaWrap.appendChild(actions);

      if (wallpaper.featured) {
        const badge = document.createElement('div');
        badge.className = 'card-floating-badge';
        badge.textContent = 'Curated';
        mediaWrap.appendChild(badge);
      }
    } else {
      const demoBadge = document.createElement('div');
      demoBadge.className = 'card-floating-badge badge-demo-preview';
      demoBadge.textContent = 'Demo Preview';
      mediaWrap.appendChild(demoBadge);
    }

    const info = document.createElement('div');
    info.className = 'wallpaper-info';

    const metaRow = document.createElement('div');
    metaRow.className = 'wallpaper-meta-row';

    const catTag = document.createElement('span');
    catTag.className = 'wallpaper-category-tag';
    catTag.textContent = wallpaper.category;

    const resTag = document.createElement('span');
    resTag.className = 'wallpaper-res-tag';
    resTag.textContent = wallpaper.aspectRatio || wallpaper.resolution;
    metaRow.append(catTag, resTag);

    const titleEl = document.createElement('h3');
    titleEl.className = 'wallpaper-title';
    titleEl.textContent = wallpaper.title;

    const animeEl = document.createElement('div');
    animeEl.className = 'wallpaper-anime-title';
    animeEl.appendChild(createSvgElement('0 0 24 24', [
      { tag: 'polygon', attrs: { points: '5 3 19 12 5 21 5 3' } }
    ], { style: 'width:13px;height:13px;opacity:0.7;' }));
    const animeText = document.createElement('span');
    animeText.textContent = isDemo ? 'Demo Visual Preview' : wallpaper.anime;
    animeEl.appendChild(animeText);

    info.append(metaRow, titleEl, animeEl);
    article.append(mediaWrap, info);
    return article;
  }

  function createWallpaperCardHTML(wallpaper) {
    return createWallpaperCardElement(wallpaper).outerHTML;
  }

  function getCategoryDemoCover(cat) {
    if (!SHOW_DEMO_SHOWCASE || typeof CATEGORIES_DATA === 'undefined' || !Array.isArray(CATEGORIES_DATA)) {
      return null;
    }
    const slug = cat.slug || cat.id;
    const match = CATEGORIES_DATA.find((c) => c.id === slug || (c.name && cat.name && c.name.toLowerCase() === cat.name.toLowerCase()));
    return match ? match.cover : null;
  }

  function createCategoryCardElement(cat, options) {
    const isFull = options && options.full;
    const slug = cat.slug || cat.id;
    const count = typeof cat.wallpaper_count === 'number' ? cat.wallpaper_count : (cat.count || 0);
    const countWord = count === 1 ? 'Wallpaper' : 'Wallpapers';
    const descText = cat.description || '';

    const card = document.createElement('div');
    card.className = 'category-card';
    if (isFull) {
      card.style.aspectRatio = '16/9';
    }
    card.setAttribute('role', 'button');
    card.setAttribute('tabindex', '0');
    card.addEventListener('click', function () {
      quickFilterCategory(slug);
    });
    card.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') {
        e.preventDefault();
        quickFilterCategory(slug);
      }
    });

    const fallbackBg = document.createElement('div');
    fallbackBg.className = 'category-card-fallback';
    if (isValidHexColor(cat.accent_color)) {
      fallbackBg.style.setProperty('--cat-accent', cat.accent_color.trim());
    }

    const coverUrl = cat.cover_url || getCategoryDemoCover(cat);
    if (isSafeUrl(coverUrl)) {
      const img = document.createElement('img');
      img.src = coverUrl;
      img.alt = cat.name;
      img.className = 'category-card-bg';
      img.loading = 'lazy';
      img.addEventListener('error', function () {
        if (img.parentNode) img.replaceWith(fallbackBg);
      }, { once: true });
      card.appendChild(img);
    } else {
      card.appendChild(fallbackBg);
    }

    const overlay = document.createElement('div');
    overlay.className = 'category-overlay';

    const kanjiWatermark = document.createElement('div');
    kanjiWatermark.className = 'category-watermark-kanji';
    kanjiWatermark.setAttribute('aria-hidden', 'true');
    kanjiWatermark.textContent = cat.kanji || '美';

    const content = document.createElement('div');
    content.className = 'category-content';

    const badge = document.createElement('span');
    badge.className = 'category-count-badge';
    badge.textContent = isFull ? `${count} Master ${countWord}` : `${count} ${countWord}`;

    if (isFull) {
      const heading = document.createElement('h2');
      heading.className = 'category-name';
      heading.style.fontSize = '1.75rem';
      heading.textContent = `${cat.name} `;
      if (cat.kanji) {
        const kanjiSpan = document.createElement('span');
        kanjiSpan.style.fontSize = '1.125rem';
        kanjiSpan.style.fontWeight = 'normal';
        kanjiSpan.style.opacity = '0.8';
        kanjiSpan.textContent = `(${cat.kanji})`;
        heading.appendChild(kanjiSpan);
      }

      const subline = document.createElement('p');
      subline.className = 'category-subline';
      subline.style.fontSize = '0.9375rem';
      subline.style.maxWidth = '440px';
      subline.style.marginTop = '0.5rem';
      subline.style.lineHeight = '1.5';
      subline.textContent = descText;

      const cta = document.createElement('div');
      cta.style.marginTop = '1rem';
      cta.style.display = 'inline-flex';
      cta.style.alignItems = 'center';
      cta.style.gap = '0.5rem';
      cta.style.fontSize = '0.875rem';
      cta.style.fontWeight = '600';
      cta.style.color = 'var(--white)';
      const ctaText = document.createElement('span');
      ctaText.textContent = `Explore ${cat.name} Wallpapers`;
      cta.append(ctaText, createSvgElement('0 0 24 24', [
        { tag: 'line', attrs: { x1: '5', y1: '12', x2: '19', y2: '12' } },
        { tag: 'polyline', attrs: { points: '12 5 19 12 12 19' } }
      ], { strokeWidth: '2.5', style: 'width:15px;height:15px;' }));

      content.append(badge, heading, subline, cta);
    } else {
      const heading = document.createElement('h3');
      heading.className = 'category-name';
      heading.textContent = cat.name;

      const subline = document.createElement('p');
      subline.className = 'category-subline';
      const shortDesc = descText.length > 48 ? `${descText.slice(0, 48)}...` : descText;
      subline.textContent = cat.romaji ? `${cat.romaji}${shortDesc ? ' — ' + shortDesc : ''}` : shortDesc;

      content.append(badge, heading, subline);
    }

    card.append(overlay, kanjiWatermark, content);
    return card;
  }

  function createTrendingCardElement(wallpaper, index) {
    const isDemo = !!wallpaper._isDemoPreview;
    const card = document.createElement('div');
    card.className = `trending-card${isDemo ? ' is-demo-preview' : ''}`;
    card.addEventListener('click', function () {
      openWallpaperModal(wallpaper.id);
    });

    const rankBadge = document.createElement('div');
    rankBadge.className = 'trending-rank-badge';
    rankBadge.textContent = `#0${index + 1}`;

    const media = document.createElement('div');
    media.className = 'trending-media';
    const imgUrl = wallpaper.thumb || wallpaper.image;
    if (isSafeUrl(imgUrl)) {
      const img = document.createElement('img');
      img.src = imgUrl;
      img.alt = isDemo ? `${wallpaper.title} (Demo Preview)` : wallpaper.title;
      img.className = 'trending-img';
      img.loading = 'lazy';
      img.addEventListener('error', function () {
        if (img.parentNode) img.replaceWith(createMediaFallbackNode('人'));
      }, { once: true });
      media.appendChild(img);
    } else {
      media.appendChild(createMediaFallbackNode('人'));
    }

    if (isDemo) {
      const demoBadge = document.createElement('div');
      demoBadge.className = 'card-floating-badge badge-demo-preview';
      demoBadge.textContent = 'Demo Preview';
      media.appendChild(demoBadge);
    }

    const info = document.createElement('div');
    info.className = 'wallpaper-info';

    const metaRow = document.createElement('div');
    metaRow.className = 'wallpaper-meta-row';
    const catTag = document.createElement('span');
    catTag.className = 'wallpaper-category-tag';
    catTag.textContent = wallpaper.category;
    const resTag = document.createElement('span');
    resTag.className = 'wallpaper-res-tag';
    resTag.textContent = wallpaper.resolution ? wallpaper.resolution.split(' ')[0] : wallpaper.aspectRatio;
    metaRow.append(catTag, resTag);

    const titleEl = document.createElement('h3');
    titleEl.className = 'wallpaper-title';
    titleEl.style.fontSize = '1rem';
    titleEl.textContent = wallpaper.title;

    const animeEl = document.createElement('div');
    animeEl.className = 'wallpaper-anime-title';
    animeEl.textContent = isDemo ? 'Demo Visual Preview' : wallpaper.anime;

    info.append(metaRow, titleEl, animeEl);
    card.append(rankBadge, media, info);
    return card;
  }

  function createCollectionCardElement(coll, options) {
    const isFull = options && options.full;
    const isDemo = !!coll._isDemoPreview;
    const slug = coll.slug || coll.id;
    const firstCollWallpaper = Array.isArray(coll.wallpapers) && coll.wallpapers.length > 0 ? coll.wallpapers[0] : null;
    const coverUrl = coll.cover_url || coll.cover || (firstCollWallpaper && (firstCollWallpaper.thumbnail_url || firstCollWallpaper.image_url));
    const count = typeof coll.wallpaper_count === 'number'
      ? coll.wallpaper_count
      : (Array.isArray(coll.wallpapers) ? coll.wallpapers.length : 0);

    const card = document.createElement('div');
    card.className = `collection-card${isDemo ? ' is-demo-preview' : ''}`;
    card.addEventListener('click', function () {
      openCollectionDetail(slug);
    });

    const media = document.createElement('div');
    media.className = 'collection-media';
    if (isFull) {
      media.style.aspectRatio = '16/9';
    }
    if (isSafeUrl(coverUrl)) {
      const img = document.createElement('img');
      img.src = coverUrl;
      img.alt = coll.title;
      img.className = 'collection-img';
      img.loading = 'lazy';
      img.addEventListener('error', function () {
        if (img.parentNode) img.replaceWith(createMediaFallbackNode(coll.kanji || '集', 'collection-media-fallback'));
      }, { once: true });
      media.appendChild(img);
    } else {
      media.appendChild(createMediaFallbackNode(coll.kanji || '集', 'collection-media-fallback'));
    }

    if (isDemo) {
      const demoBadge = document.createElement('div');
      demoBadge.className = 'card-floating-badge badge-demo-preview';
      demoBadge.textContent = 'Demo Preview';
      media.appendChild(demoBadge);
    }

    const kanjiStamp = document.createElement('div');
    kanjiStamp.className = 'collection-kanji-stamp';
    if (isFull) kanjiStamp.style.fontSize = '0.875rem';
    kanjiStamp.textContent = coll.kanji || '集';
    media.appendChild(kanjiStamp);

    const body = document.createElement('div');
    body.className = 'collection-body';
    if (isFull) body.style.padding = '2rem';

    const titleEl = document.createElement(isFull ? 'h2' : 'h3');
    titleEl.className = 'collection-title';
    if (isFull) titleEl.style.fontSize = '1.625rem';
    titleEl.textContent = coll.title;

    const subtitleEl = document.createElement('span');
    subtitleEl.className = 'collection-subtitle';
    if (isFull) subtitleEl.style.fontSize = '0.9375rem';
    subtitleEl.textContent = coll.subtitle || '';

    const descEl = document.createElement('p');
    descEl.className = 'collection-desc';
    if (isFull) {
      descEl.style.fontSize = '0.9375rem';
      descEl.style.lineHeight = '1.65';
      descEl.style.marginBottom = '1.5rem';
    }
    descEl.textContent = coll.description || '';

    body.append(titleEl, subtitleEl, descEl);

    if (isFull && !isDemo && (coll.curator_note || coll.curatorNote)) {
      const noteBox = document.createElement('div');
      noteBox.style.backgroundColor = 'var(--bg-secondary)';
      noteBox.style.padding = '0.875rem 1rem';
      noteBox.style.borderRadius = 'var(--radius-sm)';
      noteBox.style.border = '1px solid var(--border-color)';
      noteBox.style.fontSize = '0.8125rem';
      noteBox.style.color = 'var(--text-secondary)';
      noteBox.style.marginBottom = '1.5rem';
      const strong = document.createElement('strong');
      strong.style.color = 'var(--text-primary)';
      strong.style.display = 'block';
      strong.style.marginBottom = '0.25rem';
      strong.textContent = 'Curator’s Note:';
      noteBox.append(strong, document.createTextNode(coll.curator_note || coll.curatorNote));
      body.appendChild(noteBox);
    }

    const footer = document.createElement('div');
    footer.className = 'collection-footer';
    const countEl = document.createElement('span');
    countEl.textContent = isDemo
      ? 'Visual Preview Collection'
      : `${count} Curated Artwork${count === 1 ? '' : 's'}`;

    const exploreBtn = document.createElement('span');
    exploreBtn.className = isFull ? 'btn-primary' : 'collection-explore-btn';
    if (isFull) {
      exploreBtn.style.padding = '0.5rem 1rem';
      exploreBtn.style.fontSize = '0.8125rem';
    }
    const viewLabel = document.createElement('span');
    viewLabel.textContent = isFull ? 'Explore Collection' : 'View';
    exploreBtn.append(viewLabel, createSvgElement('0 0 24 24', [
      { tag: 'polyline', attrs: { points: '9 18 15 12 9 6' } }
    ], { style: 'width:14px;height:14px;' }));

    footer.append(countEl, exploreBtn);
    body.appendChild(footer);
    card.append(media, body);
    return card;
  }

  // ========================================================================
  // Homepage & Categories Live API Loaders (Phase 2)
  // ========================================================================
  function renderAllViews() {
    loadHomepageData();
    renderExploreGallery();
    renderFavoritesView();
  }

  function loadHomepageData() {
    loadHomeFeatured();
    loadCategoriesData();
    loadHomeTrending();
    loadHomeCollections();
    loadHomeLatest();
  }

  async function loadCategoriesData(options) {
    const force = options && options.force;
    if (AppState.liveCategories && !force) {
      return AppState.liveCategories;
    }
    if (AppState.categoriesPromise && !force) {
      return AppState.categoriesPromise;
    }

    renderSectionSkeletons(DOM.homeCategoriesGrid, 'categories', 8);
    renderSectionSkeletons(DOM.fullCategoriesGrid, 'categories', 8);
    if (DOM.exploreCategoryPills) {
      DOM.exploreCategoryPills.textContent = '';
      for (let i = 0; i < 6; i++) {
        const pill = document.createElement('span');
        pill.className = 'skeleton-loading skeleton-pill';
        DOM.exploreCategoryPills.appendChild(pill);
      }
    }

    AppState.categoriesPromise = (async function () {
      try {
        const categories = await AnimeWallAPI.categories.list();
        const list = Array.isArray(categories) ? categories : [];
        AppState.liveCategories = list;
        AppState.categoriesError = null;
        AppState.homeSectionLoaded.categories = true;

        if (DOM.statCategoriesCount) {
          DOM.statCategoriesCount.textContent = `${list.length} Style${list.length === 1 ? '' : 's'}`;
        }

        renderHomeCategories(list);
        renderFullCategories(list);
        renderCategoryPills();
        return list;
      } catch (err) {
        AppState.liveCategories = null;
        AppState.categoriesError = err;
        if (DOM.statCategoriesCount) {
          DOM.statCategoriesCount.textContent = '—';
        }
        const retryCategories = function () { loadCategoriesData({ force: true }); };
        renderSectionError(DOM.homeCategoriesGrid, {
          title: 'Could Not Load Categories',
          message: (err && err.message) || 'Failed to fetch categories from the server.',
          onRetry: retryCategories
        });
        renderSectionError(DOM.fullCategoriesGrid, {
          title: 'Could Not Load Categories',
          message: (err && err.message) || 'Failed to fetch categories from the server.',
          onRetry: retryCategories
        });
        renderCategoryPills();
        return null;
      } finally {
        AppState.categoriesPromise = null;
      }
    })();

    return AppState.categoriesPromise;
  }

  function renderHomeCategories(categories) {
    if (!DOM.homeCategoriesGrid) return;
    if (!categories || categories.length === 0) {
      renderSectionEmpty(DOM.homeCategoriesGrid, {
        kanji: '分',
        title: 'No Categories Available',
        message: 'Aesthetic categories have not been published yet.'
      });
      return;
    }
    DOM.homeCategoriesGrid.textContent = '';
    const frag = document.createDocumentFragment();
    categories.forEach((cat) => frag.appendChild(createCategoryCardElement(cat, { full: false })));
    DOM.homeCategoriesGrid.appendChild(frag);
  }

  function renderFullCategories(categories) {
    if (!DOM.fullCategoriesGrid) return;
    if (!categories || categories.length === 0) {
      renderSectionEmpty(DOM.fullCategoriesGrid, {
        kanji: '分',
        title: 'No Categories Available',
        message: 'Aesthetic categories have not been published yet.'
      });
      return;
    }
    DOM.fullCategoriesGrid.textContent = '';
    const frag = document.createDocumentFragment();
    categories.forEach((cat) => frag.appendChild(createCategoryCardElement(cat, { full: true })));
    DOM.fullCategoriesGrid.appendChild(frag);
  }

  async function loadHomeFeatured(options) {
    const force = options && options.force;
    if (AppState.homeSectionLoaded.featured && !force) return;
    if (AppState.homeSectionPromises.featured && !force) return AppState.homeSectionPromises.featured;

    renderSectionSkeletons(DOM.homeFeaturedGallery, 'masonry', 4);

    AppState.homeSectionPromises.featured = (async function () {
      try {
        const res = await AnimeWallAPI.wallpapers.list({ featured: true, page_size: 8, sort: 'popular' });
        const liveItems = normalizeWallpapersList(res && res.data);
        const displayItems = mergeLiveAndDemoWallpapers(liveItems, (w) => !!w.featured, 8);
        AppState.homeSectionLoaded.featured = true;

        if (!DOM.homeFeaturedGallery) return;
        if (displayItems.length === 0) {
          renderSectionEmpty(DOM.homeFeaturedGallery, {
            kanji: '選',
            title: 'No Featured Wallpapers Yet',
            message: 'No artworks are currently highlighted as featured. Browse the latest uploads or explore the full gallery.',
            actionLabel: 'Explore All Wallpapers',
            onAction: function () { quickFilterCategory('all'); }
          });
          return;
        }

        DOM.homeFeaturedGallery.textContent = '';
        const frag = document.createDocumentFragment();
        displayItems.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
        DOM.homeFeaturedGallery.appendChild(frag);

        if (liveItems.length > 0) {
          applyHeroWallpaper(liveItems[0], true);
        }
      } catch (err) {
        renderSectionError(DOM.homeFeaturedGallery, {
          title: 'Could Not Load Featured Wallpapers',
          message: (err && err.message) || 'Failed to load featured wallpapers.',
          onRetry: function () { loadHomeFeatured({ force: true }); }
        });
      } finally {
        AppState.homeSectionPromises.featured = null;
      }
    })();

    return AppState.homeSectionPromises.featured;
  }

  async function loadHomeTrending(options) {
    const force = options && options.force;
    if (AppState.homeSectionLoaded.trending && !force) return;
    if (AppState.homeSectionPromises.trending && !force) return AppState.homeSectionPromises.trending;

    renderSectionSkeletons(DOM.homeTrendingGrid, 'trending', 4);

    AppState.homeSectionPromises.trending = (async function () {
      try {
        const res = await AnimeWallAPI.wallpapers.list({ sort: 'trending', page_size: 4 });
        const liveItems = normalizeWallpapersList(res && res.data);
        const displayItems = mergeLiveAndDemoWallpapers(liveItems, (w) => !!w.trending, 4);
        AppState.homeSectionLoaded.trending = true;

        if (!DOM.homeTrendingGrid) return;
        if (displayItems.length === 0) {
          renderSectionEmpty(DOM.homeTrendingGrid, {
            kanji: '人',
            title: 'No Trending Wallpapers Yet',
            message: 'Community favorites will appear here once wallpapers are viewed and downloaded.'
          });
          return;
        }

        DOM.homeTrendingGrid.textContent = '';
        const frag = document.createDocumentFragment();
        displayItems.forEach((w, idx) => frag.appendChild(createTrendingCardElement(w, idx)));
        DOM.homeTrendingGrid.appendChild(frag);

        if (!AppState.heroWallpaperSet && liveItems.length > 0) {
          applyHeroWallpaper(liveItems[0], false);
        }
      } catch (err) {
        renderSectionError(DOM.homeTrendingGrid, {
          title: 'Could Not Load Trending Wallpapers',
          message: (err && err.message) || 'Failed to load trending wallpapers.',
          onRetry: function () { loadHomeTrending({ force: true }); }
        });
      } finally {
        AppState.homeSectionPromises.trending = null;
      }
    })();

    return AppState.homeSectionPromises.trending;
  }

  function mergeLiveAndDemoCollections(liveCollections, targetCount) {
    const live = Array.isArray(liveCollections) ? liveCollections.slice() : [];
    if (!SHOW_DEMO_SHOWCASE || typeof COLLECTIONS_DATA === 'undefined' || !Array.isArray(COLLECTIONS_DATA)) {
      return live;
    }
    if (typeof targetCount === 'number' && live.length >= targetCount) {
      return live;
    }
    const seenSlugs = new Set(live.map((c) => (c.slug || c.id || '').toLowerCase()));
    const demos = COLLECTIONS_DATA
      .filter((c) => !seenSlugs.has((c.slug || c.id || '').toLowerCase()))
      .map((c) => Object.assign({}, c, { _isDemoPreview: true }));
    if (typeof targetCount === 'number') {
      return live.concat(demos.slice(0, Math.max(0, targetCount - live.length)));
    }
    return live.concat(demos);
  }

  async function loadHomeCollections(options) {
    const force = options && options.force;
    if (AppState.homeSectionLoaded.collections && !force) return;
    if (AppState.collectionsPromise && !force) return AppState.collectionsPromise;

    renderSectionSkeletons(DOM.homeCollectionsGrid, 'collections', 3);
    renderSectionSkeletons(DOM.fullCollectionsGrid, 'collections', 3);

    AppState.collectionsPromise = (async function () {
      try {
        const collections = await AnimeWallAPI.collections.list();
        const liveList = Array.isArray(collections) ? collections : [];
        AppState.liveCollections = liveList;
        AppState.homeSectionLoaded.collections = true;

        const homeDisplay = mergeLiveAndDemoCollections(liveList, 3);
        const fullDisplay = mergeLiveAndDemoCollections(liveList);

        if (DOM.homeCollectionsGrid) {
          if (homeDisplay.length === 0) {
            renderSectionEmpty(DOM.homeCollectionsGrid, {
              kanji: '集',
              title: 'No Collections Published Yet',
              message: 'Themed curations will appear here as soon as collections are created.'
            });
          } else {
            DOM.homeCollectionsGrid.textContent = '';
            const frag = document.createDocumentFragment();
            homeDisplay.forEach((coll) => frag.appendChild(createCollectionCardElement(coll, { full: false })));
            DOM.homeCollectionsGrid.appendChild(frag);
          }
        }

        renderFullCollections(fullDisplay);
      } catch (err) {
        const retryCollections = function () { loadHomeCollections({ force: true }); };
        renderSectionError(DOM.homeCollectionsGrid, {
          title: 'Could Not Load Collections',
          message: (err && err.message) || 'Failed to load curated collections.',
          onRetry: retryCollections
        });
        renderSectionError(DOM.fullCollectionsGrid, {
          title: 'Could Not Load Collections',
          message: (err && err.message) || 'Failed to load curated collections.',
          onRetry: retryCollections
        });
      } finally {
        AppState.collectionsPromise = null;
      }
    })();

    return AppState.collectionsPromise;
  }

  async function loadHomeLatest(options) {
    const force = options && options.force;
    if (AppState.homeSectionLoaded.latest && !force) return;
    if (AppState.homeSectionPromises.latest && !force) return AppState.homeSectionPromises.latest;

    renderSectionSkeletons(DOM.homeLatestGallery, 'masonry', 6);

    AppState.homeSectionPromises.latest = (async function () {
      try {
        const res = await AnimeWallAPI.wallpapers.list({ sort: 'latest', page_size: 6 });
        const liveItems = normalizeWallpapersList(res && res.data);
        const displayItems = mergeLiveAndDemoWallpapers(liveItems, (w) => !!w.latest, 6);
        AppState.homeSectionLoaded.latest = true;

        if (typeof res.total === 'number') {
          AppState.liveTotalWallpapers = res.total;
          if (DOM.statWallpapersCount) {
            DOM.statWallpapersCount.textContent = res.total.toLocaleString();
          }
          renderCategoryPills();
        }

        if (!DOM.homeLatestGallery) return;
        if (displayItems.length === 0) {
          applyHeroFallback('AnimeWall — Archive Awaiting First Uploads');
          renderSectionEmpty(DOM.homeLatestGallery, {
            kanji: '新',
            title: 'No Wallpapers Uploaded Yet',
            message: 'New anime wallpapers will appear here once added to the archive.'
          });
          return;
        }

        DOM.homeLatestGallery.textContent = '';
        const frag = document.createDocumentFragment();
        displayItems.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
        DOM.homeLatestGallery.appendChild(frag);

        if (!AppState.heroWallpaperSet) {
          if (liveItems.length > 0) {
            applyHeroWallpaper(liveItems[0], false);
          } else {
            applyHeroFallback('AnimeWall — Archive Awaiting Creator Uploads');
          }
        }
      } catch (err) {
        applyHeroFallback('AnimeWall — Server Unavailable');
        renderSectionError(DOM.homeLatestGallery, {
          title: 'Could Not Load Latest Wallpapers',
          message: (err && err.message) || 'Failed to load latest uploads.',
          onRetry: function () { loadHomeLatest({ force: true }); }
        });
      } finally {
        AppState.homeSectionPromises.latest = null;
      }
    })();

    return AppState.homeSectionPromises.latest;
  }

  // ========================================================================
  // Full Collections Page & Dedicated Collection Detail View (Phase 4)
  // ========================================================================

  function renderFullCollections(collectionsList) {
    if (!DOM.fullCollectionsGrid) return;
    const list = Array.isArray(collectionsList) ? collectionsList : mergeLiveAndDemoCollections(AppState.liveCollections || []);
    if (list.length === 0) {
      renderSectionEmpty(DOM.fullCollectionsGrid, {
        kanji: '集',
        title: 'No Collections Published Yet',
        message: 'Themed curations will appear here as soon as collections are created.'
      });
      return;
    }
    DOM.fullCollectionsGrid.textContent = '';
    const frag = document.createDocumentFragment();
    list.forEach((coll) => frag.appendChild(createCollectionCardElement(coll, { full: true })));
    DOM.fullCollectionsGrid.appendChild(frag);
  }

  function findDemoCollectionBySlug(slug) {
    if (!SHOW_DEMO_SHOWCASE || typeof COLLECTIONS_DATA === 'undefined' || !Array.isArray(COLLECTIONS_DATA)) {
      return null;
    }
    const target = String(slug || '').toLowerCase();
    return COLLECTIONS_DATA.find((c) => (c.slug || c.id || '').toLowerCase() === target) || null;
  }

  function renderCollectionDetail(coll, options) {
    const isDemo = !!(options && options.isDemo);
    const title = (coll && coll.title) || 'Untitled Collection';
    const kanji = (coll && coll.kanji) || '特集';
    const subtitle = (coll && coll.subtitle) || '';
    const description = (coll && coll.description) || '';
    const curatorNote = !isDemo && coll && coll.curator_note ? coll.curator_note : '';

    const wallpapers = isDemo
      ? getDemoWallpapers((w) => Array.isArray(coll.wallpaperIds) && coll.wallpaperIds.includes(w.id))
      : normalizeWallpapersList(coll && coll.wallpapers);

    const firstLiveCover = wallpapers.length > 0 ? (wallpapers[0].thumb || wallpapers[0].image) : '';
    const coverUrl = (coll && (coll.cover_url || coll.cover)) || firstLiveCover || '';
    const count = isDemo
      ? wallpapers.length
      : (typeof coll.wallpaper_count === 'number' ? coll.wallpaper_count : wallpapers.length);

    if (DOM.collectionDetailHero) DOM.collectionDetailHero.hidden = false;
    if (DOM.collectionDetailState) DOM.collectionDetailState.textContent = '';

    if (DOM.collectionDetailBreadcrumb) {
      DOM.collectionDetailBreadcrumb.textContent = `${kanji} / ${title}`;
    }
    if (DOM.collectionDetailKanjiLabel) {
      DOM.collectionDetailKanjiLabel.textContent = `${kanji} — ${isDemo ? 'DEMO COLLECTION' : 'CURATED COLLECTION'}`;
    }
    if (DOM.collectionDetailKanjiStamp) {
      DOM.collectionDetailKanjiStamp.textContent = kanji;
    }
    if (DOM.collectionDetailDemoBadge) {
      DOM.collectionDetailDemoBadge.hidden = !isDemo;
    }
    if (DOM.collectionDetailDemoNotice) {
      DOM.collectionDetailDemoNotice.hidden = !isDemo;
    }

    if (DOM.collectionDetailCoverImg && DOM.collectionDetailCoverFallback) {
      if (isSafeUrl(coverUrl)) {
        DOM.collectionDetailCoverImg.src = coverUrl;
        DOM.collectionDetailCoverImg.alt = isDemo ? `${title} (Demo Preview)` : title;
        DOM.collectionDetailCoverImg.hidden = false;
        DOM.collectionDetailCoverFallback.hidden = true;
        DOM.collectionDetailCoverImg.onerror = function () {
          DOM.collectionDetailCoverImg.hidden = true;
          DOM.collectionDetailCoverFallback.hidden = false;
        };
      } else {
        DOM.collectionDetailCoverImg.removeAttribute('src');
        DOM.collectionDetailCoverImg.hidden = true;
        DOM.collectionDetailCoverFallback.hidden = false;
      }
    }

    if (DOM.collectionDetailCount) {
      DOM.collectionDetailCount.textContent = isDemo
        ? `${count} Demo Preview${count === 1 ? '' : 's'}`
        : `${count} Artwork${count === 1 ? '' : 's'}`;
    }
    if (DOM.collectionDetailTitle) {
      DOM.collectionDetailTitle.textContent = title;
    }
    if (DOM.collectionDetailSubtitle) {
      DOM.collectionDetailSubtitle.textContent = subtitle;
      DOM.collectionDetailSubtitle.hidden = !subtitle;
    }
    if (DOM.collectionDetailDesc) {
      DOM.collectionDetailDesc.textContent = description;
      DOM.collectionDetailDesc.hidden = !description;
    }
    if (DOM.collectionDetailNoteBox && DOM.collectionDetailNote) {
      if (curatorNote) {
        DOM.collectionDetailNote.textContent = curatorNote;
        DOM.collectionDetailNoteBox.hidden = false;
      } else {
        DOM.collectionDetailNote.textContent = '';
        DOM.collectionDetailNoteBox.hidden = true;
      }
    }

    if (!DOM.collectionDetailGallery) return;
    DOM.collectionDetailGallery.textContent = '';

    if (wallpapers.length === 0) {
      renderSectionEmpty(DOM.collectionDetailState, {
        kanji: '空',
        title: 'No Wallpapers in This Collection Yet',
        message: 'Artworks curated into this collection will appear here once added.'
      });
      return;
    }

    const frag = document.createDocumentFragment();
    wallpapers.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
    DOM.collectionDetailGallery.appendChild(frag);
  }

  async function openCollectionDetail(collSlug, options) {
    const slug = sanitizeSlug(String(collSlug || ''));
    if (!slug) {
      switchView('collections');
      return;
    }

    const reqSeq = ++AppState.collectionDetailSeq;
    AppState.currentCollectionSlug = slug;
    switchView('collection-detail');

    const targetHash = `#collection/${slug}`;
    if (!options || !options.fromRoute) {
      if (window.location.hash !== targetHash) {
        AppState.lastHashHandled = targetHash;
        history.pushState(null, '', targetHash);
      }
    } else {
      AppState.lastHashHandled = targetHash;
    }

    const knownLiveMatch = Array.isArray(AppState.liveCollections)
      ? AppState.liveCollections.find((c) => (c.slug || c.id || '').toLowerCase() === slug.toLowerCase())
      : null;
    const demoMatch = !knownLiveMatch ? findDemoCollectionBySlug(slug) : null;

    if (demoMatch) {
      renderCollectionDetail(demoMatch, { isDemo: true });
      return;
    }

    // Show progressive loading state while fetching live collection details
    if (DOM.collectionDetailHero) DOM.collectionDetailHero.hidden = false;
    if (DOM.collectionDetailBreadcrumb) DOM.collectionDetailBreadcrumb.textContent = '集 / Loading...';
    if (DOM.collectionDetailTitle) DOM.collectionDetailTitle.textContent = 'Loading Collection...';
    if (DOM.collectionDetailSubtitle) {
      DOM.collectionDetailSubtitle.textContent = '';
      DOM.collectionDetailSubtitle.hidden = true;
    }
    if (DOM.collectionDetailDesc) {
      DOM.collectionDetailDesc.textContent = '';
      DOM.collectionDetailDesc.hidden = true;
    }
    if (DOM.collectionDetailCount) DOM.collectionDetailCount.textContent = '...';
    if (DOM.collectionDetailNoteBox) DOM.collectionDetailNoteBox.hidden = true;
    if (DOM.collectionDetailDemoBadge) DOM.collectionDetailDemoBadge.hidden = true;
    if (DOM.collectionDetailDemoNotice) DOM.collectionDetailDemoNotice.hidden = true;
    if (DOM.collectionDetailCoverImg) DOM.collectionDetailCoverImg.hidden = true;
    if (DOM.collectionDetailCoverFallback) DOM.collectionDetailCoverFallback.hidden = false;
    if (DOM.collectionDetailState) DOM.collectionDetailState.textContent = '';
    renderSectionSkeletons(DOM.collectionDetailGallery, 'masonry', 4);

    try {
      const collData = await AnimeWallAPI.collections.get(slug);
      if (reqSeq !== AppState.collectionDetailSeq || AppState.currentView !== 'collection-detail') return;
      renderCollectionDetail(collData, { isDemo: false });
    } catch (err) {
      if (reqSeq !== AppState.collectionDetailSeq || AppState.currentView !== 'collection-detail') return;
      if (DOM.collectionDetailHero) DOM.collectionDetailHero.hidden = true;
      if (DOM.collectionDetailGallery) DOM.collectionDetailGallery.textContent = '';
      if (DOM.collectionDetailBreadcrumb) DOM.collectionDetailBreadcrumb.textContent = '特集 / Unavailable';

      if (err && err.status === 404) {
        renderSectionEmpty(DOM.collectionDetailState, {
          kanji: '無',
          title: 'Collection Not Found',
          message: `We could not find a curated collection matching "${slug}".`,
          actionLabel: 'Back to Collections',
          onAction: function () {
            AppState.lastHashHandled = '#collections';
            history.pushState(null, '', '#collections');
            switchView('collections');
          }
        });
      } else {
        renderSectionError(DOM.collectionDetailState, {
          title: 'Could Not Load Collection',
          message: (err && err.message) || 'Failed to load curated collection from the server.',
          onRetry: function () { openCollectionDetail(slug, { fromRoute: true }); }
        });
      }
    }
  }

  // ========================================================================
  // Explore Page: Server-Side Search, Filters, Sort, Pagination & URL Sync
  // ========================================================================
  function setupDropdownFilters(filterData) {
    const animeList = filterData && Array.isArray(filterData.anime) ? filterData.anime : [];
    const resList = filterData && Array.isArray(filterData.resolutions) ? filterData.resolutions : [];

    if (DOM.filterAnimeSelect) {
      DOM.filterAnimeSelect.textContent = '';
      const defaultOpt = document.createElement('option');
      defaultOpt.value = 'All Anime';
      defaultOpt.textContent = 'All Anime';
      DOM.filterAnimeSelect.appendChild(defaultOpt);

      animeList.forEach((title) => {
        if (!title) return;
        const opt = document.createElement('option');
        opt.value = title;
        opt.textContent = title;
        DOM.filterAnimeSelect.appendChild(opt);
      });

      if (AppState.selectedAnime && AppState.selectedAnime !== 'All Anime') {
        ensureSelectOption(DOM.filterAnimeSelect, AppState.selectedAnime);
        DOM.filterAnimeSelect.value = AppState.selectedAnime;
      } else {
        DOM.filterAnimeSelect.value = 'All Anime';
      }
    }

    if (DOM.filterResolutionSelect) {
      DOM.filterResolutionSelect.textContent = '';
      const defaultOpt = document.createElement('option');
      defaultOpt.value = 'All Resolutions';
      defaultOpt.textContent = 'All Resolutions';
      DOM.filterResolutionSelect.appendChild(defaultOpt);

      resList.forEach((resLabel) => {
        if (!resLabel) return;
        const opt = document.createElement('option');
        opt.value = resLabel;
        opt.textContent = resLabel;
        DOM.filterResolutionSelect.appendChild(opt);
      });

      if (AppState.selectedResolution && AppState.selectedResolution !== 'All Resolutions') {
        ensureSelectOption(DOM.filterResolutionSelect, AppState.selectedResolution);
        DOM.filterResolutionSelect.value = AppState.selectedResolution;
      } else {
        DOM.filterResolutionSelect.value = 'All Resolutions';
      }
    }
  }

  async function loadExploreFilterOptions(options) {
    const force = options && options.force;
    if (AppState.filterOptionsLoaded && !force) return AppState.liveFilterOptions;
    if (AppState.filterOptionsPromise && !force) return AppState.filterOptionsPromise;

    AppState.filterOptionsPromise = (async function () {
      try {
        const data = await AnimeWallAPI.wallpapers.filters();
        AppState.liveFilterOptions = data || { anime: [], resolutions: [], orientations: [] };
        AppState.filterOptionsLoaded = true;
        setupDropdownFilters(AppState.liveFilterOptions);
        return AppState.liveFilterOptions;
      } catch (_err) {
        // Keep safe default dropdown options when filters endpoint fails
        return null;
      } finally {
        AppState.filterOptionsPromise = null;
      }
    })();

    return AppState.filterOptionsPromise;
  }

  function renderCategoryPills() {
    if (!DOM.exploreCategoryPills) return;

    const categories = AppState.liveCategories || [];
    const totalCount = typeof AppState.liveTotalWallpapers === 'number'
      ? AppState.liveTotalWallpapers
      : categories.reduce((sum, c) => sum + (typeof c.wallpaper_count === 'number' ? c.wallpaper_count : 0), 0);

    DOM.exploreCategoryPills.textContent = '';
    const frag = document.createDocumentFragment();

    const makePill = function (slug, label, count) {
      const btn = document.createElement('button');
      btn.type = 'button';
      const isSelected = AppState.selectedCategory === slug ||
        (slug !== 'all' && AppState.selectedCategory && AppState.selectedCategory.toLowerCase() === label.toLowerCase());
      btn.className = `filter-pill${isSelected ? ' active' : ''}`;
      btn.dataset.cat = slug;

      const labelSpan = document.createElement('span');
      labelSpan.textContent = label;
      btn.appendChild(labelSpan);

      if (typeof count === 'number') {
        const countSpan = document.createElement('span');
        countSpan.className = 'filter-pill-count';
        countSpan.textContent = String(count);
        btn.appendChild(countSpan);
      }

      btn.addEventListener('click', function () {
        AppState.selectedCategory = slug;
        AppState.selectedCategoryLabel = slug === 'all' ? '' : label;
        AppState.exploreCollectionSlug = '';
        renderCategoryPills();
        syncExploreUrlHash({ replace: false });
        fetchExploreWallpapers({ page: 1, append: false });
      });
      return btn;
    };

    frag.appendChild(makePill('all', 'All Aesthetics', totalCount));

    if (categories.length > 0) {
      categories.forEach((cat) => {
        const count = typeof cat.wallpaper_count === 'number' ? cat.wallpaper_count : 0;
        frag.appendChild(makePill(cat.slug, cat.name, count));
      });
    } else if (!AppState.categoriesError && typeof CATEGORIES_DATA !== 'undefined') {
      CATEGORIES_DATA.forEach((cat) => {
        frag.appendChild(makePill(cat.id, cat.name, cat.count));
      });
    }

    DOM.exploreCategoryPills.appendChild(frag);
  }

  function getFilteredWallpapers() {
    if (AppState.currentView === 'explore' && AppState.exploreLiveItems.length > 0) {
      return AppState.exploreLiveItems.slice();
    }
    const liveList = Array.from(AppState.liveWallpapersMap.values()).filter((w) => w._isLive);
    return mergeLiveAndDemoWallpapers(liveList);
  }

  function resolveCategoryDisplayName(slug) {
    if (!slug || slug === 'all') return '';
    if (Array.isArray(AppState.liveCategories)) {
      const liveCat = AppState.liveCategories.find((c) => c.slug === slug || c.id === slug || (c.name && c.name.toLowerCase() === slug.toLowerCase()));
      if (liveCat) return liveCat.name;
    }
    if (typeof CATEGORIES_DATA !== 'undefined') {
      const demoCat = CATEGORIES_DATA.find((c) => c.id === slug || (c.name && c.name.toLowerCase() === slug.toLowerCase()));
      if (demoCat) return demoCat.name;
    }
    return slug;
  }

  function buildExploreApiParams(pageNum) {
    const params = {
      page: pageNum || 1,
      page_size: AppState.explorePageSize,
      sort: ALLOWED_SORT_MODES.includes(AppState.selectedSort) ? AppState.selectedSort : 'popular'
    };

    if (AppState.selectedCategory && AppState.selectedCategory !== 'all') {
      params.category = AppState.selectedCategory;
    }
    if (AppState.exploreCollectionSlug) {
      params.collection = AppState.exploreCollectionSlug;
    }
    if (AppState.searchQuery && AppState.searchQuery.trim()) {
      params.search = AppState.searchQuery.trim().slice(0, 120);
    }
    if (AppState.selectedAnime && AppState.selectedAnime !== 'All Anime') {
      params.anime = AppState.selectedAnime;
    }
    if (AppState.selectedResolution && AppState.selectedResolution !== 'All Resolutions') {
      params.resolution = AppState.selectedResolution;
    }
    if (AppState.selectedOrientation && AppState.selectedOrientation !== 'All') {
      const orientLower = AppState.selectedOrientation.toLowerCase();
      if (ALLOWED_ORIENTATIONS.includes(orientLower)) {
        params.orientation = orientLower;
      }
    }
    return params;
  }

  function canAppendExploreDemoPreviews() {
    return (
      SHOW_DEMO_SHOWCASE &&
      !AppState.exploreHasNext &&
      !AppState.exploreCollectionSlug &&
      !(AppState.searchQuery && AppState.searchQuery.trim()) &&
      AppState.selectedAnime === 'All Anime' &&
      AppState.selectedResolution === 'All Resolutions' &&
      AppState.selectedOrientation === 'All'
    );
  }

  function getExploreDemoBackfill(liveItems) {
    if (!canAppendExploreDemoPreviews()) return [];
    const targetSlug = AppState.selectedCategory || 'all';
    const catName = resolveCategoryDisplayName(targetSlug);
    const merged = mergeLiveAndDemoWallpapers(
      liveItems,
      (w) => targetSlug === 'all' ||
        (w.category && w.category.toLowerCase() === catName.toLowerCase()) ||
        (w.category && w.category.toLowerCase() === targetSlug.toLowerCase())
    );
    return merged.slice(liveItems.length);
  }

  function updateExplorePaginationUI(loadingMore) {
    if (!DOM.explorePaginationWrap || !DOM.exploreLoadMoreBtn) return;
    if (!AppState.exploreHasNext) {
      DOM.explorePaginationWrap.style.display = 'none';
      DOM.exploreLoadMoreBtn.disabled = false;
      return;
    }
    DOM.explorePaginationWrap.style.display = 'flex';
    DOM.exploreLoadMoreBtn.disabled = !!loadingMore;
    const textEl = DOM.exploreLoadMoreBtn.querySelector('.load-more-text');
    const spinnerEl = DOM.exploreLoadMoreBtn.querySelector('.load-more-spinner');
    if (textEl) textEl.textContent = loadingMore ? 'Loading More...' : 'Load More Wallpapers';
    if (spinnerEl) spinnerEl.style.display = loadingMore ? 'inline-block' : 'none';
  }

  async function fetchExploreWallpapers(options) {
    if (!DOM.exploreMasonryGallery) return;
    const pageNum = options && options.page ? options.page : 1;
    const append = Boolean(options && options.append);
    const force = Boolean(options && options.force);

    if (append && (AppState.exploreLoadingMore || AppState.exploreLoading || !AppState.exploreHasNext)) {
      return;
    }

    const params = buildExploreApiParams(pageNum);
    const keyParams = Object.assign({}, params);
    delete keyParams.page;
    const queryKey = JSON.stringify(keyParams);

    if (!append && !force && queryKey === AppState.exploreLastQueryKey && (AppState.exploreViewLoaded || AppState.exploreLoading)) {
      return;
    }

    const seq = ++AppState.exploreRequestSeq;

    if (append) {
      AppState.exploreLoadingMore = true;
      updateExplorePaginationUI(true);
    } else {
      AppState.exploreLoading = true;
      AppState.exploreLoadingMore = false;
      AppState.explorePage = 1;
      AppState.exploreHasNext = false;
      AppState.exploreLiveItems = [];
      AppState.exploreLastQueryKey = queryKey;
      AppState.lastExecutedSearch = params.search || '';
      updateExplorePaginationUI(false);
      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
      renderSectionSkeletons(DOM.exploreMasonryGallery, 'masonry', 6);
      updateActiveFilterBadges(0, { total: 0, demoCount: 0 });
    }

    try {
      const res = await AnimeWallAPI.wallpapers.list(params);
      if (seq !== AppState.exploreRequestSeq) return;

      const incomingLive = normalizeWallpapersList(res && res.data);
      const existingIds = new Set(AppState.exploreLiveItems.map((w) => w.id));
      const uniqueIncoming = incomingLive.filter((w) => !existingIds.has(w.id));

      if (append) {
        AppState.exploreLiveItems = AppState.exploreLiveItems.concat(uniqueIncoming);
      } else {
        AppState.exploreLiveItems = uniqueIncoming;
      }

      AppState.explorePage = typeof res.page === 'number' ? res.page : pageNum;
      AppState.exploreHasNext = Boolean(res.has_next);
      AppState.exploreTotal = typeof res.total === 'number' ? res.total : AppState.exploreLiveItems.length;
      AppState.exploreViewLoaded = true;

      const demoItems = getExploreDemoBackfill(AppState.exploreLiveItems);
      updateActiveFilterBadges(AppState.exploreLiveItems.length, {
        total: AppState.exploreTotal,
        demoCount: demoItems.length
      });

      if (append) {
        const frag = document.createDocumentFragment();
        uniqueIncoming.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
        if (!AppState.exploreHasNext && demoItems.length > 0) {
          demoItems.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
        }
        DOM.exploreMasonryGallery.appendChild(frag);
        updateExplorePaginationUI(false);
        return;
      }

      const displayItems = AppState.exploreLiveItems.concat(demoItems);
      if (displayItems.length === 0) {
        DOM.exploreMasonryGallery.textContent = '';
        if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'flex';
        updateExplorePaginationUI(false);
        return;
      }

      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
      DOM.exploreMasonryGallery.textContent = '';
      const frag = document.createDocumentFragment();
      displayItems.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
      DOM.exploreMasonryGallery.appendChild(frag);
      updateExplorePaginationUI(false);
    } catch (err) {
      if (seq !== AppState.exploreRequestSeq) return;
      if (append) {
        updateExplorePaginationUI(false);
        showToast((err && err.message) || 'Could not load more wallpapers.', 'info');
        return;
      }

      AppState.exploreLastQueryKey = '';
      AppState.exploreViewLoaded = false;
      updateExplorePaginationUI(false);
      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
      renderSectionError(DOM.exploreMasonryGallery, {
        title: 'Could Not Load Wallpapers',
        message: (err && err.message) || 'Failed to fetch wallpapers from the server.',
        onRetry: function () {
          fetchExploreWallpapers({ page: 1, append: false, force: true });
        }
      });
    } finally {
      if (seq === AppState.exploreRequestSeq) {
        AppState.exploreLoading = false;
        AppState.exploreLoadingMore = false;
      }
    }
  }

  function renderExploreGallery() {
    fetchExploreWallpapers({ page: 1, append: false });
  }

  function updateActiveFilterBadges(count, statsInfo) {
    const activeFilters = [];

    if (AppState.searchQuery.trim()) {
      activeFilters.push({
        label: `Search: "${AppState.searchQuery.trim()}"`,
        clear: () => {
          AppState.searchQuery = '';
          AppState.lastExecutedSearch = '';
          if (DOM.exploreSearchInput) DOM.exploreSearchInput.value = '';
          if (DOM.exploreSearchClear) DOM.exploreSearchClear.style.display = 'none';
        }
      });
    }

    if (AppState.exploreCollectionSlug) {
      activeFilters.push({
        label: `Collection: ${AppState.exploreCollectionSlug}`,
        clear: () => {
          AppState.exploreCollectionSlug = '';
        }
      });
    }

    if (AppState.selectedCategory !== 'all') {
      const catLabel = AppState.selectedCategoryLabel || resolveCategoryDisplayName(AppState.selectedCategory);
      activeFilters.push({
        label: `Category: ${catLabel}`,
        clear: () => {
          AppState.selectedCategory = 'all';
          AppState.selectedCategoryLabel = '';
          renderCategoryPills();
        }
      });
    }

    if (AppState.selectedAnime !== 'All Anime') {
      activeFilters.push({
        label: `Anime: ${AppState.selectedAnime}`,
        clear: () => {
          AppState.selectedAnime = 'All Anime';
          if (DOM.filterAnimeSelect) DOM.filterAnimeSelect.value = 'All Anime';
        }
      });
    }

    if (AppState.selectedResolution !== 'All Resolutions') {
      activeFilters.push({
        label: `Res: ${AppState.selectedResolution.split(' ')[0]}`,
        clear: () => {
          AppState.selectedResolution = 'All Resolutions';
          if (DOM.filterResolutionSelect) DOM.filterResolutionSelect.value = 'All Resolutions';
        }
      });
    }

    if (AppState.selectedOrientation !== 'All') {
      activeFilters.push({
        label: `Orientation: ${AppState.selectedOrientation}`,
        clear: () => {
          AppState.selectedOrientation = 'All';
          if (DOM.filterOrientationSelect) DOM.filterOrientationSelect.value = 'All';
        }
      });
    }

    if (AppState.selectedSort && AppState.selectedSort !== 'popular') {
      activeFilters.push({
        label: `Sort: ${AppState.selectedSort}`,
        clear: () => {
          AppState.selectedSort = 'popular';
          if (DOM.filterSortSelect) DOM.filterSortSelect.value = 'popular';
        }
      });
    }

    if (activeFilters.length > 0) {
      const totalCount = statsInfo && typeof statsInfo.total === 'number' ? statsInfo.total : AppState.exploreTotal;
      const demoCount = statsInfo && typeof statsInfo.demoCount === 'number' ? statsInfo.demoCount : 0;
      const baseText = `Showing ${count} of ${totalCount} live wallpapers`;
      DOM.activeFiltersBar.style.display = 'flex';
      DOM.activeResultsCounter.textContent = demoCount > 0 ? `${baseText} (+ ${demoCount} demo previews)` : baseText;
      DOM.activeTagsList.textContent = '';
      activeFilters.forEach((f, i) => {
        const badge = document.createElement('span');
        badge.className = 'active-filter-badge';
        const labelEl = document.createElement('span');
        labelEl.textContent = f.label;
        const removeBtn = document.createElement('button');
        removeBtn.type = 'button';
        removeBtn.dataset.clearIdx = String(i);
        removeBtn.title = 'Remove filter';
        removeBtn.appendChild(createSvgElement('0 0 24 24', [
          { tag: 'line', attrs: { x1: '18', y1: '6', x2: '6', y2: '18' } },
          { tag: 'line', attrs: { x1: '6', y1: '6', x2: '18', y2: '18' } }
        ], { style: 'width:13px;height:13px;' }));
        removeBtn.addEventListener('click', function () {
          clearFilterIndex(i);
        });
        badge.append(labelEl, removeBtn);
        DOM.activeTagsList.appendChild(badge);
      });
      window._activeFilterClears = activeFilters.map(f => f.clear);
    } else {
      DOM.activeFiltersBar.style.display = 'none';
    }
  }

  function clearFilters() {
    if (AppState.exploreSearchTimer) {
      clearTimeout(AppState.exploreSearchTimer);
      AppState.exploreSearchTimer = null;
    }
    AppState.searchQuery = '';
    AppState.lastExecutedSearch = '';
    AppState.exploreCollectionSlug = '';
    AppState.selectedCategory = 'all';
    AppState.selectedCategoryLabel = '';
    AppState.selectedAnime = 'All Anime';
    AppState.selectedResolution = 'All Resolutions';
    AppState.selectedOrientation = 'All';
    AppState.selectedSort = 'popular';
    AppState.exploreLastQueryKey = '';

    syncExploreControlsFromState();
    renderCategoryPills();
    syncExploreUrlHash({ replace: false });
    fetchExploreWallpapers({ page: 1, append: false, force: true });
    showToast('Filters cleared', 'info');
  }

  function quickFilterCategory(catIdOrName) {
    const target = sanitizeSlug(String(catIdOrName || 'all')) || 'all';
    let slug = target;
    let displayName = target;

    if (target !== 'all' && Array.isArray(AppState.liveCategories)) {
      const found = AppState.liveCategories.find((c) =>
        c.slug === target || c.id === target || (c.name && c.name.toLowerCase() === target.toLowerCase())
      );
      if (found) {
        slug = found.slug;
        displayName = found.name;
      }
    } else if (target !== 'all' && typeof CATEGORIES_DATA !== 'undefined') {
      const fallbackCat = CATEGORIES_DATA.find((c) => c.id === target || c.name.toLowerCase() === target.toLowerCase());
      if (fallbackCat) {
        slug = fallbackCat.id;
        displayName = fallbackCat.name;
      }
    }

    AppState.selectedCategory = slug;
    AppState.selectedCategoryLabel = slug === 'all' ? '' : displayName;
    AppState.exploreCollectionSlug = '';

    switchView('explore', { skipExploreFetch: true });
    renderCategoryPills();
    syncExploreUrlHash({ replace: false });
    fetchExploreWallpapers({ page: 1, append: false, force: true });
    window.scrollTo({ top: 0, behavior: 'smooth' });
    showToast(slug === 'all' ? 'Showing all wallpapers' : `Showing ${displayName} wallpapers`, 'info');
  }

  function quickFilterCollection(collIdOrSlug) {
    openCollectionDetail(collIdOrSlug);
  }

  // ========================================================================
  // Favorites Management (Phase 5: Dual-Mode Guest & Authenticated Sync)
  // ========================================================================
  function syncFavoriteButtonsForId(wallpaperId) {
    if (!wallpaperId) return;
    const isFav = isWallpaperFavorited(wallpaperId);
    document.querySelectorAll(`[data-fav-id="${wallpaperId}"]`).forEach((btn) => {
      btn.classList.toggle('active', isFav);
      btn.title = isFav ? 'Remove from Favorites' : 'Save to Favorites';
      btn.setAttribute('aria-label', btn.title);
      const svg = btn.querySelector('svg');
      if (svg) svg.setAttribute('fill', isFav ? 'currentColor' : 'none');
    });
  }

  function syncAllFavoriteButtons() {
    document.querySelectorAll('[data-fav-id]').forEach((btn) => {
      const id = btn.getAttribute('data-fav-id');
      const isFav = isWallpaperFavorited(id);
      btn.classList.toggle('active', isFav);
      btn.title = isFav ? 'Remove from Favorites' : 'Save to Favorites';
      btn.setAttribute('aria-label', btn.title);
      const svg = btn.querySelector('svg');
      if (svg) svg.setAttribute('fill', isFav ? 'currentColor' : 'none');
    });
  }

  function updateNavFavoritesBadge() {
    if (!DOM.navFavCount) return;
    const count = getActiveFavoritesSet().size;
    DOM.navFavCount.textContent = String(count);
    DOM.navFavCount.classList.toggle('empty', count === 0);
  }

  async function syncFavoritesOnAuth(options) {
    const migrateGuest = !(options && options.migrateGuest === false);
    const force = !!(options && options.force);
    const silent = !!(options && options.silent);

    if (!isUserLoggedIn()) {
      AppState.serverFavorites.clear();
      AppState.favoritesLoadedFromServer = false;
      AppState.favoritesError = null;
      AppState.lastSyncedUserId = null;
      updateNavFavoritesBadge();
      syncAllFavoriteButtons();
      return [];
    }

    if (AppState.favoritesSyncPromise) {
      return AppState.favoritesSyncPromise;
    }

    const reqSeq = ++AppState.favoritesRequestSeq;
    const currentUser = typeof AnimeWallAuth !== 'undefined' ? AnimeWallAuth.getUser() : null;
    AppState.favoritesLoading = true;
    AppState.favoritesError = null;

    AppState.favoritesSyncPromise = (async function () {
      try {
        // 1. Fetch authoritative server favorites
        let listRes = await AnimeWallAPI.favorites.list();
        if (reqSeq !== AppState.favoritesRequestSeq || !isUserLoggedIn()) return null;

        let rows = Array.isArray(listRes && listRes.data) ? listRes.data : [];
        const serverIds = new Set();
        rows.forEach((row) => {
          if (row && row.wallpaper) {
            const normalized = normalizeWallpaper(row.wallpaper);
            if (normalized && !normalized._isDemoPreview) {
              serverIds.add(normalized.id);
            }
          }
        });

        // 2. Merge guest live favorites on login without creating duplicates
        if (migrateGuest && AppState.guestFavorites.size > 0) {
          const guestIds = Array.from(AppState.guestFavorites).filter((id) => !isDemoWallpaperId(id));
          let guestChanged = false;
          let migratedCount = 0;
          const failedIds = [];

          // Remove any guest IDs already saved on the server without redundant POST calls
          guestIds.forEach((id) => {
            if (serverIds.has(id)) {
              AppState.guestFavorites.delete(id);
              guestChanged = true;
            }
          });

          const toMigrate = guestIds.filter((id) => !serverIds.has(id));
          for (const id of toMigrate) {
            if (reqSeq !== AppState.favoritesRequestSeq || !isUserLoggedIn()) return null;
            try {
              await AnimeWallAPI.favorites.add(id);
              AppState.guestFavorites.delete(id);
              serverIds.add(id);
              guestChanged = true;
              migratedCount++;
            } catch (migErr) {
              if (migErr && migErr.status === 404) {
                // Prune deleted/invalid wallpaper ID cleanly
                AppState.guestFavorites.delete(id);
                guestChanged = true;
              } else {
                // Keep failed ID in localStorage so it can retry on next sync
                failedIds.push(id);
              }
            }
          }

          if (guestChanged) {
            saveStoredPreferences();
          }

          // Re-fetch authoritative server list once after migrations succeed
          if (migratedCount > 0 && isUserLoggedIn() && reqSeq === AppState.favoritesRequestSeq) {
            try {
              listRes = await AnimeWallAPI.favorites.list();
              rows = Array.isArray(listRes && listRes.data) ? listRes.data : rows;
              serverIds.clear();
              rows.forEach((row) => {
                if (row && row.wallpaper) {
                  const normalized = normalizeWallpaper(row.wallpaper);
                  if (normalized && !normalized._isDemoPreview) {
                    serverIds.add(normalized.id);
                  }
                }
              });
            } catch (_refreshErr) {
              // Keep merged serverIds populated above if refresh hiccups
            }
          }

          if (migratedCount > 0 && failedIds.length === 0) {
            showToast(`Synced ${migratedCount} saved wallpaper${migratedCount === 1 ? '' : 's'} to your account!`, 'success');
          } else if (migratedCount > 0 && failedIds.length > 0) {
            showToast(`Synced ${migratedCount} wallpaper(s); ${failedIds.length} remaining kept locally to retry.`, 'info');
          } else if (failedIds.length > 0 && !silent) {
            showToast('Could not sync some local favorites right now. Kept safely in browser storage.', 'info');
          }
        }

        if (reqSeq !== AppState.favoritesRequestSeq || !isUserLoggedIn()) return null;

        AppState.serverFavorites = serverIds;
        AppState.favoritesLoadedFromServer = true;
        AppState.favoritesError = null;
        AppState.lastSyncedUserId = currentUser ? currentUser.id : null;

        updateNavFavoritesBadge();
        syncAllFavoriteButtons();
        if (AppState.currentWallpaperId) {
          syncModalFavoriteState();
        }
        if (AppState.currentView === 'favorites') {
          renderFavoritesView();
        }
        return rows;
      } catch (err) {
        if (reqSeq !== AppState.favoritesRequestSeq) return null;
        AppState.favoritesError = err || new Error('Failed to load favorites.');
        updateNavFavoritesBadge();
        if (AppState.currentView === 'favorites') {
          renderFavoritesView();
        }
        throw err;
      } finally {
        if (reqSeq === AppState.favoritesRequestSeq) {
          AppState.favoritesLoading = false;
        }
        AppState.favoritesSyncPromise = null;
      }
    })();

    return AppState.favoritesSyncPromise;
  }

  async function toggleFavorite(wallpaperId, event) {
    if (event) event.stopPropagation();
    if (!wallpaperId) return;

    const wallpaper = findWallpaperById(wallpaperId);
    if ((wallpaper && wallpaper._isDemoPreview) || isDemoWallpaperId(wallpaperId)) {
      showToast('Demo previews cannot be saved to favorites.', 'info');
      return;
    }

    if (AppState.favoriteMutationInFlight.has(wallpaperId)) return;

    const title = wallpaper ? wallpaper.title : 'Wallpaper';

    if (isUserLoggedIn()) {
      const wasFav = AppState.serverFavorites.has(wallpaperId);
      AppState.favoriteMutationInFlight.add(wallpaperId);

      // Briefly mark matching buttons busy without corrupting saved state
      document.querySelectorAll(`[data-fav-id="${wallpaperId}"]`).forEach((b) => { b.disabled = true; });
      if (AppState.currentWallpaperId === wallpaperId && DOM.modalFavToggleBtn) {
        DOM.modalFavToggleBtn.disabled = true;
      }

      try {
        if (wasFav) {
          await AnimeWallAPI.favorites.remove(wallpaperId);
          AppState.serverFavorites.delete(wallpaperId);
          if (wallpaper && typeof wallpaper.likes === 'number' && wallpaper.likes > 0) {
            wallpaper.likes -= 1;
          }
          showToast(`Removed "${title}" from Favorites`, 'info');
        } else {
          await AnimeWallAPI.favorites.add(wallpaperId);
          AppState.serverFavorites.add(wallpaperId);
          if (wallpaper && typeof wallpaper.likes === 'number') {
            wallpaper.likes += 1;
          }
          showToast(`Saved "${title}" to Favorites`, 'success');
        }
        AppState.favoritesError = null;
        AppState.favoritesLoadedFromServer = true;
      } catch (err) {
        showToast((err && err.message) || 'Could not update favorites. Please try again.', 'error');
      } finally {
        AppState.favoriteMutationInFlight.delete(wallpaperId);
        document.querySelectorAll(`[data-fav-id="${wallpaperId}"]`).forEach((b) => { b.disabled = false; });
        updateNavFavoritesBadge();
        syncFavoriteButtonsForId(wallpaperId);
        if (AppState.currentWallpaperId === wallpaperId) {
          syncModalFavoriteState();
        }
        if (AppState.currentView === 'favorites') {
          renderFavoritesView();
        }
      }
      return;
    }

    // Guest mode: stored cleanly in localStorage
    const wasFav = AppState.guestFavorites.has(wallpaperId);
    if (wasFav) {
      AppState.guestFavorites.delete(wallpaperId);
      showToast(`Removed "${title}" from Favorites`, 'info');
    } else {
      AppState.guestFavorites.add(wallpaperId);
      showToast(`Saved "${title}" to Favorites`, 'success');
    }

    saveStoredPreferences();
    updateNavFavoritesBadge();
    syncFavoriteButtonsForId(wallpaperId);

    if (AppState.currentWallpaperId === wallpaperId) {
      syncModalFavoriteState();
    }
    if (AppState.currentView === 'favorites') {
      renderFavoritesView();
    }
  }

  async function loadAndRenderFavoritesView(options) {
    const force = !!(options && options.force);

    if (AppState.sessionValidationPromise) {
      try {
        await AppState.sessionValidationPromise;
      } catch (_e) { /* handled */ }
    }

    if (DOM.favSyncBanner) {
      DOM.favSyncBanner.hidden = isUserLoggedIn();
    }

    if (isUserLoggedIn()) {
      if (typeof AnimeWallAuth !== 'undefined' &&
        typeof AnimeWallAuth.isValidationUnavailable === 'function' &&
        AnimeWallAuth.isValidationUnavailable()) {
        const lastAttempt = typeof AnimeWallAuth.getLastValidationAttemptAt === 'function'
          ? AnimeWallAuth.getLastValidationAttemptAt()
          : 0;
        const shouldRetryAuth = force || (Date.now() - lastAttempt > 2000);

        if (shouldRetryAuth) {
          AppState.favoritesError = null;
          if (DOM.favoritesStatePanel) {
            DOM.favoritesStatePanel.hidden = false;
            renderSectionSkeletons(DOM.favoritesStatePanel, 'masonry', 4);
          }
          if (DOM.favoritesMasonryGallery) DOM.favoritesMasonryGallery.textContent = '';
          if (DOM.favoritesEmptyState) DOM.favoritesEmptyState.style.display = 'none';
          if (DOM.favDownloadAllBtn) DOM.favDownloadAllBtn.style.display = 'none';
          if (DOM.favClearAllBtn) DOM.favClearAllBtn.style.display = 'none';
          if (DOM.favStatusSubtitle) DOM.favStatusSubtitle.textContent = 'Reconnecting session...';

          const recovered = await AnimeWallAuth.retryValidation();
          updateNavAuthState();
          if (!recovered) {
            if (AnimeWallAuth.isValidationUnavailable() && isUserLoggedIn()) {
              AppState.favoritesError = AnimeWallAuth.getValidationError() ||
                new Error('Backend temporarily unavailable. Please retry.');
              renderFavoritesView();
              return;
            }
            // Session was confirmed invalid (401) and cleared; fall through cleanly to guest mode
          }
        } else {
          AppState.favoritesError = AnimeWallAuth.getValidationError() ||
            new Error('Backend temporarily unavailable. Please retry.');
          renderFavoritesView();
          return;
        }
      }
    }

    if (isUserLoggedIn()) {
      if (!AppState.favoritesLoadedFromServer || AppState.favoritesError || force) {
        AppState.favoritesError = null;
        if (DOM.favoritesStatePanel) {
          DOM.favoritesStatePanel.hidden = false;
          renderSectionSkeletons(DOM.favoritesStatePanel, 'masonry', 4);
        }
        if (DOM.favoritesMasonryGallery) DOM.favoritesMasonryGallery.textContent = '';
        if (DOM.favoritesEmptyState) DOM.favoritesEmptyState.style.display = 'none';
        if (DOM.favDownloadAllBtn) DOM.favDownloadAllBtn.style.display = 'none';
        if (DOM.favClearAllBtn) DOM.favClearAllBtn.style.display = 'none';
        if (DOM.favStatusSubtitle) DOM.favStatusSubtitle.textContent = 'Loading your synced favorites...';

        try {
          await syncFavoritesOnAuth({ migrateGuest: true, force: true, silent: true });
        } catch (_err) {
          // renderFavoritesView displays the error + Retry panel
        }
      }
      renderFavoritesView();
      return;
    }

    // Guest mode: hydrate any stored public_ids missing from cache (e.g. cold page reload on #favorites)
    const missingIds = Array.from(AppState.guestFavorites)
      .filter((id) => !isDemoWallpaperId(id) && !AppState.liveWallpapersMap.has(id));

    if (missingIds.length > 0) {
      AppState.favoritesError = null;
      if (DOM.favoritesStatePanel) {
        DOM.favoritesStatePanel.hidden = false;
        renderSectionSkeletons(DOM.favoritesStatePanel, 'masonry', Math.min(4, missingIds.length));
      }
      if (DOM.favoritesMasonryGallery) DOM.favoritesMasonryGallery.textContent = '';
      if (DOM.favoritesEmptyState) DOM.favoritesEmptyState.style.display = 'none';
      if (DOM.favStatusSubtitle) DOM.favStatusSubtitle.textContent = 'Loading your saved wallpapers...';

      const results = await Promise.allSettled(
        missingIds.map((id) => AnimeWallAPI.wallpapers.get(id).then((raw) => ({ id: id, raw: raw })))
      );

      let guestPruned = false;
      let firstFetchError = null;
      results.forEach((res) => {
        if (res.status === 'fulfilled') {
          const normalized = normalizeWallpaper(res.value.raw);
          if (!normalized || normalized._isDemoPreview) {
            AppState.guestFavorites.delete(res.value.id);
            guestPruned = true;
          }
        } else {
          const err = res.reason;
          if (err && err.status === 404) {
            // Unavailable/deleted wallpaper
          } else if (!firstFetchError) {
            firstFetchError = err || new Error('Failed to load saved wallpapers.');
          }
        }
      });

      // Prune specific 404 items safely
      results.forEach((res, idx) => {
        if (res.status === 'rejected' && res.reason && res.reason.status === 404) {
          AppState.guestFavorites.delete(missingIds[idx]);
          guestPruned = true;
        }
      });

      if (guestPruned) {
        saveStoredPreferences();
        updateNavFavoritesBadge();
      }
      AppState.favoritesError = firstFetchError;
    } else {
      AppState.favoritesError = null;
    }

    renderFavoritesView();
  }

  function renderFavoritesView() {
    if (!DOM.favoritesMasonryGallery || !DOM.favoritesEmptyState) return;
    const loggedIn = isUserLoggedIn();
    const user = loggedIn && typeof AnimeWallAuth !== 'undefined' ? AnimeWallAuth.getUser() : null;

    if (DOM.favSyncBanner) {
      DOM.favSyncBanner.hidden = loggedIn;
    }

    if (AppState.favoritesError) {
      DOM.favoritesMasonryGallery.textContent = '';
      DOM.favoritesEmptyState.style.display = 'none';
      if (DOM.favDownloadAllBtn) DOM.favDownloadAllBtn.style.display = 'none';
      if (DOM.favClearAllBtn) DOM.favClearAllBtn.style.display = 'none';
      if (DOM.favStatusSubtitle) {
        DOM.favStatusSubtitle.textContent = 'Could not load your saved wallpapers from the server.';
      }
      if (DOM.favoritesStatePanel) {
        DOM.favoritesStatePanel.hidden = false;
        renderSectionError(DOM.favoritesStatePanel, {
          title: 'Could Not Load Favorites',
          message: (AppState.favoritesError && AppState.favoritesError.message) || 'Failed to load favorites. Please check your connection and try again.',
          onRetry: function () {
            AppState.favoritesError = null;
            loadAndRenderFavoritesView({ force: true });
          }
        });
      }
      return;
    }

    if (DOM.favoritesStatePanel) {
      DOM.favoritesStatePanel.hidden = true;
      DOM.favoritesStatePanel.textContent = '';
    }

    const activeIds = Array.from(getActiveFavoritesSet());
    const favWallpapers = activeIds
      .map((id) => AppState.liveWallpapersMap.get(id))
      .filter((w) => w && !w._isDemoPreview);
    const count = favWallpapers.length;

    if (count === 0) {
      DOM.favoritesMasonryGallery.textContent = '';
      DOM.favoritesEmptyState.style.display = 'flex';
      if (DOM.favStatusSubtitle) {
        DOM.favStatusSubtitle.textContent = loggedIn
          ? `Signed in as ${user && user.username ? user.username : 'Curator'} — no synced favorites yet.`
          : 'No saved wallpapers yet — favorites are stored locally in your browser.';
      }
      if (DOM.favDownloadAllBtn) DOM.favDownloadAllBtn.style.display = 'none';
      if (DOM.favClearAllBtn) DOM.favClearAllBtn.style.display = 'none';
      return;
    }

    DOM.favoritesEmptyState.style.display = 'none';
    if (DOM.favStatusSubtitle) {
      DOM.favStatusSubtitle.textContent = loggedIn
        ? `Synced to ${user && user.username ? user.username : 'your'} account — ${count} saved wallpaper${count === 1 ? '' : 's'}.`
        : `Saved locally on your browser — ${count} wallpaper${count === 1 ? '' : 's'} (log in to sync).`;
    }
    if (DOM.favDownloadAllBtn) DOM.favDownloadAllBtn.style.display = 'inline-flex';
    if (DOM.favClearAllBtn) DOM.favClearAllBtn.style.display = 'inline-flex';
    DOM.favoritesMasonryGallery.textContent = '';
    const frag = document.createDocumentFragment();
    favWallpapers.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
    DOM.favoritesMasonryGallery.appendChild(frag);
  }

  async function downloadAllFavorites() {
    if (AppState.batchDownloading) return;

    const activeIds = Array.from(getActiveFavoritesSet()).filter((id) => !isDemoWallpaperId(id));
    if (activeIds.length === 0) return;

    AppState.batchDownloading = true;
    const dlBtn = DOM.favDownloadAllBtn;
    const dlSpan = dlBtn ? dlBtn.querySelector('span') : null;
    if (dlBtn) dlBtn.disabled = true;

    let downloaded = 0;
    let unavailable = 0;
    let failed = 0;

    try {
      for (let i = 0; i < activeIds.length; i++) {
        const id = activeIds[i];
        if (dlSpan) {
          dlSpan.textContent = `Preparing (${i + 1}/${activeIds.length})...`;
        }

        let wallpaper = AppState.liveWallpapersMap.get(id);
        if (!wallpaper || !Array.isArray(wallpaper.assets) || wallpaper.assets.length === 0) {
          try {
            const raw = await AnimeWallAPI.wallpapers.get(id);
            wallpaper = normalizeWallpaper(raw);
          } catch (_fetchErr) {
            failed++;
            continue;
          }
        }

        if (!wallpaper || wallpaper._isDemoPreview) {
          unavailable++;
          continue;
        }

        const spec = resolveDownloadSpec(wallpaper);
        if (!spec) {
          unavailable++;
          continue;
        }

        try {
          if (downloaded > 0) {
            await new Promise((resolve) => setTimeout(resolve, 450));
          }
          await downloadWallpaperWithSignedUrl(wallpaper, spec);
          downloaded++;
        } catch (_dlErr) {
          failed++;
        }
      }

      if (downloaded > 0 && unavailable === 0 && failed === 0) {
        showToast(`Downloaded ${downloaded} high-res wallpaper${downloaded === 1 ? '' : 's'}.`, 'success');
      } else if (downloaded > 0) {
        const notes = [];
        if (unavailable > 0) notes.push(`${unavailable} unavailable`);
        if (failed > 0) notes.push(`${failed} failed`);
        showToast(`Downloaded ${downloaded} wallpaper(s) (${notes.join(', ')}).`, 'info');
      } else if (unavailable > 0 && failed === 0) {
        showToast('No downloadable asset variants are available for your saved wallpapers.', 'info');
      } else {
        showToast('Could not download saved wallpapers right now. Please try again.', 'error');
      }
    } finally {
      AppState.batchDownloading = false;
      if (dlBtn) dlBtn.disabled = false;
      if (dlSpan) dlSpan.textContent = 'Download All';
    }
  }

  async function clearAllFavorites() {
    const activeSet = getActiveFavoritesSet();
    if (activeSet.size === 0) return;

    if (isUserLoggedIn()) {
      if (!confirm('Are you sure you want to remove all synced wallpapers from your account favorites?')) {
        return;
      }
      const clearBtn = DOM.favClearAllBtn;
      if (clearBtn) clearBtn.disabled = true;

      const ids = Array.from(AppState.serverFavorites);
      let failed = 0;
      try {
        for (const id of ids) {
          try {
            await AnimeWallAPI.favorites.remove(id);
            AppState.serverFavorites.delete(id);
          } catch (err) {
            if (err && err.status === 404) {
              AppState.serverFavorites.delete(id);
            } else {
              failed++;
            }
          }
        }
        updateNavFavoritesBadge();
        syncAllFavoriteButtons();
        if (AppState.currentWallpaperId) syncModalFavoriteState();
        renderFavoritesView();

        if (failed === 0) {
          showToast('All saved favorites cleared from your account.', 'info');
        } else {
          showToast(`Cleared most favorites, but ${failed} could not be removed due to an error.`, 'error');
        }
      } finally {
        if (clearBtn) clearBtn.disabled = false;
      }
      return;
    }

    if (confirm('Are you sure you want to clear all saved wallpapers from your local favorites?')) {
      AppState.guestFavorites.clear();
      saveStoredPreferences();
      updateNavFavoritesBadge();
      syncAllFavoriteButtons();
      if (AppState.currentWallpaperId) syncModalFavoriteState();
      renderFavoritesView();
      showToast('All local saved wallpapers cleared.', 'info');
    }
  }

  // ========================================================================
  // Wallpaper Details Modal Controller (Phase 4 Live Integration)
  // ========================================================================
  const DOWNLOADABLE_VARIANTS = ['original', '2k', '1080p', 'mobile'];
  const VARIANT_DISPLAY_LABELS = {
    original: 'Original / Master',
    '2k': '2K QHD',
    '1080p': 'Full HD 1080p',
    mobile: 'Mobile Crop (9:16)'
  };

  function getAvailableDownloadAssets(wallpaper) {
    if (!wallpaper || wallpaper._isDemoPreview || !Array.isArray(wallpaper.assets)) {
      return [];
    }
    const byVariant = new Map();
    wallpaper.assets.forEach((asset) => {
      if (asset && DOWNLOADABLE_VARIANTS.includes(asset.variant) && !byVariant.has(asset.variant)) {
        byVariant.set(asset.variant, asset);
      }
    });
    return DOWNLOADABLE_VARIANTS
      .map((variant) => byVariant.get(variant))
      .filter(Boolean);
  }

  function populateModalDownloadOptions(wallpaper, options) {
    if (!DOM.modalDownloadResSelect || !DOM.modalDownloadBtn) return [];
    const isDemo = !!(wallpaper && wallpaper._isDemoPreview);
    const isRefreshing = !!(options && options.isRefreshing);
    const dlSpan = DOM.modalDownloadBtn.querySelector('span');

    DOM.modalDownloadResSelect.textContent = '';

    if (isDemo) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = 'Demo Preview Only';
      DOM.modalDownloadResSelect.appendChild(opt);
      DOM.modalDownloadResSelect.disabled = true;
      DOM.modalDownloadBtn.disabled = true;
      if (dlSpan) dlSpan.textContent = 'Download Unavailable (Demo Preview)';
      return [];
    }

    const availableAssets = getAvailableDownloadAssets(wallpaper);
    if (availableAssets.length === 0) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = isRefreshing ? 'Checking Available Formats...' : 'No Downloadable Assets';
      DOM.modalDownloadResSelect.appendChild(opt);
      DOM.modalDownloadResSelect.disabled = true;
      DOM.modalDownloadBtn.disabled = true;
      if (dlSpan) dlSpan.textContent = isRefreshing ? 'Checking Formats...' : 'Download Unavailable';
      return [];
    }

    availableAssets.forEach((asset) => {
      const opt = document.createElement('option');
      opt.value = asset.variant;
      const baseLabel = VARIANT_DISPLAY_LABELS[asset.variant] || asset.variant.toUpperCase();
      const dims = asset.width && asset.height ? `${asset.width}x${asset.height}` : '';
      const sizeStr = typeof asset.size_bytes === 'number' ? formatBytes(asset.size_bytes) : '';
      const suffix = [dims, sizeStr].filter(Boolean).join(' • ');
      opt.textContent = suffix ? `${baseLabel} (${suffix})` : baseLabel;
      DOM.modalDownloadResSelect.appendChild(opt);
    });

    const defaultAsset = availableAssets.find((a) => a.variant === 'original') || availableAssets[0];
    DOM.modalDownloadResSelect.value = defaultAsset.variant;
    DOM.modalDownloadResSelect.disabled = false;
    DOM.modalDownloadBtn.disabled = false;
    if (dlSpan) dlSpan.textContent = 'Download Wallpaper';
    return availableAssets;
  }

  function setModalViewMode(mode) {
    if (DOM.modalDetailGrid) {
      DOM.modalDetailGrid.hidden = mode !== 'content';
    }
    if (DOM.modalRelatedSection) {
      DOM.modalRelatedSection.hidden = mode !== 'content';
    }
    if (DOM.modalStatePanel) {
      DOM.modalStatePanel.hidden = mode === 'content';
      if (mode === 'content') {
        DOM.modalStatePanel.textContent = '';
      }
    }
  }

  function populateModalContent(wallpaper, options) {
    if (!wallpaper || !DOM.modal) return;
    const isDemo = !!wallpaper._isDemoPreview;
    AppState.currentWallpaperId = wallpaper.id;
    AppState.modalWallpaperObj = wallpaper;

    const activePool = getFilteredWallpapers();
    AppState.activeModalIndex = activePool.findIndex((w) => w.id === wallpaper.id);

    // Clean up any previous demo preview badges/notices
    const stampRow = DOM.modal.querySelector('.modal-stamp-row');
    if (stampRow) {
      stampRow.querySelectorAll('.badge-demo-preview-inline').forEach((el) => el.remove());
      if (isDemo) {
        const demoPill = document.createElement('span');
        demoPill.className = 'badge-demo-preview-inline';
        demoPill.textContent = 'Demo Preview';
        stampRow.insertBefore(demoPill, DOM.modalKanjiStamp || null);
      }
    }
    const infoPanel = DOM.modal.querySelector('.modal-info-panel');
    if (infoPanel) {
      infoPanel.querySelectorAll('.modal-demo-notice').forEach((el) => el.remove());
      if (isDemo && DOM.modalDescText && DOM.modalDescText.parentNode) {
        const notice = document.createElement('div');
        notice.className = 'modal-demo-notice';
        notice.textContent = 'Demo Preview: Sample visual placeholder only. Unverified attribution, downloads, and favorites are disabled for demo items.';
        DOM.modalDescText.parentNode.insertBefore(notice, DOM.modalDescText.nextSibling);
      }
    }

    // Update Modal Data
    DOM.modalBreadcrumbCategory.textContent = wallpaper.category;
    DOM.modalBreadcrumbTitle.textContent = wallpaper.title;
    DOM.modalPreviewImg.src = isSafeUrl(wallpaper.image) ? wallpaper.image : '';
    DOM.modalPreviewImg.alt = isDemo ? `${wallpaper.title} (Demo Preview)` : `${wallpaper.title} — ${wallpaper.anime}`;
    DOM.modalCategoryBadge.textContent = wallpaper.category;
    DOM.modalKanjiStamp.textContent = wallpaper.kanji ? wallpaper.kanji.slice(0, 1) : '美';
    DOM.modalWallpaperTitle.textContent = wallpaper.title;

    const animeNameRow = document.getElementById('modal-anime-name');
    const animeRowLabel = animeNameRow ? animeNameRow.querySelector('span') : null;
    if (animeRowLabel) {
      animeRowLabel.textContent = isDemo ? 'Type:' : 'Anime:';
    }
    DOM.modalAnimeTitle.textContent = isDemo ? 'Demo Visual Preview' : wallpaper.anime;
    DOM.modalDescText.textContent = wallpaper.description || 'Curated AnimeWall artwork.';

    // Specs — never display unverified artist/studio ownership or license claims on demo previews
    DOM.modalSpecRes.textContent = wallpaper.resolution || '—';
    DOM.modalSpecRatio.textContent = `${wallpaper.aspectRatio || '—'}${wallpaper.orientation ? ' ' + wallpaper.orientation : ''}`;
    DOM.modalSpecArtist.textContent = isDemo ? 'Unverified Demo Asset (Placeholder)' : (wallpaper.artist || 'Unknown');
    DOM.modalSpecFormat.textContent = isDemo
      ? 'Visual Preview Only'
      : (wallpaper.fileSize ? `${wallpaper.format} • ${wallpaper.fileSize}` : (wallpaper.format || '—'));

    // Attribution & Licensing (strictly verified on live items; masked on demo previews)
    if (DOM.modalLicenseBox && DOM.modalLicenseValue && DOM.modalAttributionText && DOM.modalLicenseLink) {
      if (isDemo) {
        DOM.modalLicenseValue.textContent = 'Demo Preview Only';
        DOM.modalAttributionText.textContent = 'Unverified visual placeholder. Attribution and downloadable rights apply only to verified live artworks.';
        DOM.modalLicenseLink.style.display = 'none';
        DOM.modalLicenseLink.removeAttribute('href');
      } else {
        DOM.modalLicenseValue.textContent = wallpaper.licenseName || 'Verified License';
        const attribution = wallpaper.attributionText || (wallpaper.artist ? `Credit: ${wallpaper.artist}` : 'Verified creator attribution on file.');
        DOM.modalAttributionText.textContent = attribution;
        const safeLicenseHref = isSafeUrl(wallpaper.licenseUrl) ? wallpaper.licenseUrl : (isSafeUrl(wallpaper.sourceUrl) ? wallpaper.sourceUrl : '');
        if (safeLicenseHref) {
          DOM.modalLicenseLink.href = safeLicenseHref;
          DOM.modalLicenseLink.textContent = isSafeUrl(wallpaper.licenseUrl) ? 'View License Terms' : 'View Artwork Source';
          DOM.modalLicenseLink.style.display = 'inline-flex';
        } else {
          DOM.modalLicenseLink.style.display = 'none';
          DOM.modalLicenseLink.removeAttribute('href');
        }
      }
    }

    // Populate resolution variants strictly from live wallpaper.assets
    populateModalDownloadOptions(wallpaper, options);

    if (DOM.modalFavToggleBtn) {
      DOM.modalFavToggleBtn.disabled = isDemo;
    }

    // Color Palette Swatches (safe DOM rendering)
    DOM.modalPaletteSwatches.textContent = '';
    const colors = Array.isArray(wallpaper.colors) ? wallpaper.colors.filter(isValidHexColor) : [];
    if (colors.length === 0) {
      const noColors = document.createElement('span');
      noColors.style.fontSize = '0.8125rem';
      noColors.style.color = 'var(--text-muted)';
      noColors.textContent = 'No palette extracted';
      DOM.modalPaletteSwatches.appendChild(noColors);
    } else {
      colors.forEach((hex) => {
        const swatch = document.createElement('div');
        swatch.className = 'palette-swatch';
        swatch.style.backgroundColor = hex;
        swatch.title = `Copy ${hex}`;
        swatch.addEventListener('click', function () { copyColorHex(hex); });
        DOM.modalPaletteSwatches.appendChild(swatch);
      });
    }

    // Sync Favorite Button State
    syncModalFavoriteState(wallpaper);
    setModalViewMode('content');
  }

  async function openWallpaperModal(wallpaperId) {
    if (!wallpaperId || !DOM.modal) return;

    const reqSeq = ++AppState.modalRequestSeq;
    const relSeq = ++AppState.relatedRequestSeq;

    // Identify Option A demo entries only when not present as live IDs
    const cachedCandidate = findWallpaperById(wallpaperId);
    const isKnownDemo = !!(cachedCandidate && cachedCandidate._isDemoPreview && !AppState.liveWallpapersMap.has(wallpaperId));

    // Show modal and update URL hash immediately
    DOM.modal.classList.add('open');
    DOM.modal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    const bodyScroll = DOM.modal.querySelector('.modal-body-scroll');
    if (bodyScroll) bodyScroll.scrollTop = 0;
    AppState.currentWallpaperId = wallpaperId;

    const modalHash = `#wallpaper/${wallpaperId}`;
    if (window.location.hash !== modalHash) {
      AppState.lastHashHandled = modalHash;
      history.pushState(null, '', modalHash);
    }

    // Option A Demo Safeguard: Zero backend calls for demo previews
    if (isKnownDemo) {
      AppState.lastTrackedViewKey = '';
      populateModalContent(cachedCandidate);
      renderModalRelated(cachedCandidate);
      return;
    }

    // Live / Unknown ID: render immediate progressive preview if cached, otherwise loading panel
    if (cachedCandidate) {
      populateModalContent(cachedCandidate, { isRefreshing: true });
    } else {
      DOM.modalBreadcrumbCategory.textContent = 'Archive';
      DOM.modalBreadcrumbTitle.textContent = 'Loading...';
      setModalViewMode('state');
      renderSectionEmpty(DOM.modalStatePanel, {
        kanji: '画',
        title: 'Loading Wallpaper Details...',
        message: 'Fetching artwork metadata and available download resolutions from the archive.'
      });
    }
    if (DOM.modalRelatedGrid) {
      renderSectionSkeletons(DOM.modalRelatedGrid, 'masonry', 4);
    }

    try {
      const raw = await AnimeWallAPI.wallpapers.get(wallpaperId);
      if (reqSeq !== AppState.modalRequestSeq || !DOM.modal.classList.contains('open')) return;

      const freshWallpaper = normalizeWallpaper(raw);
      if (!freshWallpaper) {
        throw { status: 404, message: 'Wallpaper not found.' };
      }

      populateModalContent(freshWallpaper, { isRefreshing: false });

      // Fire-and-forget view tracking once per open modal session (never duplicated on retry/re-render)
      const viewTargetId = freshWallpaper.public_id || freshWallpaper.id;
      if (viewTargetId && AppState.lastTrackedViewKey !== viewTargetId) {
        AppState.lastTrackedViewKey = viewTargetId;
        AnimeWallAPI.wallpapers.recordView(viewTargetId).catch(function () {});
      }

      // Fetch live related artworks from backend
      loadModalRelatedLive(viewTargetId, relSeq);
    } catch (err) {
      if (reqSeq !== AppState.modalRequestSeq || !DOM.modal.classList.contains('open')) return;

      AppState.modalWallpaperObj = null;
      setModalViewMode('state');

      if (err && err.status === 404) {
        DOM.modalBreadcrumbCategory.textContent = 'Archive';
        DOM.modalBreadcrumbTitle.textContent = 'Not Found';
        renderSectionEmpty(DOM.modalStatePanel, {
          kanji: '無',
          title: 'Wallpaper Not Found',
          message: `We could not find a wallpaper matching "${wallpaperId}".`,
          actionLabel: 'Close Modal',
          onAction: function () { closeModal(true); }
        });
      } else {
        DOM.modalBreadcrumbCategory.textContent = 'Archive';
        DOM.modalBreadcrumbTitle.textContent = 'Connection Error';
        renderSectionError(DOM.modalStatePanel, {
          title: 'Could Not Load Wallpaper Details',
          message: (err && err.message) || 'Failed to load artwork metadata from the server.',
          onRetry: function () { openWallpaperModal(wallpaperId); }
        });
      }
    }
  }

  function closeModal(restoreHash = true) {
    if (!DOM.modal.classList.contains('open')) return;

    AppState.modalRequestSeq++;
    AppState.relatedRequestSeq++;
    DOM.modal.classList.remove('open');
    DOM.modal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
    AppState.currentWallpaperId = null;
    AppState.modalWallpaperObj = null;
    AppState.lastTrackedViewKey = '';

    if (restoreHash) {
      let targetHash = `#${AppState.currentView}`;
      if (AppState.currentView === 'explore') {
        targetHash = getExploreTargetHash();
      } else if (AppState.currentView === 'collection-detail' && AppState.currentCollectionSlug) {
        targetHash = `#collection/${AppState.currentCollectionSlug}`;
      }
      AppState.lastHashHandled = targetHash;
      history.pushState(null, '', targetHash);
    }
  }

  function syncModalFavoriteState(wallpaperObj) {
    if (!AppState.currentWallpaperId) return;
    const wallpaper = wallpaperObj || findWallpaperById(AppState.currentWallpaperId);
    if (wallpaper && wallpaper._isDemoPreview) {
      DOM.modalFavToggleBtn.classList.remove('active');
      DOM.modalFavToggleBtn.querySelector('svg').setAttribute('fill', 'none');
      DOM.modalFavToggleBtn.disabled = true;
      DOM.modalFavText.textContent = 'Demo Preview Only';
      return;
    }

    DOM.modalFavToggleBtn.disabled = false;
    const isFav = isWallpaperFavorited(AppState.currentWallpaperId);
    if (isFav) {
      DOM.modalFavToggleBtn.classList.add('active');
      DOM.modalFavToggleBtn.querySelector('svg').setAttribute('fill', 'currentColor');
      DOM.modalFavText.textContent = 'Saved in Favorites';
    } else {
      DOM.modalFavToggleBtn.classList.remove('active');
      DOM.modalFavToggleBtn.querySelector('svg').setAttribute('fill', 'none');
      DOM.modalFavText.textContent = 'Save to Favorites';
    }
  }

  function toggleModalFavorite() {
    if (!AppState.currentWallpaperId) return;
    toggleFavorite(AppState.currentWallpaperId);
  }

  function copyWallpaperLink() {
    if (!AppState.currentWallpaperId) return;
    const url = `${window.location.origin}${window.location.pathname}#wallpaper/${AppState.currentWallpaperId}`;
    navigator.clipboard.writeText(url).then(() => {
      showToast('Artwork link copied to clipboard!', 'success');
    }).catch(() => {
      showToast('Link copied to clipboard', 'info');
    });
  }

  function copyColorHex(hex) {
    navigator.clipboard.writeText(hex).then(() => {
      showToast(`Copied color ${hex} to clipboard!`, 'info');
    });
  }

  function createModalRelatedCardElement(w) {
    const isDemo = !!w._isDemoPreview;
    const card = document.createElement('div');
    card.className = `wallpaper-card${isDemo ? ' is-demo-preview' : ''}`;
    card.style.marginBottom = '0';
    card.addEventListener('click', function () { openWallpaperModal(w.id); });

    const wrap = document.createElement('div');
    wrap.className = 'wallpaper-media-wrap';
    wrap.style.aspectRatio = '16/10';
    const imgUrl = w.thumb || w.image;
    if (isSafeUrl(imgUrl)) {
      const img = document.createElement('img');
      img.src = imgUrl;
      img.alt = isDemo ? `${w.title} (Demo Preview)` : w.title;
      img.className = 'wallpaper-img';
      img.loading = 'lazy';
      img.addEventListener('error', function () {
        if (img.parentNode) img.replaceWith(createMediaFallbackNode('絵'));
      }, { once: true });
      wrap.appendChild(img);
    } else {
      wrap.appendChild(createMediaFallbackNode('絵'));
    }

    if (isDemo) {
      const demoBadge = document.createElement('div');
      demoBadge.className = 'card-floating-badge badge-demo-preview';
      demoBadge.textContent = 'Demo Preview';
      wrap.appendChild(demoBadge);
    }

    const info = document.createElement('div');
    info.className = 'wallpaper-info';
    info.style.padding = '0.75rem 1rem';
    const titleEl = document.createElement('h4');
    titleEl.className = 'wallpaper-title';
    titleEl.style.fontSize = '0.875rem';
    titleEl.textContent = w.title;
    const animeEl = document.createElement('span');
    animeEl.style.fontSize = '0.75rem';
    animeEl.style.color = 'var(--text-secondary)';
    animeEl.textContent = isDemo ? 'Demo Visual Preview' : w.anime;
    info.append(titleEl, animeEl);

    card.append(wrap, info);
    return card;
  }

  async function loadModalRelatedLive(publicId, relSeq) {
    if (!DOM.modalRelatedGrid || !publicId) return;
    renderSectionSkeletons(DOM.modalRelatedGrid, 'masonry', 4);

    try {
      const rawRelated = await AnimeWallAPI.wallpapers.related(publicId, 4);
      if (relSeq !== AppState.relatedRequestSeq || !DOM.modal.classList.contains('open')) return;

      const normalized = normalizeWallpapersList(rawRelated);
      const seenIds = new Set([publicId]);
      const related = normalized.filter((w) => {
        if (!w || seenIds.has(w.id)) return false;
        seenIds.add(w.id);
        return true;
      }).slice(0, 4);

      DOM.modalRelatedGrid.textContent = '';
      if (related.length === 0) {
        const emptyWrap = document.createElement('div');
        emptyWrap.className = 'modal-related-state';
        renderSectionEmpty(emptyWrap, {
          kanji: '関',
          title: 'No Related Artworks Yet',
          message: 'No related live artworks are in the archive yet.'
        });
        DOM.modalRelatedGrid.appendChild(emptyWrap);
        return;
      }

      const frag = document.createDocumentFragment();
      related.forEach((w) => frag.appendChild(createModalRelatedCardElement(w)));
      DOM.modalRelatedGrid.appendChild(frag);
    } catch (err) {
      if (relSeq !== AppState.relatedRequestSeq || !DOM.modal.classList.contains('open')) return;
      DOM.modalRelatedGrid.textContent = '';
      const errWrap = document.createElement('div');
      errWrap.className = 'modal-related-state';
      renderSectionError(errWrap, {
        title: 'Could Not Load Related Artworks',
        message: (err && err.message) || 'Failed to load related wallpapers.',
        onRetry: function () {
          loadModalRelatedLive(publicId, ++AppState.relatedRequestSeq);
        }
      });
      DOM.modalRelatedGrid.appendChild(errWrap);
    }
  }

  function renderModalRelated(currentWallpaper) {
    if (!DOM.modalRelatedGrid) return;
    DOM.modalRelatedGrid.textContent = '';

    // Demo previews strictly relate to other demo previews — zero live/demo cross-pollution or API calls
    const pool = getDemoWallpapers();
    let related = pool.filter(w => w.id !== currentWallpaper.id && w.category === currentWallpaper.category);
    if (related.length < 4) {
      const remaining = pool.filter(w => w.id !== currentWallpaper.id && !related.includes(w));
      related = [...related, ...remaining];
    }
    related = related.slice(0, 4);

    if (related.length === 0) {
      const emptyNote = document.createElement('p');
      emptyNote.className = 'modal-related-state';
      emptyNote.style.fontSize = '0.8125rem';
      emptyNote.style.color = 'var(--text-muted)';
      emptyNote.textContent = 'No related preview artworks available.';
      DOM.modalRelatedGrid.appendChild(emptyNote);
      return;
    }

    const frag = document.createDocumentFragment();
    related.forEach((w) => frag.appendChild(createModalRelatedCardElement(w)));
    DOM.modalRelatedGrid.appendChild(frag);
  }

  // ========================================================================
  // Direct Download Engine (Signed Download Variant Flow)
  // ========================================================================
  function getExtensionFromContentType(contentType) {
    if (typeof contentType !== 'string') return 'webp';
    const lower = contentType.toLowerCase();
    if (lower.includes('png')) return 'png';
    if (lower.includes('jpeg') || lower.includes('jpg')) return 'jpg';
    if (lower.includes('webp')) return 'webp';
    return 'webp';
  }

  function resolveDownloadSpec(wallpaper, preferredVariant) {
    const availableAssets = getAvailableDownloadAssets(wallpaper);
    if (availableAssets.length === 0) return null;
    const chosenAsset = (preferredVariant && availableAssets.find((a) => a.variant === preferredVariant)) ||
      availableAssets.find((a) => a.variant === 'original') ||
      availableAssets[0];
    const cleanTitle = (wallpaper.title || 'Wallpaper').replace(/[^a-zA-Z0-9]+/g, '_').replace(/^_+|_+$/g, '') || 'Wallpaper';
    const ext = getExtensionFromContentType(chosenAsset.content_type);
    return {
      variant: chosenAsset.variant,
      fileName: `AnimeWall_${cleanTitle}_${chosenAsset.variant}.${ext}`,
      label: VARIANT_DISPLAY_LABELS[chosenAsset.variant] || chosenAsset.variant.toUpperCase()
    };
  }

  async function downloadWallpaperWithSignedUrl(wallpaper, spec) {
    const publicId = wallpaper.public_id || wallpaper.id;
    const downloadMeta = await AnimeWallAPI.wallpapers.requestDownload(publicId, spec.variant);
    const signedUrl = downloadMeta && downloadMeta.download_url;
    if (!isSafeUrl(signedUrl)) {
      throw new Error('Server did not return a valid download link.');
    }
    await downloadFile(signedUrl, spec.fileName);
  }

  async function triggerWallpaperDownload() {
    if (!AppState.currentWallpaperId) return;
    const wallpaper = AppState.modalWallpaperObj || findWallpaperById(AppState.currentWallpaperId);
    if (!wallpaper) return;
    if (wallpaper._isDemoPreview) {
      showToast('Downloads are disabled for demo previews.', 'info');
      return;
    }

    const selectedVariant = DOM.modalDownloadResSelect ? DOM.modalDownloadResSelect.value : '';
    const spec = resolveDownloadSpec(wallpaper, selectedVariant);
    if (!spec) {
      showToast('No downloadable variants are available for this wallpaper.', 'info');
      return;
    }

    const dlBtn = DOM.modalDownloadBtn;
    const dlSpan = dlBtn ? dlBtn.querySelector('span') : null;
    if (dlBtn) dlBtn.disabled = true;
    if (dlSpan) dlSpan.textContent = 'Preparing Download...';

    try {
      showToast(`Downloading "${wallpaper.title}" (${spec.label})...`, 'success');
      await downloadWallpaperWithSignedUrl(wallpaper, spec);
    } catch (err) {
      showToast((err && err.message) || 'Download failed. Please try again.', 'error');
    } finally {
      if (dlBtn && DOM.modal && DOM.modal.classList.contains('open')) {
        const current = AppState.modalWallpaperObj || findWallpaperById(AppState.currentWallpaperId);
        const stillLive = current && !current._isDemoPreview && getAvailableDownloadAssets(current).length > 0;
        dlBtn.disabled = !stillLive;
        if (dlSpan) dlSpan.textContent = stillLive ? 'Download Wallpaper' : 'Download Unavailable';
      }
    }
  }

  async function downloadFile(url, fileName) {
    const res = await fetch(url);
    if (!res.ok) {
      throw new Error(`Download failed or link expired (HTTP ${res.status}).`);
    }
    const blob = await res.blob();
    const blobUrl = window.URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.style.display = 'none';
    a.href = blobUrl;
    a.download = fileName;
    document.body.appendChild(a);
    a.click();
    setTimeout(() => {
      window.URL.revokeObjectURL(blobUrl);
      if (a.parentNode) document.body.removeChild(a);
    }, 300);
  }

  // ========================================================================
  // Quick Search Command Palette (Ctrl + K) — Server Search + Navigation
  // ========================================================================
  const COMMAND_SHORTCUTS = [
    { id: 'nav-explore', title: 'Explore Archive', subtitle: 'Browse & filter all wallpapers', kanji: '探', hash: '#explore', keywords: 'explore search browse archive filter gallery' },
    { id: 'nav-categories', title: 'Aesthetic Categories', subtitle: 'Explore by mood & visual theme', kanji: '分', hash: '#categories', keywords: 'categories styles aesthetics themes' },
    { id: 'nav-collections', title: 'Themed Collections', subtitle: 'Hand-curated editorial stories', kanji: '集', hash: '#collections', keywords: 'collections curated series stories' },
    { id: 'nav-favorites', title: 'Saved Favorites', subtitle: 'View your personal sanctuary', kanji: '心', hash: '#favorites', keywords: 'favorites saved library likes heart' },
    { id: 'nav-about', title: 'About & Contact', subtitle: 'Philosophy, creator & links', kanji: '理', hash: '#about', keywords: 'about contact stoicdot links' },
    { id: 'act-theme', title: 'Toggle Light / Sumi Night Theme', subtitle: 'Switch visual color mode', kanji: '夜', action: toggleTheme, keywords: 'theme dark light sumi washi mode' }
  ];

  function openCommandPalette() {
    if (!DOM.commandPaletteModal || !DOM.commandPaletteInput) return;
    DOM.commandPaletteModal.classList.add('open');
    DOM.commandPaletteModal.setAttribute('aria-hidden', 'false');
    DOM.commandPaletteInput.value = '';
    AppState.commandLastQuery = null;
    AppState.commandSelectedIndex = -1;
    handleCommandQuery('');
    DOM.commandPaletteInput.focus();
  }

  function closeCommandPalette() {
    if (!DOM.commandPaletteModal) return;
    if (AppState.commandSearchTimer) {
      clearTimeout(AppState.commandSearchTimer);
      AppState.commandSearchTimer = null;
    }
    AppState.commandRequestSeq++;
    DOM.commandPaletteModal.classList.remove('open');
    DOM.commandPaletteModal.setAttribute('aria-hidden', 'true');
  }

  function getMatchingCommandShortcuts(queryLower) {
    if (!queryLower) return COMMAND_SHORTCUTS.slice(0, 4);
    return COMMAND_SHORTCUTS.filter((sc) =>
      sc.title.toLowerCase().includes(queryLower) ||
      sc.subtitle.toLowerCase().includes(queryLower) ||
      sc.keywords.includes(queryLower)
    );
  }

  function getMatchingDemoCommandWallpapers(queryLower, liveSeenIds) {
    if (!SHOW_DEMO_SHOWCASE) return [];
    let demos = getDemoWallpapers().filter((w) => !liveSeenIds.has(w.id));
    if (queryLower) {
      demos = demos.filter((w) => {
        const fields = [w.title || '', w.category || '', ...(Array.isArray(w.tags) ? w.tags : [])];
        return fields.some((val) => val.toLowerCase().includes(queryLower));
      });
    }
    return demos.slice(0, 4);
  }

  function renderCommandResults(liveMatches, rawQuery, options) {
    if (!DOM.commandResultsList) return;
    const isLoading = !!(options && options.loading);
    const searchError = options && options.error;
    const q = (rawQuery || '').toLowerCase().trim();

    const liveItems = Array.isArray(liveMatches) ? liveMatches : [];
    const liveSeenIds = new Set(liveItems.map((w) => w.id));
    const shortcuts = getMatchingCommandShortcuts(q);
    const demoItems = getMatchingDemoCommandWallpapers(q, liveSeenIds);

    DOM.commandResultsList.textContent = '';
    AppState.commandItems = [];
    const frag = document.createDocumentFragment();

    const addGroupLabel = function (text) {
      const lbl = document.createElement('div');
      lbl.className = 'command-group-label';
      lbl.textContent = text;
      frag.appendChild(lbl);
    };

    const registerItem = function (itemEl, onExecute) {
      const idx = AppState.commandItems.length;
      itemEl.dataset.cmdIdx = String(idx);
      itemEl.setAttribute('role', 'option');
      itemEl.addEventListener('click', function () { onExecute(); });
      itemEl.addEventListener('mouseenter', function () { updateCommandSelection(idx); });
      AppState.commandItems.push({ el: itemEl, execute: onExecute });
      frag.appendChild(itemEl);
    };

    // 1. Live Archive Section
    if (isLoading) {
      addGroupLabel('Live Archive Search');
      const loadingMsg = document.createElement('div');
      loadingMsg.style.padding = '0.75rem 0.875rem';
      loadingMsg.style.fontSize = '0.8125rem';
      loadingMsg.style.color = 'var(--text-muted)';
      loadingMsg.textContent = `Searching archive for "${rawQuery.trim()}"...`;
      frag.appendChild(loadingMsg);
    } else if (searchError) {
      addGroupLabel('Live Archive Search');
      const errMsg = document.createElement('div');
      errMsg.style.padding = '0.75rem 0.875rem';
      errMsg.style.fontSize = '0.8125rem';
      errMsg.style.color = 'var(--accent-red)';
      errMsg.textContent = 'Could not reach live archive search right now.';
      frag.appendChild(errMsg);
    } else if (liveItems.length > 0) {
      addGroupLabel('Live Archive');
      liveItems.slice(0, 6).forEach((w) => {
        const item = document.createElement('div');
        item.className = 'command-result-item';
        const thumbUrl = w.thumb || w.image;
        if (isSafeUrl(thumbUrl)) {
          const img = document.createElement('img');
          img.src = thumbUrl;
          img.alt = w.title;
          img.className = 'command-result-thumb';
          item.appendChild(img);
        }
        const info = document.createElement('div');
        info.className = 'command-result-info';
        const titleEl = document.createElement('span');
        titleEl.className = 'command-result-title';
        titleEl.textContent = w.title;
        const subEl = document.createElement('span');
        subEl.className = 'command-result-sub';
        subEl.textContent = `${w.anime} • ${w.category}`;
        info.append(titleEl, subEl);

        const badge = document.createElement('span');
        badge.className = 'command-result-badge is-live';
        badge.textContent = 'Live';

        item.append(info, badge);
        registerItem(item, function () { selectCommandItem(w.id); });
      });
    }

    // 2. Quick Navigation Shortcuts
    if (shortcuts.length > 0) {
      addGroupLabel('Navigation Shortcuts');
      shortcuts.forEach((sc) => {
        const item = document.createElement('div');
        item.className = 'command-result-item';

        const icon = document.createElement('span');
        icon.className = 'command-shortcut-icon';
        icon.setAttribute('aria-hidden', 'true');
        icon.textContent = sc.kanji;

        const info = document.createElement('div');
        info.className = 'command-result-info';
        const titleEl = document.createElement('span');
        titleEl.className = 'command-result-title';
        titleEl.textContent = sc.title;
        const subEl = document.createElement('span');
        subEl.className = 'command-result-sub';
        subEl.textContent = sc.subtitle;
        info.append(titleEl, subEl);

        const badge = document.createElement('span');
        badge.className = 'command-result-badge';
        badge.textContent = sc.hash ? 'Jump' : 'Action';

        item.append(icon, info, badge);
        registerItem(item, function () {
          closeCommandPalette();
          if (typeof sc.action === 'function') {
            sc.action();
          } else if (sc.hash) {
            window.location.hash = sc.hash;
          }
        });
      });
    }

    // 3. Option A Demo Preview Results (strictly isolated & labeled)
    if (demoItems.length > 0) {
      addGroupLabel('Demo Previews (Visual Showcase Only)');
      demoItems.forEach((w) => {
        const item = document.createElement('div');
        item.className = 'command-result-item';
        const thumbUrl = w.thumb || w.image;
        if (isSafeUrl(thumbUrl)) {
          const img = document.createElement('img');
          img.src = thumbUrl;
          img.alt = `${w.title} (Demo Preview)`;
          img.className = 'command-result-thumb';
          item.appendChild(img);
        }
        const info = document.createElement('div');
        info.className = 'command-result-info';
        const titleEl = document.createElement('span');
        titleEl.className = 'command-result-title';
        titleEl.textContent = w.title;
        const subEl = document.createElement('span');
        subEl.className = 'command-result-sub';
        subEl.textContent = `Demo Preview • ${w.category}`;
        info.append(titleEl, subEl);

        const badge = document.createElement('span');
        badge.className = 'command-result-badge is-demo';
        badge.textContent = 'Demo Preview';

        item.append(info, badge);
        registerItem(item, function () { selectCommandItem(w.id); });
      });
    }

    if (AppState.commandItems.length === 0 && !isLoading && !searchError) {
      const empty = document.createElement('div');
      empty.style.padding = '1.5rem';
      empty.style.textAlign = 'center';
      empty.style.color = 'var(--text-muted)';
      empty.style.fontSize = '0.875rem';
      empty.textContent = q ? `No matching wallpapers or shortcuts found for "${rawQuery.trim()}"` : 'No items available right now.';
      frag.appendChild(empty);
    }

    DOM.commandResultsList.appendChild(frag);
    updateCommandSelection(AppState.commandItems.length > 0 ? 0 : -1);
  }

  function updateCommandSelection(nextIdx) {
    if (!Array.isArray(AppState.commandItems) || AppState.commandItems.length === 0) {
      AppState.commandSelectedIndex = -1;
      return;
    }
    const clamped = Math.max(0, Math.min(nextIdx, AppState.commandItems.length - 1));
    AppState.commandSelectedIndex = clamped;
    AppState.commandItems.forEach((entry, idx) => {
      const selected = idx === clamped;
      entry.el.classList.toggle('selected', selected);
      entry.el.setAttribute('aria-selected', selected ? 'true' : 'false');
    });
    const current = AppState.commandItems[clamped];
    if (current && current.el && typeof current.el.scrollIntoView === 'function') {
      current.el.scrollIntoView({ block: 'nearest' });
    }
  }

  async function handleCommandQuery(rawQuery) {
    const trimmed = (rawQuery || '').trim();
    if (trimmed === AppState.commandLastQuery) return;
    AppState.commandLastQuery = trimmed;

    const reqSeq = ++AppState.commandRequestSeq;

    if (!trimmed) {
      const cachedLive = Array.from(AppState.liveWallpapersMap.values()).filter((w) => w._isLive).slice(0, 4);
      renderCommandResults(cachedLive, '', { loading: false });
      return;
    }

    // Immediate local feedback while live server query runs
    const cachedMatches = Array.from(AppState.liveWallpapersMap.values()).filter((w) => {
      if (!w._isLive) return false;
      const lower = trimmed.toLowerCase();
      return [w.title, w.anime, w.category, w.artist].some((v) => v && v.toLowerCase().includes(lower));
    });
    renderCommandResults(cachedMatches, trimmed, { loading: true });

    try {
      const res = await AnimeWallAPI.wallpapers.list({ search: trimmed, page_size: 6, sort: 'popular' });
      if (reqSeq !== AppState.commandRequestSeq || !DOM.commandPaletteModal.classList.contains('open')) return;
      const liveResults = normalizeWallpapersList(res && res.data);
      renderCommandResults(liveResults, trimmed, { loading: false });
    } catch (err) {
      if (reqSeq !== AppState.commandRequestSeq || !DOM.commandPaletteModal.classList.contains('open')) return;
      renderCommandResults(cachedMatches, trimmed, { loading: false, error: err });
    }
  }

  function selectCommandItem(wallpaperId) {
    closeCommandPalette();
    openWallpaperModal(wallpaperId);
  }

  // ========================================================================
  // Toast Notifications (XSS-Safe DOM Construction)
  // ========================================================================
  function showToast(message, type = 'info') {
    if (!DOM.toastContainer) return;
    const toast = document.createElement('div');
    toast.className = 'toast toast-accent';

    const mark = document.createElement('div');
    mark.className = 'hanko-mini';
    mark.style.cssText = 'width:16px;height:16px;font-size:0.625rem;background:var(--accent-red);color:#FFF;border-radius:2px;display:flex;align-items:center;justify-content:center;font-family:var(--font-serif);flex-shrink:0;';
    mark.textContent = '印';

    const msgSpan = document.createElement('span');
    msgSpan.textContent = String(message || '');

    toast.append(mark, msgSpan);
    DOM.toastContainer.appendChild(toast);

    setTimeout(() => {
      toast.style.opacity = '0';
      toast.style.transform = 'translateY(10px)';
      toast.style.transition = 'all 0.25s ease';
      setTimeout(() => {
        if (toast.parentNode) {
          DOM.toastContainer.removeChild(toast);
        }
      }, 250);
    }, 3200);
  }

  // ========================================================================
  // Event Listeners Setup
  // ========================================================================
  function setupEventListeners() {
    // Hash & History Routing (supports Back/Forward for #explore?... filters)
    window.addEventListener('hashchange', onRouteChange);
    window.addEventListener('popstate', onRouteChange);

    // Mobile Hamburger
    DOM.mobileToggleBtn.addEventListener('click', () => {
      DOM.mobileDrawer.classList.toggle('open');
    });

    // Theme Toggle
    DOM.themeToggleBtn.addEventListener('click', toggleTheme);

    // User Profile Action — opens auth modal (guest) or dropdown (logged in)
    DOM.userProfileBtn.addEventListener('click', function (e) {
      e.stopPropagation();
      if (typeof AnimeWallAuth !== 'undefined' && AnimeWallAuth.isLoggedIn()) {
        toggleUserDropdown();
      } else {
        openAuthModal('login');
      }
    });

    // Modal Close Button & Backdrop
    DOM.modalCloseBtn.addEventListener('click', () => closeModal(true));
    DOM.modal.addEventListener('click', (e) => {
      if (e.target === DOM.modal) closeModal(true);
    });

    if (DOM.collectionBackBtn) {
      DOM.collectionBackBtn.addEventListener('click', () => {
        AppState.lastHashHandled = '#collections';
        history.pushState(null, '', '#collections');
        switchView('collections');
      });
    }

    // Zoom Toggle Button
    DOM.modalZoomBtn.addEventListener('click', () => {
      if (DOM.modalPreviewImg.src) {
        window.open(DOM.modalPreviewImg.src, '_blank');
      }
    });

    // Explore Server-Side Search (400 ms debounce + trimmed dedup)
    DOM.exploreSearchInput.addEventListener('input', (e) => {
      const nextVal = e.target.value;
      const trimmedNext = nextVal.trim();
      AppState.searchQuery = nextVal;
      DOM.exploreSearchClear.style.display = nextVal ? 'flex' : 'none';

      if (AppState.exploreSearchTimer) {
        clearTimeout(AppState.exploreSearchTimer);
        AppState.exploreSearchTimer = null;
      }

      if (trimmedNext === AppState.lastExecutedSearch) {
        return;
      }

      AppState.exploreSearchTimer = setTimeout(() => {
        AppState.exploreSearchTimer = null;
        syncExploreUrlHash({ replace: false });
        fetchExploreWallpapers({ page: 1, append: false });
      }, 400);
    });

    DOM.exploreSearchClear.addEventListener('click', () => {
      if (AppState.exploreSearchTimer) {
        clearTimeout(AppState.exploreSearchTimer);
        AppState.exploreSearchTimer = null;
      }
      const hadSearch = AppState.lastExecutedSearch !== '';
      AppState.searchQuery = '';
      AppState.lastExecutedSearch = '';
      DOM.exploreSearchInput.value = '';
      DOM.exploreSearchClear.style.display = 'none';
      if (hadSearch) {
        syncExploreUrlHash({ replace: false });
        fetchExploreWallpapers({ page: 1, append: false });
      }
    });

    // Explore Filter Dropdowns
    DOM.filterAnimeSelect.addEventListener('change', (e) => {
      AppState.selectedAnime = e.target.value;
      syncExploreUrlHash({ replace: false });
      fetchExploreWallpapers({ page: 1, append: false });
    });

    DOM.filterResolutionSelect.addEventListener('change', (e) => {
      AppState.selectedResolution = e.target.value;
      syncExploreUrlHash({ replace: false });
      fetchExploreWallpapers({ page: 1, append: false });
    });

    DOM.filterOrientationSelect.addEventListener('change', (e) => {
      AppState.selectedOrientation = e.target.value;
      syncExploreUrlHash({ replace: false });
      fetchExploreWallpapers({ page: 1, append: false });
    });

    DOM.filterSortSelect.addEventListener('change', (e) => {
      AppState.selectedSort = e.target.value;
      syncExploreUrlHash({ replace: false });
      fetchExploreWallpapers({ page: 1, append: false });
    });

    if (DOM.exploreLoadMoreBtn) {
      DOM.exploreLoadMoreBtn.addEventListener('click', () => {
        fetchExploreWallpapers({ page: AppState.explorePage + 1, append: true, force: true });
      });
    }

    DOM.clearAllFiltersBtn.addEventListener('click', clearFilters);

    const exploreEmptyResetBtn = document.getElementById('explore-empty-reset-btn');
    if (exploreEmptyResetBtn) {
      exploreEmptyResetBtn.addEventListener('click', clearFilters);
    }

    const newsletterForm = document.getElementById('newsletter-form');
    if (newsletterForm) {
      newsletterForm.addEventListener('submit', (e) => {
        e.preventDefault();
        handleNewsletter(newsletterForm);
      });
    }

    const favDownloadAllBtn = document.getElementById('fav-download-all-btn');
    if (favDownloadAllBtn) {
      favDownloadAllBtn.addEventListener('click', downloadAllFavorites);
    }

    const favClearAllBtn = document.getElementById('fav-clear-all-btn');
    if (favClearAllBtn) {
      favClearAllBtn.addEventListener('click', clearAllFavorites);
    }

    const modalBreadcrumbGallery = document.getElementById('modal-breadcrumb-gallery');
    if (modalBreadcrumbGallery) {
      modalBreadcrumbGallery.addEventListener('click', () => closeModal());
    }

    const modalDownloadBtn = document.getElementById('modal-download-btn');
    if (modalDownloadBtn) {
      modalDownloadBtn.addEventListener('click', triggerWallpaperDownload);
    }

    const modalFavToggleBtn = document.getElementById('modal-fav-toggle-btn');
    if (modalFavToggleBtn) {
      modalFavToggleBtn.addEventListener('click', toggleModalFavorite);
    }

    const modalShareBtn = document.getElementById('modal-share-btn');
    if (modalShareBtn) {
      modalShareBtn.addEventListener('click', copyWallpaperLink);
    }

    if (DOM.favLoginSyncBtn) {
      DOM.favLoginSyncBtn.addEventListener('click', function () {
        openAuthModal('login');
      });
    }

    // Command Palette Trigger & Debounced Server Search
    DOM.searchOpenBtn.addEventListener('click', openCommandPalette);
    DOM.commandPaletteModal.addEventListener('click', (e) => {
      if (e.target === DOM.commandPaletteModal) closeCommandPalette();
    });

    DOM.commandPaletteInput.addEventListener('input', (e) => {
      const nextVal = e.target.value;
      const trimmed = nextVal.trim();
      if (AppState.commandSearchTimer) {
        clearTimeout(AppState.commandSearchTimer);
        AppState.commandSearchTimer = null;
      }
      if (!trimmed) {
        handleCommandQuery('');
        return;
      }
      if (trimmed === AppState.commandLastQuery) return;
      AppState.commandSearchTimer = setTimeout(() => {
        AppState.commandSearchTimer = null;
        handleCommandQuery(nextVal);
      }, 280);
    });

    DOM.commandPaletteInput.addEventListener('keydown', (e) => {
      if (!DOM.commandPaletteModal.classList.contains('open')) return;
      if (e.key === 'ArrowDown') {
        e.preventDefault();
        updateCommandSelection(AppState.commandSelectedIndex + 1);
      } else if (e.key === 'ArrowUp') {
        e.preventDefault();
        updateCommandSelection(AppState.commandSelectedIndex - 1);
      } else if (e.key === 'Enter') {
        if (AppState.commandSelectedIndex >= 0 && AppState.commandItems[AppState.commandSelectedIndex]) {
          e.preventDefault();
          AppState.commandItems[AppState.commandSelectedIndex].execute();
        }
      }
    });

    // Global Keyboard Shortcuts
    window.addEventListener('keydown', (e) => {
      // Ctrl + K or Cmd + K: Quick Search
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (DOM.commandPaletteModal.classList.contains('open')) {
          closeCommandPalette();
        } else {
          openCommandPalette();
        }
        return;
      }

      // Escape: Close Modals
      if (e.key === 'Escape') {
        if (DOM.authModal && DOM.authModal.classList.contains('open')) {
          closeAuthModal();
          return;
        }
        if (DOM.userDropdown && DOM.userDropdown.style.display === 'block') {
          closeUserDropdown();
          return;
        }
        if (DOM.commandPaletteModal.classList.contains('open')) {
          closeCommandPalette();
          return;
        }
        if (DOM.modal.classList.contains('open')) {
          closeModal(true);
          return;
        }
        if (DOM.mobileDrawer.classList.contains('open')) {
          DOM.mobileDrawer.classList.remove('open');
          return;
        }
      }

      // Left / Right arrow navigation when wallpaper modal is open
      if (DOM.modal.classList.contains('open')) {
        const wallpapers = getFilteredWallpapers();
        if (AppState.activeModalIndex < 0 || wallpapers.length <= 1) return;

        if (e.key === 'ArrowRight') {
          e.preventDefault();
          let nextIdx = (AppState.activeModalIndex + 1) % wallpapers.length;
          openWallpaperModal(wallpapers[nextIdx].id);
        } else if (e.key === 'ArrowLeft') {
          e.preventDefault();
          let prevIdx = (AppState.activeModalIndex - 1 + wallpapers.length) % wallpapers.length;
          openWallpaperModal(wallpapers[prevIdx].id);
        }
      }
    });

    // Home Section Trending "View All" Link
    const trendingViewAll = document.getElementById('home-trending-view-all');
    if (trendingViewAll) {
      trendingViewAll.addEventListener('click', (e) => {
        e.preventDefault();
        window.location.hash = '#explore?sort=trending';
      });
    }

    // Home Section Latest "View All" Link
    const latestViewAll = document.getElementById('home-latest-view-all');
    if (latestViewAll) {
      latestViewAll.addEventListener('click', (e) => {
        e.preventDefault();
        window.location.hash = '#explore?sort=latest';
      });
    }
  }

  // Newsletter Submission Handler
  async function handleNewsletter(form) {
    const input = form.querySelector('input[type="email"]');
    const submitBtn = form.querySelector('button[type="submit"]');
    const email = input ? input.value.trim() : '';
    if (!email) return;

    if (typeof AnimeWallAPI === 'undefined') {
      showToast(`Thank you for subscribing! Aesthetic updates sent to ${email}`, 'success');
      form.reset();
      return;
    }

    if (submitBtn) submitBtn.disabled = true;
    try {
      const res = await AnimeWallAPI.newsletter.subscribe({ email: email, consent: true });
      const msg = (res && res.message) ? res.message : `Subscribed ${email} to weekly curations!`;
      showToast(msg, 'success');
      form.reset();
    } catch (err) {
      showToast((err && err.message) || 'Could not subscribe right now. Please try again.', 'info');
    } finally {
      if (submitBtn) submitBtn.disabled = false;
    }
  }

  // Clear single filter index
  function clearFilterIndex(idx) {
    if (window._activeFilterClears && window._activeFilterClears[idx]) {
      window._activeFilterClears[idx]();
      syncExploreUrlHash({ replace: false });
      fetchExploreWallpapers({ page: 1, append: false, force: true });
    }
  }

  // ========================================================================
  // Authentication Modal, MFA Flow & User Dropdown Controller
  // ========================================================================

  // Strictly ephemeral in-memory MFA state (never written to localStorage/sessionStorage or logged)
  const _mfaState = {
    mode: 'login',
    challengeToken: null,
    pendingUser: null,
    enrollSecret: null,
    enrollUri: null,
    recoveryCodes: [],
    verifyUseRecovery: false,
    stepUpUseRecovery: false,
    stepUpResolve: null,
    stepUpReject: null,
  };

  function _wipeMfaEphemeralState(cancelStepUp) {
    _mfaState.challengeToken = null;
    _mfaState.pendingUser = null;
    _mfaState.enrollSecret = null;
    _mfaState.enrollUri = null;
    for (let i = 0; i < _mfaState.recoveryCodes.length; i += 1) {
      _mfaState.recoveryCodes[i] = '';
    }
    _mfaState.recoveryCodes = [];
    _mfaState.verifyUseRecovery = false;
    _mfaState.stepUpUseRecovery = false;

    if (DOM.mfaQrContainer) DOM.mfaQrContainer.textContent = '';
    if (DOM.mfaManualSecret) DOM.mfaManualSecret.textContent = '';
    if (DOM.mfaRecoveryCodesGrid) DOM.mfaRecoveryCodesGrid.textContent = '';
    if (DOM.mfaRecoveryAckCheckbox) DOM.mfaRecoveryAckCheckbox.checked = false;
    if (DOM.mfaRecoveryDoneBtn) DOM.mfaRecoveryDoneBtn.disabled = true;

    [
      DOM.mfaVerifyOtpInput,
      DOM.mfaVerifyRecoveryInput,
      DOM.mfaEnrollOtpInput,
      DOM.mfaStepupOtpInput,
      DOM.mfaStepupRecoveryInput,
    ].forEach(function (inputEl) {
      if (inputEl) inputEl.value = '';
    });

    if (DOM.mfaVerifySubmitBtn) DOM.mfaVerifySubmitBtn.disabled = false;
    if (DOM.mfaEnrollSubmitBtn) DOM.mfaEnrollSubmitBtn.disabled = false;
    if (DOM.mfaStepupSubmitBtn) DOM.mfaStepupSubmitBtn.disabled = false;

    if (cancelStepUp && typeof _mfaState.stepUpReject === 'function') {
      const rejectFn = _mfaState.stepUpReject;
      _mfaState.stepUpResolve = null;
      _mfaState.stepUpReject = null;
      rejectFn(new AnimeWallAPI.ApiError(403, 'STEP_UP_CANCELLED', 'Step-up MFA verification was cancelled.', null, null));
    }
  }

  function _setAuthModalView(mode, titleText) {
    _mfaState.mode = mode;
    const panels = [
      DOM.authLoginForm,
      DOM.authRegisterForm,
      DOM.authMfaVerifyForm,
      DOM.authMfaEnrollForm,
      DOM.authMfaRecoveryView,
      DOM.authMfaStepupForm,
      DOM.authMfaSecurityPanel,
    ];
    panels.forEach(function (panel) {
      if (panel) panel.style.display = 'none';
    });

    const showTabs = mode === 'login' || mode === 'register';
    if (DOM.authTabs) {
      DOM.authTabs.style.display = showTabs ? '' : 'none';
    }
    if (DOM.authModalTitle) {
      DOM.authModalTitle.textContent = titleText || 'Welcome to AnimeWall';
    }

    if (mode === 'login') {
      if (DOM.authTabLogin) DOM.authTabLogin.classList.add('active');
      if (DOM.authTabRegister) DOM.authTabRegister.classList.remove('active');
      if (DOM.authLoginForm) DOM.authLoginForm.style.display = '';
    } else if (mode === 'register') {
      if (DOM.authTabLogin) DOM.authTabLogin.classList.remove('active');
      if (DOM.authTabRegister) DOM.authTabRegister.classList.add('active');
      if (DOM.authRegisterForm) DOM.authRegisterForm.style.display = '';
    } else if (mode === 'mfa-verify') {
      if (DOM.authMfaVerifyForm) DOM.authMfaVerifyForm.style.display = '';
    } else if (mode === 'mfa-enroll') {
      if (DOM.authMfaEnrollForm) DOM.authMfaEnrollForm.style.display = '';
    } else if (mode === 'mfa-recovery') {
      if (DOM.authMfaRecoveryView) DOM.authMfaRecoveryView.style.display = '';
    } else if (mode === 'mfa-stepup') {
      if (DOM.authMfaStepupForm) DOM.authMfaStepupForm.style.display = '';
    } else if (mode === 'mfa-security') {
      if (DOM.authMfaSecurityPanel) DOM.authMfaSecurityPanel.style.display = '';
    }
  }

  function _openAuthModalBackdrop() {
    DOM.authModal.classList.add('open');
    DOM.authModal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
  }

  function openAuthModal(tab) {
    const targetTab = tab || 'login';
    _wipeMfaEphemeralState(true);
    switchAuthTab(targetTab);
    _openAuthModalBackdrop();
    if (targetTab === 'login' && DOM.loginEmail) {
      DOM.loginEmail.focus();
    } else if (DOM.registerUsername) {
      DOM.registerUsername.focus();
    }
  }

  function closeAuthModal() {
    _wipeMfaEphemeralState(true);
    DOM.authModal.classList.remove('open');
    DOM.authModal.setAttribute('aria-hidden', 'true');
    if (!DOM.modal.classList.contains('open')) {
      document.body.style.overflow = '';
    }
    clearAuthErrors();
  }

  function switchAuthTab(tab) {
    if (tab === 'login') {
      _setAuthModalView('login', 'Welcome to AnimeWall');
    } else {
      _setAuthModalView('register', 'Welcome to AnimeWall');
    }
    clearAuthErrors();
  }

  function clearAuthErrors() {
    var errorEls = [
      DOM.loginEmailError, DOM.loginPasswordError,
      DOM.registerUsernameError, DOM.registerEmailError, DOM.registerPasswordError,
      DOM.mfaVerifyCodeError, DOM.mfaVerifyRecoveryError,
      DOM.mfaEnrollOtpError, DOM.mfaStepupOtpError, DOM.mfaStepupRecoveryError,
    ];
    errorEls.forEach(function (el) {
      if (el) el.textContent = '';
    });
    var banners = [
      DOM.loginErrorBanner, DOM.registerErrorBanner,
      DOM.mfaVerifyErrorBanner, DOM.mfaEnrollErrorBanner,
      DOM.mfaStepupErrorBanner, DOM.mfaSecurityErrorBanner,
    ];
    banners.forEach(function (banner) {
      if (banner) {
        banner.textContent = '';
        banner.style.display = 'none';
      }
    });
    var inputs = [
      DOM.loginEmail, DOM.loginPassword,
      DOM.registerUsername, DOM.registerEmail, DOM.registerPassword,
      DOM.mfaVerifyOtpInput, DOM.mfaVerifyRecoveryInput,
      DOM.mfaEnrollOtpInput, DOM.mfaStepupOtpInput, DOM.mfaStepupRecoveryInput,
    ];
    inputs.forEach(function (el) {
      if (el) el.classList.remove('error');
    });
  }

  function setButtonSubmitting(btn, loading) {
    if (!btn) return;
    btn.disabled = loading;
    var textEl = btn.querySelector('.auth-submit-text');
    var spinnerEl = btn.querySelector('.auth-submit-spinner');
    if (textEl) textEl.style.opacity = loading ? '0' : '1';
    if (spinnerEl) spinnerEl.style.display = loading ? 'flex' : 'none';
  }

  function setAuthSubmitting(formType, loading) {
    var btnMap = {
      login: DOM.loginSubmitBtn,
      register: DOM.registerSubmitBtn,
      'mfa-verify': DOM.mfaVerifySubmitBtn,
      'mfa-enroll': DOM.mfaEnrollSubmitBtn,
      'mfa-stepup': DOM.mfaStepupSubmitBtn,
      'mfa-security': DOM.mfaRegenerateCodesBtn,
    };
    setButtonSubmitting(btnMap[formType] || DOM.loginSubmitBtn, loading);
  }

  function showAuthFieldError(fieldEl, errorEl, message) {
    if (fieldEl) fieldEl.classList.add('error');
    if (errorEl) errorEl.textContent = message;
  }

  function showAuthBannerError(bannerEl, message) {
    if (!bannerEl) return;
    bannerEl.textContent = message;
    bannerEl.style.display = 'block';
  }

  function _formatRoleLabel(role) {
    if (role === 'owner') return 'Owner';
    if (role === 'admin') return 'Administrator';
    if (role === 'sub_admin') return 'Sub-Admin';
    if (role === 'support') return 'Support';
    return 'Staff';
  }

  function _syncVerifyModeUi() {
    const useRecovery = _mfaState.verifyUseRecovery;
    if (DOM.mfaVerifyOtpGroup) DOM.mfaVerifyOtpGroup.style.display = useRecovery ? 'none' : '';
    if (DOM.mfaVerifyRecoveryGroup) DOM.mfaVerifyRecoveryGroup.style.display = useRecovery ? '' : 'none';
    if (DOM.mfaToggleRecoveryBtn) {
      DOM.mfaToggleRecoveryBtn.textContent = useRecovery
        ? 'Use 6-digit authenticator code instead'
        : 'Use a recovery code instead';
    }
    if (DOM.mfaVerifyDescription) {
      DOM.mfaVerifyDescription.textContent = useRecovery
        ? 'Enter one of your single-use recovery codes (for example, ABCD-EFGH-IJKL).'
        : 'Enter the 6-digit code from your authenticator app to complete sign-in.';
    }
    if (useRecovery && DOM.mfaVerifyRecoveryInput) {
      DOM.mfaVerifyRecoveryInput.focus();
    } else if (!useRecovery && DOM.mfaVerifyOtpInput) {
      DOM.mfaVerifyOtpInput.focus();
    }
  }

  function _syncStepUpModeUi() {
    const useRecovery = _mfaState.stepUpUseRecovery;
    if (DOM.mfaStepupOtpGroup) DOM.mfaStepupOtpGroup.style.display = useRecovery ? 'none' : '';
    if (DOM.mfaStepupRecoveryGroup) DOM.mfaStepupRecoveryGroup.style.display = useRecovery ? '' : 'none';
    if (DOM.mfaStepupToggleBtn) {
      DOM.mfaStepupToggleBtn.textContent = useRecovery
        ? 'Use 6-digit authenticator code instead'
        : 'Use a recovery code instead';
    }
    if (useRecovery && DOM.mfaStepupRecoveryInput) {
      DOM.mfaStepupRecoveryInput.focus();
    } else if (!useRecovery && DOM.mfaStepupOtpInput) {
      DOM.mfaStepupOtpInput.focus();
    }
  }

  function _openMfaVerifyScreen(loginResult) {
    _wipeMfaEphemeralState(false);
    _mfaState.challengeToken = loginResult.challengeToken;
    _mfaState.pendingUser = loginResult.user || null;
    clearAuthErrors();
    _setAuthModalView('mfa-verify', 'Two-Factor Verification');
    if (DOM.mfaVerifyRolePill) {
      const roleLabel = _formatRoleLabel(loginResult.user && loginResult.user.role);
      DOM.mfaVerifyRolePill.textContent = roleLabel + ' 2FA Required';
    }
    _openAuthModalBackdrop();
    _syncVerifyModeUi();
  }

  async function _openMfaEnrollScreen(loginResult) {
    _wipeMfaEphemeralState(false);
    _mfaState.challengeToken = loginResult.challengeToken;
    _mfaState.pendingUser = loginResult.user || null;
    clearAuthErrors();
    _setAuthModalView('mfa-enroll', 'Set Up Staff MFA');
    if (DOM.mfaEnrollRolePill) {
      const roleLabel = _formatRoleLabel(loginResult.user && loginResult.user.role);
      DOM.mfaEnrollRolePill.textContent = 'Mandatory ' + roleLabel + ' Setup';
    }
    if (DOM.mfaQrContainer) {
      DOM.mfaQrContainer.textContent = 'Preparing encrypted TOTP secret...';
    }
    if (DOM.mfaEnrollSubmitBtn) {
      DOM.mfaEnrollSubmitBtn.disabled = true;
    }
    _openAuthModalBackdrop();

    try {
      const setup = await AnimeWallAuth.beginMfaEnrollment({
        challengeToken: _mfaState.challengeToken,
      });
      _mfaState.enrollSecret = setup.secret || '';
      _mfaState.enrollUri = setup.otpauth_uri || '';

      if (DOM.mfaManualSecret) {
        DOM.mfaManualSecret.textContent = _mfaState.enrollSecret;
      }
      if (DOM.mfaQrContainer) {
        DOM.mfaQrContainer.textContent = '';
        if (typeof AnimeWallQR !== 'undefined' && _mfaState.enrollUri) {
          DOM.mfaQrContainer.appendChild(AnimeWallQR.renderSvg(_mfaState.enrollUri, { size: 172, quietZone: 4 }));
        } else {
          DOM.mfaQrContainer.textContent = 'Use the manual setup key below in your authenticator app.';
        }
      }
      if (DOM.mfaEnrollSubmitBtn) {
        DOM.mfaEnrollSubmitBtn.disabled = false;
      }
      if (DOM.mfaEnrollOtpInput) {
        DOM.mfaEnrollOtpInput.focus();
      }
    } catch (err) {
      if (DOM.mfaQrContainer) {
        DOM.mfaQrContainer.textContent = 'Could not load MFA setup.';
      }
      _handleMfaError(err, DOM.mfaEnrollErrorBanner, null, null, DOM.mfaEnrollSubmitBtn, true);
    }
  }

  function _openRecoveryCodesScreen(codes, user) {
    const safeCodes = Array.isArray(codes) ? codes.slice() : [];
    _wipeMfaEphemeralState(false);
    _mfaState.pendingUser = user || AnimeWallAuth.getUser() || null;
    _mfaState.recoveryCodes = safeCodes;
    clearAuthErrors();
    _setAuthModalView('mfa-recovery', 'Save Recovery Codes');

    if (DOM.mfaRecoveryCodesGrid) {
      DOM.mfaRecoveryCodesGrid.textContent = '';
      safeCodes.forEach(function (code) {
        const cell = document.createElement('div');
        cell.className = 'mfa-recovery-code';
        cell.textContent = code;
        DOM.mfaRecoveryCodesGrid.appendChild(cell);
      });
    }
    if (DOM.mfaRecoveryAckCheckbox) DOM.mfaRecoveryAckCheckbox.checked = false;
    if (DOM.mfaRecoveryDoneBtn) DOM.mfaRecoveryDoneBtn.disabled = true;
    _openAuthModalBackdrop();
  }

  function requestStepUpMfa(description) {
    return new Promise(function (resolve, reject) {
      if (_mfaState.stepUpReject) {
        _mfaState.stepUpReject(new AnimeWallAPI.ApiError(403, 'STEP_UP_SUPERSEDED', 'Previous step-up prompt was superseded.', null, null));
      }
      _wipeMfaEphemeralState(false);
      _mfaState.stepUpResolve = resolve;
      _mfaState.stepUpReject = reject;
      clearAuthErrors();
      _setAuthModalView('mfa-stepup', 'Confirm Your Identity');
      if (DOM.mfaStepupDescription) {
        DOM.mfaStepupDescription.textContent = description ||
          'Confirm a fresh authenticator or recovery code to authorize this sensitive security action.';
      }
      _openAuthModalBackdrop();
      _syncStepUpModeUi();
    });
  }

  async function withStepUpMfa(actionFn, options) {
    try {
      return await actionFn();
    } catch (err) {
      if (err && err.code === 'STEP_UP_MFA_REQUIRED') {
        await requestStepUpMfa(options && options.description);
        return await actionFn();
      }
      throw err;
    }
  }

  function openSecurityModal() {
    if (!AnimeWallAuth.isLoggedIn()) {
      openAuthModal('login');
      return;
    }
    const user = AnimeWallAuth.getUser();
    _wipeMfaEphemeralState(false);
    clearAuthErrors();
    _setAuthModalView('mfa-security', 'Security & MFA');
    if (DOM.mfaSecurityBadge) {
      const roleLabel = _formatRoleLabel(user && user.role);
      DOM.mfaSecurityBadge.textContent = (user && user.mfa_enabled)
        ? roleLabel + ' · TOTP Active'
        : roleLabel + ' · MFA Pending';
    }
    _openAuthModalBackdrop();
  }

  function _handleMfaError(err, bannerEl, fieldEl, fieldErrorEl, submitBtn, isChallengeFlow) {
    const code = err && err.code;
    const msg = (err && err.message) || 'MFA verification failed.';

    if (code === 'INVALID_MFA_CHALLENGE' && isChallengeFlow) {
      _mfaState.challengeToken = null;
      if (submitBtn) submitBtn.disabled = true;
      showAuthBannerError(bannerEl, 'Your MFA verification session has expired. Please return to Login and sign in again.');
      return;
    }
    if (err && err.status === 429) {
      showAuthBannerError(bannerEl, msg || 'Too many MFA attempts. Please wait a minute and try again.');
      return;
    }
    if ((code === 'INVALID_MFA_CODE' || code === 'MFA_CODE_REPLAYED' || code === 'INVALID_RECOVERY_CODE') && fieldEl && fieldErrorEl) {
      const friendly = code === 'MFA_CODE_REPLAYED'
        ? 'That code was already used. Wait for the next 30-second code.'
        : msg;
      showAuthFieldError(fieldEl, fieldErrorEl, friendly);
      fieldEl.value = '';
      fieldEl.focus();
      return;
    }
    showAuthBannerError(bannerEl, msg);
  }

  /**
   * Parse backend validation errors and assign to the correct field.
   * Backend 422 shape: { error: { details: [{ field, message, code }] } }
   */
  function handleAuthValidationErrors(err, formType) {
    if (err.status === 422 && err.details && Array.isArray(err.details)) {
      err.details.forEach(function (detail) {
        var field = detail.field || '';
        var msg = detail.message || 'Invalid value.';
        if (formType === 'login') {
          if (field.indexOf('email') !== -1) {
            showAuthFieldError(DOM.loginEmail, DOM.loginEmailError, msg);
          } else if (field.indexOf('password') !== -1) {
            showAuthFieldError(DOM.loginPassword, DOM.loginPasswordError, msg);
          } else {
            showAuthBannerError(DOM.loginErrorBanner, msg);
          }
        } else {
          if (field.indexOf('username') !== -1) {
            showAuthFieldError(DOM.registerUsername, DOM.registerUsernameError, msg);
          } else if (field.indexOf('email') !== -1) {
            showAuthFieldError(DOM.registerEmail, DOM.registerEmailError, msg);
          } else if (field.indexOf('password') !== -1) {
            showAuthFieldError(DOM.registerPassword, DOM.registerPasswordError, msg);
          } else {
            showAuthBannerError(DOM.registerErrorBanner, msg);
          }
        }
      });
      return;
    }
    var bannerEl = formType === 'login' ? DOM.loginErrorBanner : DOM.registerErrorBanner;
    showAuthBannerError(bannerEl, err.message || 'An unexpected error occurred.');
  }

  async function handleLoginSubmit(e) {
    e.preventDefault();
    clearAuthErrors();

    var email = DOM.loginEmail.value.trim();
    var password = DOM.loginPassword.value;

    if (!email) {
      showAuthFieldError(DOM.loginEmail, DOM.loginEmailError, 'Email is required.');
      return;
    }
    if (!password) {
      showAuthFieldError(DOM.loginPassword, DOM.loginPasswordError, 'Password is required.');
      return;
    }

    setAuthSubmitting('login', true);
    try {
      var result = await AnimeWallAuth.login({ email: email, password: password });
      DOM.loginPassword.value = '';
      if (result.mfaRequired) {
        if (result.mfaStatus === 'enrollment_required') {
          await _openMfaEnrollScreen(result);
        } else {
          _openMfaVerifyScreen(result);
        }
        return;
      }
      closeAuthModal();
      showToast('Welcome back, ' + (result.user.username || 'Curator') + '!', 'success');
    } catch (err) {
      handleAuthValidationErrors(err, 'login');
    } finally {
      setAuthSubmitting('login', false);
    }
  }

  async function handleMfaVerifySubmit(e) {
    e.preventDefault();
    clearAuthErrors();

    if (!_mfaState.challengeToken) {
      showAuthBannerError(DOM.mfaVerifyErrorBanner, 'MFA challenge expired or missing. Please sign in again.');
      if (DOM.mfaVerifySubmitBtn) DOM.mfaVerifySubmitBtn.disabled = true;
      return;
    }

    const useRecovery = _mfaState.verifyUseRecovery;
    const rawOtp = DOM.mfaVerifyOtpInput ? DOM.mfaVerifyOtpInput.value.trim() : '';
    const rawRecovery = DOM.mfaVerifyRecoveryInput ? DOM.mfaVerifyRecoveryInput.value.trim() : '';

    if (!useRecovery && !rawOtp) {
      showAuthFieldError(DOM.mfaVerifyOtpInput, DOM.mfaVerifyCodeError, 'Enter the 6-digit code from your authenticator app.');
      return;
    }
    if (useRecovery && !rawRecovery) {
      showAuthFieldError(DOM.mfaVerifyRecoveryInput, DOM.mfaVerifyRecoveryError, 'Enter a single-use recovery code.');
      return;
    }

    setAuthSubmitting('mfa-verify', true);
    try {
      const result = await AnimeWallAuth.verifyMfaLogin({
        challengeToken: _mfaState.challengeToken,
        otpCode: useRecovery ? null : rawOtp,
        recoveryCode: useRecovery ? rawRecovery : null,
      });
      closeAuthModal();
      showToast('Verified! Welcome back, ' + ((result.user && result.user.username) || 'Staff') + '.', 'success');
    } catch (err) {
      _handleMfaError(
        err,
        DOM.mfaVerifyErrorBanner,
        useRecovery ? DOM.mfaVerifyRecoveryInput : DOM.mfaVerifyOtpInput,
        useRecovery ? DOM.mfaVerifyRecoveryError : DOM.mfaVerifyCodeError,
        DOM.mfaVerifySubmitBtn,
        true
      );
    } finally {
      if (_mfaState.challengeToken && DOM.mfaVerifySubmitBtn) {
        setAuthSubmitting('mfa-verify', false);
      } else {
        setButtonSubmitting(DOM.mfaVerifySubmitBtn, false);
        if (!_mfaState.challengeToken && DOM.mfaVerifySubmitBtn) {
          DOM.mfaVerifySubmitBtn.disabled = true;
        }
      }
    }
  }

  async function handleMfaEnrollSubmit(e) {
    e.preventDefault();
    clearAuthErrors();

    if (!_mfaState.challengeToken) {
      showAuthBannerError(DOM.mfaEnrollErrorBanner, 'MFA enrollment session expired. Please return to Login and try again.');
      if (DOM.mfaEnrollSubmitBtn) DOM.mfaEnrollSubmitBtn.disabled = true;
      return;
    }

    const otp = DOM.mfaEnrollOtpInput ? DOM.mfaEnrollOtpInput.value.trim() : '';
    if (!otp || otp.length < 6) {
      showAuthFieldError(DOM.mfaEnrollOtpInput, DOM.mfaEnrollOtpError, 'Enter the 6-digit code shown in your authenticator app.');
      return;
    }

    setAuthSubmitting('mfa-enroll', true);
    try {
      const result = await AnimeWallAuth.verifyMfaEnrollment({
        challengeToken: _mfaState.challengeToken,
        otpCode: otp,
      });
      showToast('Two-factor authentication is now active.', 'success');
      if (result.recoveryCodes && result.recoveryCodes.length > 0) {
        _openRecoveryCodesScreen(result.recoveryCodes, result.user);
      } else {
        closeAuthModal();
      }
    } catch (err) {
      _handleMfaError(
        err,
        DOM.mfaEnrollErrorBanner,
        DOM.mfaEnrollOtpInput,
        DOM.mfaEnrollOtpError,
        DOM.mfaEnrollSubmitBtn,
        true
      );
    } finally {
      setButtonSubmitting(DOM.mfaEnrollSubmitBtn, false);
      if (!_mfaState.challengeToken && DOM.mfaEnrollSubmitBtn) {
        DOM.mfaEnrollSubmitBtn.disabled = true;
      }
    }
  }

  async function handleMfaStepupSubmit(e) {
    e.preventDefault();
    clearAuthErrors();

    const useRecovery = _mfaState.stepUpUseRecovery;
    const otp = DOM.mfaStepupOtpInput ? DOM.mfaStepupOtpInput.value.trim() : '';
    const recovery = DOM.mfaStepupRecoveryInput ? DOM.mfaStepupRecoveryInput.value.trim() : '';

    if (!useRecovery && !otp) {
      showAuthFieldError(DOM.mfaStepupOtpInput, DOM.mfaStepupOtpError, 'Enter your 6-digit authenticator code.');
      return;
    }
    if (useRecovery && !recovery) {
      showAuthFieldError(DOM.mfaStepupRecoveryInput, DOM.mfaStepupRecoveryError, 'Enter a single-use recovery code.');
      return;
    }

    setAuthSubmitting('mfa-stepup', true);
    try {
      const data = await AnimeWallAuth.stepUpMfa({
        otpCode: useRecovery ? null : otp,
        recoveryCode: useRecovery ? recovery : null,
      });
      const resolveFn = _mfaState.stepUpResolve;
      _mfaState.stepUpResolve = null;
      _mfaState.stepUpReject = null;
      closeAuthModal();
      showToast('Step-up verification confirmed.', 'success');
      if (typeof resolveFn === 'function') {
        resolveFn(data);
      }
    } catch (err) {
      _handleMfaError(
        err,
        DOM.mfaStepupErrorBanner,
        useRecovery ? DOM.mfaStepupRecoveryInput : DOM.mfaStepupOtpInput,
        useRecovery ? DOM.mfaStepupRecoveryError : DOM.mfaStepupOtpError,
        DOM.mfaStepupSubmitBtn,
        false
      );
    } finally {
      setButtonSubmitting(DOM.mfaStepupSubmitBtn, false);
    }
  }

  async function handleRegisterSubmit(e) {
    e.preventDefault();
    clearAuthErrors();

    var username = DOM.registerUsername.value.trim();
    var email = DOM.registerEmail.value.trim();
    var password = DOM.registerPassword.value;

    // Client-side validation
    var hasError = false;
    if (!username || username.length < 3) {
      showAuthFieldError(DOM.registerUsername, DOM.registerUsernameError, 'Username must be at least 3 characters.');
      hasError = true;
    } else if (!/^[a-zA-Z0-9_]+$/.test(username)) {
      showAuthFieldError(DOM.registerUsername, DOM.registerUsernameError, 'Only letters, numbers and underscores allowed.');
      hasError = true;
    }
    if (!email) {
      showAuthFieldError(DOM.registerEmail, DOM.registerEmailError, 'Email is required.');
      hasError = true;
    }
    if (!password || password.length < 12) {
      showAuthFieldError(DOM.registerPassword, DOM.registerPasswordError, 'Password must be at least 12 characters.');
      hasError = true;
    }
    if (hasError) return;

    setAuthSubmitting('register', true);
    try {
      var result = await AnimeWallAuth.register({ username: username, email: email, password: password });
      closeAuthModal();
      showToast('Account created! Welcome, ' + (result.user.username || 'Curator') + '!', 'success');
    } catch (err) {
      handleAuthValidationErrors(err, 'register');
    } finally {
      setAuthSubmitting('register', false);
    }
  }

  // User dropdown
  function toggleUserDropdown() {
    if (!DOM.userDropdown) return;
    var isOpen = DOM.userDropdown.style.display !== 'none';
    if (isOpen) {
      closeUserDropdown();
    } else {
      openUserDropdown();
    }
  }

  function openUserDropdown() {
    if (!DOM.userDropdown) return;
    var user = AnimeWallAuth.getUser();
    if (!user) return;

    // Populate using textContent (safe, no XSS)
    if (DOM.userDropdownAvatar) {
      DOM.userDropdownAvatar.textContent = (user.username || 'U').charAt(0).toUpperCase();
    }
    if (DOM.userDropdownName) {
      DOM.userDropdownName.textContent = user.username || 'User';
    }
    if (DOM.userDropdownEmail) {
      DOM.userDropdownEmail.textContent = user.email || '';
    }
    if (DOM.userDropdownRoleBadge) {
      const isStaff = typeof AnimeWallAuth.isStaffUser === 'function' && AnimeWallAuth.isStaffUser(user);
      if (isStaff) {
        DOM.userDropdownRoleBadge.textContent = _formatRoleLabel(user.role);
        DOM.userDropdownRoleBadge.style.display = '';
      } else {
        DOM.userDropdownRoleBadge.textContent = '';
        DOM.userDropdownRoleBadge.style.display = 'none';
      }
    }
    if (DOM.userDropdownWorkspaceNav && typeof AnimeWallAuth.getDashboardNavModel === 'function') {
      const navModel = AnimeWallAuth.getDashboardNavModel(user);
      DOM.userDropdownWorkspaceNav.textContent = '';
      if (navModel && navModel.scope && navModel.scope !== 'user') {
        const heading = document.createElement('div');
        heading.className = 'user-dropdown-nav-heading';
        heading.textContent = navModel.workspaceLabel || 'Workspace';
        DOM.userDropdownWorkspaceNav.appendChild(heading);

        if (navModel.items.length === 0) {
          const empty = document.createElement('div');
          empty.className = 'user-dropdown-nav-heading';
          empty.style.textTransform = 'none';
          empty.textContent = 'No delegated permissions yet';
          DOM.userDropdownWorkspaceNav.appendChild(empty);
        } else {
          navModel.items.forEach(function (item) {
            const btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'user-dropdown-nav-item';
            btn.setAttribute('data-workspace-item', item.id);
            btn.textContent = item.label;
            btn.addEventListener('click', function () {
              closeUserDropdown();
              window.dispatchEvent(new CustomEvent('animewall:workspace-navigate', {
                detail: { scope: navModel.scope, item: item },
              }));
              const nextHash = item.hash || '#dashboard';
              AppState.lastHashHandled = nextHash;
              if (window.location.hash !== nextHash) {
                history.pushState(null, '', nextHash);
              }
              const seg = nextHash.startsWith('#dashboard/') ? nextHash.slice('#dashboard/'.length) : null;
              switchView('dashboard', { dashboardModule: seg });
            });
            DOM.userDropdownWorkspaceNav.appendChild(btn);
          });
        }
        DOM.userDropdownWorkspaceNav.style.display = '';
      } else {
        DOM.userDropdownWorkspaceNav.style.display = 'none';
      }
    }
    if (DOM.userDropdownDashboardLabel && typeof AnimeWallAuth.getDashboardNavModel === 'function') {
      const m = AnimeWallAuth.getDashboardNavModel(user);
      DOM.userDropdownDashboardLabel.textContent = (m && m.workspaceLabel) || 'My Dashboard';
    }
    if (DOM.userDropdownSecurity) {
      const showSecurity = (typeof AnimeWallAuth.isStaffUser === 'function' && AnimeWallAuth.isStaffUser(user)) || Boolean(user.mfa_enabled);
      DOM.userDropdownSecurity.style.display = showSecurity ? '' : 'none';
    }

    DOM.userDropdown.style.display = 'block';
  }

  function closeUserDropdown() {
    if (DOM.userDropdown) {
      DOM.userDropdown.style.display = 'none';
    }
  }

  /**
   * Update the navbar to reflect auth state.
   * Logged in: show avatar initial inside the user button.
   * Logged out: show default user icon SVG.
   */
  function updateNavAuthState() {
    if (typeof AnimeWallAuth === 'undefined' || !DOM.userProfileBtn) return;

    if (AnimeWallAuth.isLoggedIn()) {
      var user = AnimeWallAuth.getUser();
      var initial = (user && user.username) ? user.username.charAt(0).toUpperCase() : 'U';
      var avatarSpan = document.createElement('span');
      avatarSpan.className = 'nav-avatar-initial';
      avatarSpan.textContent = initial;
      DOM.userProfileBtn.textContent = '';
      DOM.userProfileBtn.appendChild(avatarSpan);
      DOM.userProfileBtn.setAttribute('title', 'Account: ' + (user ? user.username : 'User'));
    } else {
      DOM.userProfileBtn.textContent = '';
      DOM.userProfileBtn.appendChild(createSvgElement('0 0 24 24', [
        { tag: 'path', attrs: { d: 'M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2' } },
        { tag: 'circle', attrs: { cx: '12', cy: '7', r: '4' } }
      ]));
      DOM.userProfileBtn.setAttribute('title', 'Login / Register');
      closeUserDropdown();
    }
  }

  function setupAuthEventListeners() {
    // Auth modal close
    if (DOM.authModalCloseBtn) {
      DOM.authModalCloseBtn.addEventListener('click', closeAuthModal);
    }
    if (DOM.authModal) {
      DOM.authModal.addEventListener('click', function (e) {
        if (e.target === DOM.authModal) closeAuthModal();
      });
    }

    // Tab switching
    if (DOM.authTabLogin) {
      DOM.authTabLogin.addEventListener('click', function () { switchAuthTab('login'); });
    }
    if (DOM.authTabRegister) {
      DOM.authTabRegister.addEventListener('click', function () { switchAuthTab('register'); });
    }
    if (DOM.authSwitchToRegister) {
      DOM.authSwitchToRegister.addEventListener('click', function () { switchAuthTab('register'); });
    }
    if (DOM.authSwitchToLogin) {
      DOM.authSwitchToLogin.addEventListener('click', function () { switchAuthTab('login'); });
    }

    // Form submissions
    if (DOM.authLoginForm) {
      DOM.authLoginForm.addEventListener('submit', handleLoginSubmit);
    }
    if (DOM.authRegisterForm) {
      DOM.authRegisterForm.addEventListener('submit', handleRegisterSubmit);
    }
    if (DOM.authMfaVerifyForm) {
      DOM.authMfaVerifyForm.addEventListener('submit', handleMfaVerifySubmit);
    }
    if (DOM.authMfaEnrollForm) {
      DOM.authMfaEnrollForm.addEventListener('submit', handleMfaEnrollSubmit);
    }
    if (DOM.authMfaStepupForm) {
      DOM.authMfaStepupForm.addEventListener('submit', handleMfaStepupSubmit);
    }

    // MFA controls
    if (DOM.mfaToggleRecoveryBtn) {
      DOM.mfaToggleRecoveryBtn.addEventListener('click', function () {
        clearAuthErrors();
        _mfaState.verifyUseRecovery = !_mfaState.verifyUseRecovery;
        _syncVerifyModeUi();
      });
    }
    if (DOM.mfaVerifyBackBtn) {
      DOM.mfaVerifyBackBtn.addEventListener('click', function () {
        _wipeMfaEphemeralState(false);
        switchAuthTab('login');
        if (DOM.loginEmail) DOM.loginEmail.focus();
      });
    }
    if (DOM.mfaEnrollBackBtn) {
      DOM.mfaEnrollBackBtn.addEventListener('click', function () {
        _wipeMfaEphemeralState(false);
        switchAuthTab('login');
        if (DOM.loginEmail) DOM.loginEmail.focus();
      });
    }
    if (DOM.mfaCopySecretBtn) {
      DOM.mfaCopySecretBtn.addEventListener('click', async function () {
        if (_mfaState.enrollSecret && navigator.clipboard) {
          try {
            await navigator.clipboard.writeText(_mfaState.enrollSecret);
            showToast('Setup key copied to clipboard.', 'success');
          } catch (_e) { showToast('Copy blocked by browser.', 'error'); }
        }
      });
    }
    if (DOM.mfaCopyUriBtn) {
      DOM.mfaCopyUriBtn.addEventListener('click', async function () {
        if (_mfaState.enrollUri && navigator.clipboard) {
          try {
            await navigator.clipboard.writeText(_mfaState.enrollUri);
            showToast('Provisioning URI copied to clipboard.', 'success');
          } catch (_e) { showToast('Copy blocked by browser.', 'error'); }
        }
      });
    }
    if (DOM.mfaRecoveryAckCheckbox) {
      DOM.mfaRecoveryAckCheckbox.addEventListener('change', function () {
        if (DOM.mfaRecoveryDoneBtn) {
          DOM.mfaRecoveryDoneBtn.disabled = !DOM.mfaRecoveryAckCheckbox.checked;
        }
      });
    }
    if (DOM.mfaCopyRecoveryBtn) {
      DOM.mfaCopyRecoveryBtn.addEventListener('click', async function () {
        if (_mfaState.recoveryCodes.length > 0 && navigator.clipboard) {
          try {
            await navigator.clipboard.writeText(_mfaState.recoveryCodes.join('\n'));
            showToast('Recovery codes copied to clipboard.', 'success');
          } catch (_e) { showToast('Copy blocked by browser.', 'error'); }
        }
      });
    }
    if (DOM.mfaDownloadRecoveryBtn) {
      DOM.mfaDownloadRecoveryBtn.addEventListener('click', function () {
        if (_mfaState.recoveryCodes.length === 0) return;
        const text = 'AnimeWall Single-Use MFA Recovery Codes\nKeep offline in a secure password manager.\n\n' +
          _mfaState.recoveryCodes.join('\n') + '\n';
        const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const link = document.createElement('a');
        link.href = url;
        link.download = 'animewall-recovery-codes.txt';
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
        setTimeout(function () { URL.revokeObjectURL(url); }, 1000);
      });
    }
    if (DOM.mfaRecoveryDoneBtn) {
      DOM.mfaRecoveryDoneBtn.addEventListener('click', function () {
        const user = _mfaState.pendingUser || AnimeWallAuth.getUser();
        closeAuthModal();
        if (user && user.username) {
          showToast('Welcome, ' + user.username + '!', 'success');
        }
      });
    }
    if (DOM.mfaStepupToggleBtn) {
      DOM.mfaStepupToggleBtn.addEventListener('click', function () {
        clearAuthErrors();
        _mfaState.stepUpUseRecovery = !_mfaState.stepUpUseRecovery;
        _syncStepUpModeUi();
      });
    }
    if (DOM.mfaStepupCancelBtn) {
      DOM.mfaStepupCancelBtn.addEventListener('click', closeAuthModal);
    }
    if (DOM.mfaSecurityCloseBtn) {
      DOM.mfaSecurityCloseBtn.addEventListener('click', closeAuthModal);
    }
    if (DOM.mfaRegenerateCodesBtn) {
      DOM.mfaRegenerateCodesBtn.addEventListener('click', async function () {
        clearAuthErrors();
        setAuthSubmitting('mfa-security', true);
        try {
          const result = await withStepUpMfa(function () {
            return AnimeWallAuth.regenerateRecoveryCodes();
          }, { description: 'Confirm a fresh authenticator code to replace all existing recovery codes.' });
          if (result && result.recoveryCodes && result.recoveryCodes.length > 0) {
            _openRecoveryCodesScreen(result.recoveryCodes, result.user);
            showToast('Generated new single-use recovery codes.', 'success');
          }
        } catch (err) {
          if (err && err.code !== 'STEP_UP_CANCELLED') {
            showAuthBannerError(DOM.mfaSecurityErrorBanner, (err && err.message) || 'Could not regenerate recovery codes.');
          }
        } finally {
          setAuthSubmitting('mfa-security', false);
        }
      });
    }
    if (DOM.userDropdownSecurity) {
      DOM.userDropdownSecurity.addEventListener('click', function () {
        closeUserDropdown();
        openSecurityModal();
      });
    }

    // User dropdown
    if (DOM.userDropdownLogout) {
      DOM.userDropdownLogout.addEventListener('click', async function () {
        closeUserDropdown();
        try {
          await AnimeWallAuth.logout();
        } catch (_e) { /* handled internally */ }
        showToast('Logged out successfully.', 'info');
      });
    }
    if (DOM.userDropdownFavorites) {
      DOM.userDropdownFavorites.addEventListener('click', function () {
        closeUserDropdown();
      });
    }
    if (DOM.userDropdownDashboard) {
      DOM.userDropdownDashboard.addEventListener('click', function () {
        closeUserDropdown();
      });
    }
    if (typeof AnimeWallDashboard !== 'undefined' && typeof AnimeWallDashboard.setupListeners === 'function') {
      AnimeWallDashboard.setupListeners();
    }

    // Close user dropdown when clicking outside
    document.addEventListener('click', function (e) {
      if (DOM.userDropdown && DOM.userDropdown.style.display !== 'none') {
        if (!DOM.userDropdown.contains(e.target) && e.target !== DOM.userProfileBtn && !DOM.userProfileBtn.contains(e.target)) {
          closeUserDropdown();
        }
      }
    });

    // Listen for auth state changes (sync/migrate favorites on login, restore guest state on logout)
    if (typeof AnimeWallAuth !== 'undefined') {
      AnimeWallAuth.onAuthChange(function (detail) {
        updateNavAuthState();
        if (detail && detail.loggedIn) {
          syncFavoritesOnAuth({ migrateGuest: true, force: true }).catch(function () {});
        } else {
          AppState.favoritesRequestSeq++;
          AppState.serverFavorites.clear();
          AppState.favoritesLoadedFromServer = false;
          AppState.favoritesError = null;
          AppState.lastSyncedUserId = null;
          updateNavFavoritesBadge();
          syncAllFavoriteButtons();
          if (AppState.currentWallpaperId) {
            syncModalFavoriteState();
          }
          if (AppState.currentView === 'favorites') {
            loadAndRenderFavoritesView();
          }
          if (typeof AnimeWallDashboard !== 'undefined') {
            AnimeWallDashboard.wipe();
          }
          if (AppState.currentView === 'dashboard') {
            AppState.lastHashHandled = '#home';
            history.replaceState(null, '', '#home');
            switchView('home');
          }
        }
      });
    }

    // Listen for auth validation recovery (e.g. 'online' auto-retry or manual Retry)
    window.addEventListener('animewall:auth-validation', function (e) {
      var detail = e && e.detail;
      updateNavAuthState();
      if (detail && detail.status === 'valid' && isUserLoggedIn() && !AppState.favoritesLoadedFromServer && !AppState.sessionValidationPromise) {
        syncFavoritesOnAuth({ migrateGuest: true, silent: true }).catch(function () {});
      }
    });

    // Listen for session expired
    var lastSessionExpiredToastAt = 0;
    window.addEventListener('animewall:session-expired', function () {
      var now = Date.now();
      var isAuthModalOpen = DOM.authModal && DOM.authModal.classList.contains('open');
      if (!isAuthModalOpen && now - lastSessionExpiredToastAt > 1500) {
        lastSessionExpiredToastAt = now;
        showToast('Session expired. Please log in again.', 'info');
      }
      if (typeof AnimeWallDashboard !== 'undefined') {
        AnimeWallDashboard.wipe();
      }
      if (AppState.currentView === 'dashboard') {
        AppState.lastHashHandled = '#home';
        history.replaceState(null, '', '#home');
        switchView('home');
      }
      updateNavAuthState();
    });

    // ESC to close auth modal and user dropdown is handled in setupEventListeners() keydown handler
  }

  // Export Public API to Window for Inline HTML Handlers
  window.AnimeApp = {
    openWallpaper: openWallpaperModal,
    closeModal: closeModal,
    toggleFavorite: toggleFavorite,
    toggleModalFavorite: toggleModalFavorite,
    copyWallpaperLink: copyWallpaperLink,
    copyColorHex: copyColorHex,
    triggerWallpaperDownload: triggerWallpaperDownload,
    quickFilterCategory: quickFilterCategory,
    quickFilterCollection: quickFilterCollection,
    clearFilters: clearFilters,
    clearFilterIndex: clearFilterIndex,
    downloadAllFavorites: downloadAllFavorites,
    clearAllFavorites: clearAllFavorites,
    handleNewsletter: handleNewsletter,
    selectCommandItem: selectCommandItem,
    withStepUpMfa: withStepUpMfa,
    requestStepUpMfa: requestStepUpMfa,
    openSecurityModal: openSecurityModal,
    getDashboardNavModel: function () {
      return (typeof AnimeWallAuth !== 'undefined' && typeof AnimeWallAuth.getDashboardNavModel === 'function')
        ? AnimeWallAuth.getDashboardNavModel()
        : { scope: null, workspaceLabel: null, items: [] };
    },
    showToast: showToast
  };

  // Launch Application on DOM Ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initApp);
  } else {
    initApp();
  }

})();
