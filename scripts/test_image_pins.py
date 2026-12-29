"""G-13 test: every third-party image in the production stack is pinned by digest.

Renders the real compose files (`docker compose config`, no engine needed) and checks each service
image. Our own images (`*:local`) are built here and are not pinned. A new third-party image fails this
test until it is pinned. Skipped when the `docker compose` CLI is missing."""

from __future__ import annotations

import json
import os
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
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}$")
EXPECTED_THIRD_PARTY = {"pg17", "nginx"}
ENV = {
    "SAAS_DB_PASSWORD": "dbs",
    "SAAS_WEB_HOST": "w.test",
    "SAAS_API_HOST": "a.test",
    "PKI_DIR": "/pki",
    "LETSENCRYPT_DIR": "/le",
    "CERTBOT_WEBROOT": "/cb",
}


def _render() -> dict[str, dict]:
    """The rendered services; build contexts are made relative to the repository root."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name in ("docker-compose.unified.yml", "docker-compose.unified.prod.yml"):
            shutil.copy(REPO / name, root / name)
        (root / ".env.unified").write_text("".join(f"{k}={v}\n" for k, v in ENV.items()))
        (root / ".env.saas").write_text("CHAT_OPENAI_API_KEY=x\n")
        result = subprocess.run(
            [
                "docker", "compose",
                "-f", "docker-compose.unified.yml",
                "-f", "docker-compose.unified.prod.yml",
                "--env-file", ".env.unified",
                "config", "--format", "json",
            ],
            cwd=root, capture_output=True, text=True, check=False,
        )
        assert result.returncode == 0, result.stderr
        services = json.loads(result.stdout)["services"]
        for svc in services.values():
            if "build" in svc:
                svc["build"]["context"] = os.path.relpath(svc["build"]["context"], root.resolve())
        return services


@unittest.skipUnless(HAVE_COMPOSE, "needs the docker compose CLI")
class ImagePins(unittest.TestCase):
    def test_every_third_party_image_is_pinned_by_digest(self) -> None:
        services = _render()
        third_party = {
            name: svc["image"]
            for name, svc in services.items()
            if "image" in svc and not svc["image"].split("@")[0].endswith(":local")
        }
        self.assertEqual(set(third_party), EXPECTED_THIRD_PARTY)
        for name, image in third_party.items():
            self.assertRegex(image, DIGEST, f"{name} is not pinned by digest: {image}")

    def test_every_dockerfile_base_image_is_pinned_by_digest(self) -> None:
        dockerfiles = sorted(
            {
                (Path(svc["build"]["context"]) / svc["build"].get("dockerfile", "Dockerfile")).as_posix()
                for svc in _render().values()
                if "build" in svc
            }
        )
        self.assertEqual(
            dockerfiles, ["modules/saas/apps/api/Dockerfile", "modules/saas/apps/web/Dockerfile"]
        )
        for name in dockerfiles:
            stages: set[str] = set()
            for line in (REPO / name).read_text(encoding="utf-8").splitlines():
                match = re.match(r"FROM (\S+)(?: AS (\S+))?\s*$", line.strip())
                if not match:
                    continue
                image, stage = match.groups()
                if image not in stages:  # "FROM base" names an earlier stage, not an image
                    self.assertRegex(image, DIGEST, f"{name}: {image} is not pinned by digest")
                if stage:
                    stages.add(stage)

    def test_the_base_file_still_uses_plain_tags_for_local_development(self) -> None:
        text = (REPO / "docker-compose.unified.yml").read_text(encoding="utf-8")
        self.assertNotIn("@sha256:", text)


if __name__ == "__main__":
    unittest.main()
