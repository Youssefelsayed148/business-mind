"""Where secrets go: .env.stack is compose-only, app secrets live in .env.business-mind.

Renders the real compose files (`docker compose config`, no engine needed) in a temporary folder with
sentinel values and checks which container receives which value, and that a missing .env.business-mind stops
the stack. Also runs the real preflight in a temporary tree. The compose tests are skipped when the
`docker compose` CLI is missing."""

from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HAVE_COMPOSE = shutil.which("docker") is not None and (
    subprocess.run(
        ["docker", "compose", "version"], capture_output=True, check=False
    ).returncode
    == 0
)
# The native Meta engine reads META_WEBHOOK_VERIFY_TOKEN from .env.business-mind (app/core/config.py).
SAAS_SECRETS = {
    "CHANNEL_SECRET_ENCRYPTION_KEYS": "sentinel-saas-channel-keys",
    "CHAT_OPENAI_API_KEY": "sentinel-saas-openai",
    "CHAT_OPENAI_MODEL": "sentinel-saas-model",
    "META_WEBHOOK_VERIFY_TOKEN": "sentinel-saas-verify",
    "DATA_UNIFICATION_ENABLED": "false",
}
UNIFIED = {
    "SAAS_DB_PASSWORD": "dbs",
    "WEB_HOST": "w.test",
    "API_HOST": "a.test",
    "PKI_DIR": "/pki",
    "LETSENCRYPT_DIR": "/le",
    "CERTBOT_WEBROOT": "/cb",
    "UNIFIED_ONLY_CANARY": "sentinel-unified-only",
}
SAAS_SERVICES = ("api", "worker", "agent-worker", "migrate")
NO_SECRET_SERVICES = ("pg17", "nginx", "web")


def _write(path: Path, values: dict[str, str]) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)


def _tree(
    tmp: str,
    *,
    saas: bool = True,
    unified: dict[str, str] | None = None,
) -> Path:
    root = Path(tmp)
    for name in ("docker-compose.unified.yml", "docker-compose.unified.prod.yml"):
        shutil.copy(REPO / name, root / name)
    _write(root / ".env.stack", UNIFIED if unified is None else unified)
    if saas:
        _write(root / ".env.business-mind", SAAS_SECRETS)
    return root


def _config(root: Path, *, prod: bool = True) -> subprocess.CompletedProcess[str]:
    files = ["-f", "docker-compose.unified.yml"] + (
        ["-f", "docker-compose.unified.prod.yml"] if prod else []
    )
    return subprocess.run(
        [
            "docker",
            "compose",
            *files,
            "--env-file",
            ".env.stack",
            "config",
            "--format",
            "json",
        ],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )


def _services(root: Path) -> dict[str, dict]:
    result = _config(root)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]


@unittest.skipUnless(HAVE_COMPOSE, "needs the docker compose CLI")
class SecretSplit(unittest.TestCase):
    def test_the_services_are_exactly_these(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            self.assertEqual(
                set(services), set(SAAS_SERVICES) | set(NO_SECRET_SERVICES), sorted(services)
            )

    def test_app_containers_get_the_app_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            for name in SAAS_SERVICES:
                env = services[name]["environment"]
                for key, value in SAAS_SECRETS.items():
                    self.assertEqual(env.get(key), value, f"{name} lacks {key}")

    def test_unified_env_is_not_injected_anywhere(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            for name, service in services.items():
                self.assertNotIn(
                    "UNIFIED_ONLY_CANARY", service.get("environment", {}), name
                )
                self.assertNotIn("sentinel-unified-only", json.dumps(service), name)

    def test_databases_nginx_and_web_apps_hold_no_application_secret(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            for name in NO_SECRET_SERVICES:
                env = services[name].get("environment", {})
                self.assertFalse(set(SAAS_SECRETS) & set(env), name)

    def test_missing_saas_file_stops_the_stack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = _config(_tree(tmp, saas=False))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(".env.business-mind", result.stderr)

    def test_dev_stack_needs_only_the_database_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _tree(tmp, saas=False, unified={"SAAS_DB_PASSWORD": "b"})
            result = _config(root, prod=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            services = json.loads(result.stdout)["services"]
            for name in SAAS_SERVICES:
                env = services[name]["environment"]
                self.assertFalse(set(SAAS_SECRETS) & set(env), name)


def _preflight_tree(tmp: str) -> Path:
    root = Path(tmp)
    (root / "scripts/staging").mkdir(parents=True)
    (root / "scripts/tls").mkdir(parents=True)
    for name in ("common.sh", "preflight.sh"):
        shutil.copy(REPO / "scripts/staging" / name, root / "scripts/staging" / name)
    (root / "scripts/staging/preflight.sh").chmod(0o755)
    ok_script = "#!/usr/bin/env bash\nexit 0\n"
    (root / "scripts/tls/check_internal_pki.sh").write_text(ok_script, encoding="utf-8")
    (root / "scripts/tls/check_internal_pki.sh").chmod(0o755)
    bin_dir = root / "bin"
    bin_dir.mkdir()
    for name, body in (
        ("docker", "exit 0\n"),
        ("git", 'case "$1" in rev-parse) echo abc;; *) exit 0;; esac\n'),
    ):
        (bin_dir / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    pki, le = root / "pki", root / "le/live/edge"
    pki.mkdir()
    le.mkdir(parents=True)
    for f in ("ca.pem", "ca-bundle.pem", "api.pem", "api.key"):
        (pki / f).write_text("x", encoding="utf-8")
    (le / "fullchain.pem").write_text("x", encoding="utf-8")
    unified = {**UNIFIED, "PKI_DIR": str(pki), "LETSENCRYPT_DIR": str(root / "le")}
    del unified["UNIFIED_ONLY_CANARY"]
    _write(root / ".env.stack", unified)
    # Preflight checks the Fernet shape of the SaaS encryption keys and EMBEDDING_PROVIDER.
    fernet = "A" * 43 + "="
    _write(
        root / ".env.business-mind",
        {**SAAS_SECRETS, "CHANNEL_SECRET_ENCRYPTION_KEYS": fernet, "EMBEDDING_PROVIDER": "openai"},
    )
    return root


def _preflight(root: Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{root / 'bin'}:{os.environ['PATH']}"}
    env.pop("ENV_FILE", None)
    return subprocess.run(
        [str(root / "scripts/staging/preflight.sh")],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )


class Preflight(unittest.TestCase):
    def test_a_correct_layout_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = _preflight(_preflight_tree(tmp))
            out = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, out)
            self.assertNotIn("sentinel-", out)

    def _fails_with(self, root: Path, text: str) -> None:
        result = _preflight(root)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(text, result.stdout)
        self.assertNotIn(
            "sentinel-", result.stdout + result.stderr, "a value was printed"
        )

    def test_the_saas_file_may_hold_the_native_webhook_verify_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            text = (root / ".env.business-mind").read_text(encoding="utf-8")
            self.assertIn("META_WEBHOOK_VERIFY_TOKEN=", text)
            result = _preflight(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("META_WEBHOOK_VERIFY_TOKEN", result.stdout)

    def test_native_meta_secrets_stay_out_of_the_compose_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.stack").open("a", encoding="utf-8") as fh:
                fh.write("META_WEBHOOK_VERIFY_TOKEN=sentinel-wrong\n")
            self._fails_with(root, "META_WEBHOOK_VERIFY_TOKEN is defined in .env.stack")

    def test_an_app_secret_left_in_the_compose_file_fails_because_it_is_not_injected(
        self,
    ) -> None:
        for name in ("CHANNEL_SECRET_ENCRYPTION_KEYS", "CHAT_OPENAI_API_KEY"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = _preflight_tree(tmp)
                with (root / ".env.stack").open("a", encoding="utf-8") as fh:
                    fh.write(f"{name}=sentinel-old-place\n")
                self._fails_with(root, f"{name} is defined in .env.stack")

    def test_a_missing_saas_file_or_saas_pki_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / ".env.business-mind").unlink()
            self._fails_with(root, ".env.business-mind missing")
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / "pki" / "api.key").unlink()
            self._fails_with(root, "PKI file missing: api.key")

    def test_loose_modes_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / ".env.business-mind").chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP)
            self._fails_with(root, ".env.business-mind mode is 640")


if __name__ == "__main__":
    unittest.main()
