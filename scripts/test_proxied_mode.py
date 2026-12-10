"""Shared-VM mode (nginx behind the host's Caddy): the stack must adapt to the host and nothing else.

Renders the real compose files (`docker compose config`, no engine needed) and checks: the whole stack
publishes exactly one port, on loopback, never 80 or 443; no certbot or certificate mounts; the project
name cannot collide with other stacks; internal TLS is unchanged; the Caddy snippet and nginx edge set
carry the headers the backends rely on. Skipped when the `docker compose` CLI is missing."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HAVE_COMPOSE = shutil.which("docker") is not None and (
    subprocess.run(["docker", "compose", "version"], capture_output=True, check=False).returncode
    == 0
)
ENV = {
    "MANY_DB_PASSWORD": "dbm",
    "SAAS_DB_PASSWORD": "dbs",
    "REDIS_PASSWORD": "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718",
    "MANY_HOST": "m.test",
    "SAAS_WEB_HOST": "w.test",
    "SAAS_API_HOST": "a.test",
    "MANY_PUBLIC_URL": "https://m.test",
    "PKI_DIR": "/pki",
    "EDGE_MODE": "proxied",
}
FILES = (
    "docker-compose.unified.yml",
    "docker-compose.unified.prod.yml",
    "docker-compose.unified.proxied.yml",
)


def _render(extra: dict[str, str] | None = None, files: tuple[str, ...] = FILES) -> dict:
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in files:
            shutil.copy(REPO / name, root / name)
        env = {**ENV, **(extra or {})}
        (root / ".env.unified").write_text("".join(f"{k}={v}\n" for k, v in env.items()))
        (root / ".env.saas").write_text("CHAT_OPENAI_API_KEY=x\n")
        args = ["docker", "compose"]
        for name in files:
            args += ["-f", name]
        # LETSENCRYPT_DIR and CERTBOT_WEBROOT are deliberately NOT set: proxied mode must not need them
        # beyond the dummy values scripts/staging/common.sh exports.
        proc_env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "LETSENCRYPT_DIR": "/x", "CERTBOT_WEBROOT": "/x"}
        result = subprocess.run(
            [*args, "--env-file", ".env.unified", "config", "--format", "json"],
            cwd=root, capture_output=True, text=True, check=False, env=proc_env,
        )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)


@unittest.skipUnless(HAVE_COMPOSE, "needs the docker compose CLI")
class ProxiedMode(unittest.TestCase):
    def test_the_stack_publishes_one_loopback_port_and_never_80_or_443(self) -> None:
        published = [
            (name, p)
            for name, svc in _render()["services"].items()
            for p in svc.get("ports", [])
        ]
        self.assertEqual(len(published), 1, published)
        name, port = published[0]
        self.assertEqual(name, "nginx")
        self.assertEqual(port["host_ip"], "127.0.0.1")
        self.assertEqual(int(port["published"]), 18080)
        self.assertEqual(int(port["target"]), 80)

    def test_the_port_can_be_changed_without_editing_a_file(self) -> None:
        port = _render({"PROXIED_PORT": "18123"})["services"]["nginx"]["ports"][0]
        self.assertEqual(int(port["published"]), 18123)

    def test_no_certificate_or_certbot_mount_remains(self) -> None:
        mounts = [v["source"] for v in _render()["services"]["nginx"]["volumes"]]
        self.assertFalse([m for m in mounts if "letsencrypt" in m or "certbot" in m or m == "/x"], mounts)
        self.assertTrue(any(m.endswith("nginx/edge/proxied") for m in mounts), mounts)
        self.assertTrue(any(m.endswith("nginx/upstream/tls") for m in mounts), mounts)

    def test_the_project_cannot_collide_with_other_stacks_on_the_host(self) -> None:
        self.assertEqual(_render()["name"], "business-mind")

    def test_internal_tls_between_nginx_and_the_apis_is_unchanged(self) -> None:
        rendered = _render()["services"]
        self.assertEqual(rendered["nginx"]["environment"]["UPSTREAM_SCHEME"], "https")
        self.assertIn("--ssl-keyfile", rendered["saas-api"]["command"])
        self.assertIn("/pki/saas-api.key", rendered["saas-api"]["command"])
        # D8: Many's services are gone; nothing else in the stack serves an API.
        self.assertFalse([name for name in rendered if name.startswith("many-")])

    def test_direct_mode_is_untouched_by_the_new_overlay(self) -> None:
        services = _render(files=FILES[:2])["services"]
        ports = sorted(int(p["published"]) for p in services["nginx"]["ports"])
        self.assertEqual(ports, [80, 443])


class EdgeFilesAndCaddy(unittest.TestCase):
    def test_every_edge_set_defines_the_scheme_the_backends_are_told(self) -> None:
        for mode, expect in (("http", "$scheme"), ("https", "$scheme"), ("proxied", "https")):
            text = (REPO / "nginx/edge" / mode / "scheme.conf").read_text()
            self.assertRegex(text, r"map \$scheme \$edge_scheme \{ default " + re.escape(expect) + r"; \}")

    def test_the_proxied_set_trusts_forwarded_for_only_from_the_proxy(self) -> None:
        for host in ("many", "web", "api"):
            text = (REPO / "nginx/edge/proxied" / f"listen-{host}.conf").read_text()
            trusted = re.findall(r"set_real_ip_from (\S+);", text)
            self.assertEqual(trusted, ["127.0.0.1", "172.16.0.0/12"], host)
            self.assertIn("real_ip_header X-Forwarded-For;", text)
            self.assertNotIn("0.0.0.0", text)
            self.assertNotIn("listen 443", text)

    def test_the_edge_still_tells_backends_https_through_the_variable(self) -> None:
        conf = (REPO / "nginx/unified.conf").read_text()
        self.assertEqual(conf.count("X-Forwarded-Proto $edge_scheme;"), 3)
        self.assertNotIn("X-Forwarded-Proto $scheme;", conf)

    def test_the_caddy_snippet_passes_host_client_and_scheme_to_loopback_only(self) -> None:
        text = (REPO / "deploy/caddy/business-mind.caddy").read_text()
        for needle in (
            "reverse_proxy 127.0.0.1:18080",
            "header_up Host {host}",
            "header_up X-Forwarded-For {remote_host}",
            "header_up X-Forwarded-Proto https",
            "Strict-Transport-Security",
            "MANY_HOST_HERE",
            "SAAS_WEB_HOST_HERE",
            "SAAS_API_HOST_HERE",
        ):
            self.assertIn(needle, text)
        self.assertNotIn("trusted_proxies", text)  # Caddy must replace a client's X-Forwarded-For


if __name__ == "__main__":
    unittest.main()
