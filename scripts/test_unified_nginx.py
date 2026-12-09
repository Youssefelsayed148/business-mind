"""Static checks on nginx/unified.conf. The live behaviour is checked by e2e/phase2/check_nginx.py."""

from __future__ import annotations

import re
from pathlib import Path

CONF = (Path(__file__).resolve().parents[1] / "nginx" / "unified.conf").read_text(
    encoding="utf-8"
)


def _server(name_variable: str) -> str:
    """The text of the server block whose server_name is ${name_variable}."""
    blocks = re.split(r"(?m)^server \{", CONF)[1:]
    found = [b for b in blocks if f"server_name ${{{name_variable}}};" in b]
    assert len(found) == 1, name_variable
    return found[0]


def test_saas_hosts_replace_the_client_supplied_forwarded_for_header() -> None:
    # The SaaS API scopes its rate limits by the first X-Forwarded-For value, so the edge must
    # overwrite that header instead of appending to whatever the client sent.
    for host in ("MANY_HOST", "SAAS_WEB_HOST", "SAAS_API_HOST"):
        values = re.findall(r"proxy_set_header X-Forwarded-For (\S+);", _server(host))
        assert values == ["$remote_addr"], (host, values)


def test_every_spelling_of_the_sso_exchange_on_the_many_host_is_denied_at_the_edge() -> (
    None
):
    many = _server("MANY_HOST")
    for selector in (
        "= /auth/sso/exchange",
        "~* ^/auth/sso/exchange/?$",
        "= /api/auth/sso/exchange",
        "~* ^/api/auth/sso/exchange/?$",
    ):
        match = re.search(
            r"(?m)^\s*location " + re.escape(selector) + r" \{(?P<body>[^}]*)\}", many
        )
        assert match, selector
        body = match["body"]
        assert "return 403" in body, selector
        assert "X-Edge-Deny 1" in body, selector
        assert "proxy_pass" not in body, selector
        assert "limit_req" not in body, selector


def test_the_exchange_has_no_public_proxy_location_or_limit_zone_left() -> None:
    assert "sso_exchange" not in CONF.replace("sso_exchange limit", "")
    for host in ("SAAS_WEB_HOST", "SAAS_API_HOST"):
        assert "sso/exchange" not in _server(host)


def test_the_exchange_regex_twins_match_every_odd_spelling() -> None:
    twins = (r"^/auth/sso/exchange/?$", r"^/api/auth/sso/exchange/?$")
    for path in (
        "/AUTH/sso/exchange",
        "/Auth/SSO/Exchange",
        "/auth/sso/exchange/",
        "/API/auth/sso/EXCHANGE/",
    ):
        assert any(re.match(t, path, re.IGNORECASE) for t in twins), path


def test_the_edge_never_frames_or_csp_blocks_the_saas_hosts_so_the_widget_keeps_working() -> None:
    # G-09: the SaaS web app sets its own frame rules per route (dashboard: none; widget frame page:
    # the per-bot list). An X-Frame-Options or CSP added here would override that and break the widget.
    for host in ("SAAS_WEB_HOST", "SAAS_API_HOST"):
        block = _server(host)
        assert "X-Frame-Options" not in block, host
        assert "Content-Security-Policy" not in block, host
        assert "X-Content-Type-Options nosniff" in block, host
        assert "Referrer-Policy" in block, host
    assert "X-Frame-Options SAMEORIGIN" in _server("MANY_HOST")


def test_hsts_never_covers_subdomains_because_the_host_serves_other_sites() -> None:
    root = Path(__file__).resolve().parents[1]
    for name in ("nginx/edge/https/tls-common.conf", "deploy/caddy/business-mind.caddy"):
        text = (root / name).read_text(encoding="utf-8")
        assert "Strict-Transport-Security" in text, name
        assert "includeSubDomains" not in text, name


def test_many_host_has_no_root_proxy_for_paths_that_are_dashboard_pages() -> None:
    # A refresh on /campaigns/<id> must reach the dashboard page, not the API. The dashboard calls
    # the API under /api/ (NEXT_PUBLIC_API_URL), which is kept; the Meta, auth and webhook paths stay.
    block = _server("MANY_HOST")
    for name in ("campaigns", "leads", "messages", "logs"):
        assert f"location /{name}/ " not in block, name
    for kept in ("/api/", "/auth/", "/meta/", "/instagram/", "/stats/", "/webhooks/"):
        assert f"location {kept} " in block, kept


def test_dashboard_build_url_ends_in_api_in_both_compose_files() -> None:
    root = Path(__file__).resolve().parents[1]
    for name in ("docker-compose.unified.yml", "docker-compose.unified.prod.yml"):
        text = (root / name).read_text(encoding="utf-8")
        lines = [ln for ln in text.splitlines() if ln.strip().startswith("NEXT_PUBLIC_API_URL:")]
        assert len(lines) == 1 and lines[0].rstrip().endswith("}/api"), (name, lines)


def _log_format() -> str:
    match = re.search(r"(?s)log_format scrubbed (.*?);", CONF)
    assert match
    return match.group(1)


def test_every_host_logs_with_the_scrubbed_format_so_no_token_reaches_the_access_log() -> None:
    # F2: invitation tokens are in the query string, opt-in tokens in the path, and the Referer
    # of the page's own calls holds the page address. A server without its own access_log would
    # inherit the image's default line, which has all three.
    for host in ("MANY_HOST", "SAAS_WEB_HOST", "SAAS_API_HOST"):
        lines = re.findall(r"access_log (\S+) (\S+);", _server(host))
        assert lines == [("/var/log/nginx/access.log", "scrubbed")], (host, lines)
    top = CONF.split("\nserver {", 1)[0]
    assert not re.search(r"(?m)^\s*access_log\b", top)


def test_the_scrubbed_format_has_no_query_referer_cookie_or_raw_request_line() -> None:
    fmt = _log_format()
    for forbidden in (
        "$request ",
        "$request\"",
        "$request_uri",
        "$args",
        "$query_string",
        "$http_referer",
        "$http_cookie",
        "$http_authorization",
        "$http_x_",
    ):
        assert forbidden not in fmt, forbidden
    assert "$log_path" in fmt


def test_the_log_path_map_redacts_both_opt_in_spellings_and_nothing_else() -> None:
    block = re.search(r"(?s)map \$uri \$log_path \{(.*?)\}", CONF)
    assert block
    rules = re.findall(r'(?m)^\s*~(\S+)\s+"([^"]+)";', block[1])
    assert len(rules) == 2

    def logged(path: str) -> str:
        for pattern, value in rules:
            if re.search(pattern, path):
                return value
        return path

    secret = "tok.ABC-123_secret"
    assert secret not in logged(f"/opt-in/{secret}")
    assert secret not in logged(f"/api/v1/many/public/whatsapp/opt-in/{secret}")
    assert logged("/accept-invite") == "/accept-invite"
    assert logged("/api/v1/me") == "/api/v1/me"
