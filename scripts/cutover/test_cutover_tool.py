"""Tests for cutover_tool. Database tests need a throwaway Postgres: APP_ENV=test and
TEST_DATABASE_URL set explicitly (they create and drop their own database); otherwise skipped."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cutover_tool as ct

REPO = Path(__file__).resolve().parents[2]
RAW_URL = os.environ.get("TEST_DATABASE_URL", "")
DB_OK = os.environ.get("APP_ENV") == "test" and bool(RAW_URL)


def _write_chain(folder: Path, spec: list[tuple[str, str | None]]) -> None:
    for rev, down in spec:
        value = "None" if down is None else f'"{down}"'
        (folder / f"{rev}.py").write_text(
            f'revision = "{rev}"\ndown_revision = {value}\n', encoding="utf-8"
        )


class ChainTests(unittest.TestCase):
    def test_chain_and_plan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_chain(Path(tmp), [("a", None), ("b", "a"), ("c", "b")])
            chain = ct.read_chain(Path(tmp))
            self.assertEqual(chain, ["a", "b", "c"])
            self.assertEqual(ct.plan_steps(chain, "a"), ["b", "c"])
            self.assertEqual(ct.plan_steps(chain, "c"), [])
            self.assertEqual(ct.plan_steps(chain, None), ["a", "b", "c"])
            with self.assertRaises(LookupError):
                ct.plan_steps(chain, "zzz")

    def test_branch_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_chain(Path(tmp), [("a", None), ("b", "a"), ("c", "a")])
            with self.assertRaises(ValueError):
                ct.read_chain(Path(tmp))

    def test_real_repository_chains(self) -> None:
        many = ct.read_chain(REPO / "backend/alembic/versions")
        saas = ct.read_chain(REPO / "modules/saas/apps/api/alembic/versions")
        self.assertEqual(many[-1], "0031_sso_link")
        self.assertEqual(saas[-1], "0038_grant_location_scope")


class CompareTests(unittest.TestCase):
    def test_unexplained_differences_fail(self) -> None:
        before = {"head": "a", "tables": {"public.x": 1, "public.y": 2}}
        after = {"head": "b", "tables": {"public.x": 1, "public.y": 3, "public.z": 0}}
        res = ct.compare(before, after, set(), set())
        self.assertFalse(res["ok"])
        self.assertEqual(len(res["unexplained"]), 2)
        ok = ct.compare(before, after, {"public.y"}, {"public.z"})
        self.assertTrue(ok["ok"])
        bare = ct.compare(
            before, after, {"y"}, {"z"}
        )  # names without the schema prefix
        self.assertTrue(bare["ok"])
        gone = ct.compare(after, before, set(), set())
        self.assertIn("removed table public.z", gone["unexplained"])


class BeatTests(unittest.TestCase):
    def test_beat_count(self) -> None:
        one = "many-beat celery -A app beat Up 2 hours\nmany-worker celery worker Up 2 hours\n"
        self.assertEqual(ct.count_beats(one), ["many-beat"])
        two = one + "old-beat celery beat Up 5 days\n"
        self.assertEqual(len(ct.count_beats(two)), 2)
        self.assertEqual(
            ct.count_beats("old-beat celery beat Exited (0) 1 hour ago\n"), []
        )


class BackupManifestTests(unittest.TestCase):
    def _manifest(self, tmp: Path, age: timedelta, tamper: bool = False) -> Path:
        dump = tmp / "dump.sql"
        dump.write_bytes(b"data")
        import hashlib

        digest = hashlib.sha256(b"data").hexdigest()
        if tamper:
            dump.write_bytes(b"data2")
        man = tmp / "m.json"
        man.write_text(
            json.dumps(
                {
                    "file": str(dump),
                    "sha256": digest,
                    "taken_at": (datetime.now(UTC) - age).isoformat(),
                }
            ),
            encoding="utf-8",
        )
        return man

    def test_manifest_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            self.assertTrue(ct.backup_ok(self._manifest(t, timedelta(hours=1)), 24)[0])
            self.assertFalse(
                ct.backup_ok(self._manifest(t, timedelta(hours=30)), 24)[0]
            )
            self.assertFalse(
                ct.backup_ok(self._manifest(t, timedelta(hours=1), tamper=True), 24)[0]
            )
            self.assertFalse(ct.backup_ok(t / "missing.json", 24)[0])


class SchemaCompatTests(unittest.TestCase):
    def _s(self, **tables: dict[str, tuple[str, bool, bool]]) -> dict:
        return {
            "head": "h",
            "tables": {
                t: {
                    c: {"type": v[0], "nullable": v[1], "has_default": v[2]}
                    for c, v in cols.items()
                }
                for t, cols in tables.items()
            },
        }

    def test_additive_change_is_compatible(self) -> None:
        old = self._s(a={"id": ("integer", False, False)})
        new = self._s(
            a={
                "id": ("integer", False, False),
                "x": ("text", True, False),
                "y": ("text", False, True),
            },
            b={"id": ("integer", False, False)},
        )
        res = ct.schema_compat(old, new)
        self.assertTrue(res["ok"])
        self.assertEqual(res["new_tables"], ["b"])

    def test_breaking_changes_are_listed(self) -> None:
        old = self._s(
            a={"id": ("integer", False, False), "n": ("text", True, False)},
            gone={"id": ("integer", False, False)},
        )
        new = self._s(
            a={
                "id": ("bigint", False, False),
                "n": ("text", False, False),
                "z": ("text", False, False),
            }
        )
        res = ct.schema_compat(old, new)
        joined = " | ".join(res["breaking"])
        for needle in (
            "table removed: gone",
            "type changed: a.id",
            "became NOT NULL: a.n",
            "NOT NULL column without default: a.z",
        ):
            self.assertIn(needle, joined)
        self.assertFalse(res["ok"])


@unittest.skipUnless(
    DB_OK, "needs APP_ENV=test and TEST_DATABASE_URL (throwaway Postgres)"
)
class DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import psycopg

        base = RAW_URL.replace("postgresql+psycopg://", "postgresql://")
        head, _, query = base.partition("?")
        server, _, _old = head.rpartition("/")
        cls.name = f"cutover_t_{uuid.uuid4().hex[:8]}"
        cls.admin = psycopg.connect(
            f"{server}/postgres" + (f"?{query}" if query else ""), autocommit=True
        )
        print(f"throwaway database: {cls.name}", file=sys.stderr)
        cls.admin.execute(f'CREATE DATABASE "{cls.name}"')
        cls.url = f"{server}/{cls.name}" + (f"?{query}" if query else "")
        cls.conn = psycopg.connect(cls.url, autocommit=True)
        cls.conn.execute(
            "CREATE TABLE alembic_version (version_num varchar(64) primary key)"
        )
        cls.conn.execute("INSERT INTO alembic_version VALUES ('0030')")
        cls.conn.execute("CREATE TABLE parent (id int primary key)")
        cls.conn.execute("CREATE TABLE child (id int primary key, pid int)")
        cls.conn.execute("INSERT INTO parent VALUES (1),(2)")
        cls.conn.execute("INSERT INTO child VALUES (1,1),(2,2)")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.conn.close()
        cls.admin.execute(f'DROP DATABASE IF EXISTS "{cls.name}"')
        cls.admin.close()

    def test_inventory_counts_and_head(self) -> None:
        inv = ct.inventory(self.conn)
        self.assertEqual(inv["head"], "0030")
        self.assertEqual(inv["tables"]["public.parent"], 2)
        self.assertEqual(inv["database"], self.name)

    def test_fkcheck_finds_orphans_and_not_valid(self) -> None:
        self.conn.execute(
            "INSERT INTO child VALUES (3, 99)"
        )  # orphan, written before the constraint exists
        self.conn.execute(
            "ALTER TABLE child ADD CONSTRAINT child_fk FOREIGN KEY (pid) REFERENCES parent(id) NOT VALID"
        )
        try:
            res = ct.fkcheck(self.conn)
            self.assertEqual(res["not_valid"], ["child.child_fk"])
            self.assertEqual(res["orphans"], {"child.child_fk": 1})
            self.assertFalse(res["ok"])
        finally:
            self.conn.execute("ALTER TABLE child DROP CONSTRAINT child_fk")
            self.conn.execute("DELETE FROM child WHERE id = 3")
        self.conn.execute(
            "ALTER TABLE child ADD CONSTRAINT child_fk FOREIGN KEY (pid) REFERENCES parent(id)"
        )
        try:
            self.assertTrue(ct.fkcheck(self.conn)["ok"])
        finally:
            self.conn.execute("ALTER TABLE child DROP CONSTRAINT child_fk")

    def test_keycheck_old_key_fails_new_ring_ok_and_never_prints(self) -> None:
        from cryptography.fernet import Fernet

        good, other = Fernet.generate_key(), Fernet.generate_key()
        secret = "super-secret-token-value"
        self.conn.execute("CREATE TABLE IF NOT EXISTS vault (v text)")
        self.conn.execute("DELETE FROM vault")
        self.conn.execute(
            "INSERT INTO vault VALUES (%s)",
            (Fernet(good).encrypt(secret.encode()).decode(),),
        )
        os.environ["TEST_RING"] = good.decode()
        res = ct.keycheck(self.conn, ct.keyring("TEST_RING"), ["vault.v"], 10)
        self.assertTrue(res["ok"])
        self.assertEqual(res["vault.v"]["decrypted"], 1)
        os.environ["TEST_RING"] = other.decode()
        bad = ct.keycheck(self.conn, ct.keyring("TEST_RING"), ["vault.v"], 10)
        self.assertFalse(bad["ok"])
        self.assertNotIn(secret, json.dumps(res) + json.dumps(bad))
        os.environ["TEST_RING"] = (
            f"{other.decode()},{good.decode()}"  # rotation ring still reads old data
        )
        self.assertTrue(
            ct.keycheck(self.conn, ct.keyring("TEST_RING"), ["vault.v"], 10)["ok"]
        )
        del os.environ["TEST_RING"]

    def test_keycheck_rejects_injection_and_reports_missing(self) -> None:
        os.environ["TEST_RING"] = (
            __import__("cryptography.fernet", fromlist=["Fernet"])
            .Fernet.generate_key()
            .decode()
        )
        with self.assertRaises(SystemExit):
            ct.keycheck(
                self.conn,
                ct.keyring("TEST_RING"),
                ['vault.v"; drop table parent; --'],
                1,
            )
        res = ct.keycheck(self.conn, ct.keyring("TEST_RING"), ["nope.col"], 1)
        self.assertEqual(res["nope.col"]["status"], "missing_column")
        del os.environ["TEST_RING"]

    def test_cli_plan_and_migrate_refuse(self) -> None:
        os.environ["TEST_DB_URL"] = self.url
        with tempfile.TemporaryDirectory() as tmp:
            versions = Path(tmp)
            _write_chain(versions, [("0029", None), ("0030", "0029"), ("0031", "0030")])
            self.assertEqual(
                ct.main(["plan", "--db-env", "TEST_DB_URL", "--versions-dir", tmp]), 0
            )
            # Without --apply migrate must only plan.
            self.assertEqual(
                ct.main(
                    [
                        "migrate",
                        "--db-env",
                        "TEST_DB_URL",
                        "--versions-dir",
                        tmp,
                        "--alembic-dir",
                        tmp,
                    ]
                ),
                0,
            )
            # --apply without a manifest or typed name is refused before anything runs.
            self.assertEqual(
                ct.main(
                    [
                        "migrate",
                        "--db-env",
                        "TEST_DB_URL",
                        "--versions-dir",
                        tmp,
                        "--alembic-dir",
                        tmp,
                        "--apply",
                        "--confirm-database",
                        "wrong",
                    ]
                ),
                2,
            )
            self.assertEqual(
                ct.main(
                    [
                        "migrate",
                        "--db-env",
                        "TEST_DB_URL",
                        "--versions-dir",
                        tmp,
                        "--alembic-dir",
                        tmp,
                        "--apply",
                        "--confirm-database",
                        self.name,
                    ]
                ),
                2,
            )
            # A head that is not in the chain stops everything.
            other = Path(tmp) / "other"
            other.mkdir()
            _write_chain(other, [("x1", None), ("x2", "x1")])
            self.assertEqual(
                ct.main(
                    ["plan", "--db-env", "TEST_DB_URL", "--versions-dir", str(other)]
                ),
                2,
            )
        head = self.conn.execute("SELECT version_num FROM alembic_version").fetchone()[
            0
        ]
        self.assertEqual(head, "0030")  # nothing was run
        del os.environ["TEST_DB_URL"]


if __name__ == "__main__":
    unittest.main()
