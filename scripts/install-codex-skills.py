#!/usr/bin/env python3
"""Install only this repository's skill packages, with verified local backups."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
NAME = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
GUARD = "本 fork 的输出约定（所有客户端）"
GENERATED_GUARD = "default personal research and drafts to `localReports/`"


def directory(path: Path, *, create: bool = False) -> Path:
    """Validate every path component, never follow symbolic links."""
    path = Path(os.path.abspath(path.expanduser()))
    for part in reversed((path, *path.parents)):
        try:
            mode = part.lstat().st_mode
        except FileNotFoundError:
            if not create:
                raise
            part.mkdir(mode=0o700)
            mode = part.lstat().st_mode
        if not stat.S_ISDIR(mode):
            raise ValueError(f"Not an ordinary directory: {part}")
    return path


def is_finder_cache(path: Path) -> bool:
    if path.name != ".DS_Store":
        return False
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError(f"Finder cache is not an ordinary file: {path}")
    return True


def manifest(path: Path, *, source: bool = False) -> dict:
    result = {}
    def scan(folder: Path):
        for child in sorted(folder.iterdir()):
            mode = child.lstat().st_mode
            if source and is_finder_cache(child):
                continue
            key = str(child.relative_to(path))
            if stat.S_ISDIR(mode):
                result[key] = {"kind": "dir", "mode": stat.S_IMODE(mode)}
                scan(child)
            elif stat.S_ISREG(mode):
                h = hashlib.sha256()
                with child.open("rb") as stream:
                    for block in iter(lambda: stream.read(1048576), b""):
                        h.update(block)
                result[key] = {"kind": "file", "mode": stat.S_IMODE(mode), "sha256": h.hexdigest()}
            else:
                raise ValueError(f"Symbolic link or special path refused: {child}")
    result["."] = {"kind": "dir", "mode": stat.S_IMODE(path.lstat().st_mode)}
    scan(path)
    return result


def packages(source: Path) -> dict:
    result = {}
    for path in sorted(directory(source).iterdir()):
        if is_finder_cache(path):
            continue
        if not NAME.fullmatch(path.name):
            raise ValueError(f"Invalid package name: {path.name}")
        directory(path)
        tree = manifest(path, source=True)
        if tree.get("SKILL.md", {}).get("kind") != "file":
            raise ValueError(f"Missing ordinary SKILL.md: {path.name}")
        text = (path / "SKILL.md").read_text(encoding="utf-8")
        front = text.split("\n---\n", 1)[0] if text.startswith("---\n") else ""
        if not re.search(r"(?m)^name:\s*" + re.escape(path.name) + r"\s*$", front):
            raise ValueError(f"Package name mismatch: {path.name}")
        if not (GENERATED_GUARD in text or (GUARD in text and "localReports/" in text)):
            raise ValueError(f"Missing localReports output guard: {path.name}")
        result[path.name] = tree
    if not result:
        raise ValueError("No skill packages found")
    return result


def checked_copy(source: Path, destination: Path, expected: dict, *, filter_finder_cache=False):
    def ignore(folder, names):
        return [name for name in names if is_finder_cache(Path(folder) / name)]
    shutil.copytree(source, destination, symlinks=True,
                    ignore=ignore if filter_finder_cache else None)
    if manifest(destination) != expected:
        raise ValueError(f"Copy verification failed: {destination.name}")


def install(source: Path, home: Path, backups: Path) -> None:
    specs = packages(source)
    home = Path(os.path.abspath(home.expanduser()))
    backups = Path(os.path.abspath(backups.expanduser()))
    dest = home / "skills"
    # Nothing may be written in the repository, inside a skill package, or
    # into a path containing the source tree.
    for path in (home, backups):
        if path == ROOT or ROOT in path.parents or path in ROOT.parents:
            raise ValueError("Choose paths outside the repository")
    if backups == dest or dest in backups.parents or backups in dest.parents:
        raise ValueError("Backup directory must be separate from skills")
    directory(home, create=True)
    directory(dest, create=True)
    lock = dest / ".ai-berkshire-install.lock"
    lock.mkdir(mode=0o700)  # concurrent or interrupted installs stop for inspection
    stage = None
    preserve = False
    try:
        previous = {}
        for name, expected in specs.items():
            path = dest / name
            if os.path.lexists(path):
                previous[name] = manifest(directory(path))
        changed = [name for name, tree in specs.items() if previous.get(name) != tree]
        if not changed:
            print(f"Unchanged: {len(specs)}; added: 0; replaced: 0")
            return
        directory(backups, create=True)
        backup = Path(tempfile.mkdtemp(prefix="ai-berkshire-", dir=backups))
        stage = Path(tempfile.mkdtemp(prefix=".ai-berkshire-stage-", dir=home))
        old = stage / "old"; old.mkdir()
        new = stage / "new"; new.mkdir()
        for name in changed:
            checked_copy(source / name, new / name, specs[name], filter_finder_cache=True)
            if name in previous:
                checked_copy(dest / name, backup / name, previous[name])
        (backup / "manifest.json").write_text(json.dumps(
            {"replaced": {n: previous[n] for n in changed if n in previous},
             "added": [n for n in changed if n not in previous]}, indent=2, sort_keys=True),
            encoding="utf-8")
        print(f"Verified private backup: {backup}")
        moved = []; installed = []
        try:
            for name in changed:
                path = dest / name
                if name in previous:
                    if manifest(directory(path)) != previous[name]:
                        raise ValueError(f"Destination changed during installation: {name}")
                    os.rename(path, old / name)
                    moved.append(name)
                elif os.path.lexists(path):
                    raise ValueError(f"Destination appeared during installation: {name}")
                os.rename(new / name, path)
                installed.append(name)
            for name in changed:
                if manifest(directory(dest / name)) != specs[name]:
                    raise ValueError(f"Post-install verification failed: {name}")
        except BaseException:
            try:
                for name in reversed(installed):
                    os.rename(dest / name, new / name)
                for name in reversed(moved):
                    os.rename(old / name, dest / name)
            except BaseException:
                preserve = True
                print(f"Rollback interrupted. Keep staging directory and lock: {stage} ; backup: {backup}", file=sys.stderr)
                raise
            print(f"Install rolled back; backup retained: {backup}", file=sys.stderr)
            raise
        for name in changed:
            print(f"{'Replaced' if name in previous else 'Added'}: {name}")
        print(f"Unchanged: {len(specs)-len(changed)}; added: {sum(n not in previous for n in changed)}; replaced: {sum(n in previous for n in changed)}")
    finally:
        if not preserve:
            if stage is not None:
                shutil.rmtree(stage)
            lock.rmdir()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-dir", type=Path)
    parser.add_argument("--validate-source", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex")))
    backups = args.backup_dir or Path(os.environ.get("CODEX_SKILL_BACKUP_DIR", str(home / "skill-backups")))
    os.umask(0o077)
    try:
        if args.validate_source:
            tree = packages(ROOT / "codex-skills")
            actual = {f"codex-skills/{n}/{p}" for n, files in tree.items()
                      for p, item in files.items() if item["kind"] == "file"}
            canonical = directory(ROOT / "skills")
            for path in canonical.iterdir():
                if is_finder_cache(path):
                    continue
                if path.suffix != ".md":
                    continue
                if not stat.S_ISREG(path.lstat().st_mode):
                    raise ValueError(f"Invalid canonical skill: {path.name}")
                actual.add(f"skills/{path.name}")
            tracked = set(subprocess.check_output(
                ["git", "-C", str(ROOT), "ls-files", "-z", "--", "skills", "codex-skills"]
            ).decode("utf-8").rstrip("\0").split("\0"))
            tracked = {p for p in tracked if p.startswith("codex-skills/") or (p.startswith("skills/") and (p.endswith(".md") or Path(p).name == ".DS_Store"))}
            if actual != tracked:
                raise ValueError("Skill source contains missing/untracked files; review first")
            return
        install(ROOT / "codex-skills", home, backups)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Install stopped: {error}\n")


if __name__ == "__main__":
    main()
