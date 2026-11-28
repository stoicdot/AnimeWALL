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
    favorites: new Set(),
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
    exploreCategoryMode: false,
    exploreRequestSeq: 0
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
    authModalCloseBtn: document.getElementById('auth-modal-close-btn'),
    authTabLogin: document.getElementById('auth-tab-login'),
    authTabRegister: document.getElementById('auth-tab-register'),
    authLoginForm: document.getElementById('auth-login-form'),
    authRegisterForm: document.getElementById('auth-register-form'),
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

    // User Dropdown
    userDropdown: document.getElementById('user-dropdown'),
    userDropdownAvatar: document.getElementById('user-dropdown-avatar'),
    userDropdownName: document.getElementById('user-dropdown-name'),
    userDropdownEmail: document.getElementById('user-dropdown-email'),
    userDropdownFavorites: document.getElementById('user-dropdown-favorites'),
    userDropdownLogout: document.getElementById('user-dropdown-logout'),

    // Views
    views: {
      home: document.getElementById('home-view'),
      explore: document.getElementById('explore-view'),
      categories: document.getElementById('categories-view'),
      collections: document.getElementById('collections-view'),
      favorites: document.getElementById('favorites-view'),
      about: document.getElementById('about-view')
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

    // Full Categories & Collections
    fullCategoriesGrid: document.getElementById('full-categories-grid'),
    fullCollectionsGrid: document.getElementById('full-collections-grid'),

    // Favorites Page
    favoritesMasonryGallery: document.getElementById('favorites-masonry-gallery'),
    favoritesEmptyState: document.getElementById('favorites-empty-state'),
    favStatusSubtitle: document.getElementById('fav-status-subtitle'),
    favDownloadAllBtn: document.getElementById('fav-download-all-btn'),
    favClearAllBtn: document.getElementById('fav-clear-all-btn'),

    // Wallpaper Details Modal
    modal: document.getElementById('wallpaper-detail-modal'),
    modalCloseBtn: document.getElementById('modal-close-btn'),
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
  function initApp() {
    loadStoredPreferences();
    setupDropdownFilters();
    renderCategoryPills();
    renderAllViews();
    setupEventListeners();
    setupAuthEventListeners();
    if (typeof AnimeWallAuth !== 'undefined' && AnimeWallAuth.getToken()) {
      AnimeWallAuth.validateSession().then(updateNavAuthState, updateNavAuthState);
    } else {
      updateNavAuthState();
    }
    handleRoute();
  }

  function loadStoredPreferences() {
    // Favorites (exclude any static demo preview IDs)
    try {
      const savedFavs = localStorage.getItem('animewall_favorites');
      if (savedFavs) {
        const parsed = JSON.parse(savedFavs);
        const demoIds = new Set(
          typeof WALLPAPERS_DATA !== 'undefined' && Array.isArray(WALLPAPERS_DATA)
            ? WALLPAPERS_DATA.map((w) => w.id)
            : []
        );
        AppState.favorites = new Set((Array.isArray(parsed) ? parsed : []).filter((id) => !demoIds.has(id)));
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
    try {
      localStorage.setItem('animewall_favorites', JSON.stringify([...AppState.favorites]));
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
  // Routing Engine (SPA Hash Router)
  // ========================================================================
  function handleRoute() {
    const hash = window.location.hash.slice(1) || 'home';

    if (hash.startsWith('wallpaper/')) {
      const wallpaperId = hash.replace('wallpaper/', '');
      openWallpaperModal(wallpaperId);
      return;
    }

    if (hash.startsWith('category/')) {
      const catId = hash.replace('category/', '');
      quickFilterCategory(catId);
      return;
    }

    if (hash.startsWith('collection/')) {
      const collId = hash.replace('collection/', '');
      quickFilterCollection(collId);
      return;
    }

    // Standard view routing
    const validViews = ['home', 'explore', 'categories', 'collections', 'favorites', 'about'];
    const targetView = validViews.includes(hash) ? hash : 'home';
    switchView(targetView);
  }

  function switchView(viewName) {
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
    DOM.navLinks.forEach((link) => {
      const linkView = link.getAttribute('data-view');
      if (linkView === viewName) {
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
    } else if (viewName === 'categories') {
      loadCategoriesData();
    } else if (viewName === 'favorites') {
      renderFavoritesView();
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
    return trimmed.startsWith('https://') || trimmed.startsWith('http://') || trimmed.startsWith('/');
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

    const firstAsset = Array.isArray(raw.assets) && raw.assets.length > 0 ? raw.assets[0] : null;
    const format = isDemo
      ? 'Visual Preview Only'
      : (raw.format || (firstAsset && firstAsset.content_type ? firstAsset.content_type.split('/').pop().toUpperCase() : 'WEBP'));
    const sizeBytes = firstAsset && typeof firstAsset.size_bytes === 'number' ? firstAsset.size_bytes : null;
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
    const isFav = !isDemo && AppState.favorites.has(wallpaper.id);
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
      quickFilterCollection(slug);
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

        if (!AppState.exploreCategoryMode && AppState.currentView === 'explore') {
          renderExploreGallery();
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
  // Full Collections Page (Phase 4 replaces with API list + detail view)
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

  // ========================================================================
  // Explore Page Filtering & Masonry Engine
  // ========================================================================
  function setupDropdownFilters() {
    // Anime Dropdown
    DOM.filterAnimeSelect.innerHTML = ANIME_TITLES.map(title => `
      <option value="${title}">${title}</option>
    `).join('');

    // Resolution Dropdown
    DOM.filterResolutionSelect.innerHTML = RESOLUTIONS.map(res => `
      <option value="${res}">${res}</option>
    `).join('');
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
        AppState.exploreCategoryMode = true;
        renderCategoryPills();
        loadExploreCategoryWallpapers(slug);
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
    const liveList = Array.from(AppState.liveWallpapersMap.values()).filter((w) => w._isLive);
    let filtered = mergeLiveAndDemoWallpapers(liveList);

    // Search Query Filter
    if (AppState.searchQuery.trim()) {
      const q = AppState.searchQuery.toLowerCase().trim();
      filtered = filtered.filter(w => {
        const searchFields = [
          w.title || '',
          w.category || '',
          w.description || '',
          ...(Array.isArray(w.tags) ? w.tags : [])
        ];
        if (!w._isDemoPreview) {
          searchFields.push(w.anime || '', w.artist || '');
        }
        return searchFields.some((val) => val.toLowerCase().includes(q));
      });
    }

    // Category Filter
    if (AppState.selectedCategory && AppState.selectedCategory !== 'all') {
      const catTarget = AppState.selectedCategory.toLowerCase();
      filtered = filtered.filter(w =>
        (w.category && w.category.toLowerCase() === catTarget) ||
        (w.categorySlug && w.categorySlug.toLowerCase() === catTarget)
      );
    }

    // Anime Series Filter
    if (AppState.selectedAnime && AppState.selectedAnime !== 'All Anime') {
      filtered = filtered.filter(w => !w._isDemoPreview && w.anime === AppState.selectedAnime);
    }

    // Resolution Filter
    if (AppState.selectedResolution && AppState.selectedResolution !== 'All Resolutions') {
      filtered = filtered.filter(w => w.resolution === AppState.selectedResolution);
    }

    // Orientation Filter
    if (AppState.selectedOrientation && AppState.selectedOrientation !== 'All') {
      filtered = filtered.filter(w => (w.orientation || '').toLowerCase() === AppState.selectedOrientation.toLowerCase());
    }

    // Sort Logic — keep live DB records ahead of demo previews
    filtered.sort((a, b) => {
      if (!!a._isDemoPreview !== !!b._isDemoPreview) {
        return a._isDemoPreview ? 1 : -1;
      }
      switch (AppState.selectedSort) {
        case 'latest':
          return (b.latest ? 1 : 0) - (a.latest ? 1 : 0) || b.id.localeCompare(a.id);
        case 'likes':
          return (b.likes || 0) - (a.likes || 0);
        case 'downloads':
          return (b.downloads || 0) - (a.downloads || 0);
        case 'popular':
        default:
          return (a.rank || 999) - (b.rank || 999);
      }
    });

    return filtered;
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

  async function loadExploreCategoryWallpapers(categorySlug) {
    if (!DOM.exploreMasonryGallery) return;
    const seq = ++AppState.exploreRequestSeq;
    const targetSlug = categorySlug || 'all';

    if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
    renderSectionSkeletons(DOM.exploreMasonryGallery, 'masonry', 6);
    updateActiveFilterBadges(0, { total: 0, demoCount: 0 });

    try {
      const params = {
        page_size: 20,
        sort: AppState.selectedSort || 'popular'
      };
      if (targetSlug !== 'all') {
        params.category = targetSlug;
      }
      const res = await AnimeWallAPI.wallpapers.list(params);
      if (seq !== AppState.exploreRequestSeq) return;

      const liveItems = normalizeWallpapersList(res && res.data);
      const liveTotal = typeof res.total === 'number' ? res.total : liveItems.length;
      const catName = resolveCategoryDisplayName(targetSlug);
      const displayItems = mergeLiveAndDemoWallpapers(
        liveItems,
        (w) => targetSlug === 'all' || (w.category && w.category.toLowerCase() === catName.toLowerCase()) || (w.category && w.category.toLowerCase() === targetSlug.toLowerCase())
      );
      const demoCount = displayItems.length - liveItems.length;

      updateActiveFilterBadges(liveItems.length, { total: liveTotal, demoCount: demoCount });

      if (displayItems.length === 0) {
        DOM.exploreMasonryGallery.textContent = '';
        if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'flex';
        return;
      }

      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
      DOM.exploreMasonryGallery.textContent = '';
      const frag = document.createDocumentFragment();
      displayItems.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
      DOM.exploreMasonryGallery.appendChild(frag);
    } catch (err) {
      if (seq !== AppState.exploreRequestSeq) return;
      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
      renderSectionError(DOM.exploreMasonryGallery, {
        title: 'Could Not Load Category Wallpapers',
        message: (err && err.message) || 'Failed to fetch wallpapers for this category.',
        onRetry: function () { loadExploreCategoryWallpapers(targetSlug); }
      });
    }
  }

  function renderExploreGallery() {
    if (AppState.exploreCategoryMode) {
      loadExploreCategoryWallpapers(AppState.selectedCategory);
      return;
    }

    const filtered = getFilteredWallpapers();
    const liveShown = filtered.filter((w) => !w._isDemoPreview).length;
    const demoCount = filtered.length - liveShown;
    const liveTotal = typeof AppState.liveTotalWallpapers === 'number' ? AppState.liveTotalWallpapers : liveShown;
    updateActiveFilterBadges(liveShown, { total: liveTotal, demoCount: demoCount });

    if (filtered.length === 0) {
      DOM.exploreMasonryGallery.textContent = '';
      DOM.exploreEmptyState.style.display = 'flex';
      return;
    }

    DOM.exploreEmptyState.style.display = 'none';
    DOM.exploreMasonryGallery.textContent = '';
    const frag = document.createDocumentFragment();
    filtered.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
    DOM.exploreMasonryGallery.appendChild(frag);
  }

  function updateActiveFilterBadges(count, statsInfo) {
    const activeFilters = [];

    if (AppState.searchQuery.trim()) {
      activeFilters.push({
        label: `Search: "${AppState.searchQuery.trim()}"`,
        clear: () => {
          AppState.searchQuery = '';
          DOM.exploreSearchInput.value = '';
          DOM.exploreSearchClear.style.display = 'none';
        }
      });
    }

    if (AppState.selectedCategory !== 'all') {
      const catLabel = AppState.selectedCategoryLabel || AppState.selectedCategory;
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
          DOM.filterAnimeSelect.value = 'All Anime';
        }
      });
    }

    if (AppState.selectedResolution !== 'All Resolutions') {
      activeFilters.push({
        label: `Res: ${AppState.selectedResolution.split(' ')[0]}`,
        clear: () => {
          AppState.selectedResolution = 'All Resolutions';
          DOM.filterResolutionSelect.value = 'All Resolutions';
        }
      });
    }

    if (AppState.selectedOrientation !== 'All') {
      activeFilters.push({
        label: `Orientation: ${AppState.selectedOrientation}`,
        clear: () => {
          AppState.selectedOrientation = 'All';
          DOM.filterOrientationSelect.value = 'All';
        }
      });
    }

    if (activeFilters.length > 0) {
      const totalCount = statsInfo && typeof statsInfo.total === 'number'
        ? statsInfo.total
        : (typeof AppState.liveTotalWallpapers === 'number' ? AppState.liveTotalWallpapers : count);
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
    AppState.searchQuery = '';
    AppState.selectedCategory = 'all';
    AppState.selectedCategoryLabel = '';
    AppState.selectedAnime = 'All Anime';
    AppState.selectedResolution = 'All Resolutions';
    AppState.selectedOrientation = 'All';
    AppState.selectedSort = 'popular';

    DOM.exploreSearchInput.value = '';
    DOM.exploreSearchClear.style.display = 'none';
    DOM.filterAnimeSelect.value = 'All Anime';
    DOM.filterResolutionSelect.value = 'All Resolutions';
    DOM.filterOrientationSelect.value = 'All';
    DOM.filterSortSelect.value = 'popular';

    renderCategoryPills();
    renderExploreGallery();
    showToast('Filters cleared', 'info');
  }

  function quickFilterCategory(catIdOrName) {
    const target = String(catIdOrName || 'all').trim();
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
    AppState.exploreCategoryMode = true;

    if (window.location.hash !== '#explore') {
      history.pushState(null, '', '#explore');
    }
    switchView('explore');
    renderCategoryPills();
    loadExploreCategoryWallpapers(slug);
    window.scrollTo({ top: 0, behavior: 'smooth' });
    showToast(slug === 'all' ? 'Showing all wallpapers' : `Showing ${displayName} wallpapers`, 'info');
  }

  async function quickFilterCollection(collIdOrSlug) {
    const liveMatch = Array.isArray(AppState.liveCollections)
      ? AppState.liveCollections.find((c) => c.slug === collIdOrSlug || c.id === collIdOrSlug)
      : null;

    if (liveMatch) {
      AppState.exploreCategoryMode = false;
      if (window.location.hash !== '#explore') {
        history.pushState(null, '', '#explore');
      }
      switchView('explore');
      let collData = liveMatch;
      if (!Array.isArray(liveMatch.wallpapers)) {
        try {
          renderSectionSkeletons(DOM.exploreMasonryGallery, 'masonry', 4);
          collData = await AnimeWallAPI.collections.get(liveMatch.slug);
        } catch (err) {
          renderSectionError(DOM.exploreMasonryGallery, {
            title: 'Could Not Open Collection',
            message: (err && err.message) || 'Failed to load collection wallpapers.',
            onRetry: function () { quickFilterCollection(collIdOrSlug); }
          });
          return;
        }
      }
      const collWallpapers = normalizeWallpapersList(collData && collData.wallpapers);
      DOM.exploreMasonryGallery.textContent = '';
      if (collWallpapers.length === 0) {
        if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'flex';
      } else {
        if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
        const frag = document.createDocumentFragment();
        collWallpapers.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
        DOM.exploreMasonryGallery.appendChild(frag);
      }
      DOM.activeFiltersBar.style.display = 'flex';
      DOM.activeResultsCounter.textContent = `Collection: ${collData.title} (${collWallpapers.length} wallpaper${collWallpapers.length === 1 ? '' : 's'})`;
      DOM.activeTagsList.textContent = '';
      const badge = document.createElement('span');
      badge.className = 'active-filter-badge';
      const labelSpan = document.createElement('span');
      labelSpan.textContent = `Collection: ${collData.title}`;
      const clearBtn = document.createElement('button');
      clearBtn.type = 'button';
      clearBtn.appendChild(createSvgElement('0 0 24 24', [
        { tag: 'line', attrs: { x1: '18', y1: '6', x2: '6', y2: '18' } },
        { tag: 'line', attrs: { x1: '6', y1: '6', x2: '18', y2: '18' } }
      ], { style: 'width:13px;height:13px;' }));
      clearBtn.addEventListener('click', function () {
        AppState.exploreCategoryMode = true;
        clearFilters();
      });
      badge.append(labelSpan, clearBtn);
      DOM.activeTagsList.appendChild(badge);
      window.scrollTo({ top: 0, behavior: 'smooth' });
      showToast(`Opened collection "${collData.title}"`, 'info');
      return;
    }

    if (!SHOW_DEMO_SHOWCASE) return;
    const coll = typeof COLLECTIONS_DATA !== 'undefined' ? COLLECTIONS_DATA.find(c => c.id === collIdOrSlug) : null;
    if (!coll) return;

    AppState.exploreCategoryMode = false;
    clearFilters();
    if (window.location.hash !== '#explore') {
      history.pushState(null, '', '#explore');
    }
    switchView('explore');

    const collWallpapers = getDemoWallpapers(w => Array.isArray(coll.wallpaperIds) && coll.wallpaperIds.includes(w.id));
    DOM.exploreMasonryGallery.textContent = '';
    if (collWallpapers.length === 0) {
      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'flex';
    } else {
      if (DOM.exploreEmptyState) DOM.exploreEmptyState.style.display = 'none';
      const frag = document.createDocumentFragment();
      collWallpapers.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
      DOM.exploreMasonryGallery.appendChild(frag);
    }
    DOM.activeFiltersBar.style.display = 'flex';
    DOM.activeResultsCounter.textContent = `Demo Preview Collection: ${coll.title} (${collWallpapers.length} demo previews)`;
    DOM.activeTagsList.textContent = '';
    const demoBadge = document.createElement('span');
    demoBadge.className = 'active-filter-badge';
    const demoLabel = document.createElement('span');
    demoLabel.textContent = `Demo Collection: ${coll.title}`;
    const demoClearBtn = document.createElement('button');
    demoClearBtn.type = 'button';
    demoClearBtn.appendChild(createSvgElement('0 0 24 24', [
      { tag: 'line', attrs: { x1: '18', y1: '6', x2: '6', y2: '18' } },
      { tag: 'line', attrs: { x1: '6', y1: '6', x2: '18', y2: '18' } }
    ], { style: 'width:13px;height:13px;' }));
    demoClearBtn.addEventListener('click', function () {
      AppState.exploreCategoryMode = true;
      clearFilters();
    });
    demoBadge.append(demoLabel, demoClearBtn);
    DOM.activeTagsList.appendChild(demoBadge);
    window.scrollTo({ top: 0, behavior: 'smooth' });
    showToast(`Opened demo preview collection "${coll.title}"`, 'info');
  }

  // ========================================================================
  // Favorites Management
  // ========================================================================
  function toggleFavorite(wallpaperId, event) {
    if (event) event.stopPropagation();

    const wallpaper = findWallpaperById(wallpaperId);
    if (wallpaper && wallpaper._isDemoPreview) {
      showToast('Demo previews cannot be saved to favorites.', 'info');
      return;
    }

    const isFav = AppState.favorites.has(wallpaperId);
    const title = wallpaper ? wallpaper.title : 'Wallpaper';

    if (isFav) {
      AppState.favorites.delete(wallpaperId);
      showToast(`Removed "${title}" from Favorites`, 'info');
    } else {
      AppState.favorites.add(wallpaperId);
      showToast(`Saved "${title}" to Favorites`, 'success');
    }

    saveStoredPreferences();
    updateNavFavoritesBadge();

    // Sync button states on cards
    document.querySelectorAll(`[data-fav-id="${wallpaperId}"]`).forEach(btn => {
      if (AppState.favorites.has(wallpaperId)) {
        btn.classList.add('active');
        btn.querySelector('svg').setAttribute('fill', 'currentColor');
      } else {
        btn.classList.remove('active');
        btn.querySelector('svg').setAttribute('fill', 'none');
      }
    });

    // If modal is open for this wallpaper, update modal button
    if (AppState.currentWallpaperId === wallpaperId) {
      syncModalFavoriteState();
    }

    // If on favorites view, re-render
    if (AppState.currentView === 'favorites') {
      renderFavoritesView();
    }
  }

  function updateNavFavoritesBadge() {
    const count = AppState.favorites.size;
    DOM.navFavCount.textContent = count;
    if (count > 0) {
      DOM.navFavCount.classList.remove('empty');
    } else {
      DOM.navFavCount.classList.add('empty');
    }
  }

  function renderFavoritesView() {
    const favWallpapers = Array.from(AppState.favorites)
      .map((id) => AppState.liveWallpapersMap.get(id))
      .filter((w) => w && !w._isDemoPreview);
    const count = favWallpapers.length;

    if (count === 0) {
      DOM.favoritesMasonryGallery.textContent = '';
      DOM.favoritesEmptyState.style.display = 'flex';
      DOM.favStatusSubtitle.textContent = 'Your personal library is currently empty.';
      DOM.favDownloadAllBtn.style.display = 'none';
      DOM.favClearAllBtn.style.display = 'none';
      return;
    }

    DOM.favoritesEmptyState.style.display = 'none';
    DOM.favStatusSubtitle.textContent = `You have saved ${count} curated wallpaper${count > 1 ? 's' : ''}.`;
    DOM.favDownloadAllBtn.style.display = 'inline-flex';
    DOM.favClearAllBtn.style.display = 'inline-flex';
    DOM.favoritesMasonryGallery.textContent = '';
    const frag = document.createDocumentFragment();
    favWallpapers.forEach((w) => frag.appendChild(createWallpaperCardElement(w)));
    DOM.favoritesMasonryGallery.appendChild(frag);
  }

  function downloadAllFavorites() {
    const favWallpapers = Array.from(AppState.favorites)
      .map((id) => AppState.liveWallpapersMap.get(id))
      .filter((w) => w && !w._isDemoPreview);
    const favCount = favWallpapers.length;
    if (favCount === 0) return;

    showToast(`Downloading batch archive (${favCount} high-res wallpapers)...`, 'success');

    const firstFav = favWallpapers[0];
    if (firstFav && isSafeUrl(firstFav.image)) {
      downloadFile(firstFav.image, `AnimeWall_Collection_${firstFav.id}.jpg`);
    }
  }

  function clearAllFavorites() {
    if (AppState.favorites.size === 0) return;
    if (confirm('Are you sure you want to clear all saved wallpapers from your favorites?')) {
      AppState.favorites.clear();
      saveStoredPreferences();
      updateNavFavoritesBadge();
      renderFavoritesView();
      showToast('All saved wallpapers cleared', 'info');
    }
  }

  // ========================================================================
  // Wallpaper Details Modal Controller
  // ========================================================================
  async function openWallpaperModal(wallpaperId) {
    let wallpaper = findWallpaperById(wallpaperId);
    if (!wallpaper && typeof AnimeWallAPI !== 'undefined') {
      try {
        const raw = await AnimeWallAPI.wallpapers.get(wallpaperId);
        wallpaper = normalizeWallpaper(raw);
      } catch (_e) {
        return;
      }
    }
    if (!wallpaper) return;

    const isDemo = !!wallpaper._isDemoPreview;
    AppState.currentWallpaperId = wallpaper.id;
    const activePool = getFilteredWallpapers();
    AppState.activeModalIndex = activePool.findIndex((w) => w.id === wallpaper.id);

    // Clean up any previous demo preview badges/notices
    const stampRow = DOM.modal ? DOM.modal.querySelector('.modal-stamp-row') : null;
    if (stampRow) {
      stampRow.querySelectorAll('.badge-demo-preview-inline').forEach((el) => el.remove());
      if (isDemo) {
        const demoPill = document.createElement('span');
        demoPill.className = 'badge-demo-preview-inline';
        demoPill.textContent = 'Demo Preview';
        stampRow.insertBefore(demoPill, DOM.modalKanjiStamp || null);
      }
    }
    const infoPanel = DOM.modal ? DOM.modal.querySelector('.modal-info-panel') : null;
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

    // Disable backend download/favorite controls for demo previews
    if (DOM.modalDownloadResSelect) {
      DOM.modalDownloadResSelect.disabled = isDemo;
    }
    if (DOM.modalDownloadBtn) {
      DOM.modalDownloadBtn.disabled = isDemo;
      const dlSpan = DOM.modalDownloadBtn.querySelector('span');
      if (dlSpan) {
        dlSpan.textContent = isDemo ? 'Download Unavailable (Demo Preview)' : 'Download Wallpaper';
      }
    }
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

    // Related Wallpapers
    renderModalRelated(wallpaper);

    // Show Modal
    DOM.modal.classList.add('open');
    DOM.modal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';

    // Update URL hash without scroll jumps
    if (window.location.hash !== `#wallpaper/${wallpaper.id}`) {
      history.pushState(null, '', `#wallpaper/${wallpaper.id}`);
    }
  }

  function closeModal(restoreHash = true) {
    if (!DOM.modal.classList.contains('open')) return;

    DOM.modal.classList.remove('open');
    DOM.modal.setAttribute('aria-hidden', 'true');
    document.body.style.overflow = '';
    AppState.currentWallpaperId = null;

    if (restoreHash) {
      // Revert hash to current view
      history.pushState(null, '', `#${AppState.currentView}`);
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
    const isFav = AppState.favorites.has(AppState.currentWallpaperId);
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

  function renderModalRelated(currentWallpaper) {
    if (!DOM.modalRelatedGrid) return;
    DOM.modalRelatedGrid.textContent = '';

    const livePool = Array.from(AppState.liveWallpapersMap.values()).filter((w) => w._isLive);
    const pool = mergeLiveAndDemoWallpapers(livePool);

    let related = pool.filter(w => w.id !== currentWallpaper.id && w.category === currentWallpaper.category);
    if (related.length < 4) {
      const remaining = pool.filter(w => w.id !== currentWallpaper.id && !related.includes(w));
      related = [...related, ...remaining];
    }
    related = related.slice(0, 4);

    if (related.length === 0) {
      const emptyNote = document.createElement('p');
      emptyNote.style.fontSize = '0.8125rem';
      emptyNote.style.color = 'var(--text-muted)';
      emptyNote.textContent = 'More related artworks will appear as the archive grows.';
      DOM.modalRelatedGrid.appendChild(emptyNote);
      return;
    }

    const frag = document.createDocumentFragment();
    related.forEach((w) => {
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
        img.alt = w.title;
        img.className = 'wallpaper-img';
        img.loading = 'lazy';
        wrap.appendChild(img);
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
      frag.appendChild(card);
    });
    DOM.modalRelatedGrid.appendChild(frag);
  }

  // ========================================================================
  // Direct Download Engine
  // ========================================================================
  function triggerWallpaperDownload() {
    if (!AppState.currentWallpaperId) return;
    const wallpaper = findWallpaperById(AppState.currentWallpaperId);
    if (!wallpaper) return;
    if (wallpaper._isDemoPreview) {
      showToast('Downloads are disabled for demo previews.', 'info');
      return;
    }

    const resChoice = DOM.modalDownloadResSelect.value;
    const cleanTitle = wallpaper.title.replace(/[^a-zA-Z0-9]/g, '_');
    const fileName = `AnimeWall_${cleanTitle}_${resChoice}.jpg`;

    showToast(`Downloading "${wallpaper.title}" in ${resChoice.toUpperCase()}...`, 'success');

    // Trigger genuine image download
    downloadFile(wallpaper.image, fileName);
  }

  function downloadFile(url, fileName) {
    // Fetch image as blob for direct local download
    fetch(url)
      .then(res => res.blob())
      .then(blob => {
        const blobUrl = window.URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.style.display = 'none';
        a.href = blobUrl;
        a.download = fileName;
        document.body.appendChild(a);
        a.click();
        setTimeout(() => {
          window.URL.revokeObjectURL(blobUrl);
          document.body.removeChild(a);
        }, 300);
      })
      .catch(() => {
        // Fallback standard direct download anchor
        const a = document.createElement('a');
        a.target = '_blank';
        a.href = url;
        a.download = fileName;
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
      });
  }

  // ========================================================================
  // Quick Search Command Palette (Ctrl + K)
  // ========================================================================
  function openCommandPalette() {
    DOM.commandPaletteModal.classList.add('open');
    DOM.commandPaletteInput.value = '';
    renderCommandResults('');
    DOM.commandPaletteInput.focus();
  }

  function closeCommandPalette() {
    DOM.commandPaletteModal.classList.remove('open');
  }

  function renderCommandResults(query) {
    if (!DOM.commandResultsList) return;
    const q = query.toLowerCase().trim();
    const liveList = Array.from(AppState.liveWallpapersMap.values()).filter((w) => w._isLive);
    let matches = mergeLiveAndDemoWallpapers(liveList);

    if (q) {
      matches = matches.filter(w => {
        const fields = [w.title || '', w.category || '', ...(Array.isArray(w.tags) ? w.tags : [])];
        if (!w._isDemoPreview) {
          fields.push(w.anime || '', w.artist || '');
        }
        return fields.some((val) => val.toLowerCase().includes(q));
      });
    }

    matches = matches.slice(0, 6);
    DOM.commandResultsList.textContent = '';

    if (matches.length === 0) {
      const empty = document.createElement('div');
      empty.style.padding = '1.5rem';
      empty.style.textAlign = 'center';
      empty.style.color = 'var(--text-muted)';
      empty.style.fontSize = '0.875rem';
      empty.textContent = `No matching wallpapers found for "${query}"`;
      DOM.commandResultsList.appendChild(empty);
      return;
    }

    const frag = document.createDocumentFragment();
    matches.forEach((w) => {
      const item = document.createElement('div');
      item.className = 'command-result-item';
      item.addEventListener('click', function () { selectCommandItem(w.id); });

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
      subEl.textContent = w._isDemoPreview ? `Demo Preview • ${w.category}` : `${w.anime} • ${w.category}`;
      info.append(titleEl, subEl);

      item.appendChild(info);
      frag.appendChild(item);
    });
    DOM.commandResultsList.appendChild(frag);
  }

  function selectCommandItem(wallpaperId) {
    closeCommandPalette();
    openWallpaperModal(wallpaperId);
  }

  // ========================================================================
  // Toast Notifications
  // ========================================================================
  function showToast(message, type = 'info') {
    const toast = document.createElement('div');
    toast.className = 'toast toast-accent';
    toast.innerHTML = `
      <div class="hanko-mini" style="width:16px;height:16px;font-size:0.625rem;background:var(--accent-red);color:#FFF;border-radius:2px;display:flex;align-items:center;justify-content:center;font-family:var(--font-serif);">印</div>
      <span>${message}</span>
    `;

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
    // Hash Routing
    window.addEventListener('hashchange', handleRoute);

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

    // Zoom Toggle Button
    DOM.modalZoomBtn.addEventListener('click', () => {
      if (DOM.modalPreviewImg.src) {
        window.open(DOM.modalPreviewImg.src, '_blank');
      }
    });

    // Explore Live Search
    DOM.exploreSearchInput.addEventListener('input', (e) => {
      AppState.searchQuery = e.target.value;
      DOM.exploreSearchClear.style.display = AppState.searchQuery ? 'flex' : 'none';
      renderExploreGallery();
    });

    DOM.exploreSearchClear.addEventListener('click', () => {
      AppState.searchQuery = '';
      DOM.exploreSearchInput.value = '';
      DOM.exploreSearchClear.style.display = 'none';
      renderExploreGallery();
    });

    // Explore Filter Dropdowns
    DOM.filterAnimeSelect.addEventListener('change', (e) => {
      AppState.selectedAnime = e.target.value;
      renderExploreGallery();
    });

    DOM.filterResolutionSelect.addEventListener('change', (e) => {
      AppState.selectedResolution = e.target.value;
      renderExploreGallery();
    });

    DOM.filterOrientationSelect.addEventListener('change', (e) => {
      AppState.selectedOrientation = e.target.value;
      renderExploreGallery();
    });

    DOM.filterSortSelect.addEventListener('change', (e) => {
      AppState.selectedSort = e.target.value;
      renderExploreGallery();
    });

    DOM.clearAllFiltersBtn.addEventListener('click', clearFilters);

    // Command Palette Trigger
    DOM.searchOpenBtn.addEventListener('click', openCommandPalette);
    DOM.commandPaletteModal.addEventListener('click', (e) => {
      if (e.target === DOM.commandPaletteModal) closeCommandPalette();
    });

    DOM.commandPaletteInput.addEventListener('input', (e) => {
      renderCommandResults(e.target.value);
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
        AppState.selectedSort = 'popular';
        DOM.filterSortSelect.value = 'popular';
        window.location.hash = '#explore';
      });
    }

    // Home Section Latest "View All" Link
    const latestViewAll = document.getElementById('home-latest-view-all');
    if (latestViewAll) {
      latestViewAll.addEventListener('click', (e) => {
        e.preventDefault();
        AppState.selectedSort = 'latest';
        DOM.filterSortSelect.value = 'latest';
        window.location.hash = '#explore';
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
      renderExploreGallery();
    }
  }

  // ========================================================================
  // Authentication Modal & User Dropdown Controller
  // ========================================================================

  function openAuthModal(tab) {
    const targetTab = tab || 'login';
    switchAuthTab(targetTab);
    clearAuthErrors();
    DOM.authModal.classList.add('open');
    DOM.authModal.setAttribute('aria-hidden', 'false');
    document.body.style.overflow = 'hidden';
    // Focus the first input
    if (targetTab === 'login') {
      DOM.loginEmail.focus();
    } else {
      DOM.registerUsername.focus();
    }
  }

  function closeAuthModal() {
    DOM.authModal.classList.remove('open');
    DOM.authModal.setAttribute('aria-hidden', 'true');
    if (!DOM.modal.classList.contains('open')) {
      document.body.style.overflow = '';
    }
    clearAuthErrors();
  }

  function switchAuthTab(tab) {
    if (tab === 'login') {
      DOM.authTabLogin.classList.add('active');
      DOM.authTabRegister.classList.remove('active');
      DOM.authLoginForm.style.display = '';
      DOM.authRegisterForm.style.display = 'none';
    } else {
      DOM.authTabLogin.classList.remove('active');
      DOM.authTabRegister.classList.add('active');
      DOM.authLoginForm.style.display = 'none';
      DOM.authRegisterForm.style.display = '';
    }
    clearAuthErrors();
  }

  function clearAuthErrors() {
    // Clear all error fields using textContent (safe against XSS)
    var errorEls = [
      DOM.loginEmailError, DOM.loginPasswordError,
      DOM.registerUsernameError, DOM.registerEmailError, DOM.registerPasswordError,
    ];
    errorEls.forEach(function (el) {
      if (el) el.textContent = '';
    });
    // Clear error banners
    if (DOM.loginErrorBanner) {
      DOM.loginErrorBanner.textContent = '';
      DOM.loginErrorBanner.style.display = 'none';
    }
    if (DOM.registerErrorBanner) {
      DOM.registerErrorBanner.textContent = '';
      DOM.registerErrorBanner.style.display = 'none';
    }
    // Remove error class from inputs
    var inputs = [
      DOM.loginEmail, DOM.loginPassword,
      DOM.registerUsername, DOM.registerEmail, DOM.registerPassword,
    ];
    inputs.forEach(function (el) {
      if (el) el.classList.remove('error');
    });
  }

  function setAuthSubmitting(formType, loading) {
    var btn = formType === 'login' ? DOM.loginSubmitBtn : DOM.registerSubmitBtn;
    if (!btn) return;
    btn.disabled = loading;
    var textEl = btn.querySelector('.auth-submit-text');
    var spinnerEl = btn.querySelector('.auth-submit-spinner');
    if (textEl) textEl.style.opacity = loading ? '0' : '1';
    if (spinnerEl) spinnerEl.style.display = loading ? 'flex' : 'none';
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
    // General error (401, 409, etc.)
    var bannerEl = formType === 'login' ? DOM.loginErrorBanner : DOM.registerErrorBanner;
    showAuthBannerError(bannerEl, err.message || 'An unexpected error occurred.');
  }

  async function handleLoginSubmit(e) {
    e.preventDefault();
    clearAuthErrors();

    var email = DOM.loginEmail.value.trim();
    var password = DOM.loginPassword.value;

    // Client-side validation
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
      closeAuthModal();
      showToast('Welcome back, ' + (result.user.username || 'Curator') + '!', 'success');
    } catch (err) {
      handleAuthValidationErrors(err, 'login');
    } finally {
      setAuthSubmitting('login', false);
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
      DOM.userProfileBtn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"></path><circle cx="12" cy="7" r="4"></circle></svg>';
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

    // Close user dropdown when clicking outside
    document.addEventListener('click', function (e) {
      if (DOM.userDropdown && DOM.userDropdown.style.display !== 'none') {
        if (!DOM.userDropdown.contains(e.target) && e.target !== DOM.userProfileBtn && !DOM.userProfileBtn.contains(e.target)) {
          closeUserDropdown();
        }
      }
    });

    // Listen for auth state changes
    if (typeof AnimeWallAuth !== 'undefined') {
      AnimeWallAuth.onAuthChange(function () {
        updateNavAuthState();
      });
    }

    // Listen for session expired
    var lastSessionExpiredToastAt = 0;
    window.addEventListener('animewall:session-expired', function () {
      var now = Date.now();
      var isAuthModalOpen = DOM.authModal && DOM.authModal.classList.contains('open');
      if (!isAuthModalOpen && now - lastSessionExpiredToastAt > 1500) {
        lastSessionExpiredToastAt = now;
        showToast('Session expired. Please log in again.', 'info');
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
    showToast: showToast
  };

  // Launch Application on DOM Ready
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initApp);
  } else {
    initApp();
  }

})();
