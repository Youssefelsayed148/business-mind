"""Staging examples and preflight key checks (local rehearsal findings F1, F2, F4)."""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _text(name):
    return (ROOT / name).read_text()


def _names(name):
    return set(re.findall(r"^([A-Z_]+)=", _text(name), re.M))


def test_saas_example_sets_embedding_provider():
    assert "EMBEDDING_PROVIDER" in _names(".env.saas.staging.example")


def test_many_example_names_both_meta_apps():
    assert {"META_APP_ID", "META_APP_SECRET", "FACEBOOK_APP_ID", "FACEBOOK_APP_SECRET"} <= _names(
        ".env.many.staging.example"
    )


def _fernet_ok(value):
    code = "fernet_ok() { printf %s \"$1\" | grep -qE '^[A-Za-z0-9_-]{43}=$'; }; fernet_ok \"$1\""
    return subprocess.run(["bash", "-c", code, "x", value]).returncode == 0


def test_preflight_uses_same_regex_and_accepts_only_fernet_shape():
    assert "[A-Za-z0-9_-]{43}=$" in _text("scripts/staging/preflight.sh")
    good = "A" * 43 + "="
    assert _fernet_ok(good)
    assert not _fernet_ok("CHANGE_ME")
    assert not _fernet_ok("a" * 44)
    assert not _fernet_ok("+" * 43 + "=")  # standard base64 characters are not URL-safe


def test_facebook_secret_stays_with_many():
    assert "FACEBOOK_APP_SECRET" in re.search(r"MANY_ONLY_NAMES=\((.*?)\)", _text("scripts/staging/common.sh")).group(1)
