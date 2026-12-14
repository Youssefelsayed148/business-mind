"""Tests for check_outside.py against a local fake edge (real TLS, fake answers)."""

from __future__ import annotations

import http.server
import socket
import ssl
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

import check_outside as co

HOSTS = ("many.test", "saas.test", "api.test")


def _certs(tmp: Path, days: int = 60) -> tuple[Path, Path, Path]:
    sh = (
        f"cd {tmp} && openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes "
        "-keyout ca.key -out ca.pem -days 30 -subj /CN=testca -addext basicConstraints=critical,CA:TRUE -addext keyUsage=critical,keyCertSign "
        "&& openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -keyout s.key "
        "-out s.csr -subj /CN=many.test && printf 'subjectAltName=DNS:many.test,DNS:saas.test,DNS:api.test' > s.ext "
        f"&& openssl x509 -req -in s.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days {days} -extfile s.ext -out s.pem"
    )
    subprocess.run(sh, shell=True, check=True, capture_output=True)
    return tmp / "ca.pem", tmp / "s.pem", tmp / "s.key"


def _handler(
    leak: bool, hsts: bool, redirect_ok: int | bool, retired_ok: bool = True, webhook_status: int = 403
):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a: object) -> None:
            pass

        def _send(self, code: int, body: str = "", headers: dict[str, str] | None = None) -> None:
            self.send_response(code)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            if hsts and self.server.is_tls:  # type: ignore[attr-defined]
                self.send_header("Strict-Transport-Security", "max-age=1")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body.encode())

        def do_GET(self) -> None:
            host = self.headers["Host"]
            if not self.server.is_tls:  # type: ignore[attr-defined]
                loc = f"https://{host}{self.path}"
                self._send(redirect_ok if redirect_ok else 200, "", {"Location": loc})
            elif host == "many.test" and self.path == "/webhooks/meta":
                # Retired Many host: forwarded to the SaaS API, which refuses a GET without a valid token.
                self._send(webhook_status, '{"error": {}}')
            elif host == "many.test":
                if retired_ok:
                    self._send(301, "", {"Location": "https://saas.test/"})
                else:
                    self._send(200, "old many page")
            elif self.path in ("/health", "/ready"):
                self._send(200, "ok")
            else:
                self._send(200, "page")

        def do_POST(self) -> None:
            if leak and self.path == "/api/channels/manyosiris/events":
                self._send(200, "{}")
            else:
                self._send(403, "denied at the edge\n", {"X-Edge-Deny": "1"})

    return H


class Fake:
    def __init__(self, tmp: Path, days: int = 60, **kw: object) -> None:
        self.ca, pem, key = _certs(tmp, days)
        flags = {"leak": False, "hsts": True, "redirect_ok": 301, **kw}
        h = _handler(**flags)
        self.https = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        self.https.is_tls = True  # type: ignore[attr-defined]
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(pem, key)
        self.https.socket = ctx.wrap_socket(self.https.socket, server_side=True)
        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
        self.http.is_tls = False  # type: ignore[attr-defined]
        for srv in (self.https, self.http):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.ctx = ssl.create_default_context(cafile=str(self.ca))

    def targets(self) -> dict[str, co.Target]:
        hp, pp = self.https.server_address[1], self.http.server_address[1]
        return {
            "many": co.Target(HOSTS[0], "127.0.0.1", hp, pp),
            "saas_web": co.Target(HOSTS[1], "127.0.0.1", hp, pp),
            "saas_api": co.Target(HOSTS[2], "127.0.0.1", hp, pp),
        }

    def close(self) -> None:
        for srv in (self.https, self.http):
            srv.shutdown()
            srv.server_close()


class CheckOutside(unittest.TestCase):
    def _run(self, **kw: object) -> list[tuple[bool, str]]:
        days = int(kw.pop("days", 60))  # type: ignore[arg-type]
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Fake(Path(tmp.name), days, **kw)
        self.addCleanup(fake.close)
        return co.run(fake.targets(), 14, fake.ctx)

    def test_everything_correct_passes(self) -> None:
        results = self._run()
        self.assertTrue(all(ok for ok, _ in results), [t for ok, t in results if not ok])
        # 3 hosts x (redirect, certificate, HSTS) + 2 retired-host checks + 2 denies + SaaS API /ready.
        self.assertEqual(len(results), 14)
        texts = " ".join(t for _, t in results)
        for gone in ("/auth/sso/exchange", "/api/saas/messages", "/saas/messages", "many.test/health"):
            self.assertNotIn(gone, texts)

    def test_a_leaked_signed_events_route_fails(self) -> None:
        results = self._run(leak=True)
        bad = [t for ok, t in results if not ok]
        self.assertEqual(len(bad), 2, bad)  # on both SaaS hosts
        self.assertTrue(all("/api/channels/manyosiris/events" in t for t in bad), bad)

    def test_the_retired_host_serving_a_page_instead_of_the_redirect_fails(self) -> None:
        bad = [t for ok, t in self._run(retired_ok=False) if not ok]
        self.assertEqual(len(bad), 1, bad)
        self.assertIn("redirects to https://saas.test/", bad[0])

    def test_the_webhook_safety_net_not_forwarded_fails(self) -> None:
        for status in (404, 502):
            bad = [t for ok, t in self._run(webhook_status=status) if not ok]
            self.assertEqual(len(bad), 1, (status, bad))
            self.assertIn("/webhooks/meta", bad[0])

    def test_the_webhook_refusing_an_unverified_get_passes(self) -> None:
        for status in (400, 403):
            results = self._run(webhook_status=status)
            self.assertTrue(all(ok for ok, _ in results), [t for ok, t in results if not ok])

    def test_missing_hsts_fails(self) -> None:
        self.assertTrue(any(not ok and "HSTS" in t for ok, t in self._run(hsts=False)))

    def test_308_redirect_passes(self) -> None:
        self.assertTrue(all(ok for ok, t in self._run(redirect_ok=308) if "redirects" in t))

    def test_no_redirect_fails(self) -> None:
        self.assertTrue(any(not ok and "redirects" in t for ok, t in self._run(redirect_ok=False)))

    def test_untrusted_certificate_fails(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Fake(Path(tmp.name))
        self.addCleanup(fake.close)
        results = co.run(fake.targets(), 14, ssl.create_default_context())  # no private CA
        self.assertTrue(any(not ok and "certificate" in t for ok, t in results))

    def test_short_lived_certificate_fails(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        fake = Fake(Path(tmp.name), days=5)
        self.addCleanup(fake.close)
        results = co.run(fake.targets(), 14, fake.ctx)
        self.assertTrue(any(not ok and "days left" in t for ok, t in results))


if __name__ == "__main__":
    unittest.main()
