"""Offline integration tests for sync-upstream.sh, using only synthetic local repos."""
from __future__ import annotations

import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "sync-upstream.sh"


class SyncUpstreamTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ai-berkshire-sync-test-")
        self.root = pathlib.Path(self.tmp.name).resolve()
        self.env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_TERMINAL_PROMPT": "0", "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                    "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid"}
        self.env.pop("SYNC_BACKUP_DIR", None)
        self.env.pop("UPSTREAM_REMOTE", None)
        self.env.pop("UPSTREAM_BRANCH", None)
        self.seed = self.root / "seed"; self.seed.mkdir()
        self.git(self.seed, "init", "--initial-branch=main")
        (self.seed / "scripts").mkdir(); shutil.copy2(SCRIPT, self.seed / "scripts/sync-upstream.sh")
        (self.seed / "localReports").mkdir(); self.write(self.seed, "localReports/existing.md", "fixture baseline\n")
        self.write(self.seed, "shared.txt", "base\n"); self.write(self.seed, "tracked.txt", "base\n")
        self.git(self.seed, "add", "."); self.git(self.seed, "commit", "-m", "fixture base")
        self.origin = self.root / "origin.git"; self.upstream = self.root / "upstream.git"
        self.git(self.root, "clone", "--bare", str(self.seed), str(self.origin))
        self.git(self.root, "clone", "--bare", str(self.seed), str(self.upstream))
        self.work = self.root / "work"; self.upwork = self.root / "upwork"
        self.git(self.root, "clone", str(self.origin), str(self.work))
        self.git(self.root, "clone", str(self.upstream), str(self.upwork))
        self.git(self.work, "remote", "add", "upstream", str(self.upstream))
        self.initial_origin = self.git(self.origin, "rev-parse", "main").strip()

    def tearDown(self):
        self.tmp.cleanup()

    def cmd(self, cwd, args, check=True):
        p = subprocess.run(args, cwd=cwd, env=self.env, text=True, encoding="utf-8", errors="replace", capture_output=True)
        if check and p.returncode: self.fail(f"{args}: {p.stdout}\n{p.stderr}")
        return p

    def git(self, cwd, *args): return self.cmd(cwd, ["git", *args]).stdout
    def sync(self, *args, check=True): return self.cmd(self.work, ["bash", "scripts/sync-upstream.sh", *args], check=check)
    def write(self, cwd, path, text):
        file = cwd / path; file.parent.mkdir(parents=True, exist_ok=True); file.write_text(text, encoding="utf-8")
    def upstream_change(self, path="upstream.txt", content="upstream fixture\n"):
        self.write(self.upwork, path, content)
        self.git(self.upwork, "add", path); self.git(self.upwork, "commit", "-m", "upstream fixture")
        self.git(self.upwork, "push", "origin", "main")
        return self.git(self.upwork, "rev-parse", "HEAD").strip()
    def backup_refs(self): return self.git(self.work, "for-each-ref", "--format=%(refname)", "refs/backup/sync-upstream/").splitlines()

    def prepare_installer_fixture(self, result=0):
        for name in ("install-codex-skills.py", "sync-codex-skills.py", "sync-codex-prompts.py"):
            (self.work / "scripts" / name).write_text("# fixture\n")
        (self.work / "scripts/install-codex-skills.sh").write_text(
            'printf "installed %s\\n" "$*" > installed-marker\nexit ' + str(result) + "\n")
        self.git(self.work, "add", "scripts")
        self.git(self.work, "commit", "-m", "reviewed synthetic installer")

    def test_install_then_push_and_fetch_only_rejected(self):
        self.prepare_installer_fixture()
        self.upstream_change()
        run = self.sync("--fetch-only", "--install-skills", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertFalse((self.work / "installed-marker").exists())
        self.sync("--push", "--install-skills", "--skill-backup-dir", str(self.root / "skillbackup"))
        self.assertIn(str(self.root / "skillbackup"), (self.work / "installed-marker").read_text())
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), self.git(self.work, "rev-parse", "HEAD"))

    def test_install_failure_prevents_push(self):
        self.prepare_installer_fixture(result=7)
        self.upstream_change()
        run = self.sync("--push", "--install-skills", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("no push", run.stderr)
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.initial_origin)

    def test_incoming_generator_change_refuses_merge_install(self):
        self.prepare_installer_fixture()
        self.upstream_change("scripts/sync-codex-skills.py", "# unreviewed")
        before = self.git(self.work, "rev-parse", "HEAD")
        run = self.sync("--install-skills", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("manual review", run.stderr)
        self.assertEqual(self.git(self.work, "rev-parse", "HEAD"), before)
        self.assertFalse((self.work / "installed-marker").exists())

    def test_clean_merge_keeps_both_histories_and_repeat_is_noop(self):
        self.write(self.work, "own.txt", "fork fixture\n"); self.git(self.work, "add", "own.txt"); self.git(self.work, "commit", "-m", "own fixture")
        own = self.git(self.work, "rev-parse", "HEAD").strip(); upstream = self.upstream_change()
        self.sync(); head = self.git(self.work, "rev-parse", "HEAD").strip()
        self.git(self.work, "merge-base", "--is-ancestor", own, head); self.git(self.work, "merge-base", "--is-ancestor", upstream, head)
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.initial_origin)
        refs = self.backup_refs(); self.sync()
        self.assertEqual(self.git(self.work, "rev-parse", "HEAD").strip(), head)
        self.assertEqual(self.backup_refs(), refs)

    def test_dirty_staged_unstaged_untracked_and_existing_stash_protected(self):
        self.write(self.work, "shared.txt", "prior stash\n"); self.git(self.work, "stash", "push", "-m", "prior fixture stash")
        prior = self.git(self.work, "rev-parse", "refs/stash").strip()
        self.write(self.work, "tracked.txt", "staged fixture\n"); self.git(self.work, "add", "tracked.txt")
        self.write(self.work, "localReports/existing.md", "edited personal fixture\n")
        self.write(self.work, "localReports/new.md", "untracked fixture\n")
        status = self.git(self.work, "status", "--porcelain=v1", "--untracked-files=all")
        self.upstream_change(); run = self.sync("--backup-dir", str(self.root / "backups"))
        self.assertEqual(self.git(self.work, "status", "--porcelain=v1", "--untracked-files=all"), status, run.stdout + run.stderr)
        self.assertEqual((self.work / "localReports/existing.md").read_text(), "edited personal fixture\n")
        self.assertEqual((self.work / "localReports/new.md").read_text(), "untracked fixture\n")
        self.assertEqual(self.git(self.work, "rev-parse", "refs/stash").strip(), prior)
        bundles = list((self.root / "backups").glob("*/recovery.bundle")); self.assertEqual(len(bundles), 1)
        self.git(self.work, "bundle", "verify", str(bundles[0]))
        self.assertEqual(len(self.backup_refs()), 2)
        refs = self.backup_refs(); self.sync(); self.assertEqual(self.backup_refs(), refs)

    def test_conflict_keeps_before_head_and_exact_stash(self):
        self.write(self.work, "shared.txt", "prior stash\n"); self.git(self.work, "stash", "push", "-m", "prior fixture stash")
        old = self.git(self.work, "rev-parse", "refs/stash").strip()
        self.write(self.work, "shared.txt", "fork conflict\n"); self.git(self.work, "add", "shared.txt"); self.git(self.work, "commit", "-m", "fork conflict")
        head = self.git(self.work, "rev-parse", "HEAD").strip()
        self.write(self.work, "localReports/existing.md", "protected dirty\n"); self.write(self.work, "localReports/new.md", "protected untracked\n")
        self.upstream_change("shared.txt", "upstream conflict\n")
        run = self.sync("--push", check=False); self.assertNotEqual(run.returncode, 0)
        self.assertTrue((self.work / ".git/MERGE_HEAD").exists())
        refs = self.backup_refs(); self.assertEqual(len(refs), 2)
        before = next(r for r in refs if r.endswith("/main")); stash = next(r for r in refs if r.endswith("/stash"))
        self.assertEqual(self.git(self.work, "rev-parse", before).strip(), head)
        self.assertNotEqual(self.git(self.work, "rev-parse", stash).strip(), old)
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.initial_origin)
        self.git(self.work, "merge", "--abort"); self.git(self.work, "stash", "apply", "--index", stash)
        self.assertEqual((self.work / "localReports/existing.md").read_text(), "protected dirty\n")
        self.assertEqual((self.work / "localReports/new.md").read_text(), "protected untracked\n")

    def test_refuses_incoming_personal_path_and_automation_changes(self):
        # Public counterpart's synthetic change would modify the personal tree; no stash or merge permitted.
        self.upstream_change("localReports/existing.md", "upstream overwrite\n")
        run = self.sync(check=False); self.assertNotEqual(run.returncode, 0)
        self.assertIn("localReports", run.stderr)
        self.assertEqual((self.work / "localReports/existing.md").read_text(), "fixture baseline\n")
        self.assertEqual(self.backup_refs(), [])

    def test_fetch_only_and_explicit_push_does_not_commit_dirty_reports(self):
        self.write(self.work, "localReports/new.md", "untracked fixture\n")
        want = self.upstream_change(); self.sync("--fetch-only")
        self.assertEqual(self.git(self.work, "rev-parse", "HEAD").strip(), self.initial_origin)
        self.assertEqual(self.git(self.work, "rev-parse", "upstream/main").strip(), want)
        self.sync("--push")
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.git(self.work, "rev-parse", "HEAD").strip())
        self.assertFalse(self.git(self.origin, "ls-tree", "-r", "main", "--", "localReports/new.md"))
        self.assertTrue((self.work / "localReports/new.md").exists())

    def test_push_rejects_unpublished_personal_history_even_if_reverted(self):
        self.write(self.work, "localReports/existing.md", "private fixture revision\n")
        self.git(self.work, "add", "localReports/existing.md"); self.git(self.work, "commit", "-m", "private fixture")
        self.git(self.work, "revert", "--no-edit", "HEAD")
        self.upstream_change(); run = self.sync("--push", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("localReports", run.stderr)
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.initial_origin)

    def test_stash_restore_conflict_keeps_exact_recovery_reference(self):
        self.write(self.work, "shared.txt", "dirty conflict\n")
        self.write(self.work, "localReports/new.md", "protected fixture\n")
        upstream_head = self.upstream_change("shared.txt", "upstream conflict\n")
        run = self.sync("--push", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.git(self.work, "merge-base", "--is-ancestor", upstream_head, "HEAD")
        refs = self.backup_refs()
        stash = next(r for r in refs if r.endswith("/stash"))
        self.assertEqual(self.git(self.work, "show", f"{stash}:shared.txt"), "dirty conflict\n")
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.initial_origin)

    def test_new_skill_requires_output_policy_before_push(self):
        self.upstream_change("skills/new-skill.md", "# New fixture skill\n")
        run = self.sync("--push", check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("new-skill", run.stderr)
        self.assertTrue((self.work / "skills/new-skill.md").exists())
        self.assertEqual(self.git(self.origin, "rev-parse", "main").strip(), self.initial_origin)

    def test_new_automation_requires_review(self):
        self.upstream_change(".github/workflows/example.yml", "on: push\n")
        run = self.sync(check=False)
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("Actions", run.stderr)
        self.assertEqual(self.backup_refs(), [])


if __name__ == "__main__":
    unittest.main()
