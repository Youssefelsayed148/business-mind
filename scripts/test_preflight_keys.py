"""Staging examples and preflight key checks (local rehearsal findings F1, F2, F4), as of D8."""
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


def _many_only_names():
    return set(re.search(r"MANY_ONLY_NAMES=\((.*?)\)", _text("scripts/staging/common.sh")).group(1).split())


def _saas_setting_names():
    """Env names the SaaS API reads: the Settings fields of app/core/config.py, upper-cased."""
    config = _text("modules/saas/apps/api/app/core/config.py")
    body = config[config.index("class Settings(BaseSettings):"):]
    return {name.upper() for name in re.findall(r"^    ([a-z_][a-z0-9_]*): ", body, re.M)}


def test_the_saas_api_reads_none_of_the_names_preflight_refuses_as_many_only():
    settings = _saas_setting_names()
    assert "META_WEBHOOK_VERIFY_TOKEN" in settings and "CHANNEL_SECRET_ENCRYPTION_KEYS" in settings
    assert _many_only_names() == {
        "JWT_SECRET", "APP_SECRET_KEY", "TOKEN_ENCRYPTION_KEY", "META_APP_SECRET",
        "FACEBOOK_APP_SECRET", "OPENAI_API_KEY", "SSO_PUBLIC_KEYS",
    }
    assert not _many_only_names() & settings


def test_the_native_webhook_verify_token_may_live_in_the_saas_file():
    assert "META_WEBHOOK_VERIFY_TOKEN" not in _many_only_names()


def test_saas_example_has_no_many_only_name():
    assert not _many_only_names() & _names(".env.saas.staging.example")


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


def test_facebook_secret_is_still_refused_as_many_only():
    assert "FACEBOOK_APP_SECRET" in _many_only_names()


def test_preflight_no_longer_requires_the_many_file_or_certificate():
    text = _text("scripts/staging/preflight.sh")
    assert "for f in .env.many" not in text
    assert "many-api.pem" not in text and "many-api.key" not in text
    flags = re.search(r"^for flag in (.*); do$", text, re.M).group(1).split()
    assert flags == ["IDENTITY_V2_ENABLED", "SSO_ISSUER_ENABLED", "DATA_UNIFICATION_ENABLED"]
