"""PC backup job: safe DB copies, restic commands, retention, quota, reports, no secrets."""
import json
import os
import sqlite3
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pc_backup as b  # noqa: E402

CONFIG = Path(__file__).resolve().parents[1] / "config" / "pc-backup.json"


def make_db(path: Path, rows: int = 50) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute("create table t (id integer primary key, v text)")
    con.executemany("insert into t (v) values (?)", [(f"row{i}",) for i in range(rows)])
    con.commit()
    con.close()


class FakeRunner:
    def __init__(self, results=None):
        self.calls = []
        self.results = results or {}

    def __call__(self, cmd, env):
        self.calls.append((cmd, env))
        key = cmd[1] if cmd[0] == "restic" else cmd[0]
        res = self.results.get(key)
        if callable(res):
            return res(cmd)
        return res or b.CmdResult(0, "", "")


def summary_line(**kw):
    base = {"message_type": "summary", "files_new": 3, "files_changed": 2, "data_added": 2 * b.GB,
            "total_bytes_processed": 9 * b.GB, "snapshot_id": "abcdef1234567890"}
    base.update(kw)
    return json.dumps({"message_type": "status", "percent_done": 0.5}) + "\n" + json.dumps(base)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        self.cfg = b.load_config(CONFIG)
        self.cfg.update({
            "staging_dir": str(self.d / "backup" / "staging"),
            "log_file": str(self.d / "backup" / "log.txt"),
            "lock_file": str(self.d / "backup" / "x.lock"),
            "restore_dir": str(self.d / "backup" / "restore-test"),
            "include": [str(self.d / "benchmark"), str(self.d / "backup")],
            "databases": [str(self.d / "benchmark" / "forward" / "forward.sqlite3"),
                          str(self.d / "research-data" / "football-warehouse" / "football.sqlite3")],
            "min_free_after_staging_bytes": 0,
        })
        make_db(Path(self.cfg["databases"][0]))
        make_db(Path(self.cfg["databases"][1]), rows=10)
        (self.d / "benchmark" / "master-rules.md").write_text("rules", encoding="utf-8")
        self.cfg["restore_test"] = {"database": self.cfg["databases"][1],
                                    "file": str(self.d / "benchmark" / "master-rules.md")}

    def tearDown(self):
        self.tmp.cleanup()


class ConfigSafety(unittest.TestCase):
    def test_config_excludes_secrets_and_heavy_copies(self):
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        ex = cfg["exclude"]
        for must in ("**/rclone.conf", "**/.env", "**/.env.*", "**/env.local", "**/node_modules",
                     "**/statshub-capture/profile", "**/.worktrees", "**/*.sqlite3",
                     "**/il-margine/.git"):
            self.assertIn(must, ex)

    def test_config_has_no_secret_values(self):
        text = CONFIG.read_text(encoding="utf-8")
        self.assertEqual(b.redact(text).count("[redacted]"), 0)
        self.assertNotRegex(text, r"(?i)\"(password|token|secret)\"\s*:")

    def test_retention_is_8_weekly_12_monthly_and_quota_20gb(self):
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(cfg["retention"], {"keep_weekly": 8, "keep_monthly": 12})
        self.assertEqual(cfg["quota_bytes"], 20 * b.GB)

    def test_every_staged_database_sits_under_an_included_folder(self):
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        for db in cfg["databases"]:
            self.assertTrue(db.endswith(".sqlite3"))
            self.assertTrue(any(db.startswith(root + "/") for root in cfg["include"]), db)
        self.assertIn(cfg["restore_test"]["database"], cfg["databases"])


class StagedName(unittest.TestCase):
    def test_stable_and_distinct(self):
        a = b.staged_name("D:/IlMargine/benchmark/fable-shots/forward/forward.sqlite3")
        c = b.staged_name("D:\\IlMargine\\other\\forward\\forward.sqlite3")
        self.assertEqual(a, "fable-shots__forward__forward.sqlite3.snapshot")
        self.assertNotEqual(a, c)
        self.assertFalse(a.endswith(".sqlite3"))  # never caught by the *.sqlite3 exclude


class SqliteStaging(Base):
    def test_copy_is_consistent_and_checked(self):
        staged = b.stage_databases(self.cfg, Path(self.cfg["staging_dir"]), free_bytes=lambda p: 10 ** 12)
        self.assertEqual([s.skipped for s in staged], ["", ""])
        con = sqlite3.connect(staged[0].staged)
        self.assertEqual(con.execute("select count(*) from t").fetchone()[0], 50)
        con.close()
        self.assertEqual(staged[0].quick_check, "ok")
        self.assertEqual(staged[0].sha256, b.sha256_file(Path(staged[0].staged)))

    def test_copy_works_while_another_writer_holds_the_db(self):
        src = self.cfg["databases"][0]
        writer = sqlite3.connect(src)
        writer.execute("begin immediate")
        writer.execute("insert into t (v) values ('uncommitted')")
        try:
            staged = b.stage_databases(self.cfg, Path(self.cfg["staging_dir"]), free_bytes=lambda p: 10 ** 12)
        finally:
            writer.rollback()
            writer.close()
        con = sqlite3.connect(staged[0].staged)
        self.assertEqual(con.execute("select count(*) from t").fetchone()[0], 50)  # committed rows only
        con.close()

    def test_missing_and_low_space_are_skipped_not_fatal(self):
        os.remove(self.cfg["databases"][1])
        staged = b.stage_databases(self.cfg, Path(self.cfg["staging_dir"]), free_bytes=lambda p: 10)
        self.assertIn("not enough free space", staged[0].skipped)
        self.assertEqual(staged[1].skipped, "missing")

    def test_unstaged_sqlite_is_reported(self):
        make_db(self.d / "benchmark" / "preview" / "shots.sqlite3")
        found = b.find_unstaged_sqlite(self.cfg)
        self.assertEqual([Path(p).name for p, _ in found], ["shots.sqlite3"])


class HotJournal(Base):
    def test_interrupted_write_is_never_copied_and_is_shouted(self):
        src = self.cfg["databases"][0]
        Path(src + "-journal").write_bytes(b"x" * 100)
        staged = b.stage_databases(self.cfg, Path(self.cfg["staging_dir"]), free_bytes=lambda p: 10 ** 12)
        self.assertIn("INTERRUPTED WRITE", staged[0].skipped)
        self.assertEqual(staged[1].skipped, "")
        self.assertTrue(Path(src + "-journal").exists())  # journal left untouched
        db_dir = Path(self.cfg["staging_dir"]) / "db"
        self.assertFalse(any(n.name.startswith("forward__") for n in db_dir.iterdir()))
        runner = FakeRunner({"backup": b.CmdResult(0, summary_line(), ""),
                             "stats": b.CmdResult(0, json.dumps({"total_size": b.GB}), "")})
        rep = b.do_backup(self.cfg, "pw", runner, dry_run=False, free_bytes=lambda p: 10 ** 12)
        text = b.format_report(rep)
        self.assertIn("DONE, BUT NOT BACKED UP: forward.sqlite3", text.splitlines()[0])
        self.assertIn("INTERRUPTED WRITE", text)

    def test_real_crash_mid_write_is_refused_and_original_untouched(self):
        import subprocess
        src = self.cfg["databases"][0]
        script = self.d / "crash_writer.py"
        script.write_text(
            "import os, sqlite3, sys\n"
            "c = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
            "c.execute('pragma cache_size=10')\n"
            "c.execute('begin')\n"
            "c.execute(\"update t set v = v || 'x'\")\n"
            "for _ in range(3000):\n"
            "    c.execute('insert into t(v) values (randomblob(4000))')\n"
            "os._exit(0)\n", encoding="utf-8")
        subprocess.run([sys.executable, str(script), src], check=True)
        journal = Path(src + "-journal")
        self.assertTrue(journal.exists() and journal.stat().st_size > 0, "test did not leave a hot journal")
        before = (Path(src).read_bytes(), journal.read_bytes())
        staged = b.stage_databases(self.cfg, Path(self.cfg["staging_dir"]), free_bytes=lambda p: 10 ** 12)
        self.assertIn("INTERRUPTED WRITE", staged[0].skipped)
        self.assertEqual((Path(src).read_bytes(), journal.read_bytes()), before)  # nothing rolled back or changed

    def test_leftover_part_files_are_cleaned(self):
        db_dir = Path(self.cfg["staging_dir"]) / "db"
        db_dir.mkdir(parents=True)
        for n in ("a.sqlite3.snapshot.part", "a.sqlite3.snapshot.part-wal", "a.sqlite3.snapshot.part-shm"):
            (db_dir / n).write_bytes(b"")
        b.cleanup_staging(Path(self.cfg["staging_dir"]))
        self.assertEqual(list(db_dir.iterdir()), [])


class ResticCommands(Base):
    def test_backup_cmd_has_excludes_host_tag_and_no_password(self):
        excl = b.write_exclude_file(self.cfg, self.d)
        cmd = b.backup_cmd(self.cfg, excl, dry_run=False)
        self.assertEqual(cmd[:2], ["restic", "backup"])
        self.assertIn("--exclude-file", cmd)
        self.assertIn("weekly", cmd)
        self.assertNotIn("--dry-run", cmd)
        self.assertIn("--dry-run", b.backup_cmd(self.cfg, excl, dry_run=True))
        self.assertIn(self.cfg["include"][0], cmd)
        self.assertIn("**/rclone.conf", excl.read_text(encoding="utf-8"))

    def test_password_only_in_env(self):
        env = b.restic_env(self.cfg, "s3cret-pass-123")
        self.assertEqual(env["RESTIC_PASSWORD"], "s3cret-pass-123")
        self.assertEqual(env["RESTIC_REPOSITORY"], "rclone:mega-backup:ilmargine-restic")

    def test_forget_keeps_8_weekly_12_monthly_with_bounded_repack(self):
        cmd = b.forget_cmd(self.cfg)
        self.assertEqual(cmd[cmd.index("--keep-weekly") + 1], "8")
        self.assertEqual(cmd[cmd.index("--keep-monthly") + 1], "12")
        self.assertIn("--prune", cmd)
        self.assertIn("--max-repack-size", cmd)

    def test_summary_and_stats_parsing(self):
        s = b.parse_backup_summary(summary_line())
        self.assertEqual(s["data_added"], 2 * b.GB)
        self.assertEqual(b.parse_stats('{"total_size": 123, "total_file_count": 4}'), 123)
        self.assertIsNone(b.parse_stats("garbage"))

    def test_quota_levels(self):
        self.assertEqual(b.quota_status(5 * b.GB, self.cfg)[0], "ok")
        self.assertEqual(b.quota_status(17 * b.GB, self.cfg)[0], "warn")
        self.assertEqual(b.quota_status(int(19.5 * b.GB), self.cfg)[0], "full")
        self.assertEqual(b.quota_status(None, self.cfg)[0], "unknown")

    def test_find_node_matches_windows_snapshot_paths(self):
        ls = "\n".join([
            json.dumps({"struct_type": "snapshot", "id": "x"}),
            json.dumps({"struct_type": "node", "type": "file",
                        "path": "/D/IlMargine/backup/staging/db/football-warehouse__football.sqlite3__x"}),
            json.dumps({"struct_type": "node", "type": "file",
                        "path": "/D/IlMargine/backup/staging/db/research-data__football-warehouse__football.sqlite3.snapshot"}),
            json.dumps({"struct_type": "node", "type": "file", "path": "/D/IlMargine/benchmark/master-rules.md"}),
        ])
        self.assertTrue(b.find_node_path(ls, "research-data__football-warehouse__football.sqlite3.snapshot")
                        .endswith(".snapshot"))
        self.assertEqual(b.find_node_path(ls, "D:/IlMargine/benchmark/master-rules.md"),
                         "/D/IlMargine/benchmark/master-rules.md")
        self.assertIsNone(b.find_node_path(ls, "D:/IlMargine/nothing.md"))


class WeeklyRun(Base):
    def test_full_run_order_report_and_cleanup(self):
        runner = FakeRunner({
            "backup": b.CmdResult(0, summary_line(), ""),
            "stats": b.CmdResult(0, json.dumps({"total_size": 6 * b.GB}), ""),
        })
        rep = b.do_backup(self.cfg, "pw-not-printed-123", runner, dry_run=False, free_bytes=lambda p: 10 ** 12)
        self.assertTrue(rep.ok, rep.error)
        restic_steps = [c[0][1] for c in runner.calls if c[0][0] == "restic"]
        self.assertEqual(restic_steps, ["backup", "forget", "check", "stats"])
        db_dir = Path(self.cfg["staging_dir"]) / "db"
        self.assertEqual(list(db_dir.iterdir()), [])  # big copies removed after upload
        manifest = json.loads((Path(self.cfg["staging_dir"]) / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(len(manifest["databases"]), 2)
        text = b.format_report(rep)
        self.assertIn("PC backup: OK", text)
        self.assertIn("Uploaded 2.00 GB", text)
        self.assertIn("6.00 GB (30% of 20 GB): ok", text)
        self.assertNotIn("pw-not-printed-123", text)

    def test_switched_off_tasks_are_reported(self):
        def ps(cmd):
            if "Disabled" in cmd[-1]:
                return b.CmdResult(0, "IlMargine Fable Forward Research Join\r\n")
            return b.CmdResult(0)
        runner = FakeRunner({"backup": b.CmdResult(0, summary_line(), ""),
                             "stats": b.CmdResult(0, json.dumps({"total_size": b.GB}), ""),
                             "powershell.exe": ps})
        rep = b.do_backup(self.cfg, "pw", runner, dry_run=False, free_bytes=lambda p: 10 ** 12)
        self.assertIn("scheduled tasks switched OFF: IlMargine Fable Forward Research Join", b.format_report(rep))

    def test_backup_failure_stops_and_reports(self):
        runner = FakeRunner({"backup": b.CmdResult(1, "", "Fatal: unable to open repo password=hunter2hunter2")})
        rep = b.do_backup(self.cfg, "pw", runner, dry_run=False, free_bytes=lambda p: 10 ** 12)
        self.assertFalse(rep.ok)
        self.assertEqual([c[0][1] for c in runner.calls if c[0][0] == "restic"], ["backup"])
        text = b.format_report(rep)
        self.assertIn("FAILED", text)
        self.assertNotIn("hunter2hunter2", text)

    def test_dry_run_uploads_nothing_and_adds_db_sizes(self):
        runner = FakeRunner({"backup": b.CmdResult(0, summary_line(data_added=1000, snapshot_id=None), ""),
                             "stats": b.CmdResult(1, "", "no repo yet")})
        rep = b.do_backup(self.cfg, "pw", runner, dry_run=True)
        self.assertTrue(rep.ok)
        cmds = [c[0] for c in runner.calls]
        self.assertIn("--dry-run", cmds[0])
        self.assertNotIn("forget", [c[1] for c in cmds if c[0] == "restic"])
        db_total = sum(os.path.getsize(p) for p in self.cfg["databases"])
        self.assertEqual(rep.data_added, 1000 + db_total)
        text = b.format_report(rep)
        self.assertIn("Would upload", text)
        self.assertIn("would copy", text)
        self.assertNotIn("copied", text)

    def test_real_run_shows_compressed_size(self):
        runner = FakeRunner({"backup": b.CmdResult(0, summary_line(data_added_packed=b.GB // 2), ""),
                             "stats": b.CmdResult(0, json.dumps({"total_size": b.GB}), "")})
        rep = b.do_backup(self.cfg, "pw", runner, dry_run=False, free_bytes=lambda p: 10 ** 12)
        self.assertIn("0.50 GB after compression", b.format_report(rep))


class RestoreTest(Base):
    def test_restore_verifies_hash_and_reports(self):
        staged = b.stage_databases(self.cfg, Path(self.cfg["staging_dir"]), free_bytes=lambda p: 10 ** 12)
        manifest = b.write_manifest(Path(self.cfg["staging_dir"]), staged)
        db_staged = staged[1].staged
        files = {
            "/D" + Path(db_staged).as_posix(): db_staged,
            "/D" + (self.d / "benchmark" / "master-rules.md").as_posix(): str(self.d / "benchmark" / "master-rules.md"),
            "/D" + Path(manifest).as_posix(): str(manifest),
        }
        ls = "\n".join(json.dumps({"struct_type": "node", "type": "file", "path": p}) for p in files)

        def dump(cmd):
            Path(cmd[cmd.index("--target") + 1]).write_bytes(Path(files[cmd[-3]]).read_bytes())
            return b.CmdResult(0)

        runner = FakeRunner({"ls": b.CmdResult(0, ls), "dump": dump})
        rep = b.do_restore_test(self.cfg, "pw", runner)
        self.assertTrue(rep.ok, rep.error)
        self.assertIn("hash matches", b.format_report(rep))
        self.assertEqual(list(Path(self.cfg["restore_dir"]).iterdir()), [])  # scratch removed after success


class LockAndRedact(Base):
    def test_lock_blocks_second_run_and_clears_stale(self):
        lock = self.cfg["lock_file"]
        self.assertTrue(b.acquire_lock(lock))
        self.assertFalse(b.acquire_lock(lock))
        old = time.time() - 13 * 3600
        os.utime(lock, (old, old))
        self.assertTrue(b.acquire_lock(lock))
        b.release_lock(lock)
        self.assertFalse(Path(lock).exists())

    def test_redact_bot_tokens(self):
        msg = "send to https://api.telegram.org/bot1234567890:AAabcdefghijklmnopqrstuvwxyz12345/sendMessage"
        self.assertNotIn("AAabcdefghijklmnopqrstuvwxyz12345", b.redact(msg))


if __name__ == "__main__":
    unittest.main()
