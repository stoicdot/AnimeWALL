"""Regression tests for Milestone 7.2: Nginx security header inheritance and MFA edge rate limiting."""
from __future__ import annotations

from collections import Counter
from pathlib import Path
import re

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
NGINX_DIR = REPO_ROOT / "deploy" / "nginx"
TEMPLATE_PATH = NGINX_DIR / "animewall.conf.template"

REQUIRED_SECURITY_HEADERS = (
    "Strict-Transport-Security",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "Permissions-Policy",
    "Content-Security-Policy",
)


def _inline_includes(text: str, *, _depth: int = 0) -> str:
    if _depth > 5:
        raise AssertionError("Nested include depth exceeded 5")
    out_lines: list[str] = []
    for line in text.splitlines():
        match = re.match(r"^\s*include\s+([^;]+);\s*$", line)
        if match:
            rel_target = match.group(1).strip()
            snippet_file = NGINX_DIR / rel_target
            assert snippet_file.is_file(), f"Missing Nginx snippet: {snippet_file}"
            out_lines.append(_inline_includes(snippet_file.read_text(encoding="utf-8"), _depth=_depth + 1))
        else:
            out_lines.append(line)
    return "\n".join(out_lines)


def _extract_brace_blocks(text: str, header_prefix: str) -> list[tuple[str, str]]:
    """Return list of (block_header, block_body) for balanced top-level or nested brace blocks."""
    results: list[tuple[str, str]] = []
    pattern = re.compile(rf"^{re.escape(header_prefix)}([^{{]*)\{{", re.MULTILINE)
    idx = 0
    while True:
        match = pattern.search(text, idx)
        if not match:
            break
        start_body = match.end()
        depth = 1
        pos = start_body
        while pos < len(text) and depth > 0:
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
            pos += 1
        assert depth == 0, f"Unbalanced braces in block: {match.group(0)}"
        results.append((match.group(1).strip(), text[start_body : pos - 1]))
        idx = pos
    return results


def _parse_directives(body: str) -> list[str]:
    directives: list[str] = []
    buf: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        buf.append(line)
        if line.endswith(";") or line.endswith("{") or line.endswith("}"):
            directives.append(" ".join(buf))
            buf.clear()
    return directives


def _parse_add_headers(body: str) -> list[tuple[str, str, bool]]:
    parsed: list[tuple[str, str, bool]] = []
    for stmt in _parse_directives(body):
        m = re.match(r'^add_header\s+([A-Za-z0-9-]+)\s+"([^"]*)"(\s+always)?;$', stmt)
        if m:
            parsed.append((m.group(1), m.group(2), bool(m.group(3))))
    return parsed


def _parse_proxy_hide_headers(body: str) -> set[str]:
    hidden: set[str] = set()
    for stmt in _parse_directives(body):
        m = re.match(r"^proxy_hide_header\s+([A-Za-z0-9-]+);$", stmt)
        if m:
            hidden.add(m.group(1))
    return hidden


def _effective_headers_for_location(server_body_without_locations: str, location_body: str) -> list[tuple[str, str, bool]]:
    """Model Nginx `add_header` inheritance: any location `add_header` suppresses server-level `add_header`."""
    loc_headers = _parse_add_headers(location_body)
    if loc_headers:
        return loc_headers
    return _parse_add_headers(server_body_without_locations)


def _match_nginx_location(locations: list[tuple[str, str]], request_path: str) -> tuple[str, str]:
    """Resolve Nginx location precedence: exact `=`, first regex `~`/`~*`, then longest prefix."""
    for modifier_and_path, body in locations:
        if modifier_and_path.startswith("= "):
            if request_path == modifier_and_path[2:].strip():
                return modifier_and_path, body

    for modifier_and_path, body in locations:
        if modifier_and_path.startswith("~* "):
            regex = modifier_and_path[3:].strip()
            if re.search(regex, request_path, re.IGNORECASE):
                return modifier_and_path, body
        elif modifier_and_path.startswith("~ "):
            regex = modifier_and_path[2:].strip()
            if re.search(regex, request_path):
                return modifier_and_path, body

    best: tuple[str, str] | None = None
    best_len = -1
    for modifier_and_path, body in locations:
        if modifier_and_path.startswith(("= ", "~ ", "~* ")):
            continue
        prefix = modifier_and_path.strip()
        if request_path.startswith(prefix) and len(prefix) > best_len:
            best = (modifier_and_path, body)
            best_len = len(prefix)

    assert best is not None, f"No location matched {request_path}"
    return best


def _load_https_server() -> tuple[str, str, str, list[tuple[str, str]]]:
    raw_template = TEMPLATE_PATH.read_text(encoding="utf-8")
    resolved = _inline_includes(raw_template)
    server_blocks = _extract_brace_blocks(resolved, "server ")
    assert len(server_blocks) == 2
    http_body = server_blocks[0][1]
    https_body = server_blocks[1][1]
    locations = _extract_brace_blocks(https_body, "    location ")
    server_outside_locations = https_body.split("    location ", 1)[0]
    return resolved, http_body, server_outside_locations, locations


def test_nginx_template_and_snippets_have_balanced_syntax():
    files = [TEMPLATE_PATH, *sorted((NGINX_DIR / "snippets").glob("*.conf"))]
    assert len(files) >= 5
    for cfg in files:
        text = cfg.read_text(encoding="utf-8")
        assert text.count("{") == text.count("}"), f"Unbalanced braces in {cfg.name}"


def test_http_server_redirects_to_https_without_hsts():
    _resolved, http_body, _server_prefix, _locations = _load_https_server()
    assert "listen 80;" in http_body
    assert "return 301 https://$host$request_uri;" in http_body
    assert "Strict-Transport-Security" not in http_body


@pytest.mark.parametrize(
    ("request_path", "expected_location", "expected_cache_control"),
    [
        ("/", "/", "no-cache"),
        ("/index.html", "/", "no-cache"),
        ("/js/config.js", "= /js/config.js", "no-cache, no-store, must-revalidate"),
        ("/js/app.js", r"~* \.(?:css|js|svg|png|jpg|jpeg|webp|woff2?)$", "public, max-age=604800"),
        ("/css/main.css", r"~* \.(?:css|js|svg|png|jpg|jpeg|webp|woff2?)$", "public, max-age=604800"),
        ("/images/wall.webp", r"~* \.(?:css|js|svg|png|jpg|jpeg|webp|woff2?)$", "public, max-age=604800"),
    ],
)
def test_frontend_locations_retain_all_security_headers_without_duplicates(
    request_path: str,
    expected_location: str,
    expected_cache_control: str,
):
    _resolved, _http_body, server_prefix, locations = _load_https_server()
    matched_loc, loc_body = _match_nginx_location(locations, request_path)
    assert matched_loc == expected_location

    effective = _effective_headers_for_location(server_prefix, loc_body)
    counts = Counter(name for name, _val, _always in effective)
    by_name = {name: (val, always) for name, val, always in effective}

    for header in REQUIRED_SECURITY_HEADERS:
        assert counts[header] == 1, f"{matched_loc} expected 1 {header}, got {counts[header]}"
        assert by_name[header][1] is True, f"{matched_loc} missing 'always' on {header}"

    assert by_name["Strict-Transport-Security"][0] == "max-age=31536000; includeSubDomains"
    assert by_name["X-Content-Type-Options"][0] == "nosniff"
    assert by_name["X-Frame-Options"][0] == "DENY"
    assert by_name["Referrer-Policy"][0] == "strict-origin-when-cross-origin"
    assert by_name["Permissions-Policy"][0] == "camera=(), microphone=(), geolocation=(), payment=()"

    csp = by_name["Content-Security-Policy"][0]
    assert "script-src 'self';" in csp
    assert "'unsafe-eval'" not in csp
    assert "object-src 'none'" in csp
    assert "frame-ancestors 'none'" in csp

    assert counts["Cache-Control"] == 1
    assert by_name["Cache-Control"] == (expected_cache_control, True)


@pytest.mark.parametrize(
    "api_path",
    [
        "/api/auth/mfa/enroll/begin",
        "/api/auth/mfa/enroll/verify",
        "/api/auth/mfa/verify",
        "/api/auth/mfa/step-up",
        "/api/auth/mfa/recovery-codes/regenerate",
        "/api/auth/mfa/disable",
        "/api/admin/users/00000000-0000-0000-0000-000000000001/mfa/reset",
        "/api/auth/login",
        "/api/submissions",
        "/api/wallpapers",
    ],
)
def test_api_locations_enforce_strict_non_duplicate_headers_without_frontend_csp(api_path: str):
    _resolved, _http_body, server_prefix, locations = _load_https_server()
    assert _parse_add_headers(server_prefix) == [], "Server-level add_header would silently collide with locations"

    matched_loc, loc_body = _match_nginx_location(locations, api_path)
    hidden = _parse_proxy_hide_headers(loc_body)
    for header in REQUIRED_SECURITY_HEADERS:
        assert header in hidden, f"{matched_loc} must hide upstream {header} to avoid duplicates"

    effective = _effective_headers_for_location(server_prefix, loc_body)
    counts = Counter(name for name, _val, _always in effective)
    by_name = {name: (val, always) for name, val, always in effective}
    for header in REQUIRED_SECURITY_HEADERS:
        assert counts[header] == 1
        assert by_name[header][1] is True

    assert by_name["Content-Security-Policy"][0] == "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
    assert "proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;" in loc_body
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in loc_body


@pytest.mark.parametrize(
    ("mfa_path", "expected_loc"),
    [
        ("/api/auth/mfa/enroll/begin", "~ ^/api/auth/mfa/"),
        ("/api/auth/mfa/enroll/verify", "~ ^/api/auth/mfa/"),
        ("/api/auth/mfa/verify", "~ ^/api/auth/mfa/"),
        ("/api/auth/mfa/step-up", "~ ^/api/auth/mfa/"),
        ("/api/auth/mfa/recovery-codes/regenerate", "~ ^/api/auth/mfa/"),
        ("/api/auth/mfa/disable", "~ ^/api/auth/mfa/"),
        ("/api/admin/users/00000000-0000-0000-0000-000000000001/mfa/reset", "~ ^/api/admin/users/[^/]+/mfa/reset$"),
    ],
)
def test_mfa_endpoints_hit_dedicated_edge_rate_limit_before_general_api(mfa_path: str, expected_loc: str):
    resolved, _http_body, _server_prefix, locations = _load_https_server()
    assert "limit_req_zone $binary_remote_addr zone=animewall_api_mfa:10m rate=6r/m;" in resolved
    assert "limit_req_status 429;" in resolved

    matched_loc, loc_body = _match_nginx_location(locations, mfa_path)
    assert matched_loc == expected_loc
    assert "limit_req zone=animewall_api_mfa" in loc_body
    assert "nodelay;" in loc_body
    assert re.search(r"burst=[35]\s+nodelay;", loc_body)


def test_nginx_sanitized_logging_excludes_query_strings_headers_and_bodies():
    raw_template = TEMPLATE_PATH.read_text(encoding="utf-8")
    assert "log_format animewall_sanitized" in raw_template
    assert '"$request_method $uri $server_protocol"' in raw_template
    assert "access_log /var/log/nginx/animewall.access.log animewall_sanitized;" in raw_template
    for forbidden in ("$request_body", "$http_authorization", "$http_cookie", "$args", "$query_string"):
        assert forbidden not in raw_template


@pytest.mark.parametrize(
    ("blocked_path", "expected_loc"),
    [
        ("/docs", r"~ ^/(docs|redoc|openapi\.json)$"),
        ("/redoc", r"~ ^/(docs|redoc|openapi\.json)$"),
        ("/openapi.json", r"~ ^/(docs|redoc|openapi\.json)$"),
        ("/.env", r"~ /\.(?!well-known)"),
        ("/.git/config", r"~ /\.(?!well-known)"),
    ],
)
def test_nginx_blocks_internal_docs_and_dotfiles_with_404_and_security_headers(blocked_path: str, expected_loc: str):
    _resolved, _http_body, server_prefix, locations = _load_https_server()
    matched_loc, loc_body = _match_nginx_location(locations, blocked_path)
    assert matched_loc == expected_loc
    assert "return 404;" in loc_body

    effective = _effective_headers_for_location(server_prefix, loc_body)
    by_name = {name: (val, always) for name, val, always in effective}
    for header in REQUIRED_SECURITY_HEADERS:
        assert header in by_name
        assert by_name[header][1] is True

    # Allow /.well-known/ ACME challenges to pass through dotfile guard cleanly
    well_known_loc, _ = _match_nginx_location(locations, "/.well-known/acme-challenge/test-token")
    assert well_known_loc == "/"
