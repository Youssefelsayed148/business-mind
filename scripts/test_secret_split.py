"""G-12 tests: Redis password and secrets split by product.

Renders the real compose files (`docker compose config`, no engine needed) in a temporary folder with
sentinel secrets and checks which container receives which value. Also runs the real preflight in a
temporary tree. Skipped when the `docker compose` CLI is missing."""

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
MANY_SECRETS = {
    "JWT_SECRET": "sentinel-many-jwt",
    "APP_SECRET_KEY": "sentinel-many-app",
    "TOKEN_ENCRYPTION_KEY": "sentinel-many-token-key",
    "META_APP_SECRET": "sentinel-many-meta",
    "META_WEBHOOK_VERIFY_TOKEN": "sentinel-many-verify",
    "OPENAI_API_KEY": "sentinel-many-openai",
}
SAAS_SECRETS = {
    "CHANNEL_SECRET_ENCRYPTION_KEYS": "sentinel-saas-channel-keys",
    "CHAT_OPENAI_API_KEY": "sentinel-saas-openai",
    "CHAT_OPENAI_MODEL": "sentinel-saas-model",
    "DATA_UNIFICATION_ENABLED": "false",
}
REDIS_PASSWORD = "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718"
UNIFIED = {
    "MANY_DB_PASSWORD": "dbm",
    "SAAS_DB_PASSWORD": "dbs",
    "REDIS_PASSWORD": REDIS_PASSWORD,
    "MANY_HOST": "m.test",
    "SAAS_WEB_HOST": "w.test",
    "SAAS_API_HOST": "a.test",
    "MANY_PUBLIC_URL": "https://m.test",
    "PKI_DIR": "/pki",
    "LETSENCRYPT_DIR": "/le",
    "CERTBOT_WEBROOT": "/cb",
    "UNIFIED_ONLY_CANARY": "sentinel-unified-only",
}
MANY_SERVICES = ("many-api", "many-worker", "many-beat", "many-migrate")
SAAS_SERVICES = ("saas-api", "saas-worker", "saas-agent-worker", "saas-migrate")
NO_SECRET_SERVICES = ("pg15", "pg17", "nginx", "many-dashboard", "saas-web", "redis")


def _write(path: Path, values: dict[str, str]) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)


def _tree(
    tmp: str,
    *,
    many: bool = True,
    saas: bool = True,
    unified: dict[str, str] | None = None,
) -> Path:
    root = Path(tmp)
    for name in ("docker-compose.unified.yml", "docker-compose.unified.prod.yml"):
        shutil.copy(REPO / name, root / name)
    _write(root / ".env.unified", UNIFIED if unified is None else unified)
    if many:
        _write(root / ".env.many", MANY_SECRETS)
    if saas:
        _write(root / ".env.saas", SAAS_SECRETS)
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
            ".env.unified",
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
    def test_each_container_gets_only_its_own_products_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            for name in MANY_SERVICES:
                env = services[name]["environment"]
                for key in MANY_SECRETS:
                    self.assertIn(key, env, f"{name} lacks {key}")
                for key in SAAS_SECRETS:
                    self.assertNotIn(key, env, f"{name} must not hold {key}")
            for name in SAAS_SERVICES:
                env = services[name]["environment"]
                for key in SAAS_SECRETS:
                    self.assertIn(key, env, f"{name} lacks {key}")
                for key in MANY_SECRETS:
                    self.assertNotIn(key, env, f"{name} must not hold {key}")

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
            blob_keys = set(MANY_SECRETS) | set(SAAS_SECRETS)
            for name in NO_SECRET_SERVICES:
                env = services[name].get("environment", {})
                self.assertFalse(
                    blob_keys & set(env), f"{name} holds {blob_keys & set(env)}"
                )

    def test_redis_has_a_password_that_is_never_written_into_the_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            redis = _services(_tree(tmp))["redis"]
            self.assertEqual(redis["environment"], {"REDIS_PASSWORD": REDIS_PASSWORD})
            self.assertIn("--requirepass", " ".join(redis["command"]))
            self.assertNotIn(REDIS_PASSWORD, json.dumps(redis["command"]))
            self.assertNotIn(REDIS_PASSWORD, json.dumps(redis["healthcheck"]))
            self.assertIn("REDISCLI_AUTH", json.dumps(redis["healthcheck"]))
            self.assertNotIn("ports", redis)

    def test_only_many_services_get_the_redis_url_with_the_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            for name in MANY_SERVICES:
                self.assertEqual(
                    services[name]["environment"]["REDIS_URL"],
                    f"redis://:{REDIS_PASSWORD}@redis:6379/0",
                    name,
                )
            for name in SAAS_SERVICES + ("saas-web", "nginx", "pg15", "pg17"):
                self.assertNotIn(
                    "REDIS_URL", services[name].get("environment", {}), name
                )

    def test_missing_secret_files_or_redis_password_stop_the_stack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotEqual(_config(_tree(tmp, many=False)).returncode, 0)
        with tempfile.TemporaryDirectory() as tmp:
            self.assertNotEqual(_config(_tree(tmp, saas=False)).returncode, 0)
        with tempfile.TemporaryDirectory() as tmp:
            without = {k: v for k, v in UNIFIED.items() if k != "REDIS_PASSWORD"}
            result = _config(_tree(tmp, unified=without))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("REDIS_PASSWORD", result.stderr)

    def test_dev_stack_is_unchanged_without_the_new_files_or_password(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _tree(
                tmp,
                many=False,
                saas=False,
                unified={"MANY_DB_PASSWORD": "a", "SAAS_DB_PASSWORD": "b"},
            )
            result = _config(root, prod=False)
            self.assertEqual(result.returncode, 0, result.stderr)
            services = json.loads(result.stdout)["services"]
            self.assertIsNone(services["redis"].get("command"))
            self.assertEqual(
                services["many-api"]["environment"]["REDIS_URL"], "redis://redis:6379/0"
            )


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
    for f in (
        "ca.pem",
        "ca-bundle.pem",
        "many-api.pem",
        "many-api.key",
        "saas-api.pem",
        "saas-api.key",
    ):
        (pki / f).write_text("x", encoding="utf-8")
    (le / "fullchain.pem").write_text("x", encoding="utf-8")
    unified = {**UNIFIED, "PKI_DIR": str(pki), "LETSENCRYPT_DIR": str(root / "le")}
    del unified["UNIFIED_ONLY_CANARY"]
    _write(root / ".env.unified", unified)
    # Preflight checks the Fernet shape of the two encryption keys and EMBEDDING_PROVIDER.
    fernet = "A" * 43 + "="
    _write(root / ".env.many", {**MANY_SECRETS, "TOKEN_ENCRYPTION_KEY": fernet})
    _write(
        root / ".env.saas",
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
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("REDIS_PASSWORD set", result.stdout)
            self.assertNotIn(REDIS_PASSWORD, result.stdout + result.stderr)

    def _fails_with(self, root: Path, text: str) -> None:
        result = _preflight(root)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(text, result.stdout)
        self.assertNotIn(
            "sentinel-", result.stdout + result.stderr, "a value was printed"
        )

    def test_a_saas_secret_in_the_many_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.many").open("a", encoding="utf-8") as fh:
                fh.write("CHANNEL_SECRET_ENCRYPTION_KEYS=sentinel-wrong\n")
            self._fails_with(root, "CHANNEL_SECRET_ENCRYPTION_KEYS is a SaaS secret")

    def test_a_many_secret_in_the_saas_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.saas").open("a", encoding="utf-8") as fh:
                fh.write("TOKEN_ENCRYPTION_KEY=sentinel-wrong\n")
            self._fails_with(root, "TOKEN_ENCRYPTION_KEY is a Many secret")

    def test_the_saas_file_may_hold_the_native_meta_webhook_verify_token(self) -> None:
        # Both products read META_WEBHOOK_VERIFY_TOKEN, each from its own file (native Meta, Phase D).
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.saas").open("a", encoding="utf-8") as fh:
                fh.write("META_WEBHOOK_VERIFY_TOKEN=sentinel-native-verify\n")
            result = _preflight(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("sentinel-", result.stdout + result.stderr)

    def test_native_meta_secrets_stay_out_of_the_many_and_compose_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.many").open("a", encoding="utf-8") as fh:
                fh.write("META_APP_SECRETS=sentinel-wrong\n")
            self._fails_with(root, "META_APP_SECRETS is a SaaS secret")
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.unified").open("a", encoding="utf-8") as fh:
                fh.write("META_WEBHOOK_VERIFY_TOKEN=sentinel-wrong\n")
            self._fails_with(root, "META_WEBHOOK_VERIFY_TOKEN is defined in .env.unified")

    def test_an_app_secret_left_in_the_compose_file_fails_because_it_is_not_injected(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.unified").open("a", encoding="utf-8") as fh:
                fh.write("JWT_SECRET=sentinel-old-place\n")
            self._fails_with(root, "JWT_SECRET is defined in .env.unified")

    def test_weak_or_missing_redis_password_and_loose_modes_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            text = (
                (root / ".env.unified")
                .read_text(encoding="utf-8")
                .replace(REDIS_PASSWORD, "short&bad")
            )
            (root / ".env.unified").write_text(text, encoding="utf-8")
            self._fails_with(
                root, "REDIS_PASSWORD must be 24 or more letters and digits"
            )
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / ".env.saas").chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP)
            self._fails_with(root, ".env.saas mode is 640")
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / ".env.many").unlink()
            self._fails_with(root, ".env.many missing")


if __name__ == "__main__":
    unittest.main()
