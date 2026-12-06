# AnimeWALL — Catalog & Rights Governance Audit Report

**Audit Date:** 2026-12-05
**Environment:** Development (`animewall_db`, Alembic revision `20261204_m4_granular_rbac`)
**Branch:** `feat/auth-session-hardening` (`fc42e4c`)
**Audit Source:** Read-only `python -m app.scripts.audit_catalog --json` and direct read-only ORM queries across `wallpapers`, `wallpaper_rights`, `wallpaper_assets`, `categories`, `collections`, and `js/data.js`.

---

## 1. Executive Summary

| Classification | Count | Notes |
|---|---|---|
| **A. Verified production artwork** | **1** | `wall-8e2ed2a90eb14e20a4ffb7723f19f411` ("Riverside Spring") |
| **B. Pending rights review** | **0** | No pending live or test submissions remain in the queue |
| **C. Rejected or revoked artwork** | **2** | Two historical pre-beta test records (`wall-35b9fbc4b2e34532a581abbbe16d8caf`, `wall-b0ec7adb6f5343f1bf2f5b60727f0e51`) |
| **D. Demo preview artwork (Frontend)** | **23** | Unsplash showcase cards in `js/data.js` (`ANIMEWALL_SHOW_DEMO_SHOWCASE = true`) |
| **E. Incomplete / inactive DB test artifacts** | **2** | `wall-b0ec7adb6f5343f1bf2f5b60727f0e51` (also in C: zero rights/assets); `wall-05aba8d652e5469395f7a938fd0c9334` (test artifact, inactive, missing 5 variant checksums) |
| **Total non-deleted DB wallpapers** | **4** | Plus 23 static demo cards in `js/data.js` |
| **Public Beta Target** | **8** | Minimum verified, non-test live artworks |
| **Remaining Gap** | **7** | **7 additional verified non-test artworks required** before `ANIMEWALL_SHOW_DEMO_SHOWCASE` can be disabled |

> **Governance rule enforced:** No Unsplash demo preview card or unverified test record was converted or promoted to verified status. Only artwork with documented, verifiable authorization stays publicly visible.

---

## 2. Database Wallpaper Inventory

### A. Verified Production Artwork (1)

| Field | Value |
|---|---|
| **Public ID** | `wall-8e2ed2a90eb14e20a4ffb7723f19f411` |
| **Title** | Riverside Spring |
| **Category** | `nature` (active) |
| **Active / Approval Status** | `is_active = true`, `submission_status = approved`, `rights_verified = true` |
| **Rights Status & Holder** | `status = verified`, `Stoicdot (AI-assisted via ChatGPT Image Generation)` |
| **License** | AI-generated ChatGPT Output — ownership basis under OpenAI Terms of Use |
| **Rights Expiry** | None (`expires_at = NULL`, `granted_at = 2026-12-02T06:35:53Z`) |
| **Territory Scope** | `worldwide` (`public_display_allowed = true`, `commercial_use_allowed = false`, `modifications_allowed = false`) |
| **Attribution Required** | `true` — `"Stoicdot (AI-assisted · ChatGPT Image Generation)"` |
| **Download Permission** | `downloads_allowed = false` |
| **Original & Variants** | `original`, `2k`, `1080p`, `mobile` in private `wallpaper-originals` (SHA-256 verified) |
| **Preview & Thumbnail** | Versioned `wallpapers/wall-8e2ed2a90eb14e20a4ffb7723f19f411/r-5a4cf55f/{preview,thumbnail}.webp` in public `wallpaper-previews` (SHA-256 verified) |
| **Storage / Public Visibility** | Public previews visible; private originals blocked from direct public URL serialization and download routes |

---

### C & E. Rejected / Test / Incomplete Database Records (3 non-deleted test records)

| Public ID | Title | Category | Active / Approval | Rights Status | Expiry | Attribution / License | Assets (`original` / `preview`) | Visibility & Downloads | Classification |
|---|---|---|---|---|---|---|---|---|---|
| `wall-05aba8d652e5469395f7a938fd0c9334` | Abstract Test Wallpaper | `minimalist` | `is_active = false`, `approved`, `rights_verified = true` | `verified` (test record, `stoic_test_02`) | None | `Created by Stoicdot` / `Original artwork – Creator owned` | Both private originals + public previews exist; 5 variants missing SHA-256 checksums | **Not publicly visible** (`is_active = false`); downloads disabled via inactive state | Test Artifact (Inactive MVP test) |
| `wall-35b9fbc4b2e34532a581abbbe16d8caf` | AnimeWall Test Artwork | `nature` | `is_active = false`, `rejected`, `rights_verified = false` | `rejected` | None | `Creator permission – AnimeWall test` | None (`0` assets; staged object cleaned up) | Not publicly visible; downloads blocked | **C. Rejected** (Test Artifact) |
| `wall-b0ec7adb6f5343f1bf2f5b60727f0e51` | Test Anime Wallpaper | `nature` | `is_active = false`, `rejected`, `rights_verified = false` | None (`0` rights records) | N/A | `Pending verification` / `None` | None (`0` assets) | Not publicly visible; downloads blocked | **C. Rejected & E. Incomplete** (Test Artifact) |

---

### D. Frontend Demo Preview Showcase (`js/data.js`)

- **Total cards:** `23` Unsplash demo wallpapers (`60` Unsplash image URLs across `52` unique URLs), paired with `8` demo categories and `6` demo collections.
- **Public Behavior (`js/app.js` + `js/config.js`):**
  - Strictly flagged `_isDemoPreview = true` and badged `"Demo Preview"` whenever `ANIMEWALL_SHOW_DEMO_SHOWCASE = true`.
  - Unverified artist/studio/license claims are masked (`"Unverified Demo Asset (Placeholder)"`), and downloads/favorites/view tracking are disabled.
  - **Cannot** be promoted to verified production artwork; remains gated behind `ANIMEWALL_SHOW_DEMO_SHOWCASE` until verified non-test DB artworks reach at least `8`.

---

## 3. Target Gap & Missing Artwork Requirements

- **Current Verified Production Count:** `1`
- **Public Beta Minimum Target:** `8`
- **Remaining Gap:** **`7` verified non-test artworks**

To close this gap safely without infringing third-party IP:
1. Obtain **`7` human-provided original or explicitly licensed anime-inspired artworks** (e.g., founder original illustrations, verified CC0 / CC-BY 4.0 / documented creator-permitted works, or verified AI-assisted original creations with explicit attribution and clean non-infringing subjects).
2. Submit each via `POST /api/submissions` (staging private assets in `wallpaper-submissions`) with complete creator, rights holder, license, territory (`worldwide`), grant date, and documented authorization evidence (`evidence_summary` or private `permission_evidence_path`).
3. Verify each rights record through `PATCH /api/admin/rights/{rights_id}/review` (`rights:manage`) and approve via `PATCH /api/admin/submissions/{public_id}` (`submissions:moderate`).
4. Re-run `python -m app.scripts.audit_catalog --fail-if-not-ready` until `verified_production_count >= 8` before setting `window.ANIMEWALL_SHOW_DEMO_SHOWCASE = false` in production `js/config.js`.
