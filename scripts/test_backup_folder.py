"""The backup folder lives inside the checkout (`<checkout>/backups`, owner's decision 2026-11-30).

It holds customer data and the repository is public, so it must never be committable, and it must
never enter a Docker build context. Skipped when git is missing."""

from __future__ import annotations

import re
import shutil
import subprocess
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("git"), "needs git")
class BackupFolder(unittest.TestCase):
    def _ignored(self, path: str) -> bool:
        result = subprocess.run(
            ["git", "check-ignore", "-q", path], cwd=REPO, capture_output=True, check=False
        )
        return result.returncode == 0

    def test_the_backup_folder_and_its_dumps_can_never_be_committed(self) -> None:
        for path in (
            "backups/backup_20261130T024000Z/many_x.dump",
            "backups/last_success",
            "backups/backup_x/SHA256SUMS",
        ):
            self.assertTrue(self._ignored(path), path)

    def test_no_docker_build_context_includes_the_repository_root(self) -> None:
        for name in ("docker-compose.unified.yml", "docker-compose.unified.prod.yml"):
            text = (REPO / name).read_text(encoding="utf-8")
            for context in re.findall(r"^\s*context:\s*(\S+)", text, flags=re.M):
                self.assertNotIn(context.rstrip("/"), (".", ""), f"{name}: context {context}")

    def test_the_nightly_unit_writes_inside_the_checkout(self) -> None:
        unit = (REPO / "ops/systemd/business-mind-backup.service").read_text(encoding="utf-8")
        self.assertIn("--target /opt/business-mind/backups", unit)
        self.assertIn("WorkingDirectory=/opt/business-mind", unit)


if __name__ == "__main__":
    unittest.main()
