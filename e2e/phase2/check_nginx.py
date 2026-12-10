"""Edge checks THROUGH nginx (unified.conf). Raw paths are sent as-is (http.client does not
normalize), the Host header selects the vhost. Fake/unauthenticated requests only.

A request is an EDGE DENY when it gets 403 + header X-Edge-Deny: 1 + body "denied at the edge".
D8: the old Many host (MANY_HOST, "localhost" here) is retired. It proxies only /webhooks/meta (to the
SaaS API's native webhook) and answers every other path with 301 to the SaaS web root, so the old Many
signed, SSO-exchange and admin routes can no longer reach any app.
"""

import http.client
import json
import os
import sys
import uuid

EDGE = (os.environ.get("EDGE_HOST", "nginx"), int(os.environ.get("EDGE_PORT", "80")))
MANY, SAAS_WEB, SAAS_API = "localhost", "saas.localhost", "saas-api.localhost"
UID = str(uuid.uuid4())
results: list[dict] = []


def call(
    method: str, host: str, path: str, body: bytes | None = None, headers: dict | None = None
) -> dict:
    conn = http.client.HTTPConnection(*EDGE, timeout=15)
    conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    conn.putheader("Host", host)
    conn.putheader("Content-Length", str(len(body or b"")))
    conn.putheader("Content-Type", "application/json")
    for name, value in (headers or {}).items():
        conn.putheader(name, value)
    conn.endheaders(body or b"")
    response = conn.getresponse()
    text = response.read().decode("utf-8", "replace")
    out = {
        "status": response.status,
        "edge_deny": response.getheader("X-Edge-Deny") == "1" and "denied at the edge" in text,
        "location": response.getheader("Location") or "",
        "body": text[:120].replace("\n", " "),
    }
    conn.close()
    return out


def check(name: str, method: str, host: str, path: str, expect: str) -> None:
    got = call(method, host, path, b"{}" if method == "POST" else None)
    # The apps answer with a JSON error body: Many {"detail": ...}, SaaS {"error": {...}}.
    is_json_detail = got["body"].lstrip().startswith("{") and ('"detail"' in got["body"] or '"error"' in got["body"])
    if expect == "deny":
        ok = got["status"] == 403 and got["edge_deny"]
    elif expect == "app_401_403":
        ok = got["status"] in (401, 403) and not got["edge_deny"] and is_json_detail
    elif expect == "deny_or_unreached":
        ok = got["edge_deny"] or got["status"] in (400, 404)
    elif expect == "app_4xx_json":
        # The app answered with its own JSON error (flag off: 404): reached, not denied at the edge.
        ok = 400 <= got["status"] < 500 and not got["edge_deny"] and is_json_detail
    elif expect == "redirect_or_4xx":
        ok = got["status"] in (307, 308, 404, 405) and not got["edge_deny"]
    elif expect == "not_found":
        ok = got["status"] in (404, 405) and not got["edge_deny"]
    elif expect == "retired_redirect":
        # D8 retired Many host: 301 to the SaaS web root (dev edge scheme is http), nothing proxied.
        ok = got["status"] == 301 and got["location"] == f"http://{SAAS_WEB}/" and not got["edge_deny"]
    elif expect == "ok":
        ok = got["status"] < 500 and not got["edge_deny"]
    else:
        raise ValueError(expect)
    results.append({"check": name, "method": method, "host": host, "path": path, "expect": expect, **got, "ok": ok})
    print(json.dumps(results[-1]), flush=True)


# (a) D8 retired Many host: the old Many routes (signed service-to-service, SSO exchange, delegation
# admin, login, health, dashboard) all answer 301 to the SaaS web root, in every spelling. None reaches an app.
for method, path in (
    ("GET", "/"),
    ("GET", "/health"),
    ("GET", "/some/old/page?x=1"),
    ("POST", "/api/saas/messages"),
    ("POST", "/saas/messages"),
    ("POST", "//api/saas/messages"),
    ("POST", "/api/%73aas/messages"),
    ("POST", "/API/saas/messages"),
    ("GET", "/api/saas/connections/x/health"),
    ("POST", "/auth/sso/exchange"),
    ("POST", "/api/auth/sso/exchange"),
    ("POST", "/AUTH/sso/exchange"),
    ("POST", "/auth/login"),
    ("GET", f"/api/instagram/accounts/{UID}/saas-delegation"),
    ("GET", "/webhooks/meta/"),
    ("POST", "/WEBHOOKS/meta"),
):
    check("retired-many-host-redirects", method, MANY, path, "retired_redirect")
# The Meta webhook safety net: forwarded to the SaaS API's native webhook, which answers with its own
# JSON (flag off: 404 like an unknown route; flag on: an unsigned POST or a GET without the verify token
# is refused). Never an nginx 404/5xx and never the redirect.
for method, path in (("GET", "/webhooks/meta"), ("POST", "/webhooks/meta"), ("GET", "/webhooks/meta?hub.mode=subscribe")):
    check("retired-many-host-webhook-reaches-saas-api", method, MANY, path, "app_4xx_json")

# SaaS signed events endpoint: denied on BOTH hosts that reach saas-api.
for host in (SAAS_API, SAAS_WEB):
    for path in (
        "/api/channels/manyosiris/events",
        "//api/channels/manyosiris/events",
        "/api/%63hannels/manyosiris/events",
        "/api/channels/%6danyosiris/events",
        "/api/channels/%6Danyosiris/%65vents",
        "/api/channels/../channels/manyosiris/events",
        "/api/./channels/manyosiris/events",
        "/api/channels/manyosiris/events/",
    ):
        check("saas-signed-events", "POST", host, path, "deny")
    check("saas-signed-events-unreached", "POST", host, "/api/channels%2fmanyosiris%2fevents", "deny_or_unreached")
    for path in ("/API/channels/manyosiris/events", "/Api/channels/manyosiris/events"):
        check("saas-signed-events-mixedcase", "POST", host, path, "deny")
    check("saas-signed-events-mixedcase-segment", "POST", host, "/api/CHANNELS/manyosiris/events", "deny_or_unreached")

# (b) Admin routes must reach the app and get ITS 401/403, not the edge deny.
# SaaS admin API (session auth) is not shadowed either.
check("saas-admin-not-shadowed", "GET", SAAS_API, "/api/v1/platform/channel-connections", "app_401_403")
check("saas-admin-via-web-not-shadowed", "GET", SAAS_WEB, "/api/v1/platform/channel-connections", "app_401_403")

# Routing sanity (the vhosts reach the right services).
check("saas-api-ready", "GET", SAAS_API, "/ready", "ok")
check("saas-web", "GET", SAAS_WEB, "/", "ok")

# (c) SSO exchange (Phase 4F) went with Many in D8; on the retired Many host it redirects (above).
# Not routed to Many on the SaaS hosts (404 from the SaaS API or from Next, never 2xx).
for host in (SAAS_API, SAAS_WEB):
    for path in ("/auth/sso/exchange", "/AUTH/sso/exchange"):
        check("sso-exchange-not-on-saas-hosts", "POST", host, path, "not_found")
# SaaS issuing routes are ordinary app routes on the SaaS hosts (flag off: the app answers 404).
for host in (SAAS_API, SAAS_WEB):
    check("sso-issuer-routes-reach-the-saas-app", "POST", host, "/api/v1/sso/assertions", "app_4xx_json")
    check("sso-issuer-authorize-reaches-the-saas-app", "GET", host, "/api/v1/sso/authorize", "app_4xx_json")


# (d) Native Meta webhook (Phase D1b): public on the SaaS API host only. Reached there, the app
# answers with its own JSON (flag off: 404 like an unknown route; flag on: unsigned is refused 403).
for method in ("GET", "POST"):
    check("meta-webhook-reaches-saas-api", method, SAAS_API, "/api/meta/webhook", "app_4xx_json")
# Never through the SaaS web host (Next would rewrite /api/meta/* to saas-api), in any spelling.
for path in (
    "/api/meta/webhook",
    "//api/meta/webhook",
    "/api/%6deta/webhook",
    "/api/./meta/webhook",
    "/api/x/../meta/webhook",
    "/api/meta/webhook/",
    "/API/meta/webhook",
    "/Api/Meta/webhook",
):
    check("meta-webhook-denied-on-web-host", "POST", SAAS_WEB, path, "deny")
check("meta-webhook-get-denied-on-web-host", "GET", SAAS_WEB, "/api/meta/webhook", "deny")
# The signed events endpoint stays denied next to the new location.
check("signed-events-still-denied-after-meta", "POST", SAAS_API, "/api/channels/manyosiris/events", "deny")


def spoofed_login(host: str, attempt: int) -> dict:
    body = json.dumps({"email": "nobody@example.com", "password": "not-a-real-password"}).encode()
    forged = {"X-Forwarded-For": f"198.51.100.{attempt}"}
    return call("POST", host, "/api/v1/auth/login", body, forged)


def forwarded_for_cannot_be_forged() -> None:
    """The SaaS login limit is per client address; a forged header must not reset it."""
    api = [spoofed_login(SAAS_API, n) for n in range(1, 31)]
    via_web = spoofed_login(SAAS_WEB, 200)  # same real address, so the same full bucket
    limited = sum(1 for a in api if a["status"] == 429)
    ok = limited >= 1 and via_web["status"] == 429
    results.append({"check": "saas-login-limit-ignores-forged-forwarded-for", "method": "POST",
                    "host": SAAS_API, "path": "/api/v1/auth/login", "expect": "rate_limited",
                    "status": api[-1]["status"], "edge_deny": False,
                    "body": f"{limited} of {len(api)} API logins limited; web host answered {via_web['status']}",
                    "ok": ok})
    print(json.dumps(results[-1]), flush=True)


forwarded_for_cannot_be_forged()

failed = [r for r in results if not r["ok"]]
print(f"SUMMARY nginx_checks total={len(results)} passed={len(results) - len(failed)} failed={len(failed)}")
sys.exit(1 if failed else 0)
