"""Tests for scripts/ops/backup_nightly.sh. The real backup is replaced by a stub (BACKUP_CMD) that makes a
backup_<timestamp> folder the way backup_all.sh does; no Docker or database is involved."""

from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent / "backup_nightly.sh"


def _stub(root: Path, mode: str = "ok") -> str:
    """A backup command stub. Modes: ok, bad_checksum, no_folder, fail."""
    path = root / f"stub_{mode}.sh"
    path.write_text(
        "#!/usr/bin/env bash\n"
        'target="$1"\n'
        f'mode="{mode}"\n'
        '[ "$mode" = fail ] && exit 3\n'
        '[ "$mode" = no_folder ] && exit 0\n'
        'out="$target/backup_$(date -u +%Y%m%dT%H%M%S%N)"\n'
        'mkdir "$out"; echo data > "$out/one.dump"\n'
        '( cd "$out" && sha256sum one.dump > SHA256SUMS )\n'
        '[ "$mode" = bad_checksum ] && echo tampered > "$out/one.dump"\n'
        "exit 0\n",
        encoding="utf-8",
    )
    path.chmod(0o755)
    return str(path)


def _run(*args: str, stub: str | None = None, extra_env: dict[str, str] | None = None):
    env = {**os.environ, **(extra_env or {})}
    if stub:
        env["BACKUP_CMD"] = stub
    return subprocess.run(
        [str(SCRIPT), *args], capture_output=True, text=True, env=env, check=False
    )


def _age(folder: Path, days: int) -> None:
    stamp = time.time() - days * 86400
    os.utime(folder, (stamp, stamp))


def _folders(target: Path) -> list[str]:
    return sorted(
        p.name for p in target.iterdir() if p.is_dir() and p.name.startswith("backup_")
    )


class BackupNightly(unittest.TestCase):
    def test_success_writes_a_verified_backup_and_last_success_only(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, target = Path(tmp), Path(tmp) / "t"
            result = _run("--target", str(target), stub=_stub(root))
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual(len(_folders(target)), 1)
            self.assertTrue((target / "last_success").exists())
            entries = {p.name for p in target.iterdir()}
            self.assertTrue(
                all(n.startswith("backup_") or n == "last_success" for n in entries),
                entries,
            )

    def test_failures_exit_one_and_write_no_last_success(self) -> None:
        for mode in ("fail", "no_folder", "bad_checksum"):
            with tempfile.TemporaryDirectory() as tmp:
                root, target = Path(tmp), Path(tmp) / "t"
                result = _run("--target", str(target), stub=_stub(root, mode))
                self.assertEqual(result.returncode, 1, f"{mode}: {result.stdout}")
                self.assertFalse((target / "last_success").exists(), mode)
                self.assertIn("FAILED", result.stdout)

    def test_an_unwritable_target_fails_first_and_loudly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            marker = root / "ran"
            stub = root / "stub.sh"
            stub.write_text(
                f'#!/usr/bin/env bash\ntouch "{marker}"\n', encoding="utf-8"
            )
            stub.chmod(0o755)
            # /proc is a directory where nothing can be created, even for root.
            result = _run("--target", "/proc", stub=str(stub))
            self.assertEqual(result.returncode, 2)
            self.assertIn("not writable", result.stdout)
            self.assertFalse(marker.exists(), "the backup must not even start")
            file_target = root / "afile"
            file_target.write_text("x", encoding="utf-8")
            self.assertEqual(
                _run("--target", str(file_target), stub=str(stub)).returncode, 2
            )

    def test_nothing_is_deleted_unless_keep_days_is_given(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, target = Path(tmp), Path(tmp) / "t"
            target.mkdir()
            for n in range(5):
                (target / f"backup_2020010{n}T000000Z").mkdir()
                _age(target / f"backup_2020010{n}T000000Z", 400)
            self.assertEqual(
                _run("--target", str(target), stub=_stub(root)).returncode, 0
            )
            self.assertEqual(len(_folders(target)), 6)

    def test_pruning_removes_old_folders_but_keeps_the_newest_min_keep(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, target = Path(tmp), Path(tmp) / "t"
            target.mkdir()
            for n in range(5):
                folder = target / f"backup_2020010{n}T000000Z"
                folder.mkdir()
                _age(folder, 400 - n)
            result = _run(
                "--target",
                str(target),
                "--keep-days",
                "14",
                "--min-keep",
                "3",
                stub=_stub(root),
            )
            self.assertEqual(result.returncode, 0, result.stdout)
            left = _folders(target)
            self.assertEqual(len(left), 3, left)
            # kept: the new backup and the two newest old ones; the three oldest are gone
            self.assertEqual(
                left[:2], ["backup_20200103T000000Z", "backup_20200104T000000Z"]
            )
            for gone in (
                "backup_20200100T000000Z",
                "backup_20200101T000000Z",
                "backup_20200102T000000Z",
            ):
                self.assertNotIn(gone, left)

    def test_a_failed_run_never_prunes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, target = Path(tmp), Path(tmp) / "t"
            target.mkdir()
            for n in range(5):
                folder = target / f"backup_2020010{n}T000000Z"
                folder.mkdir()
                _age(folder, 400)
            result = _run(
                "--target",
                str(target),
                "--keep-days",
                "1",
                "--min-keep",
                "1",
                stub=_stub(root, "fail"),
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(len(_folders(target)), 5)

    def test_the_offsite_command_gets_the_new_folder_and_a_failure_keeps_the_backup(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root, target = Path(tmp), Path(tmp) / "t"
            seen = root / "seen"
            result = _run(
                "--target",
                str(target),
                "--offsite-cmd",
                f'echo "$BACKUP_DIR_NEW" > "{seen}"',
                stub=_stub(root),
            )
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertEqual(
                seen.read_text(encoding="utf-8").strip(),
                str(next(target.glob("backup_*"))),
            )
        with tempfile.TemporaryDirectory() as tmp:
            root, target = Path(tmp), Path(tmp) / "t"
            result = _run(
                "--target", str(target), "--offsite-cmd", "exit 9", stub=_stub(root)
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(len(_folders(target)), 1, "the verified backup stays")

    def test_usage_errors(self) -> None:
        self.assertEqual(_run().returncode, 2)
        self.assertEqual(_run("--target", "/tmp/x", "--keep-days", "abc").returncode, 2)
        self.assertEqual(_run("--target", "/tmp/x", "--min-keep", "-1").returncode, 2)
        self.assertEqual(_run("--bogus").returncode, 2)


if __name__ == "__main__":
    unittest.main()
