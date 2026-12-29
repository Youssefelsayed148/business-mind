"""Tests for scripts/platform.sh and the backup call in scripts/staging/deploy.sh.

No Docker here: each test builds a temporary copy of the script tree with stub programs
(`docker`, `git`, the preflight, the backup and the outside check) that record how they were
called, then runs the real scripts against it."""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
LOG = "calls.log"


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class Tree:
    def __init__(self, tmp: str, *, health: str = "healthy") -> None:
        self.root = Path(tmp)
        scripts = self.root / "scripts"
        (scripts / "staging").mkdir(parents=True)
        (scripts / "ops").mkdir()
        for name in ("platform.sh",):
            shutil.copy(REPO / "scripts" / name, scripts / name)
        for name in ("common.sh", "deploy.sh"):
            shutil.copy(REPO / "scripts/staging" / name, scripts / "staging" / name)
        (scripts / "platform.sh").chmod(0o755)
        (scripts / "staging/deploy.sh").chmod(0o755)
        _stub(
            scripts / "staging/preflight.sh",
            f'echo "preflight $*" >> "{self.root / LOG}"\n',
        )
        _stub(
            scripts / "staging/check_outside.py", "exit 0\n"
        )  # run through python3: valid empty script
        (scripts / "staging/check_outside.py").write_text(
            "import sys\nsys.exit(0)\n", encoding="utf-8"
        )
        _stub(
            scripts / "ops/backup_all.sh",
            f'echo "backup $*|COMPOSE_FILE=$COMPOSE_FILE|ENV_FILE=$ENV_FILE" >> "{self.root / LOG}"\n',
        )
        self.bin = self.root / "bin"
        _stub(
            self.bin / "docker",
            f'echo "docker $*" >> "{self.root / LOG}"\n'
            f'case "$*" in *"ps --format"*) echo "nginx {health}";; esac\n',
        )
        _stub(self.bin / "git", "echo abc123\n")
        _stub(self.bin / "sleep", "exit 0\n")
        (self.root / ".env.unified").write_text(
            "SAAS_WEB_HOST=w.test\nSAAS_API_HOST=a.test\n",
            encoding="utf-8",
        )

    def run(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"}
        env.pop("ENV_FILE", None)
        env.pop("COMPOSE_FILE", None)
        return subprocess.run(
            [str(self.root / script), *args],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )

    def calls(self) -> list[str]:
        path = self.root / LOG
        return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


class PlatformScript(unittest.TestCase):
    def test_down_stops_the_stack_and_keeps_volumes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            result = t.run("scripts/platform.sh", "down")
            self.assertEqual(result.returncode, 0, result.stderr)
            call = next(c for c in t.calls() if c.startswith("docker"))
            self.assertIn(
                "-f docker-compose.unified.yml -f docker-compose.unified.prod.yml", call
            )
            self.assertIn("--env-file .env.unified", call)
            self.assertTrue(call.endswith("down --remove-orphans"))
            self.assertNotIn(" -v", call)
            self.assertNotIn("--volumes", call)

    def test_proxied_mode_adds_the_shared_vm_overlay_for_start_and_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            with (t.root / ".env.unified").open("a", encoding="utf-8") as env:
                env.write("EDGE_MODE=proxied\n")
            t.run("scripts/platform.sh", "down")
            call = next(c for c in t.calls() if c.startswith("docker"))
            self.assertIn(
                "-f docker-compose.unified.yml -f docker-compose.unified.prod.yml"
                " -f docker-compose.unified.proxied.yml",
                call,
            )
            t.run("scripts/platform.sh", "backup", "--target", "/tmp/x")
            backup = next(c for c in t.calls() if c.startswith("backup"))
            self.assertIn(
                "COMPOSE_FILE=docker-compose.unified.yml:docker-compose.unified.prod.yml"
                ":docker-compose.unified.proxied.yml",
                backup,
            )

    def test_down_refuses_every_option_including_volume_removal(self) -> None:
        for option in ("-v", "--volumes", "--rmi"):
            with tempfile.TemporaryDirectory() as tmp:
                t = Tree(tmp)
                result = t.run("scripts/platform.sh", "down", option)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(t.calls(), [], "docker must not be called")

    def test_up_runs_preflight_first_then_starts_and_waits(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            result = t.run("scripts/platform.sh", "up")
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = t.calls()
            self.assertTrue(calls[0].startswith("preflight"))
            self.assertTrue(any(c.endswith("up -d --remove-orphans") for c in calls))
            self.assertFalse(any(" build" in c for c in calls))
            self.assertIn("PLATFORM UP", result.stdout)

    def test_up_restarts_nginx_after_starting_so_it_re_resolves_its_upstreams(self) -> None:
        # F1: nginx caches the container addresses it saw at start.
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            self.assertEqual(t.run("scripts/platform.sh", "up").returncode, 0)
            docker = [c for c in t.calls() if c.startswith("docker")]
            up = next(i for i, c in enumerate(docker) if c.endswith("up -d --remove-orphans"))
            restart = next(i for i, c in enumerate(docker) if c.endswith("restart nginx"))
            health = next(i for i, c in enumerate(docker) if "ps --format" in c)
            self.assertLess(up, restart)
            self.assertLess(restart, health)

    def test_up_with_build_builds_before_starting(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            self.assertEqual(
                t.run("scripts/platform.sh", "up", "--build").returncode, 0
            )
            docker = [c for c in t.calls() if c.startswith("docker")]
            build = next(i for i, c in enumerate(docker) if c.endswith(" build"))
            up = next(i for i, c in enumerate(docker) if c.endswith("up -d --remove-orphans"))
            self.assertLess(build, up)

    def test_up_fails_when_nginx_never_becomes_healthy(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp, health="starting")
            result = t.run("scripts/platform.sh", "up")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("PLATFORM UP", result.stdout)

    def test_up_stops_when_preflight_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            _stub(t.root / "scripts/staging/preflight.sh", "exit 1\n")
            result = t.run("scripts/platform.sh", "up")
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual([c for c in t.calls() if c.startswith("docker")], [])

    def test_logs_accepts_service_names_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            self.assertNotEqual(
                t.run("scripts/platform.sh", "logs", "--since", "1h").returncode, 0
            )
            self.assertEqual(
                t.run("scripts/platform.sh", "logs", "nginx").returncode, 0
            )
            self.assertTrue(t.calls()[-1].endswith("logs --tail 200 -f nginx"))

    def test_backup_passes_the_target_and_both_compose_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            self.assertNotEqual(t.run("scripts/platform.sh", "backup").returncode, 0)
            self.assertEqual(
                t.run("scripts/platform.sh", "backup", "--target", "/b").returncode, 0
            )
            line = t.calls()[-1]
            self.assertTrue(line.startswith("backup --target /b|"))
            self.assertIn(
                "COMPOSE_FILE=docker-compose.unified.yml:docker-compose.unified.prod.yml",
                line,
            )
            self.assertIn("ENV_FILE=.env.unified", line)

    def test_unknown_command_prints_help_and_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            result = t.run("scripts/platform.sh", "nuke")
            self.assertEqual(result.returncode, 2)
            self.assertIn("scripts/platform.sh up", result.stdout)
            self.assertEqual(t.calls(), [])


class DeployBackupCall(unittest.TestCase):
    def test_deploy_calls_backup_all_the_way_it_accepts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Tree(tmp)
            result = t.run(
                "scripts/staging/deploy.sh", "--backup-dir", str(t.root / "bk")
            )
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            line = next(c for c in t.calls() if c.startswith("backup"))
            self.assertTrue(line.startswith(f"backup --target {t.root / 'bk'}|"), line)
            self.assertIn(
                "COMPOSE_FILE=docker-compose.unified.yml:docker-compose.unified.prod.yml",
                line,
            )

    def test_backup_all_really_rejects_a_positional_folder(self) -> None:
        # The call the old deploy.sh made. Proves why the fix was needed.
        result = subprocess.run(
            [str(REPO / "scripts/ops/backup_all.sh"), "/some/folder"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Unknown argument", result.stderr)


if __name__ == "__main__":
    unittest.main()
