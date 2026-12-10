"""G-12 tests: Redis password and secrets split by product, as of D8 (Many switched off).

Renders the real compose files (`docker compose config`, no engine needed) in a temporary folder with
sentinel secrets and checks which container receives which value: SaaS services get only SaaS secrets,
no Many service is left, a left-over .env.many reaches no container, and a missing .env.saas stops the
stack. Also runs the real preflight in a temporary tree. The compose tests are skipped when the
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
# Many's secrets (Many is switched off since D8). The SaaS API reads none of these names.
MANY_SECRETS = {
    "JWT_SECRET": "sentinel-many-jwt",
    "APP_SECRET_KEY": "sentinel-many-app",
    "TOKEN_ENCRYPTION_KEY": "sentinel-many-token-key",
    "META_APP_SECRET": "sentinel-many-meta",
    "FACEBOOK_APP_SECRET": "sentinel-many-facebook",
    "OPENAI_API_KEY": "sentinel-many-openai",
    "SSO_PUBLIC_KEYS": "sentinel-many-sso-keys",
}
# The native Meta engine reads META_WEBHOOK_VERIFY_TOKEN from .env.saas (app/core/config.py).
SAAS_SECRETS = {
    "CHANNEL_SECRET_ENCRYPTION_KEYS": "sentinel-saas-channel-keys",
    "CHAT_OPENAI_API_KEY": "sentinel-saas-openai",
    "CHAT_OPENAI_MODEL": "sentinel-saas-model",
    "META_WEBHOOK_VERIFY_TOKEN": "sentinel-saas-verify",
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
REMOVED_MANY_SERVICES = ("many-api", "many-worker", "many-beat", "many-migrate", "many-dashboard")
SAAS_SERVICES = ("saas-api", "saas-worker", "saas-migrate")
NO_SECRET_SERVICES = ("pg15", "pg17", "nginx", "saas-web", "redis")


def _write(path: Path, values: dict[str, str]) -> None:
    path.write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")
    path.chmod(0o600)


def _tree(
    tmp: str,
    *,
    many: bool = False,
    saas: bool = True,
    unified: dict[str, str] | None = None,
) -> Path:
    root = Path(tmp)
    for name in ("docker-compose.unified.yml", "docker-compose.unified.prod.yml"):
        shutil.copy(REPO / name, root / name)
    _write(root / ".env.unified", UNIFIED if unified is None else unified)
    if many:  # a left-over file from before D8; no service may read it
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
    def test_no_many_service_is_left(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            self.assertFalse(set(REMOVED_MANY_SERVICES) & set(services))
            self.assertEqual(
                set(services), set(SAAS_SERVICES) | set(NO_SECRET_SERVICES), sorted(services)
            )

    def test_saas_containers_get_only_saas_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp, many=True))
            for name in SAAS_SERVICES:
                env = services[name]["environment"]
                for key, value in SAAS_SECRETS.items():
                    self.assertEqual(env.get(key), value, f"{name} lacks {key}")
                for key in MANY_SECRETS:
                    self.assertNotIn(key, env, f"{name} must not hold {key}")

    def test_a_left_over_many_file_reaches_no_container(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp, many=True))
            for name, service in services.items():
                blob = json.dumps(service)
                self.assertNotIn("sentinel-many-", blob, name)
                self.assertNotIn(".env.many", blob, name)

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
            services = _services(_tree(tmp, many=True))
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

    def test_no_service_gets_a_redis_url_since_many_is_gone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            services = _services(_tree(tmp))
            for name, service in services.items():
                self.assertNotIn("REDIS_URL", service.get("environment", {}), name)
                if name != "redis":
                    self.assertNotIn(REDIS_PASSWORD, json.dumps(service), name)

    def test_missing_saas_file_or_redis_password_stop_the_stack(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = _config(_tree(tmp, saas=False))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(".env.saas", result.stderr)
        with tempfile.TemporaryDirectory() as tmp:
            without = {k: v for k, v in UNIFIED.items() if k != "REDIS_PASSWORD"}
            result = _config(_tree(tmp, unified=without))
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("REDIS_PASSWORD", result.stderr)

    def test_the_many_file_is_not_needed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _tree(tmp, many=False)
            self.assertFalse((root / ".env.many").exists())
            result = _config(root)
            self.assertEqual(result.returncode, 0, result.stderr)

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
            self.assertFalse(set(REMOVED_MANY_SERVICES) & set(services))
            for name in SAAS_SERVICES:
                env = services[name]["environment"]
                self.assertFalse((set(MANY_SECRETS) | set(SAAS_SECRETS)) & set(env), name)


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
    for f in ("ca.pem", "ca-bundle.pem", "saas-api.pem", "saas-api.key"):  # D8: no many-api files
        (pki / f).write_text("x", encoding="utf-8")
    (le / "fullchain.pem").write_text("x", encoding="utf-8")
    unified = {**UNIFIED, "PKI_DIR": str(pki), "LETSENCRYPT_DIR": str(root / "le")}
    del unified["UNIFIED_ONLY_CANARY"]
    _write(root / ".env.unified", unified)
    # Preflight checks the Fernet shape of the SaaS encryption keys and EMBEDDING_PROVIDER.
    # D8: no .env.many.
    fernet = "A" * 43 + "="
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
            out = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, out)
            self.assertIn("REDIS_PASSWORD set", result.stdout)
            self.assertNotIn(REDIS_PASSWORD, out)
            self.assertNotIn("sentinel-", out)
            for gone in (".env.many", "many-api", "MANY_PROXY_ENABLED", "SSO_ASSERTION_ENABLED"):
                self.assertNotIn(gone, out)

    def _fails_with(self, root: Path, text: str) -> None:
        result = _preflight(root)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn(text, result.stdout)
        self.assertNotIn(
            "sentinel-", result.stdout + result.stderr, "a value was printed"
        )

    def test_a_left_over_many_file_is_ignored_with_a_note_and_never_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            # A SaaS secret, a placeholder or a loose mode in it no longer matter: nothing reads the file.
            _write(
                root / ".env.many",
                {**MANY_SECRETS, "CHANNEL_SECRET_ENCRYPTION_KEYS": "sentinel-wrong", "X": "CHANGE_ME"},
            )
            (root / ".env.many").chmod(0o644)
            result = _preflight(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("NOTE .env.many is present but ignored since D8", result.stdout)
            self.assertNotIn("sentinel-", result.stdout + result.stderr)

    def test_the_saas_file_may_hold_the_native_webhook_verify_token(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            text = (root / ".env.saas").read_text(encoding="utf-8")
            self.assertIn("META_WEBHOOK_VERIFY_TOKEN=", text)
            result = _preflight(root)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("META_WEBHOOK_VERIFY_TOKEN", result.stdout)

    def test_every_many_secret_in_the_saas_file_fails(self) -> None:
        for name in MANY_SECRETS:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = _preflight_tree(tmp)
                with (root / ".env.saas").open("a", encoding="utf-8") as fh:
                    fh.write(f"{name}=sentinel-wrong\n")
                self._fails_with(root, f"{name} is a Many secret")

    def test_native_meta_secrets_stay_out_of_the_compose_file(self) -> None:
        # .env.many is ignored since D8, so only the compose-only file is checked.
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            with (root / ".env.unified").open("a", encoding="utf-8") as fh:
                fh.write("META_WEBHOOK_VERIFY_TOKEN=sentinel-wrong\n")
            self._fails_with(root, "META_WEBHOOK_VERIFY_TOKEN is defined in .env.unified")

    def test_an_app_secret_left_in_the_compose_file_fails_because_it_is_not_injected(
        self,
    ) -> None:
        for name in ("JWT_SECRET", "CHAT_OPENAI_API_KEY"):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                root = _preflight_tree(tmp)
                with (root / ".env.unified").open("a", encoding="utf-8") as fh:
                    fh.write(f"{name}=sentinel-old-place\n")
                self._fails_with(root, f"{name} is defined in .env.unified")

    def test_a_missing_saas_file_or_saas_pki_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / ".env.saas").unlink()
            self._fails_with(root, ".env.saas missing")
        with tempfile.TemporaryDirectory() as tmp:
            root = _preflight_tree(tmp)
            (root / "pki" / "saas-api.key").unlink()
            self._fails_with(root, "PKI file missing: saas-api.key")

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


if __name__ == "__main__":
    unittest.main()
