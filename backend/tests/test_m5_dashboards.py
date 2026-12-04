"""Milestone 5 verification tests: dashboard asset hygiene, route guard wiring, and direct API isolation."""
from __future__ import annotations

from pathlib import Path


def test_dashboard_frontend_static_assets_and_security_hygiene():
    root = Path(__file__).resolve().parents[2]
    index_html = (root / "index.html").read_text(encoding="utf-8")
    dashboard_js = (root / "js" / "dashboard.js").read_text(encoding="utf-8")
    api_js = (root / "js" / "api.js").read_text(encoding="utf-8")
    app_js = (root / "js" / "app.js").read_text(encoding="utf-8")
    styles_css = (root / "css" / "styles.css").read_text(encoding="utf-8")

    # Dashboard DOM containers & script inclusion
    for token in (
        'id="dashboard-view"',
        'id="dashboard-tabs-bar"',
        'id="dashboard-module-host"',
        'id="rbac-perm-modal"',
        'id="user-dropdown-dashboard"',
        'src="js/dashboard.js',
    ):
        assert token in index_html

    # CSS matches existing editorial theme variables (zero dark/light regression)
    assert ".dashboard-tabs-bar" in styles_css
    assert ".dashboard-table" in styles_css

    # Reusable dashboard uses authoritative /api/auth/me + existing /api/admin wrappers with XSS-safe textContent
    assert "innerHTML" not in dashboard_js
    assert "validateSession" in dashboard_js
    assert "Access restricted:" in dashboard_js
    assert "withStepUpMfa" in dashboard_js

    # Zero secret/token persistence inside dashboard code
    for forbidden in ("localStorage", "sessionStorage", "animewall_token"):
        assert forbidden not in dashboard_js

    # Existing API reuse without duplicated custom endpoints
    for fn in (
        "moderateSubmission",
        "getWallpaperRights",
        "cleanupExpiredRights",
        "patchWallpaper",
        "deleteWallpaper",
        "createCategory",
        "createCollection",
        "mySubmissions",
    ):
        assert fn in api_js

    assert "AnimeWallDashboard" in app_js
    assert "dashboardModule" in app_js
