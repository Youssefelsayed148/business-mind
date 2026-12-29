"""Static checks on nginx/unified.conf. The live behaviour is not checked here."""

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
    for host in ("SAAS_WEB_HOST", "SAAS_API_HOST"):
        values = re.findall(r"proxy_set_header X-Forwarded-For (\S+);", _server(host))
        assert values == ["$remote_addr"], (host, values)


def test_the_exchange_has_no_public_proxy_location_or_limit_zone_left() -> None:
    assert "sso_exchange" not in CONF
    for host in ("SAAS_WEB_HOST", "SAAS_API_HOST"):
        assert "sso/exchange" not in _server(host)


def test_the_edge_never_frames_or_csp_blocks_the_saas_hosts_so_the_widget_keeps_working() -> None:
    # G-09: the SaaS web app sets its own frame rules per route (dashboard: none; widget frame page:
    # the per-bot list). An X-Frame-Options or CSP added here would override that and break the widget.
    for host in ("SAAS_WEB_HOST", "SAAS_API_HOST"):
        block = _server(host)
        assert "X-Frame-Options" not in block, host
        assert "Content-Security-Policy" not in block, host
        assert "X-Content-Type-Options nosniff" in block, host
        assert "Referrer-Policy" in block, host


def test_hsts_never_covers_subdomains_because_the_host_serves_other_sites() -> None:
    root = Path(__file__).resolve().parents[1]
    for name in ("nginx/edge/https/tls-common.conf", "deploy/caddy/business-mind.caddy"):
        text = (root / name).read_text(encoding="utf-8")
        assert "Strict-Transport-Security" in text, name
        assert "includeSubDomains" not in text, name


def _log_format() -> str:
    match = re.search(r"(?s)log_format scrubbed (.*?);", CONF)
    assert match
    return match.group(1)


def test_every_host_logs_with_the_scrubbed_format_so_no_token_reaches_the_access_log() -> None:
    # F2: invitation tokens are in the query string, opt-in tokens in the path, and the Referer
    # of the page's own calls holds the page address. A server without its own access_log would
    # inherit the image's default line, which has all three.
    for host in ("SAAS_WEB_HOST", "SAAS_API_HOST"):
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
    assert secret not in logged(f"/api/v1/public/whatsapp/opt-in/{secret}")
    assert logged("/accept-invite") == "/accept-invite"
    assert logged("/api/v1/me") == "/api/v1/me"


def test_the_default_server_answers_health_and_proxies_nothing() -> None:
    blocks = re.split(r"(?m)^server \{", CONF)[1:]
    (default,) = [b for b in blocks if "server_name _;" in b]
    default = default.split("\n# ----")[0]
    assert "listen-default.conf" in default
    assert 'location = /health { default_type text/plain; return 200 "ok\\n"; }' in default
    assert "location / { return 404; }" in default
    assert "proxy_pass" not in default
